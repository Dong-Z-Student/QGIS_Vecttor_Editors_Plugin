# -*- coding: utf-8 -*-
from qgis.PyQt.QtWidgets import QUndoCommand
from qgis.core import (
    QgsGeometry,
    QgsFeature,
    QgsPointXY,
    QgsVectorLayer,
)


class GeometryEditCommand(QUndoCommand):
    """
    所有“修改几何并支持 undo/redo”的命令的基类。
    负责通用的：
      - before / after 几何保存
      - updateFeature()
      - 刷新顶点显示层（vertex_layer）
      - 触发 canvas 重绘
    子类可以直接用默认的 undo()/redo()，或者根据需要重写。
    """

    def __init__(self, canvas, layer, vertex_layer,
                 feature_id, before_geometry, after_geometry,
                 text="Geometry edit"):
        QUndoCommand.__init__(self, text)

        self.canvas = canvas                   # QgsMapCanvas
        self.layer: QgsVectorLayer = layer     # 被编辑的目标图层
        self.vertex_layer = vertex_layer       # 内存点图层，用于显示顶点
        self.feature_id = feature_id           # 要编辑的要素 ID

        # 几何要拷贝一份，避免外部引用被修改
        self.before = QgsGeometry(before_geometry)
        self.after = QgsGeometry(after_geometry)

    # ---- 内部：刷新顶点显示图层 ----
    def _update_vertex_layer(self):
        """
        默认行为：清空 vertex_layer，使用当前要素几何重新生成所有顶点。
        如有特殊需求，子类可以重写这个函数。
        """
        if not self.vertex_layer:
            return

        provider = self.vertex_layer.dataProvider()

        # 删除原有所有点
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

    # ---- 默认 undo / redo ----
    def undo(self):
        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return

        feature.setGeometry(self.before)
        ok = self.layer.updateFeature(feature)
        if not ok:
            print("updateFeature in GeometryEditCommand.undo failed")
            return

        self.layer.triggerRepaint()
        self._update_vertex_layer()

    def redo(self):
        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return

        feature.setGeometry(self.after)
        ok = self.layer.updateFeature(feature)
        if not ok:
            print("updateFeature in GeometryEditCommand.redo failed")
            return

        self.layer.triggerRepaint()
        self._update_vertex_layer()
