# -*- coding: utf-8 -*-
"""QGIS 插件入口。QGIS 加载插件时调用 classFactory()。"""


def classFactory(iface):  # noqa: N802
    from .plugin import GeodetectorPlugin

    return GeodetectorPlugin(iface)
