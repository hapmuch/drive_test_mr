"""Drive Test Link Tools QGIS plugin."""

from .plugin import DriveTestHubLinesPlugin


def classFactory(iface):
    return DriveTestHubLinesPlugin(iface)
