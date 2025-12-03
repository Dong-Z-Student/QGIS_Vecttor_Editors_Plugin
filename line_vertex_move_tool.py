# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QUndoStack
from qgis.core import (
    QgsVectorLayer,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsMarkerSymbol,
    QgsSimpleMarkerSymbolLayer,
    QgsSingleSymbolRenderer,
)
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.core import Qgis

from .move_vertex_command import MoveVertexCommand


class LineVertexMoveTool(QgsMapTool):
    """
    只移动“已选顶点”的线编辑工具。

    构造参数：
        canvas          : QgsMapCanvas
        line_layer      : 线图层
        feature_id      : 要编辑的线要素 id
        undo_stack      : QUndoStack
        selected_vertex : 已选顶点（QgsPointXY）
        vertex_layer    : 显示所有顶点的内存点图层（可复用 VertexSelectTool 中的）
    """

    editingFinished = pyqtSignal()

    def __init__(self, canvas, line_layer, feature_id,
                 undo_stack, selected_vertex, vertex_layer=None):
        QgsMapTool.__init__(self, canvas)

        self.canvas = canvas
        self.layer = line_layer          # QgsVectorLayer
        self.feature_id = feature_id
        self.undo_stack = undo_stack     # QUndoStack

        # 只允许移动这个顶点
        self.selected_vertex = QgsPointXY(selected_vertex)

        # 已有的顶点图层可以复用，没有的话就自己创建一个
        self.vertex_layer = vertex_layer

        # 状态
        self._dragging = False
        self._move_rb = None            # QgsRubberBand
        self._start_vertex = None       # QgsPointXY
        self._before_geom = None        # QgsGeometry

        self.setCursor(Qt.OpenHandCursor)

        if self.vertex_layer is None:
            self._create_vertex_layer()

        self._populate_vertex_layer()

    # ------------------------------------------------------------------
    # 顶点图层：如果外部没有传入，则自己创建一个
    # ------------------------------------------------------------------
    def _create_vertex_layer(self):
        crs_authid = self.layer.crs().authid()
        uri = "Point?crs={}".format(crs_authid)
        self.vertex_layer = QgsVectorLayer(uri, "Line vertices", "memory")
        if not self.vertex_layer.isValid():
            self.vertex_layer = None
            return

        symbol_layer = QgsSimpleMarkerSymbolLayer()
        symbol_layer.setSize(2.5)
        marker_symbol = QgsMarkerSymbol()
        marker_symbol.changeSymbolLayer(0, symbol_layer)
        renderer = QgsSingleSymbolRenderer(marker_symbol)
        self.vertex_layer.setRenderer(renderer)

        layers = self.canvas.layers()
        layers.append(self.vertex_layer)
        self.canvas.setLayers(layers)

    def _populate_vertex_layer(self):
        """
        用当前线要素几何刷新顶点图层（显示所有顶点）
        """
        if not self.vertex_layer:
            return

        provider = self.vertex_layer.dataProvider()

        # 清空
        fids = [f.id() for f in self.vertex_layer.getFeatures()]
        if fids:
            provider.deleteFeatures(fids)

        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return

        geom = feature.geometry()
        if geom.isEmpty():
            return

        point_features = []
        for v in geom.vertices():
            pf = QgsFeature(self.vertex_layer.fields())
            pf.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(v.x(), v.y())))
            point_features.append(pf)

        if point_features:
            provider.addFeatures(point_features)

        self.vertex_layer.triggerRepaint()
        self.canvas.refresh()

    # ------------------------------------------------------------------
    # RubberBand
    # ------------------------------------------------------------------
    def _clear_move_rubberband(self):
        if self._move_rb:
            self.canvas.scene().removeItem(self._move_rb)
            self._move_rb = None

    # ------------------------------------------------------------------
    # 几何操作：把距离 old_vertex 最近的顶点移动到 new_vertex
    # ------------------------------------------------------------------
    def _geometry_with_vertex_moved(self, base_geom, old_vertex, new_vertex):
        tol = self.canvas.mapSettings().mapUnitsPerPixel() * 0.5

        if base_geom.isMultipart():
            lines = base_geom.asMultiPolyline()
            for line in lines:
                for i, pt in enumerate(line):
                    p = QgsPointXY(pt)
                    if p.distance(old_vertex) <= tol:
                        line[i] = QgsPointXY(new_vertex.x(), new_vertex.y())
                        return QgsGeometry.fromMultiPolylineXY(lines)
            return QgsGeometry.fromMultiPolylineXY(lines)
        else:
            line = base_geom.asPolyline()
            for i, pt in enumerate(line):
                p = QgsPointXY(pt)
                if p.distance(old_vertex) <= tol:
                    line[i] = QgsPointXY(new_vertex.x(), new_vertex.y())
                    break
            return QgsGeometry.fromPolylineXY(line)

    # ------------------------------------------------------------------
    # 鼠标事件
    # ------------------------------------------------------------------
    def canvasPressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        click_pt = event.mapPoint()
        tol = self.canvas.mapSettings().mapUnitsPerPixel() * 10

        # 只允许在“已选顶点”附近开始拖动
        if QgsPointXY(click_pt).distance(self.selected_vertex) > tol:
            return

        self._dragging = True
        self._start_vertex = QgsPointXY(self.selected_vertex)

        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            self._dragging = False
            return

        self._before_geom = QgsGeometry(feature.geometry())

        # 创建一个 RubberBand 显示正在被拖动的点
        self._clear_move_rubberband()
        self._move_rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Point)
        self._move_rb.setColor(Qt.red)
        self._move_rb.setWidth(8)
        self._move_rb.addPoint(self._start_vertex)

    def canvasMoveEvent(self, event):
        if not self._dragging or self._start_vertex is None:
            return

        curr_pt = self.toMapCoordinates(event.pos())

        # 更新 RubberBand
        if self._move_rb:
            self._move_rb.reset(Qgis.GeometryType.Point)
            self._move_rb.addPoint(curr_pt)

        # 实时预览几何
        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return

        new_geom = self._geometry_with_vertex_moved(
            self._before_geom,
            self._start_vertex,
            curr_pt
        )
        feature.setGeometry(new_geom)
        ok = self.layer.updateFeature(feature)
        if not ok:
            print("updateFeature in canvasMoveEvent failed (layer not editable?)")
            return

        self.layer.triggerRepaint()
        self._populate_vertex_layer()

    def _finish_drag(self):
        if not self._dragging:
            return

        self._dragging = False
        self._clear_move_rubberband()

        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return

        after_geom = QgsGeometry(feature.geometry())

        if (self._before_geom is None) or self._before_geom.equals(after_geom):
            # 没有实质变化就不入栈
            return

        cmd = MoveVertexCommand(
            canvas=self.canvas,
            layer=self.layer,
            vertex_layer=self.vertex_layer,
            feature_id=self.feature_id,
            before_geometry=self._before_geom,
            after_geometry=after_geom,
        )
        self.undo_stack.push(cmd)

        self._populate_vertex_layer()

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._finish_drag()

    def canvasDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._finish_drag()
            self.editingFinished.emit()

    def deactivate(self):
        self._clear_move_rubberband()
        # 顶点 layer 不在这里移除，这样可以在退出工具后继续看到顶点
        QgsMapTool.deactivate(self)
