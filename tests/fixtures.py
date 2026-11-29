"""Small in-memory layers shared by processor tests."""

from __future__ import annotations

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPointXY,
    QgsRectangle,
    QgsVectorLayer,
)


def make_site_mr_layers():
    """Return SITE polygon and MR point layers with the expected field names."""
    site = QgsVectorLayer("Polygon?crs=EPSG:4326", "SITE DATA", "memory")
    site.dataProvider().addAttributes(
        [
            QgsField("Cellname", QVariant.String),
            QgsField("SiteID", QVariant.String),
            QgsField("Longitude", QVariant.Double),
            QgsField("Latitude", QVariant.Double),
        ]
    )
    site.updateFields()

    site_feature = QgsFeature(site.fields())
    site_feature["Cellname"] = "CELL_A"
    site_feature["SiteID"] = "SITE-1"
    site_feature["Longitude"] = 107.5
    site_feature["Latitude"] = -6.5
    site_feature.setGeometry(
        QgsGeometry.fromRect(QgsRectangle(107.49, -6.51, 107.51, -6.49))
    )
    site.dataProvider().addFeature(site_feature)
    site.updateExtents()

    mr = QgsVectorLayer("Point?crs=EPSG:4326", "MR DATA", "memory")
    mr.dataProvider().addAttributes(
        [
            QgsField("Cell Name", QVariant.String),
            QgsField("RSRP", QVariant.Double),
            QgsField("RSRQ", QVariant.Double),
            QgsField("MR Count", QVariant.Int),
        ]
    )
    mr.updateFields()

    mr_feature = QgsFeature(mr.fields())
    mr_feature["Cell Name"] = "CELL_A"
    mr_feature["RSRP"] = -112.0
    mr_feature["RSRQ"] = -17.0
    mr_feature["MR Count"] = 3
    mr_feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(107.5005, -6.5005)))
    mr.dataProvider().addFeature(mr_feature)
    mr.updateExtents()

    return site, mr


def processor_params(site, mr, uid="uid1", name="Route 1"):
    return {
        "site_layer": site,
        "mr_layer": mr,
        "site_cell_field": "Cellname",
        "mr_cell_field": "Cell Name",
        "site_id_field": "SiteID",
        "site_lon_field": "Longitude",
        "site_lat_field": "Latitude",
        "mr_lon_field": "",
        "mr_lat_field": "",
        "buffer_value": 500.0,
        "buffer_unit": "m",
        "crs_mode": "Auto UTM",
        "custom_epsg": "",
        "route_uid": uid,
        "route_name": name,
    }
