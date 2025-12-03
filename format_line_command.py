# -*- coding: utf-8 -*-
from qgis.PyQt.QtWidgets import QUndoCommand
from qgis.core import QgsVectorLayer, QgsFeature, QgsGeometry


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

        # 深拷一份，避免外部修改
        self.before_attrs = list(before_attrs)
        self.after_attrs = list(after_attrs)

    def _apply_attrs(self, attrs):
        f = self.layer.getFeature(self.target_fid)
        if not f.isValid():
            print("[FormatLineCommand] target feature invalid")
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
