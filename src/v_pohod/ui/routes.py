from __future__ import annotations

from html import escape
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from v_pohod.db.session import get_db
from v_pohod.repositories.routes import get_route, list_routes
from v_pohod.ui.html import day_plan, layout, route_card, route_map, sample_json

router = APIRouter(include_in_schema=False)


@router.get("/", response_class=HTMLResponse)
def routes_index(db: Session = Depends(get_db)) -> HTMLResponse:
    routes = list_routes(db)
    cards = (
        "".join(route_card(route) for route in routes)
        if routes
        else '<div class="panel"><p class="muted">Маршрутов пока нет. Загрузите JSON-файл, чтобы наполнить каталог.</p></div>'
    )
    body = f"""
<section class="page-title">
  <div>
    <h1>Каталог маршрутов</h1>
    <p class="muted">Первый MVP-срез: хранение маршрутов, загрузчик и просмотр карточек.</p>
  </div>
  <a class="button" href="/routes/upload">Загрузить маршруты</a>
</section>
<section class="grid">{cards}</section>"""
    return HTMLResponse(layout("Маршруты", body))


@router.get("/routes/upload", response_class=HTMLResponse)
def upload_form(message: Optional[str] = None) -> HTMLResponse:
    message_html = f'<div class="message">{escape(message)}</div>' if message else ""
    body = f"""
<section class="page-title">
  <div>
    <h1>Загрузка маршрутов</h1>
    <p class="muted">Загрузите JSON-файл или вставьте JSON вручную. Поддерживается один маршрут, массив маршрутов или объект с полем routes.</p>
  </div>
</section>
{message_html}
<section class="detail-grid">
  <section class="panel">
    <h2>Файл JSON</h2>
    <p class="muted">Подходит для импорта подготовленного датасета маршрутов.</p>
    <p><input id="route-file" type="file" accept="application/json,.json"></p>
    <button type="button" data-import-file>Загрузить файл</button>
  </section>
  <section class="panel">
    <h2>Вставить JSON</h2>
    <textarea id="route-json" spellcheck="false">{sample_json()}</textarea>
    <p><button type="button" data-import-text>Импортировать JSON</button></p>
  </section>
</section>
<script>
async function importRoutes(raw) {{
  const response = await fetch('/api/routes/import', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json' }},
    body: raw
  }});
  if (!response.ok) {{
    const error = await response.json().catch(() => ({{ detail: 'Ошибка импорта' }}));
    alert(error.detail || 'Ошибка импорта');
    return;
  }}
  window.location.href = '/';
}}

document.querySelector('[data-import-text]').addEventListener('click', () => {{
  importRoutes(document.querySelector('#route-json').value);
}});

document.querySelector('[data-import-file]').addEventListener('click', async () => {{
  const fileInput = document.querySelector('#route-file');
  if (!fileInput.files.length) {{
    alert('Выберите JSON-файл');
    return;
  }}
  importRoutes(await fileInput.files[0].text());
}});
</script>"""
    return HTMLResponse(layout("Загрузка маршрутов", body))


@router.get("/routes/{route_id}", response_class=HTMLResponse)
def route_detail(route_id: int, db: Session = Depends(get_db)) -> HTMLResponse:
    route = get_route(db, route_id)
    if route is None:
        return HTMLResponse(layout("Маршрут не найден", "<h1>Маршрут не найден</h1>"), status_code=404)

    guide = "Да" if route.has_guide else "Нет"
    tags = " ".join(f'<span class="tag">{escape(tag)}</span>' for tag in route.tags)
    body = f"""
<section class="page-title">
  <div>
    <p class="muted">{escape(route.region)}</p>
    <h1>{escape(route.name)}</h1>
  </div>
  <a class="button secondary" href="/">Назад к каталогу</a>
</section>
<section class="detail-grid">
  <article class="panel">
    <h2>Описание</h2>
    <p>{escape(route.description)}</p>
    <h2>Карта маршрута</h2>
    {route_map(route)}
    <h2>План по дням</h2>
    {day_plan(route)}
  </article>
  <aside class="panel">
    <h2>Параметры</h2>
    <div class="metrics">
      <div class="metric"><span class="muted">Длительность</span><strong>{route.duration_days} дн.</strong></div>
      <div class="metric"><span class="muted">Дистанция</span><strong>{route.distance_km:g} км</strong></div>
      <div class="metric"><span class="muted">Набор высоты</span><strong>{route.elevation_gain_m} м</strong></div>
      <div class="metric"><span class="muted">Сложность</span><strong>{route.difficulty_score}/10</strong></div>
    </div>
    <p><strong>Категория:</strong> {escape(route.difficulty_label)}</p>
    <p><strong>Сезон:</strong> {escape(route.season) if route.season else "не указан"}</p>
    <p><strong>Гид:</strong> {guide}</p>
    <p><strong>Источник:</strong> {escape(route.source) if route.source else "не указан"}</p>
    <div class="tags">{tags}</div>
  </aside>
</section>"""
    return HTMLResponse(layout(route.name, body))
