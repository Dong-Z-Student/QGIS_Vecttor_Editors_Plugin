# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.gui import QgsMapTool
from qgis.core import (
    QgsVectorLayer,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsWkbTypes,
)


class LineSelectTool(QgsMapTool):
    """
    在指定线图层上，通过鼠标点击选择一条最近的线要素。
    选中后发出 lineSelected(fid) 信号。
    """
    lineSelected = pyqtSignal(int)  # 选中要素 id

    def __init__(self, canvas, line_layer: QgsVectorLayer):
        super().__init__(canvas)
        self.canvas = canvas
        self.layer = line_layer
        self.setCursor(Qt.CrossCursor)

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        if not isinstance(self.layer, QgsVectorLayer):
            return

        if QgsWkbTypes.geometryType(self.layer.wkbType()) != QgsWkbTypes.LineGeometry:
            return

        map_pt = self.toMapCoordinates(event.pos())
        pt_geom = QgsGeometry.fromPointXY(QgsPointXY(map_pt))

        min_dist = float("inf")
        best_fid = None

        # 简单遍历找到最近的一条线（线不多的话完全够用）
        for f in self.layer.getFeatures():
            g = f.geometry()
            if g.isEmpty():
                continue
            d = g.distance(pt_geom)
            if d < min_dist:
                min_dist = d
                best_fid = f.id()

        if best_fid is None:
            return

        tol = self.canvas.mapSettings().mapUnitsPerPixel() * 10
        if min_dist > tol:
            # 点击位置离任何一条线都太远，就不算选中
            return

        # 用 QGIS 自带的选中高亮这条线
        self.layer.selectByIds([best_fid])

        # 发信号让插件知道选中了哪条线
        self.lineSelected.emit(best_fid)
