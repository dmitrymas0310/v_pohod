from __future__ import annotations

import json
from html import escape
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from v_pohod.db.session import get_db
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.processing.schemas import TERMINAL_STATUSES, RouteProfile
from v_pohod.ui.html import layout, track_map
from v_pohod.ui.osm import osm_section
from v_pohod.ui.surface_diagnostics import surface_diagnostics

router = APIRouter(include_in_schema=False)
STATUS_LABELS = {
    "PENDING": "В очереди",
    "PARSING": "Проверка геометрии",
    "GEOMETRY_PROCESSED": "Геометрия проверена",
    "ELEVATION_ENRICHING": "Получение высот",
    "ELEVATION_PROCESSED": "Высоты обработаны",
    "METRICS_CALCULATING": "Расчёт характеристик",
    "READY": "Обработан",
    "PARTIALLY_PROCESSED": "Частично обработан",
    "FAILED": "Ошибка",
}


@router.get("/tracks", response_class=HTMLResponse)
def tracks(db: Session = Depends(get_db)):
    routes = db.scalars(select(ProcessedRoute).order_by(ProcessedRoute.uploaded_at.desc())).all()
    rows = "".join(
        f'<tr><td><a href="/tracks/{r.id}">{escape(r.name)}</a></td>'
        f"<td>{STATUS_LABELS[r.status]}</td><td>{r.uploaded_at:%Y-%m-%d %H:%M} UTC</td></tr>"
        for r in routes
    )
    body = f"""
<section class="page-title"><h1>Треки GPX / KML / KMZ</h1></section>
<form id="kml-upload" style="border-bottom:1px solid var(--line);padding-bottom:24px;margin-bottom:24px">
<p><label>Название <input name="name" maxlength="160" style="max-width:100%;padding:8px"></label></p>
<p><input name="file" type="file" accept=".gpx,.kml,.kmz" required aria-label="Файл GPX, KML или KMZ"></p>
<button type="submit">Загрузить трек</button><p id="upload-message" role="status"></p></form>
<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse;text-align:left">
<thead><tr><th>Маршрут</th><th>Статус</th><th>Загружен</th></tr></thead><tbody>{rows}</tbody></table></div>
<style>td,th {{padding:12px 8px;border-bottom:1px solid var(--line)}} td {{overflow-wrap:anywhere}}</style>
<script>
document.querySelector('#kml-upload').addEventListener('submit', async event => {{
  event.preventDefault(); const button = event.target.querySelector('button');
  const message = document.querySelector('#upload-message'); button.disabled = true; message.textContent = 'Загрузка...';
  try {{
    const response = await fetch('/api/v1/routes/import', {{method:'POST', body:new FormData(event.target)}});
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail?.message || 'Не удалось загрузить трек');
    location.href = '/tracks/' + result.routeId;
  }} catch (error) {{message.textContent = error.message; button.disabled = false;}}
}});
</script>"""
    return HTMLResponse(layout("Треки GPX / KML / KMZ", body))


