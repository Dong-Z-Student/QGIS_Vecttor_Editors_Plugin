# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.gui import QgsMapTool
from qgis.core import (
    QgsVectorLayer,
    QgsWkbTypes,
    QgsGeometry,
    QgsPointXY,
)


class PolygonSelectTool(QgsMapTool):
    """
    面要素选择工具：
    - 左键点击地图，在所有面图层中寻找最近的一个面要素
    - 选中后发出 featureSelected(layer, fid) 信号
    """

    featureSelected = pyqtSignal(object, int)  # (QgsVectorLayer, fid)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setCursor(Qt.CrossCursor)

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        pt_geom = QgsGeometry.fromPointXY(QgsPointXY(map_pt))

        best_layer = None
        best_fid = None
        min_dist = float("inf")

        # 在画布上的所有面图层中寻找最近的一个面要素
        for layer in self.canvas.layers():
            if not isinstance(layer, QgsVectorLayer):
                continue
            if QgsWkbTypes.geometryType(layer.wkbType()) != QgsWkbTypes.PolygonGeometry:
                continue

            for f in layer.getFeatures():
                g = f.geometry()
                if g.isEmpty():
                    continue

                # 使用到多边形的距离
                d = g.distance(pt_geom)
                if d < min_dist:
                    min_dist = d
                    best_layer = layer
                    best_fid = f.id()

        tol = self.canvas.mapSettings().mapUnitsPerPixel() * 10.0
        if best_layer is None or best_fid is None or min_dist > tol:
            # 点击位置离所有面要素太远
            return

        best_layer.selectByIds([best_fid])
        self.featureSelected.emit(best_layer, best_fid)
