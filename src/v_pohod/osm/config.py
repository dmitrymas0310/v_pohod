import ipaddress
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class OSMSettings(BaseSettings):
    obstacle_detection_enabled: bool = False
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    valhalla_url: str = "https://valhalla1.openstreetmap.de"
    allowed_hosts: str = "overpass-api.de,valhalla1.openstreetmap.de"
    search_buffer_m: float = Field(default=100, gt=0, le=1000)
    tile_size_m: float = Field(default=10000, ge=1000, le=50000)
    max_tiles: int = Field(default=32, ge=1, le=100)
    max_response_bytes: int = Field(default=16 * 1024 * 1024, gt=0)
    max_objects: int = Field(default=30000, gt=0)
    max_object_points: int = Field(default=50000, gt=0)
    timeout_s: float = Field(default=45, gt=0, le=60)
    query_timeout_s: int = Field(default=30, gt=0, le=60)
    attempts: int = Field(default=3, ge=1, le=5)
    retry_backoff_s: float = Field(default=1, ge=0, le=10)
    min_interval_s: float = Field(default=1, ge=0, le=10)
    cache_ttl_s: int = Field(default=86400, ge=0)
    max_deviation_m: float = Field(default=30, gt=0, le=100)
    matching_step_m: float = Field(default=20, gt=0, le=100)
    max_trace_points: int = Field(default=16000, ge=2)
    trace_batch_size: int = Field(default=2000, ge=10, le=16000)
    ambiguity_margin_m: float = Field(default=5, ge=0)
    max_path_length_ratio: float = Field(default=1.5, ge=1, le=3)
    obstacle_search_buffer_m: float = Field(default=15, gt=0, le=100)
    crossing_tolerance_m: float = Field(default=3, gt=0, le=15)
    minimum_matching_coverage: float = Field(default=0.8, ge=0, le=1)
    lease_seconds: int = Field(default=300, ge=120)
    algorithm_version: str = "1.2.0"

    model_config = SettingsConfigDict(
        env_prefix="OSM_", env_file=".env", extra="ignore", allow_inf_nan=False
    )

    @field_validator("overpass_url", "valhalla_url")
    @classmethod
    def public_url(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("External endpoints must use HTTPS without credentials")
        if parsed.port not in (None, 443) or parsed.query or parsed.fragment:
            raise ValueError("Endpoint port/query/fragment is not permitted")
        host = parsed.hostname.lower()
        if host == "localhost" or host.endswith((".local", ".internal")):
            raise ValueError("Private endpoints are not permitted")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return value
        if not address.is_global:
            raise ValueError("Private IP addresses are not permitted")
        return value


osm_settings = OSMSettings()