@router.get("/tracks/{route_id}", response_class=HTMLResponse)
def track_detail(route_id: UUID, db: Session = Depends(get_db)):
    route = db.get(ProcessedRoute, str(route_id))
    if route is None:
        raise HTTPException(404, "Маршрут не найден.")
    profile = RouteProfile.model_validate(route.profile)
    metrics = profile.metrics

    def number(value, unit):
        return "Нет данных" if value is None else f"{value:,.1f} {unit}".replace(",", " ")

    values = [
        ("Дистанция 2D", number(metrics.distance2d_m, "м")),
        ("Дистанция 3D", number(metrics.distance3d_m, "м")),
        ("Набор высоты", number(metrics.elevation_gain_m, "м")),
        ("Сброс высоты", number(metrics.elevation_loss_m, "м")),
        ("Время движения", number(metrics.estimated_moving_time_min, "мин")),
        ("С отдыхом", number(metrics.estimated_total_time_min, "мин")),
        ("Макс. подъём", number(metrics.max_ascent_slope_pct, "%")),
        ("Макс. спуск", number(metrics.max_descent_slope_pct, "%")),
    ]
    metrics_html = "".join(
        f'<div class="metric"><span class="muted">{label}</span><strong>{value}</strong></div>'
        for label, value in values
    )
    warnings = "".join(f"<p>{escape(w.message)}</p>" for w in profile.processing.warnings)
    points_json = json.dumps(route.elevation_profile).replace("</", "<\\/")
    active = route.status not in TERMINAL_STATUSES
    osm_html, osm_run = osm_section(db, route.id)
    body = f"""
<section class="page-title"><div><h1 style="overflow-wrap:anywhere">{escape(route.name)}</h1>
<p class="muted" id="track-status">{STATUS_LABELS[route.status]}</p></div>
<a href="/tracks" class="button secondary">Все треки</a></section>
<section>{track_map(route.id, route.original_geometry, [], surface_diagnostics(osm_run.segments, osm_run.osm_objects) if osm_run else None)}</section>
<section class="detail-grid"><div><h2>Профиль высот</h2>
<div style="height:260px;position:relative"><canvas id="elevation-chart" aria-label="Профиль высот" role="img" style="width:100%;height:100%"></canvas></div>
<p class="muted" id="elevation-empty"></p>
<div class="message">{warnings or "<p>Предупреждений нет.</p>"}</div>
<p>Замкнутый: {"да" if profile.geometry.is_closed else "нет"}. Повторные участки: {"да" if profile.geometry.has_repeated_sections else "нет"}.</p>
<p class="muted">DEM: {escape(profile.elevation.source)} / {escape(profile.elevation.dataset)}</p>
</div><aside><h2>Характеристики</h2><div class="metrics">{metrics_html}</div>
<p style="margin-top:20px"><a href="/api/v1/routes/{route.id}/source">Исходный {escape(profile.source.format)}</a> ·
<a href="/api/v1/routes/{route.id}/profile">Route Profile</a></p>
<p><a href="/tracks/{route.id}/requirements">Сведения для подбора</a> · <a href="/matching">Подбор маршрутов</a></p>
<button id="reprocess" {"disabled" if active else ""}>Пересчитать</button><p id="reprocess-error" role="status"></p>
</aside></section>
{osm_html}
<script>
const elevationPoints = {points_json};
function drawElevation() {{
  const canvas = document.querySelector('#elevation-chart'), context = canvas.getContext('2d');
  const width = canvas.clientWidth, height = canvas.clientHeight, ratio = devicePixelRatio || 1;
  canvas.width = width * ratio; canvas.height = height * ratio; context.scale(ratio, ratio);
  const known = elevationPoints.filter(p => p.elevationM !== null);
  if (!known.length) {{document.querySelector('#elevation-empty').textContent = 'Высотные данные пока отсутствуют.'; return;}}
  const min = Math.min(...known.map(p => p.elevationM)), max = Math.max(...known.map(p => p.elevationM));
  const span = Math.max(max - min, 10), total = elevationPoints[elevationPoints.length - 1].distanceM;
  const x = p => 55 + p.distanceM / total * (width - 75);
  const y = p => height - 35 - (p.elevationM - min + 5) / (span + 10) * (height - 55);
  context.strokeStyle = '#d9ded6'; context.lineWidth = 1;
  context.beginPath(); context.moveTo(55, 15); context.lineTo(55, height - 35); context.lineTo(width - 20, height - 35); context.stroke();
  context.fillStyle = '#697069'; context.font = '12px system-ui';
  context.fillText(Math.round(max) + ' м', 4, 25); context.fillText(Math.round(min) + ' м', 4, height - 35);
  context.fillText('0 км', 55, height - 10); context.fillText((total / 1000).toFixed(1) + ' км', width - 65, height - 10);
  context.strokeStyle = '#1f7a5b'; context.lineWidth = 2; context.beginPath(); let penDown = false;
  elevationPoints.forEach(p => {{
    if (p.elevationM === null) {{penDown = false; return;}}
    if (!penDown) context.moveTo(x(p), y(p)); else context.lineTo(x(p), y(p)); penDown = true;
  }}); context.stroke();
}}
drawElevation(); new ResizeObserver(drawElevation).observe(document.querySelector('#elevation-chart'));
async function pollStatus() {{
  try {{
    const response = await fetch('/api/v1/routes/{route.id}/processing');
    if (!response.ok) throw new Error(); const result = await response.json();
    if (['READY','PARTIALLY_PROCESSED','FAILED'].includes(result.status)) {{location.reload(); return;}}
    document.querySelector('#track-status').textContent = ({json.dumps(STATUS_LABELS, ensure_ascii=False)})[result.status];
  }} catch (error) {{document.querySelector('#track-status').textContent = 'Не удалось обновить статус';}}
  setTimeout(pollStatus, 2000);
}}
{"setTimeout(pollStatus,2000);" if active else ""}
document.querySelector('#reprocess').addEventListener('click', async event => {{
  event.target.disabled = true;
  try {{
    const response = await fetch('/api/v1/routes/{route.id}/reprocess', {{method:'POST'}});
    if (!response.ok) throw new Error('Не удалось запустить обработку'); location.reload();
  }} catch(error) {{document.querySelector('#reprocess-error').textContent = error.message; event.target.disabled = false;}}
}});
</script>"""
    return HTMLResponse(layout(route.name, body))
