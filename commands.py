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
    """
    所有“修改几何并支持 undo/redo”的命令的基类。
    负责通用的：
      - before / after 几何保存
      - updateFeature()
      - 刷新顶点显示层（vertex_layer）
      - 触发 canvas 重绘

    子类可以直接用默认的 undo()/redo()，也可以在需要时重写。
    """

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
        self.vertex_layer = vertex_layer       # 内存点图层，用于显示顶点（可为 None）
        self.feature_id = feature_id           # 要编辑的要素 ID

        # 几何要拷贝一份，避免外部引用被修改
        self.before = QgsGeometry(before_geometry) if before_geometry is not None else QgsGeometry()
        self.after = QgsGeometry(after_geometry) if after_geometry is not None else QgsGeometry()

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


# =============================================================================
# 派生类MoveVertexCommand:实现线上移动点功能，无需重载undo/redo函数
# =============================================================================
class MoveVertexCommand(GeometryEditCommand):
    """
    线上移动一个顶点的命令。
    行为与 GeometryEditCommand 完全一致，仅 text 不同。
    如将来需要在 undo/redo 时做额外操作，可重写 undo()/redo()。
    """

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
    """
    删除线要素的一个顶点的命令。
    行为与 GeometryEditCommand 相同，只是 text 不同。
    如将来需要在 undo/redo 时做额外操作，可在此类中重写。
    """

    def __init__(self, canvas, layer, vertex_layer,
                 feature_id, before_geometry, after_geometry,
                 text="Delete vertex"):
        super().__init__(canvas, layer, vertex_layer,
                         feature_id, before_geometry, after_geometry,
                         text=text)


