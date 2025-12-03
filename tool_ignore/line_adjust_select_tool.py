# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.core import (
    QgsVectorLayer,
    QgsWkbTypes,
    QgsRectangle,
    QgsGeometry,
    QgsPointXY,
    Qgis,
)


class LineAdjustSelectTool(QgsMapTool):
    """
    用拉框方式选择需要进行节点平差的节点。

    nodesSelected 信号参数：list of (fid, vertex_index, QgsPointXY)
    """

    nodesSelected = pyqtSignal(object)  # 传一个 list 对象

    def __init__(self, canvas, line_layer: QgsVectorLayer):
        super().__init__(canvas)
        self.canvas = canvas
        self.layer = line_layer
        self.setCursor(Qt.CrossCursor)

        self._rb = None               # 框选 RubberBand
        self._is_dragging = False
        self._start_map_point = None

    # ---------------- RubberBand 相关 ----------------

    def _create_rubberband(self, p1: QgsPointXY, p2: QgsPointXY):
        if self._rb is None:
            self._rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Polygon)
            self._rb.setStrokeColor(Qt.red)
            self._rb.setFillColor(Qt.transparent)
            self._rb.setWidth(1)
        self._update_rubberband(p1, p2)

    def _update_rubberband(self, p1: QgsPointXY, p2: QgsPointXY):
        if not self._rb:
            return
        self._rb.reset(Qgis.GeometryType.Polygon)
        x1, y1 = p1.x(), p1.y()
        x2, y2 = p2.x(), p2.y()
        self._rb.addPoint(QgsPointXY(x1, y1))
        self._rb.addPoint(QgsPointXY(x2, y1))
        self._rb.addPoint(QgsPointXY(x2, y2))
        self._rb.addPoint(QgsPointXY(x1, y2))
        self._rb.addPoint(QgsPointXY(x1, y1))

    def _clear_rubberband(self):
        if self._rb:
            self.canvas.scene().removeItem(self._rb)
            self._rb = None

    # ---------------- 鼠标事件 ----------------

    def canvasPressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        self._is_dragging = True
        self._start_map_point = self.toMapCoordinates(event.pos())
        self._create_rubberband(self._start_map_point, self._start_map_point)

    def canvasMoveEvent(self, event):
        if not self._is_dragging or self._start_map_point is None:
            return
        curr = self.toMapCoordinates(event.pos())
        self._update_rubberband(self._start_map_point, curr)

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or not self._is_dragging:
            return

        self._is_dragging = False
        end_pt = self.toMapCoordinates(event.pos())

        rect = QgsRectangle(self._start_map_point, end_pt)
        self._clear_rubberband()

        nodes = self._collect_nodes_in_rect(rect)
        self.nodesSelected.emit(nodes)

    # ---------------- 节点收集逻辑 ----------------

    def _collect_nodes_in_rect(self, rect: QgsRectangle):
        """
        遍历当前线图层，收集矩形范围内的所有顶点。
        返回格式：[(fid, QgsPointXY), ...]
        """
        nodes = []

        if not isinstance(self.layer, QgsVectorLayer):
            return nodes

        if QgsWkbTypes.geometryType(self.layer.wkbType()) != QgsWkbTypes.LineGeometry:
            return nodes

        for f in self.layer.getFeatures():
            geom = f.geometry()
            if geom.isEmpty():
                continue

            if geom.isMultipart():
                parts = geom.asMultiPolyline()
                for part in parts:
                    for pt in part:
                        if rect.contains(pt):
                            nodes.append((f.id(), QgsPointXY(pt)))
            else:
                line = geom.asPolyline()
                for pt in line:
                    if rect.contains(pt):
                        nodes.append((f.id(), QgsPointXY(pt)))

        return nodes


    def deactivate(self):
        self._clear_rubberband()
        super().deactivate()
