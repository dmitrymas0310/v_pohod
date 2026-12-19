from datetime import datetime, timezone
from uuid import uuid4

from test_osm_matching import straight_fixture, way

from v_pohod.osm.config import OSMSettings
from v_pohod.osm.matching import MapMatchingProcessor
from v_pohod.osm.obstacles import ObstacleDetector
from v_pohod.osm.schemas import OSMObject


def node(osm_id, lat, lon, **tags):
    return OSMObject(
        osm_id=osm_id,
        osm_type="node",
        tags=tags,
        geometry={"type": "Point", "coordinates": [lon, lat]},
        retrieved_at=datetime.now(timezone.utc),
    )


def detect(extra, repeated=False, tags=None):
    _, samples, response, objects = straight_fixture(repeated=repeated)
    objects[0].tags.update(tags or {})
    objects[0].node_ids = [1, 2, 10]
    objects.extend(extra)
    route_id = str(uuid4())
    segments = MapMatchingProcessor(OSMSettings()).process(route_id, samples, objects, response)
    return ObstacleDetector(OSMSettings()).detect(route_id, segments, objects)


def test_ford_return_one_object_two_occurrences():
    obstacles, occurrences, _ = detect([node(10, 59, 28.0005, ford="yes")], repeated=True)
    assert len(obstacles) == 1
    assert obstacles[0].type == "FORD"
    assert len(occurrences) == 2


def test_nearby_ford_not_a_passage():
    obstacles, occurrences, _ = detect([node(11, 59.00008, 28.0005, ford="yes")])
    assert not occurrences
    assert obstacles[0].properties["relationToRoute"] == "NEARBY"


def test_unknown_water_and_bridge_and_grade():
    river = way(200, [[28.0005, 58.999], [28.0005, 59.001]], waterway="stream")
    river.tags.pop("highway")
    obstacles, occurrences, warnings = detect([river])
    assert obstacles[0].type == "UNKNOWN_WATER_CROSSING"
    assert obstacles[0].verification_status == "REVIEW_REQUIRED"
    assert "UNKNOWN_WATER_CROSSING" in warnings
    assert len(occurrences) == 1
    obstacles, _, _ = detect([river], tags={"bridge": "yes", "layer": "1"})
    assert obstacles[0].type == "BRIDGE_CROSSING"
    river.tags.update(tunnel="culvert", layer="-1")
    obstacles, _, _ = detect([river])
    assert obstacles[0].type == "GRADE_SEPARATED_CROSSING"


def test_nearby_bridge_does_not_resolve_crossing():
    river = way(200, [[28.0005, 58.999], [28.0005, 59.001]], waterway="stream")
    river.tags.pop("highway")
    bridge = way(300, [[28.0004, 59.0001], [28.0006, 59.0001]], bridge="yes")
    obstacles, _, _ = detect([river, bridge])
    assert any(o.type == "UNKNOWN_WATER_CROSSING" for o in obstacles)


def test_steps_and_nearby_wetland():
    wetland = OSMObject(
        osm_id=400,
        osm_type="way",
        tags={"natural": "wetland"},
        geometry={
            "type": "Polygon",
            "coordinates": [
                [
                    [28.0004, 59.00005],
                    [28.0006, 59.00005],
                    [28.0006, 59.0001],
                    [28.0004, 59.0001],
                    [28.0004, 59.00005],
                ]
            ],
        },
        retrieved_at=datetime.now(timezone.utc),
    )
    obstacles, occurrences, _ = detect([wetland], tags={"highway": "steps"})
    assert [o.type for o in obstacles] == ["STEPS"]
    assert len(occurrences) == 1
