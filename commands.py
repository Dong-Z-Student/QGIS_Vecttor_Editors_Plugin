# -*- coding: utf-8 -*-
from qgis.PyQt.QtWidgets import QUndoCommand
from qgis.core import (
    QgsGeometry,
    QgsFeature,
    QgsPointXY,
    QgsVectorLayer,
    Qgis,
)

# =============================================================================
# 基类GeometryEditCommand：为部分派生类实现了undo/redo功能避免代码冗余，其余派生类与基类逻辑不同时自己重载即可
# =============================================================================
class GeometryEditCommand(QUndoCommand):
    def __init__(
        self,
        canvas,
        layer: QgsVectorLayer,
        vertex_layer,
        feature_id,
        before_geometry: QgsGeometry,
        after_geometry: QgsGeometry,
        text: str = "Geometry edit",
    ):
        super().__init__(text)

        self.canvas = canvas
        self.layer: QgsVectorLayer = layer     # 被编辑的目标图层
        self.vertex_layer = vertex_layer       # 内存点图层，用于显示顶点
        self.feature_id = feature_id           # 要编辑的要素 ID

        # 深拷贝，避免外部引用修改
        self.before = QgsGeometry(before_geometry) if before_geometry is not None else QgsGeometry()
        self.after = QgsGeometry(after_geometry) if after_geometry is not None else QgsGeometry()

    # 刷新顶点显示图层
    def _update_vertex_layer(self):
        if not self.vertex_layer:
            return

        provider = self.vertex_layer.dataProvider()

        # 删除原有所有点
        fids = [f.id() for f in self.vertex_layer.getFeatures()]
        if fids:
            provider.deleteFeatures(fids)

        # 从目标图层取出当前几何
        feature = self.layer.getFeature(self.feature_id)
        if not feature.isValid():
            return

        geom = feature.geometry()
        if geom.isEmpty():
            return

        # 对每一个顶点创建一个点要素
        point_features = []
        for v in geom.vertices():
            pf = QgsFeature(self.vertex_layer.fields())
            pf.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(v.x(), v.y())))
            point_features.append(pf)

        if point_features:
            provider.addFeatures(point_features)

        self.vertex_layer.triggerRepaint()
        self.canvas.refresh()

    # 默认undo/redo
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


# =============================================================================
# 派生类MoveVertexCommand:实现线上移动点功能，无需重载undo/redo函数
# =============================================================================
class MoveVertexCommand(GeometryEditCommand):
    def __init__(self, canvas, layer, vertex_layer,
                 feature_id, before_geometry, after_geometry,
                 text="Move vertex"):
        super().__init__(canvas, layer, vertex_layer,
                         feature_id, before_geometry, after_geometry,
                         text=text)


# =============================================================================
# 派生类DeleteVertexCommand:实现线上删除点功能，无需重载undo/redo函数
# =============================================================================
class DeleteVertexCommand(GeometryEditCommand):
    def __init__(self, canvas, layer, vertex_layer,
                 feature_id, before_geometry, after_geometry,
                 text="Delete vertex"):
        super().__init__(canvas, layer, vertex_layer,
                         feature_id, before_geometry, after_geometry,
                         text=text)


