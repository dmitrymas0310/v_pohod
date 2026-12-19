from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time
from urllib.parse import urlsplit

import httpx

from v_pohod.osm.config import OSMSettings
from v_pohod.osm.schemas import OSMError

locks = {}
last_calls = {}
registry_lock = threading.Lock()


def validate_endpoint(url: str, config: OSMSettings, resolve=True):
    parsed = urlsplit(url)
    if parsed.hostname not in {host.strip() for host in config.allowed_hosts.split(",")}:
        raise OSMError("ENDPOINT_NOT_ALLOWED", "Внешний источник не входит в разрешённый список.")
    if resolve:
        try:
            addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise OSMError("OSM_PROVIDER_UNAVAILABLE", "Внешний источник недоступен.") from exc
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise OSMError("ENDPOINT_NOT_ALLOWED", "Источник разрешается во внутренний адрес.")


class ExternalJSONClient:
    def __init__(self, config: OSMSettings, transport=None, heartbeat=None):
        self.config, self.transport = config, transport
        self.heartbeat = heartbeat or (lambda: None)

    def post(self, url: str, *, json_body=None, form=None, error_prefix="OSM") -> dict:
        validate_endpoint(url, self.config, resolve=self.transport is None)
        host = urlsplit(url).hostname
        with registry_lock:
            lock = locks.setdefault(host, threading.Lock())
        for attempt in range(self.config.attempts):
            self.heartbeat()
            while not lock.acquire(timeout=1):
                self.heartbeat()
            try:
                delay = max(
                    0, last_calls.get(host, 0) + self.config.min_interval_s - time.monotonic()
                )
                if delay:
                    time.sleep(delay)
                self.heartbeat()
                last_calls[host] = time.monotonic()
            finally:
                lock.release()
            try:
                with httpx.Client(
                    timeout=self.config.timeout_s,
                    transport=self.transport,
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    with client.stream(
                        "POST",
                        url,
                        json=json_body,
                        data=form,
                        headers={"User-Agent": "VPohod-RouteProcessing/1.1 (MVP)"},
                    ) as response:
                        if response.status_code == 429 or response.status_code >= 500:
                            raise httpx.HTTPStatusError(
                                "temporary", request=response.request, response=response
                            )
                        response.raise_for_status()
                        content = bytearray()
                        for chunk in response.iter_bytes():
                            if len(content) + len(chunk) > self.config.max_response_bytes:
                                raise OSMError(
                                    f"{error_prefix}_INVALID_RESPONSE",
                                    "Превышен размер ответа источника.",
                                )
                            content.extend(chunk)
                        result = json.loads(content)
                        if not isinstance(result, dict):
                            raise ValueError
                        remark = result.get("remark", "")
                        if isinstance(remark, str) and "timeout" in remark.lower():
                            raise httpx.ReadTimeout("Overpass query timeout")
                        return result
            except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as exc:
                transient = (
                    not isinstance(exc, httpx.HTTPStatusError)
                    or exc.response.status_code == 429
                    or exc.response.status_code >= 500
                )
                if not transient or attempt + 1 == self.config.attempts:
                    code = (
                        "OSM_REQUEST_TIMEOUT"
                        if isinstance(exc, httpx.TimeoutException)
                        else (
                            "MAP_MATCHING_FAILED"
                            if error_prefix == "MAP_MATCHING"
                            else "OSM_PROVIDER_UNAVAILABLE"
                        )
                    )
                    raise OSMError(code, "Внешний источник временно недоступен.") from exc
                time.sleep(self.config.retry_backoff_s * 2**attempt)
            except (ValueError, TypeError) as exc:
                raise OSMError(
                    f"{error_prefix}_INVALID_RESPONSE", "Некорректный ответ внешнего источника."
                ) from exc
        raise OSMError("OSM_PROVIDER_UNAVAILABLE", "Внешний источник недоступен.")
