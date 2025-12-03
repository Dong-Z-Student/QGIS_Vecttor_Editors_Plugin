# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt, pyqtSignal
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


class VertexSelectTool(QgsMapTool):
    """
    在一条已知线要素上选择一个顶点：
    - 进入工具时，建立一个内存点图层显示所有顶点
    - 点击某个顶点附近：高亮这个点，发出 vertexSelected(point) 信号
    """
    vertexSelected = pyqtSignal(object)  # QgsPointXY

    def __init__(self, canvas, line_layer: QgsVectorLayer, feature_id: int):
        super().__init__(canvas)
        self.canvas = canvas
        self.layer = line_layer
        self.feature_id = feature_id

        self.vertex_layer = None          # 显示所有顶点的内存图层
        self.selected_rb: QgsRubberBand | None = None  # 高亮当前选中的顶点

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

        # 小蓝点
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

    # ---------- 找最近顶点 & 高亮 ----------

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

    # ---------- 鼠标 ----------

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        nearest = self._find_nearest_vertex(map_pt)
        if nearest is None:
            return

        # 高亮
        self._highlight_vertex(nearest)

        # 通知外部：选中了这个顶点
        self.vertexSelected.emit(nearest)

    def deactivate(self):
        # 不在这里删除 selected_rb，让黄色高亮在切换工具后仍然可见
        super().deactivate()

    def clearHighlight(self):
        """
        显式清除选中顶点的高亮 RubberBand。
        在插件主类中调用，比如“编辑完成”时。
        """
        if self.selected_rb is not None:
            self.canvas.scene().removeItem(self.selected_rb)
            self.selected_rb = None
