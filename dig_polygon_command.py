# -*- coding: utf-8 -*-
from qgis.core import QgsGeometry
from .geometry_edit_command import GeometryEditCommand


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
