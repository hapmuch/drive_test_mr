"""In-memory scratch layers for the current QGIS session.

Nothing is written to disk.  The layers are ordinary QgsVectorLayer memory
layers, so they can be queried, styled and exported by the user later, but
they disappear when QGIS is closed unless the user saves them explicitly.
"""

from __future__ import annotations

import re
import uuid

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsField,
    QgsProject,
    QgsVectorLayer,
)

from .compat import is_deleted
from .schema import SCHEMAS, make_date_group
from .utils import transform_geometry


class ScratchStore:
    """Append-only result layers backed by QGIS memory providers."""

    def __init__(self, project=None, crs=None):
        self.project = project or QgsProject.instance()
        self._layers = {}
        self._field_names = {}

        candidate = QgsCoordinateReferenceSystem(crs or self.project.crs())
        if not candidate.isValid():
            candidate = QgsCoordinateReferenceSystem("EPSG:4326")
        self.storage_crs = candidate

    # ------------------------------------------------------------------
    # Layer access
    # ------------------------------------------------------------------
    def layer(self, layer_name: str) -> QgsVectorLayer:
        cached = self._layers.get(layer_name)
        if cached is not None:
            if is_deleted(cached):
                # QGIS may have deleted a layer it owned after a project reset.
                self._layers.pop(layer_name, None)
                self._field_names.pop(layer_name, None)
            elif cached.isValid():
                return cached
            else:
                self._layers.pop(layer_name, None)
                self._field_names.pop(layer_name, None)

        schema = SCHEMAS.get(layer_name)
        if schema is None:
            raise KeyError("Unknown scratch layer: {}".format(layer_name))

        geometry = schema["geometry"]
        uri = geometry if geometry == "None" else "{}?crs={}".format(
            geometry, self.storage_crs.authid() or "EPSG:4326"
        )
        memory = QgsVectorLayer(uri, layer_name, "memory")
        if not memory.isValid():
            raise RuntimeError("Could not create scratch layer {}".format(layer_name))

        provider = memory.dataProvider()
        provider.addAttributes(
            [QgsField(name, qtype) for name, qtype in schema["fields"]]
        )
        memory.updateFields()
        self._layers[layer_name] = memory
        return memory

    def uri(self, layer_name: str) -> str:
        """Kept for API compatibility; scratch layers have no file URI."""
        return layer_name

    # ------------------------------------------------------------------
    # CRS
    # ------------------------------------------------------------------
    @property
    def crs(self) -> QgsCoordinateReferenceSystem:
        return self.storage_crs

    def set_storage_crs(self, crs) -> None:
        """Fix the CRS before any layer is created; ignore later changes."""
        if crs is None or not crs.isValid():
            return
        if not self._layers:
            self.storage_crs = QgsCoordinateReferenceSystem(crs)

    # ------------------------------------------------------------------
    # Feature helpers
    # ------------------------------------------------------------------
    def new_feature(self, layer_name: str, values: list):
        layer = self.layer(layer_name)
        feature = QgsFeature(layer.fields())

        names = self._field_names.get(layer_name)
        if names is None:
            names = [field.name() for field in layer.fields()]
            self._field_names[layer_name] = names

        attributes = []
        value_index = 0
        for name in names:
            if str(name).lower() == "fid":
                attributes.append(None)
                continue
            value = values[value_index] if value_index < len(values) else None
            value_index += 1
            if isinstance(value, float) and (
                value != value or value in (float("inf"), float("-inf"))
            ):
                value = None
            attributes.append(value)
        feature.setAttributes(attributes)
        return feature

    def append_features(
        self, layer_name: str, features, progress_callback=None, chunk_size: int = 200
    ) -> None:
        if not features:
            return
        provider = self.layer(layer_name).dataProvider()
        for start in range(0, len(features), chunk_size):
            chunk = features[start : start + chunk_size]
            ok, _ = provider.addFeatures(chunk)
            if not ok:
                raise RuntimeError(
                    "Failed to append features to scratch layer {}".format(layer_name)
                )
            if progress_callback:
                progress_callback()
        self.refresh_layer(layer_name)

    def refresh_layer(self, layer_name: str) -> None:
        """Invalidate the cached render so appended features show immediately."""
        layer = self._layers.get(layer_name)
        if layer is None or is_deleted(layer):
            return
        layer.updateExtents()
        layer.triggerRepaint()

    def refresh_all_layers(self) -> None:
        for layer_name in self._layers:
            self.refresh_layer(layer_name)

    def add_route(self, route_uid, route_name, geometry, source_crs, created_at):
        layer = self.layer("Routes")
        target_geometry = transform_geometry(
            geometry, source_crs, layer.crs(), self.project
        )
        feature = self.new_feature(
            "Routes", [route_uid, route_name, created_at, source_crs.authid()]
        )
        feature.setGeometry(target_geometry)
        ok, _ = layer.dataProvider().addFeatures([feature])
        if not ok:
            raise RuntimeError("Failed to store route {}".format(route_name))
        self.refresh_layer("Routes")
        return layer

    def log_run(self, values: list) -> None:
        self.append_features("RunLog", [self.new_feature("RunLog", values)])

    def replace_features(self, layer_name: str, features) -> None:
        """Replace all features in a scratch layer (used by analysis layers)."""
        layer = self.layer(layer_name)
        ids = [feature.id() for feature in layer.getFeatures()]
        if ids:
            layer.dataProvider().deleteFeatures(ids)
        if features:
            self.append_features(layer_name, features)
        else:
            self.refresh_layer(layer_name)

    # ------------------------------------------------------------------
    # Numbering / lookup
    # ------------------------------------------------------------------
    @staticmethod
    def new_route_uid() -> str:
        return uuid.uuid4().hex

    def next_route_number(self) -> int:
        numbers = []
        for feature in self.layer("Routes").getFeatures():
            match = re.search(r"(\d+)\s*$", str(feature["route_name"] or ""))
            if match:
                numbers.append(int(match.group(1)))
        return (max(numbers) + 1) if numbers else 1

    @staticmethod
    def split_route_name(name) -> tuple:
        """Return ``(prefix, number)`` for a name ending in digits."""
        text = str(name or "").strip()
        match = re.search(r"(\d+)\s*$", text)
        if match:
            return text[: match.start()], int(match.group(1))
        return text, None

    def route_name_exists(self, name) -> bool:
        target = str(name or "").strip().lower()
        for feature in self.layer("Routes").getFeatures():
            if str(feature["route_name"] or "").strip().lower() == target:
                return True
        return False

    def next_number_for_prefix(self, prefix) -> int:
        prefix = str(prefix or "")
        if not prefix.strip():
            prefix = "Route "
        pattern = re.compile(r"^{}(\d+)\s*$".format(re.escape(prefix)), re.I)
        numbers = []
        for feature in self.layer("Routes").getFeatures():
            match = pattern.match(str(feature["route_name"] or ""))
            if match:
                numbers.append(int(match.group(1)))
        return (max(numbers) + 1) if numbers else 1

    def normalized_route_name(self, name) -> str:
        """Turn the typed name into the next unique name for that prefix."""
        text = str(name or "").strip()
        if not text:
            prefix, number = "Route ", None
        else:
            prefix, number = self.split_route_name(text)
            if not prefix.strip():
                prefix, number = "Route ", None

        if number is None:
            number = self.next_number_for_prefix(prefix)
        else:
            candidate = prefix + str(number)
            while self.route_name_exists(candidate):
                number += 1
                candidate = prefix + str(number)
        return prefix + str(number)

    def next_route_name_after(self, name) -> str:
        """Return the next name in the same series as ``name``."""
        prefix, number = self.split_route_name(name)
        if not prefix.strip():
            prefix = "Route "
        if number is None:
            number = self.next_number_for_prefix(prefix)
        else:
            number += 1

        candidate = prefix + str(number)
        while self.route_name_exists(candidate):
            number += 1
            candidate = prefix + str(number)
        return candidate

    def next_run_id(self) -> int:
        highest = 0
        for feature in self.layer("RunLog").getFeatures():
            try:
                highest = max(highest, int(feature["run_id"]))
            except (TypeError, ValueError):
                continue
        return highest + 1

    def next_hotspot_number(self) -> int:
        numbers = []
        for feature in self.layer("RunLog").getFeatures():
            match = re.search(
                r"hotspot\s+(\d+)\s*$", str(feature["route_name"] or ""), re.I
            )
            if match:
                numbers.append(int(match.group(1)))
        return (max(numbers) + 1) if numbers else 1

    def route_by_uid(self, route_uid: str):
        expression = "route_uid = '{}'".format(str(route_uid).replace("'", "''"))
        for feature in self.layer("Routes").getFeatures(expression):
            crs = QgsCoordinateReferenceSystem(str(feature["source_crs"] or "EPSG:4326"))
            return feature.geometry(), crs, str(feature["route_name"] or "")
        return None, None, ""

    # ------------------------------------------------------------------
    # Project registration
    # ------------------------------------------------------------------
    def register_project_layers(self, project=None, group=None) -> None:
        project = project or self.project
        if group is None:
            root = project.layerTreeRoot()
            group = root.findGroup("Hub Lines Results")
            if group is None:
                group = root.addGroup("Hub Lines Results")

        existing_layers = set()
        for child in group.children():
            if is_deleted(child):
                continue
            get_layer = getattr(child, "layer", None)
            layer = get_layer() if callable(get_layer) else get_layer
            if layer is not None and not is_deleted(layer):
                existing_layers.add(layer.id())

        for name in (
            "Routes",
            "HubLines",
            "MR_Selected",
            "Corridors",
            "Hotspots",
            "RunLog",
            "BadSpots",
            "FocusArea",
        ):
            layer = self.layer(name)
            if project.mapLayer(layer.id()) is None:
                project.addMapLayer(layer, False)
            if layer.id() not in existing_layers:
                group.addLayer(layer)
                existing_layers.add(layer.id())

        self.refresh_all_layers()

    def filtered_layer(self, name: str, expression: str) -> QgsVectorLayer:
        """Return a subset layer over the shared scratch HubLines layer."""
        source = self.layer("HubLines")
        uri = "{}?crs={}".format(
            SCHEMAS["HubLines"]["geometry"],
            self.storage_crs.authid() or "EPSG:4326",
        )
        layer = QgsVectorLayer(uri, name or "Route", "memory")
        layer.dataProvider().addAttributes(source.fields().toList())
        layer.updateFields()
        layer.setSubsetString(expression)
        return layer


__all__ = ["ScratchStore", "make_date_group"]
