from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v_pohod.db.base import Base
from v_pohod.models.processed_route import ProcessedRoute  # noqa: F401
from v_pohod.models.route import Route  # noqa: F401
from v_pohod.processing.config import ProcessingSettings


@pytest.fixture
def config():
    return ProcessingSettings(
        _env_file=None, smoothing_window=1, dem_min_interval_s=0, dem_retry_backoff_s=0
    )


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


@pytest.fixture
def kml_bytes():
    return b"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Test loop</name>
<Placemark><LineString><altitudeMode>absolute</altitudeMode><coordinates>
28.166780,59.582723,100 28.165578,59.583088,120
28.163776,59.582702,150 28.165578,59.583088,120
28.166780,59.582723,100 28.166780,59.582723,100
</coordinates></LineString></Placemark></Document></kml>"""


class FlatProvider:
    source = "TestDEM"
    dataset = "fixed-v1"

    def get_elevations(self, points):
        return [100.0] * len(points)