# =============================================================================
# 派生类SplitLinesCommand:实现相交线剪断功能，需重载undo/redo函数，且继承自QUndoCommand
# =============================================================================
class SplitLinesCommand(QUndoCommand):
    def __init__(self, canvas, layer: QgsVectorLayer,
                 fid1: int | None,
                 fid2: int | None,
                 split_points,
                 text: str = "Split lines at intersections"):
        super().__init__(text)

        self.canvas = canvas
        self.layer = layer

        # 支持1条或2条线
        self.feature_ids = []
        if fid1 is not None:
            self.feature_ids.append(fid1)
        if fid2 is not None:
            self.feature_ids.append(fid2)

        # 复制剪断点列表
        self.split_points = []
        if split_points:
            self.split_points = [QgsPointXY(p) for p in split_points]

        # 保存原始几何
        self.before_geometries: dict[int, QgsGeometry] = {}
        for fid in self.feature_ids:
            f = self.layer.getFeature(fid)
            if f.isValid():
                self.before_geometries[fid] = QgsGeometry(f.geometry())

        # 剪断后的几何
        self.after_geometries: dict[int, QgsGeometry] = {}
        self.new_feature_data: list[tuple[QgsGeometry, list]] = []

        # 新建要素的ID
        self.new_feature_ids: list[int] = []

        self._prepared = False

    def _prepare_split(self):
        if self._prepared:
            return

        # 构造切割线长度
        mupp = self.canvas.mapSettings().mapUnitsPerPixel()
        eps = mupp * 5.0  # 切割线长度

        for fid in self.feature_ids:
            orig_geom = self.before_geometries.get(fid)
            if orig_geom is None or orig_geom.isEmpty():
                # 没有原始几何，保持不变
                self.after_geometries[fid] = QgsGeometry(orig_geom)
                continue

            # 从原始几何开始，列表里维护当前所有段
            geoms = [QgsGeometry(orig_geom)]

            # 对每一个剪断点依次处理
            for pt in self.split_points:
                x = pt.x()
                y = pt.y()
                # 构造穿过该点的一小段垂直线
                split_line = [QgsPointXY(x, y - eps), QgsPointXY(x, y + eps)]

                new_geoms_list = []

                for g in geoms:
                    # 对列表里的每一段尝试剪断
                    if g.isEmpty():
                        new_geoms_list.append(QgsGeometry(g))
                        continue

                    geom_copy = QgsGeometry(g)
                    try:
                        result, parts, _ = geom_copy.splitGeometry(split_line, False)
                    except TypeError:
                        result, parts, _ = geom_copy.splitGeometry(split_line, False, [])

                    if result == Qgis.GeometryOperationResult.Success and parts:
                        new_geoms_list.append(QgsGeometry(geom_copy))
                        for pg in parts:
                            new_geoms_list.append(QgsGeometry(pg))
                    else:
                        # 无法在该段剪断，保持原样
                        new_geoms_list.append(QgsGeometry(g))

                geoms = new_geoms_list

            # 最终geoms列表即为剪断后的若干段
            if not geoms:
                # 没有产生新几何，保持原几何
                self.after_geometries[fid] = QgsGeometry(orig_geom)
                continue

            # 第一段写回原要素，其余做新要素
            self.after_geometries[fid] = QgsGeometry(geoms[0])

            # 记录新要素的几何和属性
            f = self.layer.getFeature(fid)
            attrs = f.attributes() if f.isValid() else []
            for g in geoms[1:]:
                if g.isEmpty():
                    continue
                self.new_feature_data.append((QgsGeometry(g), list(attrs)))

        self._prepared = True

    def redo(self):
        self._prepare_split()
        provider = self.layer.dataProvider()
        fields = self.layer.fields()

        # 更新原要素几何
        for fid, new_geom in self.after_geometries.items():
            f = self.layer.getFeature(fid)
            if not f.isValid():
                continue
            f.setGeometry(new_geom)
            ok = self.layer.updateFeature(f)
            if not ok:
                print("[SplitLinesCommand] updateFeature in redo failed for fid", fid)

        # 清空旧ID，准备记录本次新建的要素ID
        self.new_feature_ids = []

        # 根据几何+属性构造临时QgsFeature列表
        feats = []
        for geom, attrs in self.new_feature_data:
            nf = QgsFeature(fields)
            nf.setGeometry(QgsGeometry(geom))
            nf.setAttributes(list(attrs))
            feats.append(nf)

        if feats:
            ok, added = provider.addFeatures(feats)
            if not ok:
                print("[SplitLinesCommand] addFeatures in redo failed")
            else:
                for af in added:
                    fid = int(af.id())
                    if fid >= 0:
                        self.new_feature_ids.append(fid)

        self.layer.triggerRepaint()
        self.canvas.refresh()

    def undo(self):
        # 删除新要素
        if self.new_feature_ids:
            for fid in self.new_feature_ids:
                if fid >= 0:
                    ok = self.layer.deleteFeature(int(fid))
                    if not ok:
                        print("[SplitLinesCommand] deleteFeature in undo failed for fid", fid)
            self.new_feature_ids = []

        # 恢复原几何
        for fid, old_geom in self.before_geometries.items():
            f = self.layer.getFeature(fid)
            if not f.isValid():
                continue
            f.setGeometry(old_geom)
            ok = self.layer.updateFeature(f)
            if not ok:
                print("[SplitLinesCommand] updateFeature in undo failed for fid", fid)

        self.layer.triggerRepaint()
        self.canvas.refresh()


