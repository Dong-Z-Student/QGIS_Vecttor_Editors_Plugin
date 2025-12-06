# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.core import (
    QgsVectorLayer,
    QgsWkbTypes,
    QgsRectangle,
    QgsGeometry,
    QgsPointXY,
    QgsFeature,
    QgsMarkerSymbol,
    QgsSimpleMarkerSymbolLayer,
    QgsSingleSymbolRenderer,
    Qgis,
)
import math

from .commands import MoveVertexCommand


# =============================================================================
# 工具LineSelectTool:用于在活动图层上选择一条线要素（用于线上移动点/线上删除点功能）
# =============================================================================
class LineSelectTool(QgsMapTool):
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

        # 简单遍历找到最近的一条线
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
            return

        self.layer.selectByIds([best_fid])
        self.lineSelected.emit(best_fid)


# =============================================================================
# 工具VertexSelectTool：在已选中的线要素上选择一个顶点（用于线上移动点/线上删除点功能）
# =============================================================================
class VertexSelectTool(QgsMapTool):
    vertexSelected = pyqtSignal(object)  # QgsPointXY

    def __init__(self, canvas, line_layer: QgsVectorLayer, feature_id: int):
        super().__init__(canvas)
        self.canvas = canvas
        self.layer = line_layer
        self.feature_id = feature_id

        self.vertex_layer = None
        self.selected_rb: QgsRubberBand | None = None

        self.setCursor(Qt.CrossCursor)

        self._create_vertex_layer()
        self._populate_vertex_layer()

    # ---------- 顶点图层 ----------
    def _create_vertex_layer(self):
        crs_authid = self.layer.crs().authid()
        uri = f"Point?crs={crs_authid}"
        self.vertex_layer = QgsVectorLayer(uri, "Line vertices", "memory")
        if not self.vertex_layer.isValid():
            self.vertex_layer = None
            return

        # 蓝点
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
        if not self.vertex_layer:
            return

        provider = self.vertex_layer.dataProvider()

        fids = [f.id() for f in self.vertex_layer.getFeatures()]
        if fids:
            provider.deleteFeatures(fids)

        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return

        geom = feature.geometry()
        if geom.isEmpty():
            return

        pts = []
        for v in geom.vertices():
            pf = QgsFeature(self.vertex_layer.fields())
            pf.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(v.x(), v.y())))
            pts.append(pf)

        if pts:
            provider.addFeatures(pts)

        self.vertex_layer.triggerRepaint()
        self.canvas.refresh()

    # ---------- 找最近顶点&高亮 ----------
    def _find_nearest_vertex(self, map_pt: QgsPointXY):
        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return None

        geom = feature.geometry()
        if geom.isEmpty():
            return None

        min_dist = float("inf")
        nearest = None

        for v in geom.vertices():
            p = QgsPointXY(v.x(), v.y())
            d = p.distance(map_pt)
            if d < min_dist:
                min_dist = d
                nearest = p

        tol = self.canvas.mapSettings().mapUnitsPerPixel() * 10
        if nearest and min_dist <= tol:
            return nearest
        return None

    def _highlight_vertex(self, pt: QgsPointXY):
        if self.selected_rb is None:
            self.selected_rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Point)
            self.selected_rb.setWidth(8)
        self.selected_rb.setColor(Qt.green)
        self.selected_rb.reset(Qgis.GeometryType.Point)
        self.selected_rb.addPoint(pt)

    # ----------鼠标----------
    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        nearest = self._find_nearest_vertex(map_pt)
        if nearest is None:
            return

        # 高亮
        self._highlight_vertex(nearest)

        self.vertexSelected.emit(nearest)

    def deactivate(self):
        super().deactivate()

    def clearHighlight(self):
        if self.selected_rb is not None:
            self.canvas.scene().removeItem(self.selected_rb)
            self.selected_rb = None


