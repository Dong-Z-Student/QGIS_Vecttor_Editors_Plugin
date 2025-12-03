# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.core import QgsPointXY, Qgis


class PolygonSplitLineTool(QgsMapTool):
    """
    用于绘制分割线的工具：
    - 左键点击：依次添加折线顶点
    - 鼠标移动：从最后一个顶点到鼠标位置实时预览“拖尾”线段
    - 右键点击：结束绘制（不再响应后续左键/鼠标移动），但保留已绘制的分割线
    - 分割完成后，由外部调用 reset() 来清除分割线
    """

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setCursor(Qt.CrossCursor)

        self._points = []                 # 已确认的折线顶点（QgsPointXY 列表）
        self._rb = None                   # RubberBand
        self._current_mouse_point = None  # 当前鼠标位置（地图坐标）
        self._finished = False            # 是否已结束绘制（右键后为 True）

    # ------------ 内部：RubberBand 管理 ------------

    def _ensure_rubberband(self):
        if self._rb is None:
            self._rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Line)
            self._rb.setWidth(2)
            self._rb.setStrokeColor(Qt.red)

    def _update_rubberband(self, temp_point=None):
        """
        用 _points + 可选的临时点（鼠标位置）更新显示。
        """
        self._ensure_rubberband()
        self._rb.reset(Qgis.GeometryType.Line)

        for p in self._points:
            self._rb.addPoint(p)

        # 如果有临时点，就把临时点也画上，实现“尾巴”跟着鼠标动
        if temp_point is not None and self._points:
            self._rb.addPoint(QgsPointXY(temp_point))

    # ------------ 对外接口 ------------

    def points(self):
        """
        返回已确认的折线点（不包括鼠标预览点）
        """
        return list(self._points)

    def reset(self):
        """
        清空折线和 RubberBand（通常在“分割区”执行完成后调用）。
        """
        self._points = []
        self._current_mouse_point = None
        self._finished = False
        if self._rb:
            self._rb.reset(Qgis.GeometryType.Line)

    # ------------ 地图事件 ------------

    def canvasPressEvent(self, event):
        # 如果已经结束绘制，则忽略所有按键
        if self._finished:
            return

        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        p = QgsPointXY(map_pt)
        self._points.append(p)

        # 新增一个顶点后，更新 rubberband（此时没有临时点）
        self._update_rubberband()

    def canvasMoveEvent(self, event):
        # 已结束绘制 or 尚未有任何点 时，不预览
        if self._finished or not self._points:
            return

        map_pt = self.toMapCoordinates(event.pos())
        self._current_mouse_point = map_pt
        # 用当前鼠标位置做临时点更新显示
        self._update_rubberband(temp_point=map_pt)

    def canvasReleaseEvent(self, event):
        """
        右键：结束绘制（不再添加点，不再预览），但保留已绘制的线。
        左键：不做额外处理（真正添加点的逻辑在 canvasPressEvent 里）。
        """
        if event.button() == Qt.RightButton:
            # 标记为已结束绘制，后续左键/移动都不再生效
            self._finished = True
            # 去掉鼠标“拖尾”预览，只保留最终折线
            self._update_rubberband(temp_point=None)
            return

        # 其他按键，这里不需要做事
        return

    def deactivate(self):
        """
        注意：这里不删除 RubberBand，仅结束工具。
        分割线在“分割区”执行完成后，由外部调用 reset() 来清除。
        """
        super().deactivate()
