from __future__ import annotations

from math import ceil

import numpy as np
from pyproj import CRS, Transformer
from shapely import transform
from shapely.geometry import LineString, box, shape
from shapely.geometry import Point as XYPoint

from v_pohod.osm.config import OSMSettings
from v_pohod.osm.schemas import OSMError
from v_pohod.processing.schemas import Point


class LocalSpace:
    def __init__(self, points: list[Point]):
        # Local azimuthal equidistant coordinates; distance totals remain WGS84 geodesics.
        lon, lat = points[0].lon, points[0].lat
        crs = CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m")
        self.forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        self.backward = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

    def point(self, point):
        return XYPoint(*self.forward.transform(point.lon, point.lat))

    def geometry(self, geometry: dict):
        return transform(
            shape(geometry), lambda xy: np.column_stack(self.forward.transform(xy[:, 0], xy[:, 1]))
        )

    def line(self, points):
        return LineString([self.forward.transform(p.lon, p.lat) for p in points])

    def coordinates(self, geometry):
        return transform(
            geometry, lambda xy: np.column_stack(self.backward.transform(xy[:, 0], xy[:, 1]))
        )


def search_boxes(points: list[Point], config: OSMSettings) -> list[tuple]:
    if max(p.lon for p in points) - min(p.lon for p in points) > 180:
        raise OSMError(
            "OSM_AREA_UNSUPPORTED", "Обогащение трека через антимеридиан пока не поддерживается."
        )
    space = LocalSpace(points)
    route = space.line(points)
    corridor = route.buffer(config.search_buffer_m)
    west, south, east, north = corridor.bounds
    nx, ny = (
        max(1, ceil((east - west) / config.tile_size_m)),
        max(1, ceil((north - south) / config.tile_size_m)),
    )
    if nx * ny > config.max_tiles * 20:
        raise OSMError("OSM_AREA_TOO_LARGE", "Слишком большая область для публичного OSM-сервиса.")
    boxes = []
    for i in range(nx):
        for j in range(ny):
            tile = box(
                west + i * config.tile_size_m,
                south + j * config.tile_size_m,
                min(east, west + (i + 1) * config.tile_size_m),
                min(north, south + (j + 1) * config.tile_size_m),
            )
            if not tile.intersects(corridor):
                continue
            bounds = space.coordinates(tile).bounds
            boxes.append((bounds[1], bounds[0], bounds[3], bounds[2]))
            if len(boxes) > config.max_tiles:
                raise OSMError("OSM_AREA_TOO_LARGE", "Превышен лимит областей OSM.")
    return boxes
