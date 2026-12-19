from __future__ import annotations

import json
from typing import Any

from pydantic import TypeAdapter, ValidationError

from v_pohod.schemas.route import RouteCreate

_route_list_adapter = TypeAdapter(list[RouteCreate])


class RouteImportError(ValueError):
    pass


def parse_routes_json(raw: bytes) -> list[RouteCreate]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise RouteImportError("Файл должен быть в кодировке UTF-8.") from exc
    except json.JSONDecodeError as exc:
        raise RouteImportError(f"Некорректный JSON: {exc.msg}.") from exc

    records = _extract_route_records(payload)

    try:
        return _route_list_adapter.validate_python(records)
    except ValidationError as exc:
        raise RouteImportError(str(exc)) from exc


def _extract_route_records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return payload

    if isinstance(payload, dict):
        if "routes" in payload and isinstance(payload["routes"], list):
            return payload["routes"]
        return [payload]

    raise RouteImportError("JSON должен содержать объект маршрута, массив маршрутов или поле routes.")
