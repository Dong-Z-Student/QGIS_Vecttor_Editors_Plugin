# -*- coding: utf-8 -*-
from .geometry_edit_command import GeometryEditCommand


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
