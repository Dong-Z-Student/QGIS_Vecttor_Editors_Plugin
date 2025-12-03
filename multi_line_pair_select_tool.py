# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.gui import QgsMapTool
from qgis.core import (
    QgsVectorLayer,
    QgsWkbTypes,
    QgsGeometry,
    QgsPointXY,
)


class MultiLayerLinePairSelectTool(QgsMapTool):
    """
    跨图层的“两条线选择工具”：
    - 第一次点击：在所有线图层中找到最近的一条线，记为第一条
    - 第二次点击：同样找最近的一条线，记为第二条
    - 选完两条线后发出信号：linesSelected(layer1, fid1, layer2, fid2)
    """

    linesSelected = pyqtSignal(object, int, object, int)  # (layer1, fid1, layer2, fid2)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setCursor(Qt.CrossCursor)

        self._first_layer = None
        self._first_fid = None

    def _pick_nearest_line(self, map_pt):
        """
        在当前画布的所有线图层中，找到距离 map_pt 最近的一条线要素。
        返回 (layer, fid) 或 (None, None)
        """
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
            return None, None

        return best_layer, best_fid

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        layer, fid = self._pick_nearest_line(map_pt)
        if layer is None:
            return

        # 高亮当前点击的线
        layer.selectByIds([fid])

        # 第一次点击：记录第一条线
        if self._first_layer is None:
            self._first_layer = layer
            self._first_fid = fid
            return

        # 第二次点击：记录第二条线并发出信号
        layer1 = self._first_layer
        fid1 = self._first_fid
        layer2 = layer
        fid2 = fid

        self.linesSelected.emit(layer1, fid1, layer2, fid2)

        # 如果你希望一次操作后重新开始下一轮选择，可以清空 first：
        # self._first_layer = None
        # self._first_fid = None