# =============================================================================
# 派生类AdjustLineCommand:实现线节点平差功能，无需重载undo/redo函数
# =============================================================================
class AdjustLineCommand(GeometryEditCommand):
    def __init__(self, canvas, layer, vertex_layer,
                 feature_id, before_geometry, after_geometry,
                 text="Adjust line endpoints (close line)"):
        super().__init__(
            canvas=canvas,
            layer=layer,
            vertex_layer=vertex_layer,
            feature_id=feature_id,
            before_geometry=before_geometry,
            after_geometry=after_geometry,
            text=text,
        )


# =============================================================================
# 派生类FormatLineCommand:实现同一图层不同线之间的格式刷功能，需重载undo/redo函数
# =============================================================================
class FormatLineCommand(QUndoCommand):
    def __init__(self, canvas, layer: QgsVectorLayer,
                 target_fid: int,
                 before_attrs, after_attrs,
                 text="Apply line format"):
        super().__init__(text)

        self.canvas = canvas
        self.layer = layer
        self.target_fid = target_fid

        self.before_attrs = list(before_attrs) if before_attrs is not None else None
        self.after_attrs = list(after_attrs) if after_attrs is not None else None

    def _apply_attrs(self, attrs):
        f = self.layer.getFeature(self.target_fid)
        if not f.isValid():
            print("[FormatLineCommand] target feature invalid:", self.target_fid)
            return

        f.setAttributes(attrs)
        ok = self.layer.updateFeature(f)
        if not ok:
            print("[FormatLineCommand] updateFeature failed for fid", self.target_fid)
            return

        self.layer.triggerRepaint()
        self.canvas.refresh()

    def undo(self):
        self._apply_attrs(self.before_attrs)

    def redo(self):
        self._apply_attrs(self.after_attrs)


# =============================================================================
# 派生类FormatLayerStyleCommand:实现不同图层不同线之间的格式刷功能，需重载undo/redo函数
# =============================================================================
class FormatLayerStyleCommand(QUndoCommand):
    def __init__(self, canvas, source_layer, target_layer,
                 text="Apply layer style"):
        super().__init__(text)

        self.canvas = canvas
        self.source_layer = source_layer
        self.target_layer = target_layer

        # 避免引用同一个对象
        self.before_renderer = target_layer.renderer().clone()
        self.after_renderer = source_layer.renderer().clone()

    def undo(self):
        self.target_layer.setRenderer(self.before_renderer.clone())
        self.target_layer.triggerRepaint()
        self.canvas.refresh()

    def redo(self):
        self.target_layer.setRenderer(self.after_renderer.clone())
        self.target_layer.triggerRepaint()
        self.canvas.refresh()


