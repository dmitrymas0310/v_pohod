from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid5

from shapely.geometry import mapping
from shapely.strtree import STRtree

from v_pohod.osm.schemas import ObstacleOccurrence, RouteObstacle
from v_pohod.osm.spatial import LocalSpace
from v_pohod.osm.water import WaterCrossingDetector, point_intersections, positive
from v_pohod.processing.schemas import Point


def explicit_type(tags):
    if positive(tags, "ford"):
        return "FORD"
    if tags.get("highway") == "steps":
        return "STEPS"
    if tags.get("barrier") in ("gate", "stile", "fence"):
        return tags["barrier"].upper()
    if tags.get("natural") in ("scree", "bare_rock", "wetland"):
        return tags["natural"].upper()
    return None


class ObstacleDetector:
    def __init__(self, config):
        self.config = config

    def detect(self, route_id, segments, objects):
        first = segments[0].geometry["coordinates"][0]
        space = LocalSpace([Point(lon=first[0], lat=first[1])])
        geometries = [space.geometry(obj.geometry) for obj in objects]
        tree = STRtree(geometries)
        by_way = {obj.osm_id: obj for obj in objects if obj.osm_type == "way"}
        obstacles, hits, notices = {}, {}, set()
        detected = datetime.now(timezone.utc)
        water_detector = WaterCrossingDetector(self.config)

        def add(
            obj,
            kind,
            method,
            intersection,
            segment,
            verified_geometry=False,
            properties=None,
            passage=True,
        ):
            point_ll = space.coordinates(intersection)
            # An unknown crossing is a geographic location, separate from other crossings of the same stream.
            suffix = f":{point_ll.x:.6f}:{point_ll.y:.6f}" if method == "WATER_INTERSECTION" else ""
            key = f"{obj.osm_type}:{obj.osm_id}:{kind}{suffix}"
            obstacle_id = str(uuid5(UUID(route_id), "obstacle:" + key))
            status = "UNVERIFIED" if verified_geometry else "REVIEW_REQUIRED"
            if obstacle_id not in obstacles:
                obstacles[obstacle_id] = RouteObstacle(
                    id=obstacle_id,
                    route_id=route_id,
                    type=kind,
                    geometry=mapping(point_ll) if method == "WATER_INTERSECTION" else obj.geometry,
                    source_osm_id=obj.osm_id,
                    source_osm_type=obj.osm_type,
                    detection_method=method,
                    verification_status=status,
                    detected_at=detected,
                    properties={
                        "osmTags": obj.tags,
                        "relationToRoute": "CROSSED" if passage else "NEARBY",
                        "sourceDataVersion": obj.data_version,
                        **(properties or {}),
                    },
                )
            if not passage:
                return
            obstacles[obstacle_id].properties["relationToRoute"] = "CROSSED"
            if verified_geometry:
                obstacles[obstacle_id].verification_status = "UNVERIFIED"
            line = space.geometry(segment.geometry)
            fraction = line.project(intersection) / line.length if line.length else 0
            distance = segment.start_distance_m + fraction * segment.distance_m
            continuous = obj.geometry["type"] != "Point" and method != "WATER_INTERSECTION"
            hits.setdefault(obstacle_id, []).append(
                (distance, segment.segment_id, segment.sequence, segment.direction, continuous)
            )

        for segment in segments:
            line = space.geometry(segment.geometry)
            indexes = tree.query(line.buffer(self.config.obstacle_search_buffer_m))
            matching_way = (
                by_way.get(segment.osm_way_id) if segment.match_status == "MATCHED" else None
            )
            for index in indexes:
                obj, geometry = objects[index], geometries[index]
                kind = explicit_type(obj.tags)
                if kind:
                    if geometry.geom_type == "Point":
                        delta = line.distance(geometry)
                        topological = bool(
                            matching_way
                            and obj.osm_type == "node"
                            and obj.osm_id in matching_way.node_ids
                        )
                        x0, y0 = line.coords[0]
                        x1, y1 = line.coords[-1]
                        projection = (
                            (geometry.x - x0) * (x1 - x0) + (geometry.y - y0) * (y1 - y0)
                        ) / line.length**2
                        passage = (
                            topological and 0 <= projection <= 1
                        ) or delta <= self.config.crossing_tolerance_m
                        if delta <= self.config.obstacle_search_buffer_m:
                            add(
                                obj,
                                kind,
                                "OSM_TAG",
                                geometry,
                                segment,
                                topological,
                                {"distanceToRouteM": delta},
                                passage,
                            )
                    elif geometry.geom_type in ("Polygon", "MultiPolygon"):
                        intersection = line.intersection(geometry)
                        if (
                            not intersection.is_empty
                            and intersection.length > self.config.crossing_tolerance_m
                        ):
                            add(
                                obj,
                                kind,
                                "AREA_INTERSECTION",
                                intersection.representative_point(),
                                segment,
                            )
                    else:
                        if (
                            matching_way
                            and obj.osm_type == "way"
                            and obj.osm_id == matching_way.osm_id
                        ):
                            add(
                                obj,
                                kind,
                                "OSM_MATCHED_WAY",
                                line.interpolate(0.5, normalized=True),
                                segment,
                                True,
                            )
                        else:
                            for intersection in point_intersections(line.intersection(geometry)):
                                add(obj, kind, "LINE_INTERSECTION", intersection, segment)

                if not obj.tags.get("waterway") or geometry.geom_type not in (
                    "LineString",
                    "MultiLineString",
                ):
                    continue
                for target, kind, intersection in water_detector.detect(
                    line, obj, geometry, matching_way, objects, geometries, tree, space
                ):
                    if kind == "FORD":
                        add(
                            target,
                            kind,
                            "OSM_TAG",
                            intersection,
                            segment,
                            bool(matching_way),
                            {"crossedWaterwayId": obj.osm_id},
                        )
                        continue
                    if kind == "UNKNOWN_WATER_CROSSING":
                        notices.add("UNKNOWN_WATER_CROSSING")
                    add(
                        obj,
                        kind,
                        "WATER_INTERSECTION",
                        intersection,
                        segment,
                        verified_geometry=kind != "UNKNOWN_WATER_CROSSING",
                        properties={"routeWayId": matching_way.osm_id if matching_way else None},
                    )

        occurrences = []
        for obstacle_id, passages in hits.items():
            previous = None
            previous_sequence, previous_direction = None, None
            for distance, segment_id, sequence, direction, continuous in sorted(passages):
                # Collapse the same passage touching adjacent sampling segments, not later returns.
                if previous is not None and distance - previous <= self.config.crossing_tolerance_m:
                    continue
                if (
                    continuous
                    and previous_sequence is not None
                    and sequence <= previous_sequence + 1
                    and direction == previous_direction
                ):
                    previous_sequence = sequence
                    previous = distance
                    continue
                occurrences.append(
                    ObstacleOccurrence(
                        obstacle_id=obstacle_id,
                        route_id=route_id,
                        sequence=0,
                        distance_from_start_m=distance,
                        segment_id=segment_id,
                    )
                )
                previous = distance
                previous_sequence, previous_direction = sequence, direction
        occurrences.sort(key=lambda value: (value.distance_from_start_m, value.obstacle_id))
        for sequence, occurrence in enumerate(occurrences, 1):
            occurrence.sequence = sequence
        return list(obstacles.values()), occurrences, sorted(notices)
