from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ProcessingSettings(BaseSettings):
    max_file_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    max_geometry_points: int = Field(default=20000, ge=2)
    max_sample_points: int = Field(default=50000, ge=2)
    closed_threshold_m: float = Field(default=50, ge=0)
    gap_threshold_m: float = Field(default=1000, gt=0)
    sampling_step_m: float = Field(default=30, gt=0)
    smoothing_window: int = Field(default=3, ge=1, le=31)
    slope_baseline_m: float = Field(default=30, gt=0)
    min_elevation_m: float = -12000
    max_elevation_m: float = 9000
    max_abs_slope: float = Field(default=10, gt=0)
    rest_coefficient: float = Field(default=1.15, ge=1)
    tobler_base_speed_kmh: float = Field(default=6, gt=0)
    tobler_decay: float = Field(default=3.5, gt=0)
    tobler_offset: float = 0.05
    dem_base_url: str = "https://api.opentopodata.org/v1"
    dem_dataset: str = "srtm90m"
    dem_fallback_dataset: str = "mapzen"
    dem_batch_size: int = Field(default=100, ge=1, le=100)
    dem_timeout_s: float = Field(default=10, gt=0, le=60)
    dem_attempts: int = Field(default=3, ge=1, le=5)
    dem_min_interval_s: float = Field(default=1.1, ge=0)
    dem_retry_backoff_s: float = Field(default=1, ge=0, le=10)
    dem_daily_request_limit: int = Field(default=1000, gt=0)
    lease_seconds: int = Field(default=300, ge=120)
    algorithm_version: str = "1.0"

    model_config = SettingsConfigDict(
        env_prefix="RP_",
        env_file=".env",
        extra="ignore",
        env_file_encoding="utf-8",
        allow_inf_nan=False,
    )

    @field_validator("smoothing_window")
    @classmethod
    def odd_window(cls, value: int) -> int:
        if value % 2 == 0:
            raise ValueError("smoothing_window must be odd")
        return value

    @model_validator(mode="after")
    def elevation_bounds(self):
        if self.min_elevation_m >= self.max_elevation_m:
            raise ValueError("min_elevation_m must be below max_elevation_m")
        return self


processing_settings = ProcessingSettings()