# =============================================================================
# 派生类SplitPolygonCommand:实现分割区功能，需重载undo/redo函数
# =============================================================================
class SplitPolygonCommand(GeometryEditCommand):
    def __init__(self, canvas, layer: QgsVectorLayer,
                 feature_ids,
                 split_line_points,
                 text: str = "Split polygon with line"):

        # 先调用基类构造函数占位
        rep_fid = feature_ids[0] if feature_ids else None

        super().__init__(
            canvas=canvas,
            layer=layer,
            vertex_layer=None,
            feature_id=rep_fid,
            before_geometry=None,
            after_geometry=None,
            text=text,
        )

        # 然后做本命令自己的初始化
        self.feature_ids = list(feature_ids)
        self.split_line = [QgsPointXY(p) for p in split_line_points]

        self.before_geometries: dict[int, QgsGeometry] = {}
        self.after_geometries: dict[int, QgsGeometry] = {}
        self.new_feature_data = []
        self.new_feature_ids = []

        for fid in self.feature_ids:
            f = self.layer.getFeature(fid)
            if f.isValid():
                self.before_geometries[fid] = QgsGeometry(f.geometry())

        self._prepared = False

    def _prepare_split(self):
        if self._prepared:
            return

        if not self.split_line or len(self.split_line) < 2:
            for fid, g in self.before_geometries.items():
                self.after_geometries[fid] = QgsGeometry(g)
            self._prepared = True
            return

        for fid in self.feature_ids:
            orig_geom = self.before_geometries.get(fid)
            if orig_geom is None or orig_geom.isEmpty():
                self.after_geometries[fid] = QgsGeometry(orig_geom)
                continue

            geom = QgsGeometry(orig_geom)
            try:
                result, new_geoms, _ = geom.splitGeometry(self.split_line, False)
            except TypeError:
                result, new_geoms, _ = geom.splitGeometry(self.split_line, False, [])

            if result != Qgis.GeometryOperationResult.Success or not new_geoms:
                # 分割失败或没有产生新几何，就保持原状
                self.after_geometries[fid] = QgsGeometry(orig_geom)
                continue

            self.after_geometries[fid] = QgsGeometry(geom)

            f = self.layer.getFeature(fid)
            attrs = f.attributes() if f.isValid() else []

            for g in new_geoms:
                if g.isEmpty():
                    continue
                self.new_feature_data.append((QgsGeometry(g), list(attrs)))

        self._prepared = True

    def redo(self):
        self._prepare_split()
        provider = self.layer.dataProvider()
        fields = self.layer.fields()

        # 更新原要素
        for fid, new_geom in self.after_geometries.items():
            f = self.layer.getFeature(fid)
            if not f.isValid():
                continue
            f.setGeometry(new_geom)
            ok = self.layer.updateFeature(f)
            if not ok:
                print("[SplitPolygonCommand] updateFeature in redo failed for fid", fid)

        # 创建新要素
        self.new_feature_ids = []
        feats = []
        for geom, attrs in self.new_feature_data:
            nf = QgsFeature(fields)
            nf.setGeometry(QgsGeometry(geom))
            nf.setAttributes(list(attrs))
            feats.append(nf)

        if feats:
            ok, added = provider.addFeatures(feats)
            if not ok:
                print("[SplitPolygonCommand] addFeatures in redo failed")
            else:
                for af in added:
                    fid = int(af.id())
                    if fid >= 0:
                        self.new_feature_ids.append(fid)

        self.layer.triggerRepaint()
        self.canvas.refresh()

    def undo(self):
        # 删除新要素
        if self.new_feature_ids:
            for fid in self.new_feature_ids:
                if fid >= 0:
                    ok = self.layer.deleteFeature(int(fid))
                    if not ok:
                        print("[SplitPolygonCommand] deleteFeature in undo failed for fid", fid)
            self.new_feature_ids = []

        # 恢复原几何
        for fid, old_geom in self.before_geometries.items():
            f = self.layer.getFeature(fid)
            if not f.isValid():
                continue
            f.setGeometry(old_geom)
            ok = self.layer.updateFeature(f)
            if not ok:
                print("[SplitPolygonCommand] updateFeature in undo failed for fid", fid)

        self.layer.triggerRepaint()
        self.canvas.refresh()


# =============================================================================
# 派生类DigPolygonCommand:实现分割区功能，无需重载undo/redo函数
# =============================================================================
class DigPolygonCommand(GeometryEditCommand):
    def __init__(self, canvas, layer,
                 feature_id: int,
                 before_geometry: QgsGeometry,
                 after_geometry: QgsGeometry,
                 text: str = "Dig hole in polygon"):
        super().__init__(
            canvas=canvas,
            layer=layer,
            vertex_layer=None,
            feature_id=feature_id,
            before_geometry=before_geometry,
            after_geometry=after_geometry,
            text=text,
        )