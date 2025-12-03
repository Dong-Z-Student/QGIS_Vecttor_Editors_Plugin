# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.gui import QgsMapTool
from qgis.core import (
    QgsVectorLayer,
    QgsWkbTypes,
    QgsGeometry,
    QgsPointXY,
)


class FormatLineSelectTool(QgsMapTool):
    """
    格式刷用的线选择工具：
    - 左键点击地图，遍历画布上所有线图层，找到最近的一条线要素
    - 发出 featureSelected(layer, fid) 信号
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

        for layer in self.canvas.layers():
            if not isinstance(layer, QgsVectorLayer):
                continue
            if QgsWkbTypes.geometryType(layer.wkbType()) != QgsWkbTypes.LineGeometry:
                continue

            for f in layer.getFeatures():
                g = f.geometry()
                if g.isEmpty():
                    continue
                d = g.distance(pt_geom)
                if d < min_dist:
                    min_dist = d
                    best_layer = layer
                    best_fid = f.id()

        tol = self.canvas.mapSettings().mapUnitsPerPixel() * 10
        if best_layer is None or best_fid is None or min_dist > tol:
            # 点击位置离所有线要素太远
            return

        # 在对应图层上高亮选中
        best_layer.selectByIds([best_fid])
        self.featureSelected.emit(best_layer, best_fid)
