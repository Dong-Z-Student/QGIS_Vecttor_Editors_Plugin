# -*- coding: utf-8 -*-
from command_ignore.geometry_edit_command import GeometryEditCommand


class MoveVertexCommand(GeometryEditCommand):
    """
    线上移动一个顶点的命令。
    目前行为与 GeometryEditCommand 完全一致，仅 text 不同。
    如将来需要在 undo/redo 时做额外操作，可重写 undo()/redo()。
    """

    def __init__(self, canvas, layer, vertex_layer,
                 feature_id, before_geometry, after_geometry,
                 text="Move vertex"):
        super().__init__(canvas, layer, vertex_layer,
                         feature_id, before_geometry, after_geometry,
                         text=text)
