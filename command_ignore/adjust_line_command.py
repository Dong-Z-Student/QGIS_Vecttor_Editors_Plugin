# -*- coding: utf-8 -*-
from .geometry_edit_command import GeometryEditCommand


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
