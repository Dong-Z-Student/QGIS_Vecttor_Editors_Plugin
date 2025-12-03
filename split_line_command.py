# -*- coding: utf-8 -*-
from qgis.PyQt.QtWidgets import QUndoCommand
from qgis.core import (
    QgsGeometry,
    QgsFeature,
    QgsPointXY,
    QgsVectorLayer,
    Qgis,
)


class SplitLinesCommand(QUndoCommand):
    """
    在一组交点处同时剪断两条线要素的命令（支持多交点 + undo/redo）。

    redo():
      * 对每个 fid：
          - 从原始几何开始，依次对所有 split_points 调用 splitGeometry
          - 得到若干段 geometry：
                第一段写回原要素
                其余段的 geometry+attrs 存入 new_feature_data
      * 根据 new_feature_data 每次新建 QgsFeature，addFeatures，记录 new_feature_ids

    undo():
      * 按 new_feature_ids 删除本命令新建的要素
      * 恢复两条线原始几何
    """

    def __init__(self, canvas, layer: QgsVectorLayer,
                 fid1: int, fid2: int,
                 split_points,   # List[QgsPointXY]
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

        # 复制一下剪断点列表
        self.split_points = []
        if split_points:
            from qgis.core import QgsPointXY as _QPt
            self.split_points = [_QPt(p) for p in split_points]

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

        # 实际在图层中新建的要素 ID（用于 undo 删除）
        self.new_feature_ids: list[int] = []

        self._prepared = False

    # ------------------ 内部：对单个要素进行多次剪断 ------------------

    def _prepare_split(self):
        """
        只在第一次 redo() 时调用：
        - 对两条线分别在 self.split_points 处做剪断
        - 原要素几何替换为第一段
        - 其他段的几何+属性放入 self.new_feature_data
        """
        if self._prepared:
            return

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
                    try:
                        result, new_geoms, _ = g.splitGeometry(split_line, False)
                    except TypeError:
                        # 某些版本签名略有差异，多一个参数
                        result, new_geoms, _ = g.splitGeometry(split_line, False, [])

                    if result == Qgis.GeometryOperationResult.Success and new_geoms:
                        # 被剪成了多段：原 g 已经变成一部分，new_geoms 是其余部分
                        new_geoms_list.append(QgsGeometry(g))
                        for ng in new_geoms:
                            if not ng.isEmpty():
                                new_geoms_list.append(QgsGeometry(ng))
                    else:
                        # 此剪断点不在这段几何上，原样保留
                        new_geoms_list.append(QgsGeometry(g))

                geoms = new_geoms_list

            # 经过所有剪断点处理后的 geoms：
            # 第一段给原要素，其余每段建一个新要素
            if not geoms:
                # 理论上不应该为空，兜底一下
                self.after_geometries[fid] = QgsGeometry(orig_geom)
                continue

            self.after_geometries[fid] = QgsGeometry(geoms[0])

            base_feat = self.layer.getFeature(fid)
            attrs = base_feat.attributes() if base_feat.isValid() else []

            for g in geoms[1:]:
                if g.isEmpty():
                    continue
                self.new_feature_data.append((QgsGeometry(g), list(attrs)))

        self._prepared = True

    # ------------------ undo / redo ------------------

    def redo(self):
        """
        执行剪断：
          - 原要素几何改为剪断后的几何
          - 把 new_feature_data 中的几何+属性构造成 QgsFeature，addFeatures，
            并用 addFeatures 返回的 added 列表记录本次新建要素的 ID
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
            # 注意：这里一定要用 addFeatures 返回的 added 来拿 ID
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
        恢复剪断前状态：
          - 删除本命令新建的要素（根据 new_feature_ids）
          - 恢复原要素几何
        """
        # 1. 删除新要素：这里用 layer.deleteFeature，而不是 provider.deleteFeatures
        if self.new_feature_ids:
            for fid in self.new_feature_ids:
                if fid >= 0:
                    # 用 VectorLayer 自身的删除接口，让 QGIS 和驱动自己处理细节
                    ok = self.layer.deleteFeature(int(fid))
                    if not ok:
                        print("[SplitLinesCommand] deleteFeature in undo failed for fid", fid)
            # 清空，避免下一次误用旧 ID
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
