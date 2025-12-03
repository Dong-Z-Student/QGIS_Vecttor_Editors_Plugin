from qgis.core import (
    QgsVectorLayer,
    QgsGeometry,
    QgsFeature,
    QgsPointXY,
    Qgis,
)

# 关键：继承你已有的几何编辑基类
from command_ignore.geometry_edit_command import GeometryEditCommand


class SplitPolygonCommand(GeometryEditCommand):
    """
    分割区命令：
    - 使用一条折线（split_line_points）对若干面要素进行分割
    - 原要素几何更新为被分割后的第一块
    - 其余块作为新要素加入图层
    - 支持 undo/redo
    """

    def __init__(self, canvas, layer: QgsVectorLayer,
                 feature_ids,
                 split_line_points,
                 text: str = "Split polygon with line"):

        # 1. 先调用基类构造函数，占个位即可
        #    这里传入一个“代表性”的 feature_id（例如第一条），
        #    before/after_geometry 先传 None，因为我们会在 _prepare_split 里自己算。
        rep_fid = feature_ids[0] if feature_ids else None

        super().__init__(
            canvas=canvas,
            layer=layer,
            vertex_layer=None,       # 面编辑没有单独的顶点层，这里传 None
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
            # 分割线不合法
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