# =============================================================================
# 派生类SplitLinesCommand:实现相交线剪断功能，需重载undo/redo函数
# =============================================================================
class SplitLinesCommand(QUndoCommand):
    """
    在一组交点处同时剪断一条或两条线要素的命令（支持多交点 + undo/redo）。

    redo():
      - 对 feature_ids 中的每条线，根据 split_points 逐点构造一小段“切割线”。
      - 使用 splitGeometry 将线段拆分成多段。
      - 第一段写回原要素，其余段作为新要素添加到同一图层。
    undo():
      - 删除本命令中新建的要素
      - 恢复原始几何
    """

    def __init__(self, canvas, layer: QgsVectorLayer,
                 fid1: int | None,
                 fid2: int | None,
                 split_points,
                 text: str = "Split lines at intersections"):
        super().__init__(text)

        self.canvas = canvas
        self.layer = layer

        # 支持 1 条或 2 条线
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

        # 剪断后的几何（用于写回原要素）
        self.after_geometries: dict[int, QgsGeometry] = {}

        # 剪断后用于“新要素”的数据：[(geom, attrs), ...]
        self.new_feature_data: list[tuple[QgsGeometry, list]] = []

        # 实际新建要素的 ID（用于 undo 删除）
        self.new_feature_ids: list[int] = []

        self._prepared = False

    def _prepare_split(self):
        """
        只在第一次 redo() 时计算剪断结果：
        - 对每条线的几何，按所有剪断点依次用一小段垂直线进行 splitGeometry
        - 得到若干段几何：
            geoms[0] 写回原要素
            geoms[1:] 作为新要素记录到 self.new_feature_data
        """
        if self._prepared:
            return

        # 构造切割线长度（跟随显示分辨率）
        mupp = self.canvas.mapSettings().mapUnitsPerPixel()
        eps = mupp * 5.0  # 切割线长度（上下各 eps）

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
                        # 某些版本需要额外参数
                        result, parts, _ = geom_copy.splitGeometry(split_line, False, [])

                    if result == Qgis.GeometryOperationResult.Success and parts:
                        # geom_copy 变成一段，其余在 parts 里
                        new_geoms_list.append(QgsGeometry(geom_copy))
                        for pg in parts:
                            new_geoms_list.append(QgsGeometry(pg))
                    else:
                        # 无法在该段剪断，保持原样
                        new_geoms_list.append(QgsGeometry(g))

                geoms = new_geoms_list

            # 最终 geoms 列表即为剪断后的若干段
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
        """
        执行剪断：
          - 更新原要素几何为 after_geometries
          - 根据 new_feature_data 新建要素，记录 new_feature_ids
        """
        self._prepare_split()
        provider = self.layer.dataProvider()
        fields = self.layer.fields()

        # 1. 先更新原要素几何
        for fid, new_geom in self.after_geometries.items():
            f = self.layer.getFeature(fid)
            if not f.isValid():
                continue
            f.setGeometry(new_geom)
            ok = self.layer.updateFeature(f)
            if not ok:
                print("[SplitLinesCommand] updateFeature in redo failed for fid", fid)

        # 2. 清空旧的 ID，准备记录本次新建的要素 ID
        self.new_feature_ids = []

        # 3. 根据几何+属性构造临时 QgsFeature 列表
        feats = []
        for geom, attrs in self.new_feature_data:
            nf = QgsFeature(fields)
            nf.setGeometry(QgsGeometry(geom))
            nf.setAttributes(list(attrs))
            feats.append(nf)

        if feats:
            # 注意：这里仍然使用 dataProvider().addFeatures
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
        """
        撤销剪断：
          - 删除本命令新建的要素
          - 恢复原几何
        """
        # 1. 删除新要素
        if self.new_feature_ids:
            for fid in self.new_feature_ids:
                if fid >= 0:
                    ok = self.layer.deleteFeature(int(fid))
                    if not ok:
                        print("[SplitLinesCommand] deleteFeature in undo failed for fid", fid)
            self.new_feature_ids = []

        # 2. 恢复原几何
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
    """
    线节点平差命令：将同一条线要素的终点移动到起点位置，使线段闭合。
    使用通用的 GeometryEditCommand 逻辑（更新几何 + 刷新顶点层 + 支持 undo/redo）。
    """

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
    """
    格式刷命令：
    - 将一条线要素的属性（样式相关字段）应用到另一条线要素上
    - 支持 undo/redo
    """

    def __init__(self, canvas, layer: QgsVectorLayer,
                 target_fid: int,
                 before_attrs, after_attrs,
                 text="Apply line format"):
        super().__init__(text)

        self.canvas = canvas
        self.layer = layer
        self.target_fid = target_fid
        # 属性要 copy 一份，避免外部修改
        self.before_attrs = list(before_attrs) if before_attrs is not None else None
        self.after_attrs = list(after_attrs) if after_attrs is not None else None

    def _apply_attrs(self, attrs):
        if attrs is None:
            return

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
    """
    图层样式格式刷命令：
    - 将 source_layer 的 renderer 应用到 target_layer
    - 支持 undo/redo 恢复原样式
    """

    def __init__(self, canvas, source_layer, target_layer,
                 text="Apply layer style"):
        super().__init__(text)

        self.canvas = canvas
        self.source_layer = source_layer
        self.target_layer = target_layer

        # renderer 需要 clone，避免引用同一个对象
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
    """
    分割区命令：
    - 使用一条折线（split_line_points）对若干面要素进行分割
    - 原要素几何更新为分割后的第一块
    - 其它部分作为新要素加入图层
    - 支持 undo/redo
    """

    def __init__(self, canvas, layer: QgsVectorLayer,
                 feature_ids,
                 split_line_points,
                 text: str = "Split polygon with line"):

        # 1. 先调用基类构造函数，占个位即可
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

        # 2. 然后做本命令自己的初始化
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
        """
        只在第一次 redo() 时计算分割结果：
        - 对每个面要素调用 splitGeometry
        - 第一块写回原要素，其他块记入 new_feature_data
        """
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
                # 某些版本带一个额外参数
                result, new_geoms, _ = geom.splitGeometry(self.split_line, False, [])

            if result != Qgis.GeometryOperationResult.Success or not new_geoms:
                # 分割失败或没有产生新几何，就保持原状
                self.after_geometries[fid] = QgsGeometry(orig_geom)
                continue

            # geom 已经变成一部分，其余在 new_geoms 里
            self.after_geometries[fid] = QgsGeometry(geom)

            f = self.layer.getFeature(fid)
            attrs = f.attributes() if f.isValid() else []

            for g in new_geoms:
                if g.isEmpty():
                    continue
                self.new_feature_data.append((QgsGeometry(g), list(attrs)))

        self._prepared = True

    def redo(self):
        """
        执行分割：
          - 更新原要素几何为 after_geometries
          - 根据 new_feature_data 新建要素，记录 new_feature_ids
        """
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
        """
        撤销分割：
          - 删除本命令新建的要素
          - 恢复原几何
        """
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
    """
    区中挖洞命令：
    - 对单个面要素的几何执行 difference(hole_geom)
    - before_geometry / after_geometry 由外部计算好传入
    - 顶点图层在面编辑中一般不需要，因此 vertex_layer 传 None
    """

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