# =============================================================================
# 工具LineVertexMoveTool：用于移动已经选中的线上选中的点（用于线上移动点功能）
# =============================================================================
class LineVertexMoveTool(QgsMapTool):
    editingFinished = pyqtSignal()

    def __init__(self, canvas, line_layer, feature_id,
                 undo_stack, selected_vertex, vertex_layer=None):
        QgsMapTool.__init__(self, canvas)

        self.canvas = canvas
        self.layer = line_layer
        self.feature_id = feature_id
        self.undo_stack = undo_stack

        # 只允许移动这个顶点
        self.selected_vertex = QgsPointXY(selected_vertex)
        self.vertex_layer = vertex_layer

        # 状态
        self._dragging = False
        self._move_rb = None
        self._start_vertex = None
        self._before_geom = None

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

        # 创建一个RubberBand显示正在被拖动的点
        self._clear_move_rubberband()
        self._move_rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Point)
        self._move_rb.setColor(Qt.red)
        self._move_rb.setWidth(8)
        self._move_rb.addPoint(self._start_vertex)

    def canvasMoveEvent(self, event):
        if not self._dragging or self._start_vertex is None:
            return

        curr_pt = self.toMapCoordinates(event.pos())

        # 更新RubberBand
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
        QgsMapTool.deactivate(self)



# =============================================================================
# FormatLineSelectTool
# =============================================================================
class FormatLineSelectTool(QgsMapTool):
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


# =============================================================================
# 工具LinePairSelectTool:用于在同一图层上选择两个线要素（用于相交线剪断功能）
# =============================================================================
class LinePairSelectTool(QgsMapTool):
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


# =============================================================================
# 工具MultiLayerLinePairSelectTool:用于在不同图层上选择两个线要素（用于相交线剪断功能）
# =============================================================================
class MultiLayerLinePairSelectTool(QgsMapTool):
    linesSelected = pyqtSignal(object, int, object, int)  # (layer1, fid1, layer2, fid2)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setCursor(Qt.CrossCursor)

        self._first_layer = None
        self._first_fid = None

    def _pick_nearest_line(self, map_pt):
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


# =============================================================================
# 工具LineAdjustSelectTool:用于框选两个平差节点（用于线节点平差功能）
# =============================================================================
class LineAdjustSelectTool(QgsMapTool):
    nodesSelected = pyqtSignal(object)  # 传一个 list 对象

    def __init__(self, canvas, line_layer: QgsVectorLayer):
        super().__init__(canvas)
        self.canvas = canvas
        self.layer = line_layer
        self.setCursor(Qt.CrossCursor)

        self._rb = None               # 框选 RubberBand
        self._is_dragging = False
        self._start_map_point = None

    # ----------------RubberBand相关----------------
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

    # ----------------鼠标事件----------------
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

    # ----------------节点收集逻辑----------------
    def _collect_nodes_in_rect(self, rect: QgsRectangle):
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


# =============================================================================
# 工具PolygonSelectTool:用于选择区要素（用于分割区/区中挖洞功能）
# =============================================================================
class PolygonSelectTool(QgsMapTool):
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


# =============================================================================
# 工具PolygonSplitLineTool:用于绘制分割线（用于分割区功能）
# =============================================================================
class PolygonSplitLineTool(QgsMapTool):
    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setCursor(Qt.CrossCursor)

        self._points = []
        self._rb = None
        self._current_mouse_point = None
        self._finished = False

    # ------------RubberBand管理------------
    def _ensure_rubberband(self):
        if self._rb is None:
            self._rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Line)
            self._rb.setWidth(2)
            self._rb.setStrokeColor(Qt.red)

    def _update_rubberband(self, temp_point=None):
        self._ensure_rubberband()
        self._rb.reset(Qgis.GeometryType.Line)

        for p in self._points:
            self._rb.addPoint(p)

        # 如果有临时点，就把临时点也画上，实现跟着鼠标动
        if temp_point is not None and self._points:
            self._rb.addPoint(QgsPointXY(temp_point))

    # ------------对外接口------------
    def points(self):
        return list(self._points)

    def reset(self):
        self._points = []
        self._current_mouse_point = None
        self._finished = False
        if self._rb:
            self._rb.reset(Qgis.GeometryType.Line)

    # ------------地图事件------------
    def canvasPressEvent(self, event):
        # 如果已经结束绘制，则忽略所有按键
        if self._finished:
            return

        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        p = QgsPointXY(map_pt)
        self._points.append(p)

        # 新增一个顶点，更新rubberband
        self._update_rubberband()

    def canvasMoveEvent(self, event):
        if self._finished or not self._points:
            return

        map_pt = self.toMapCoordinates(event.pos())
        self._current_mouse_point = map_pt
        self._update_rubberband(temp_point=map_pt)

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            # 标记为已结束绘制，后续左键/移动都不再生效
            self._finished = True
            # 去掉鼠标“拖尾”预览，只保留最终折线
            self._update_rubberband(temp_point=None)
            return
        return

    def deactivate(self):
        super().deactivate()


