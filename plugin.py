# -*- coding: utf-8 -*-
"""插件入口：注册菜单与工具栏按钮，打开分析对话框。"""

from __future__ import annotations

import os

from qgis.core import QgsMessageLog
from qgis.PyQt.QtGui import QIcon

try:  # Qt5：QAction 在 QtWidgets；Qt6 移到了 QtGui
    from qgis.PyQt.QtWidgets import QAction
except ImportError:  # pragma: no cover
    from qgis.PyQt.QtGui import QAction


class GeodetectorPlugin(object):

    MENU = "GeoDetector 地理探测器"

    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None

    # ------------------------------------------------------------------
    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), "icon.png")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()

        self.action = QAction(icon, "地理探测器…", self.iface.mainWindow())
        self.action.setToolTip("地理探测器：因子探测 / 交互探测 / 风险探测 / 生态探测")
        self.action.setStatusTip("用 q 统计量分析空间分异的驱动因子")
        self.action.triggered.connect(self.run)

        self.iface.addToolBarIcon(self.action)
        # iface 方法在不同 QGIS 版本上略有差异，探测后调用，避免菜单注册失败连带插件加载失败
        fn = getattr(self.iface, "addPluginToMenu", None)
        if fn is not None:
            try:
                fn(self.MENU, self.action)
            except Exception as exc:  # 菜单接口在部分版本上不可用，降级为工具栏按钮
                QgsMessageLog.logMessage(
                    "GeoDetector: 注册菜单失败，仅保留工具栏按钮。{}".format(exc),
                    "GeoDetector",
                )

    def unload(self):
        if self.action is not None:
            fn = getattr(self.iface, "removePluginMenu", None)
            if fn is not None:
                try:
                    fn(self.MENU, self.action)
                except Exception as exc:  # 菜单未注册成功时移除会失败，不影响卸载流程
                    QgsMessageLog.logMessage(
                        "GeoDetector: 移除菜单失败，忽略。{}".format(exc),
                        "GeoDetector",
                    )
            self.iface.removeToolBarIcon(self.action)
            self.action = None
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None

    # ------------------------------------------------------------------
    def run(self):
        from .dialog import GeodetectorDialog

        if self.dialog is None:
            self.dialog = GeodetectorDialog(self.iface, self.iface.mainWindow())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
