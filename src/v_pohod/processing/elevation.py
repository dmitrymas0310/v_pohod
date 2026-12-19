from __future__ import annotations

import math
import threading
import time
from datetime import date
from statistics import median
from typing import Callable, Optional, Protocol

import httpx

from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.errors import ElevationUnavailable, ProcessingError
from v_pohod.processing.schemas import ElevationSample


class ElevationProvider(Protocol):
    source: str
    dataset: str

    def get_elevations(self, points: list[ElevationSample]) -> list[Optional[float]]: ...


class RequestLimiter:
    """Shared by all requests in the MVP's single application process."""

    def __init__(self):
        self.lock = threading.Lock()
        self.last_request = 0.0
        self.day = date.today()
        self.count = 0

    def acquire(self, config: ProcessingSettings):
        with self.lock:
            if self.day != date.today():
                self.day, self.count = date.today(), 0
            if self.count >= config.dem_daily_request_limit:
                raise ElevationUnavailable()
            delay = self.last_request + config.dem_min_interval_s - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.last_request = time.monotonic()
            self.count += 1


request_limiter = RequestLimiter()


class OpenTopoDataProvider:
    source = "OpenTopoData"

    def __init__(
        self,
        config: ProcessingSettings,
        transport: Optional[httpx.BaseTransport] = None,
        limiter: Optional[RequestLimiter] = None,
        heartbeat: Optional[Callable] = None,
    ):
        self.config = config
        self.dataset = config.dem_dataset
        self.transport = transport
        self.limiter = limiter or request_limiter
        self.heartbeat = heartbeat or (lambda: None)
        self.sample_datasets = []
        self.fallback_unavailable = False

    def get_elevations(self, points: list[ElevationSample]) -> list[Optional[float]]:
        elevations = []
        self.fallback_unavailable = False
        with httpx.Client(timeout=self.config.dem_timeout_s, transport=self.transport) as client:
            for start in range(0, len(points), self.config.dem_batch_size):
                batch = points[start : start + self.config.dem_batch_size]
                elevations.extend(self._batch(client, batch))
            self.sample_datasets = [
                self.dataset if value is not None else None for value in elevations
            ]
            missing = [index for index, value in enumerate(elevations) if value is None]
            fallback = self.config.dem_fallback_dataset
            if missing and fallback and fallback != self.dataset:
                for start in range(0, len(missing), self.config.dem_batch_size):
                    indexes = missing[start : start + self.config.dem_batch_size]
                    try:
                        values = self._batch(client, [points[i] for i in indexes], dataset=fallback)
                    except ElevationUnavailable:
                        self.fallback_unavailable = True
                        continue
                    for index, value in zip(indexes, values):
                        if value is not None:
                            elevations[index] = value
                            self.sample_datasets[index] = fallback
        return elevations

    def _batch(
        self, client: httpx.Client, points: list[ElevationSample], dataset=None
    ) -> list[Optional[float]]:
        dataset = dataset or self.dataset
        for attempt in range(self.config.dem_attempts):
            self.heartbeat()
            self.limiter.acquire(self.config)
            try:
                response = client.post(
                    f"{self.config.dem_base_url.rstrip('/')}/{dataset}",
                    json={
                        "locations": "|".join(f"{p.lat:.10f},{p.lon:.10f}" for p in points),
                        "interpolation": "bilinear",
                        "nodata_value": "null",
                    },
                )
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt + 1 == self.config.dem_attempts:
                        raise ElevationUnavailable()
                    time.sleep(self.config.dem_retry_backoff_s * 2**attempt)
                    continue
                response.raise_for_status()
                data = response.json()
                if data.get("status") == "SERVER_ERROR" and attempt + 1 < self.config.dem_attempts:
                    time.sleep(self.config.dem_retry_backoff_s * 2**attempt)
                    continue
                return self._validate(data, points, dataset)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if attempt + 1 == self.config.dem_attempts:
                    raise ElevationUnavailable() from exc
                time.sleep(self.config.dem_retry_backoff_s * 2**attempt)
            except (httpx.HTTPStatusError, ValueError, TypeError, KeyError, AttributeError) as exc:
                raise ElevationUnavailable() from exc
        raise ElevationUnavailable()

    def _validate(
        self, data: dict, points: list[ElevationSample], dataset=None
    ) -> list[Optional[float]]:
        results = data.get("results")
        if (
            data.get("status") != "OK"
            or not isinstance(results, list)
            or len(results) != len(points)
        ):
            raise ElevationUnavailable()
        elevations = []
        for item, point in zip(results, points):
            location = item["location"]
            if item["dataset"] != (dataset or self.dataset):
                raise ElevationUnavailable()
            if not (
                math.isclose(location["lat"], point.lat, abs_tol=1e-7)
                and math.isclose(location["lng"], point.lon, abs_tol=1e-7)
            ):
                raise ElevationUnavailable()
            value = item["elevation"]
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ElevationUnavailable()
            elevations.append(float(value) if value is not None else None)
        return elevations


def smooth_elevations(values: list[Optional[float]], window: int) -> list[Optional[float]]:
    if window < 1 or window % 2 == 0:
        raise ValueError("Median window must be a positive odd integer")
    result = list(values)
    radius = window // 2
    # Preserve endpoints and gaps; never invent heights or smooth across missing data.
    for index in range(1, len(values) - 1):
        neighborhood = values[max(0, index - radius) : min(len(values), index + radius + 1)]
        if values[index] is not None and all(value is not None for value in neighborhood):
            result[index] = float(median(neighborhood))
    return result


def build_elevation_profile(
    samples: list[ElevationSample],
    raw: list[Optional[float]],
    config: ProcessingSettings,
) -> list[ElevationSample]:
    if len(raw) != len(samples):
        raise ProcessingError("INVALID_ELEVATION_PROFILE", "Неверное число значений высоты.")
    for value in raw:
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (float, int))
            or not math.isfinite(value)
            or not config.min_elevation_m <= value <= config.max_elevation_m
        ):
            raise ProcessingError("INVALID_ELEVATION_PROFILE", "Аномальные значения высот.")
    smooth = smooth_elevations(raw, config.smoothing_window)
    return [
        sample.model_copy(update={"raw_elevation_m": value, "elevation_m": filtered})
        for sample, value, filtered in zip(samples, raw, smooth)
    ]
