# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import Qt
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.core import QgsPointXY, Qgis
import math


class PolygonHoleDrawTool(QgsMapTool):
    """
    区中挖洞时使用的多边形绘制工具。

    mode 取值：
      - "rectangle": 左键按下 → 移动 → 左键松开，绘制矩形
      - "circle": 左键按下为圆心，移动确定半径，左键松开绘制近似圆形多边形
      - "free": 左键逐点添加任意多边形顶点，右键结束绘制

    共同特性：
      - 绘制过程中实时显示多边形形状
      - 右键点击后结束绘制（不再响应后续左键/移动），但保留已绘制的图形
      - 使用 points() 返回当前多边形顶点序列（未必闭合，外部可决定是否补首尾）
      - reset() 清空多边形和 RubberBand，一般在挖洞完成后调用
    """

    def __init__(self, canvas, mode: str):
        super().__init__(canvas)
        self.canvas = canvas
        self.setCursor(Qt.CrossCursor)

        self.mode = mode  # "rectangle" / "circle" / "free"

        self._points = []                 # 已确认的多边形顶点（QgsPointXY 列表）
        self._rb = None                   # QgsRubberBand（Polygon）
        self._finished = False            # 是否已结束绘制

        # 矩形模式用
        self._start_point = None          # 左键按下的起点

        # 圆形模式用
        self._center_point = None         # 圆心

    # ------------ 内部：RubberBand 管理 ------------

    def _ensure_rubberband(self):
        if self._rb is None:
            self._rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Polygon)
            self._rb.setWidth(1)
            self._rb.setStrokeColor(Qt.red)
            self._rb.setFillColor(Qt.transparent)

    def _update_polygon(self, pts=None):
        """
        根据 pts 更新 RubberBand，如果 pts 为 None，则用 self._points。
        会自动闭合首尾（用于显示）。
        """
        self._ensure_rubberband()
        self._rb.reset(Qgis.GeometryType.Polygon)

        if pts is None:
            pts = self._points

        if not pts:
            return

        # 画点，并自动闭合
        for p in pts:
            self._rb.addPoint(p)
        if len(pts) > 1:
            self._rb.addPoint(pts[0])

    # ------------ 对外接口 ------------

    def points(self):
        """
        返回已确认的多边形顶点列表（不含鼠标预览点）。
        外部如需闭合，可自行在末尾补回首点。
        """
        return list(self._points)

    def reset(self):
        """
        清空多边形和 RubberBand（一般在“区中挖洞”执行完后调用）。
        """
        self._points = []
        self._finished = False
        self._start_point = None
        self._center_point = None
        if self._rb:
            self._rb.reset(Qgis.GeometryType.Polygon)

    # ------------ 辅助：构造矩形 & 圆形顶点 ------------

    def _build_rectangle_points(self, p1: QgsPointXY, p2: QgsPointXY):
        x1, y1 = p1.x(), p1.y()
        x2, y2 = p2.x(), p2.y()
        return [
            QgsPointXY(x1, y1),
            QgsPointXY(x2, y1),
            QgsPointXY(x2, y2),
            QgsPointXY(x1, y2),
        ]

    def _build_circle_points(self, center: QgsPointXY, radius: float, segments: int = 72):
        pts = []
        cx, cy = center.x(), center.y()
        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            pts.append(QgsPointXY(x, y))
        return pts

    # ------------ 地图事件 ------------

    def canvasPressEvent(self, event):
        if self._finished:
            return

        if event.button() != Qt.LeftButton:
            return

        map_pt = self.toMapCoordinates(event.pos())
        p = QgsPointXY(map_pt)

        if self.mode == "rectangle":
            # 记录起点，移动时再更新矩形
            self._start_point = p
            self._points = [p]
            self._update_polygon()

        elif self.mode == "circle":
            # 记录圆心
            self._center_point = p
            self._points = []  # 半径为 0 时不画
            self._update_polygon()

        elif self.mode == "free":
            # 逐点添加任意多边形顶点
            self._points.append(p)
            self._update_polygon()

    def canvasMoveEvent(self, event):
        if self._finished:
            return

        map_pt = self.toMapCoordinates(event.pos())
        p = QgsPointXY(map_pt)

        if self.mode == "rectangle":
            if self._start_point is None:
                return
            rect_pts = self._build_rectangle_points(self._start_point, p)
            self._points = rect_pts
            self._update_polygon(self._points)

        elif self.mode == "circle":
            if self._center_point is None:
                return
            # 半径为中心到当前鼠标位置的距离
            dx = p.x() - self._center_point.x()
            dy = p.y() - self._center_point.y()
            radius = math.hypot(dx, dy)
            if radius <= 0:
                return
            circle_pts = self._build_circle_points(self._center_point, radius)
            self._points = circle_pts
            self._update_polygon(self._points)

        elif self.mode == "free":
            # 自由多边形：用当前鼠标位置作为临时点进行预览
            if not self._points:
                return
            preview_pts = list(self._points)
            preview_pts.append(p)
            self._update_polygon(preview_pts)

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            # 右键结束绘制，不再响应后续事件，但保留当前图形
            self._finished = True
            self._update_polygon()  # 用当前 self._points 更新一次
            return

        if event.button() != Qt.LeftButton:
            return

        if self._finished:
            return

        if self.mode in ("rectangle", "circle"):
            # 左键松开后认为绘制完成
            self._finished = True
            self._update_polygon()
        else:
            # free 模式不在这里结束，而是靠右键结束
            pass

    def deactivate(self):
        """
        不删除 RubberBand，只是结束工具。
        RubberBand 会在外部调用 reset() 时被清空。
        """
        super().deactivate()