# =============================================================================
# 工具PolygonHoleDrawTool:用于绘制挖洞多边形（用于区中挖洞功能）
# =============================================================================
class PolygonHoleDrawTool(QgsMapTool):
    def __init__(self, canvas, mode: str):
        super().__init__(canvas)
        self.canvas = canvas
        self.setCursor(Qt.CrossCursor)

        self.mode = mode

        self._points = []
        self._rb = None
        self._finished = False

        # 矩形模式用
        self._start_point = None

        # 圆形模式用
        self._center_point = None

    # ------------RubberBand管理------------
    def _ensure_rubberband(self):
        if self._rb is None:
            self._rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Polygon)
            self._rb.setWidth(1)
            self._rb.setStrokeColor(Qt.red)
            self._rb.setFillColor(Qt.transparent)

    def _update_polygon(self, pts=None):
        self._ensure_rubberband()
        self._rb.reset(Qgis.GeometryType.Polygon)

        if pts is None:
            pts = self._points

        if not pts:
            return

        # 画点，并自动闭合
        for p in pts:
            self._rb.addPoint(p)
        if len(pts) > 1:
            self._rb.addPoint(pts[0])

    # ------------ 对外接口 ------------

    def points(self):
        return list(self._points)

    def reset(self):
        self._points = []
        self._finished = False
        self._start_point = None
        self._center_point = None
        if self._rb:
            self._rb.reset(Qgis.GeometryType.Polygon)

    # ------------辅助：构造矩形&圆形顶点------------
    def _build_rectangle_points(self, p1: QgsPointXY, p2: QgsPointXY):
        x1, y1 = p1.x(), p1.y()
        x2, y2 = p2.x(), p2.y()
        return [
            QgsPointXY(x1, y1),
            QgsPointXY(x2, y1),
            QgsPointXY(x2, y2),
            QgsPointXY(x1, y2),
        ]

    def _build_circle_points(self, center: QgsPointXY, radius: float, segments: int = 72):
        pts = []
        cx, cy = center.x(), center.y()
        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            pts.append(QgsPointXY(x, y))
        return pts

    # ------------地图事件------------
    def canvasPressEvent(self, event):
        if self._finished:
            return

        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        p = QgsPointXY(map_pt)

        if self.mode == "rectangle":
            # 记录起点，移动时再更新矩形
            self._start_point = p
            self._points = [p]
            self._update_polygon()

        elif self.mode == "circle":
            # 记录圆心
            self._center_point = p
            self._points = []  # 半径为 0 时不画
            self._update_polygon()

        elif self.mode == "free":
            # 逐点添加任意多边形顶点
            self._points.append(p)
            self._update_polygon()

    def canvasMoveEvent(self, event):
        if self._finished:
            return

        map_pt = self.toMapCoordinates(event.pos())
        p = QgsPointXY(map_pt)

        if self.mode == "rectangle":
            if self._start_point is None:
                return
            rect_pts = self._build_rectangle_points(self._start_point, p)
            self._points = rect_pts
            self._update_polygon(self._points)

        elif self.mode == "circle":
            if self._center_point is None:
                return
            #半径为中心到当前鼠标位置的距离
            dx = p.x() - self._center_point.x()
            dy = p.y() - self._center_point.y()
            radius = math.hypot(dx, dy)
            if radius <= 0:
                return
            circle_pts = self._build_circle_points(self._center_point, radius)
            self._points = circle_pts
            self._update_polygon(self._points)

        elif self.mode == "free":
            #自由多边形：用当前鼠标位置作为临时点进行预览
            if not self._points:
                return
            preview_pts = list(self._points)
            preview_pts.append(p)
            self._update_polygon(preview_pts)

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            #右键结束绘制，不再响应后续事件，但保留当前图形
            self._finished = True
            self._update_polygon()
            return

        if event.button() != Qt.LeftButton:
            return

        if self._finished:
            return

        if self.mode in ("rectangle", "circle"):
            # 左键松开后认为绘制完成
            self._finished = True
            self._update_polygon()
        else:
            pass

    def deactivate(self):
        super().deactivate()