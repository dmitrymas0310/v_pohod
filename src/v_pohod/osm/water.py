def positive(tags, key):
    return tags.get(key) is not None and tags[key] not in ("no", "0", "false")


def point_intersections(geometry):
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Point":
        return [geometry]
    if geometry.geom_type in ("MultiPoint", "GeometryCollection"):
        return [point for child in geometry.geoms for point in point_intersections(child)]
    # Coincident lines alone are not evidence of a crossing.
    return []


def different_layers(road, water):
    try:
        return int(road["layer"]) != int(water["layer"])
    except (KeyError, ValueError, TypeError):
        return False


class WaterCrossingDetector:
    def __init__(self, config):
        self.config = config

    def detect(self, line, water, water_geometry, matching_way, objects, geometries, tree, space):
        result = []
        for intersection in point_intersections(line.intersection(water_geometry)):
            ford = matching_way if matching_way and positive(matching_way.tags, "ford") else None
            for candidate in tree.query(intersection.buffer(self.config.crossing_tolerance_m)):
                target = objects[candidate]
                if (
                    not positive(target.tags, "ford")
                    or geometries[candidate].distance(intersection)
                    > self.config.crossing_tolerance_m
                ):
                    continue
                if target.osm_type == "way" and (
                    not matching_way or target.osm_id != matching_way.osm_id
                ):
                    continue
                if (
                    target.osm_type == "node"
                    and matching_way
                    and target.osm_id not in matching_way.node_ids
                ):
                    continue
                ford = target
                break
            if ford:
                result.append((ford, "FORD", intersection))
                continue
            kind = "UNKNOWN_WATER_CROSSING"
            if matching_way:
                way_geometry = space.geometry(matching_way.geometry)
                at_crossing = any(
                    point.distance(intersection) <= self.config.max_deviation_m
                    for point in point_intersections(way_geometry.intersection(water_geometry))
                )
                if at_crossing and positive(matching_way.tags, "bridge"):
                    kind = "BRIDGE_CROSSING"
                elif at_crossing and (
                    different_layers(matching_way.tags, water.tags)
                    or positive(water.tags, "tunnel")
                    or positive(matching_way.tags, "tunnel")
                ):
                    kind = "GRADE_SEPARATED_CROSSING"
            result.append((water, kind, intersection))
        return result
