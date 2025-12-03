# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.gui import QgsMapTool
from qgis.core import (
    QgsVectorLayer,
    QgsWkbTypes,
    QgsGeometry,
    QgsPointXY,
)


class LinePairSelectTool(QgsMapTool):
    """
    用于依次点击选择两条线要素。
    选好两条后发出 linesSelected(fid1, fid2) 信号。
    """

    linesSelected = pyqtSignal(int, int)

    def __init__(self, canvas, line_layer: QgsVectorLayer):
        super().__init__(canvas)
        self.canvas = canvas
        self.layer = line_layer
        self.setCursor(Qt.CrossCursor)

        self._first_fid = None

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        if not isinstance(self.layer, QgsVectorLayer):
            return

        if QgsWkbTypes.geometryType(self.layer.wkbType()) != QgsWkbTypes.LineGeometry:
            return

        map_pt = self.toMapCoordinates(event.pos())
        pt_geom = QgsGeometry.fromPointXY(QgsPointXY(map_pt))

        # 找最近的一条线
        min_dist = float("inf")
        best_fid = None
        for f in self.layer.getFeatures():
            g = f.geometry()
            if g.isEmpty():
                continue
            d = g.distance(pt_geom)
            if d < min_dist:
                min_dist = d
                best_fid = f.id()

        tol = self.canvas.mapSettings().mapUnitsPerPixel() * 10
        if best_fid is None or min_dist > tol:
            return

        # 第一次点击：记录第一条线
        if self._first_fid is None:
            self._first_fid = best_fid
            self.layer.selectByIds([best_fid])
        else:
            # 第二次点击：第二条线不能与第一条相同
            if best_fid == self._first_fid:
                # 如果两次点的是同一条线，就不触发
                return

            self.layer.selectByIds([self._first_fid, best_fid])
            self.linesSelected.emit(self._first_fid, best_fid)
