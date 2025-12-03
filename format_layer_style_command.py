# -*- coding: utf-8 -*-
from qgis.PyQt.QtWidgets import QUndoCommand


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
