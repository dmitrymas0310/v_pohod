from __future__ import annotations

import json
from html import escape

from v_pohod.models.route import Route


def layout(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)} · v_pohod</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f6f7f4;
      --surface: #ffffff;
      --ink: #1c211b;
      --muted: #697069;
      --line: #d9ded6;
      --accent: #1f7a5b;
      --accent-strong: #145940;
      --warning: #9a5b13;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--ink);
      line-height: 1.5;
    }}
    header {{
      border-bottom: 1px solid var(--line);
      background: var(--surface);
    }}
    nav, main {{
      width: min(1120px, calc(100% - 32px));
      margin: 0 auto;
    }}
    nav {{
      min-height: 64px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }}
    .brand {{
      font-weight: 750;
      font-size: 20px;
    }}
    .nav-links {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}
    @media (max-width: 600px) {{
      header nav {{ flex-wrap: wrap; padding: 12px 0; }}
      header .nav-links {{ width: 100%; }}
    }}
    a {{ color: var(--accent-strong); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .button, button {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border: 1px solid var(--accent);
      background: var(--accent);
      color: white;
      min-height: 40px;
      padding: 8px 14px;
      border-radius: 6px;
      font: inherit;
      cursor: pointer;
      text-decoration: none;
    }}
    .button.secondary {{
      background: transparent;
      color: var(--accent-strong);
    }}
    main {{ padding: 32px 0 56px; }}
    .page-title {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      margin-bottom: 24px;
    }}
    h1 {{ margin: 0; font-size: 32px; line-height: 1.15; }}
    h2 {{ margin: 0 0 12px; font-size: 22px; }}
    p {{ margin: 0 0 12px; }}
    .muted {{ color: var(--muted); }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
      gap: 16px;
    }}
    .card, .panel {{
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 18px;
    }}
    .route-card {{
      min-height: 260px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .route-card h2 {{ font-size: 20px; }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .metric {{
      border-top: 1px solid var(--line);
      padding-top: 8px;
    }}
    .metric strong {{ display: block; font-size: 18px; }}
    .tags {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .tag {{
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 2px 8px;
      color: var(--muted);
      font-size: 13px;
    }}
    .detail-grid {{
      display: grid;
      grid-template-columns: 2fr 1fr;
      gap: 18px;
    }}
    .route-map {{
      width: 100%;
      height: 420px;
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
      background: #e6ece2;
      margin-bottom: 18px;
    }}
    .map-empty {{
      min-height: 180px;
      display: grid;
      place-items: center;
      text-align: center;
      padding: 24px;
      border: 1px dashed var(--line);
      border-radius: 8px;
      background: #fbfcfa;
      color: var(--muted);
      margin-bottom: 18px;
    }}
    .day-plan {{
      display: grid;
      gap: 10px;
      padding: 0;
      list-style: none;
    }}
    textarea {{
      width: 100%;
      min-height: 280px;
      resize: vertical;
      font: 14px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 12px;
    }}
    input[type="file"] {{
      width: 100%;
      border: 1px dashed var(--line);
      background: #fbfcfa;
      border-radius: 6px;
      padding: 18px;
    }}
    .message {{
      border-left: 4px solid var(--warning);
      background: #fff8ed;
      padding: 12px 14px;
      margin-bottom: 16px;
    }}
    @media (max-width: 760px) {{
      .page-title, nav {{ align-items: stretch; flex-direction: column; }}
      .detail-grid {{ grid-template-columns: 1fr; }}
      h1 {{ font-size: 26px; }}
    }}
  </style>
</head>
<body>
  <header>
    <nav>
      <a class="brand" href="/">v_pohod</a>
      <div class="nav-links">
        <a class="button secondary" href="/">Маршруты</a>
        <a class="button secondary" href="/tracks">Треки GPX / KML / KMZ</a>
        <a class="button secondary" href="/profile">Профиль туриста</a>
        <a class="button secondary" href="/matching">Подбор</a>
        <a class="button" href="/routes/upload">Загрузить JSON</a>
      </div>
    </nav>
  </header>
  <main>{body}</main>
</body>
</html>"""


def route_card(route: Route) -> str:
    tags = "".join(f'<span class="tag">{escape(tag)}</span>' for tag in route.tags)
    guide = "с гидом" if route.has_guide else "самостоятельно"
    return f"""
<article class="card route-card">
  <div>
    <p class="muted">{escape(route.region)} · {escape(guide)}</p>
    <h2><a href="/routes/{route.id}">{escape(route.name)}</a></h2>
  </div>
  <p>{escape(route.description[:180])}{"..." if len(route.description) > 180 else ""}</p>
  <div class="metrics">
    <div class="metric"><span class="muted">Дней</span><strong>{route.duration_days}</strong></div>
    <div class="metric"><span class="muted">Км</span><strong>{route.distance_km:g}</strong></div>
    <div class="metric"><span class="muted">Набор</span><strong>{route.elevation_gain_m} м</strong></div>
    <div class="metric"><span class="muted">Сложность</span><strong>{route.difficulty_score}/10</strong></div>
  </div>
  <div class="tags">{tags}</div>
</article>"""


def day_plan(route: Route) -> str:
    if not route.day_plan:
        return '<p class="muted">План по дням пока не добавлен.</p>'

    items = []
    for index, day in enumerate(route.day_plan, start=1):
        title = escape(str(day.get("title", f"День {index}")))
        distance = escape(str(day.get("distance_km", "")))
        elevation = escape(str(day.get("elevation_gain_m", "")))
        notes = escape(str(day.get("notes", "")))
        meta = []
        if distance:
            meta.append(f"{distance} км")
        if elevation:
            meta.append(f"+{elevation} м")
        meta_html = f'<p class="muted">{" · ".join(meta)}</p>' if meta else ""
        notes_html = f"<p>{notes}</p>" if notes else ""
        items.append(f'<li class="card"><h2>{title}</h2>{meta_html}{notes_html}</li>')

    return f'<ol class="day-plan">{"".join(items)}</ol>'


def route_map(route: Route) -> str:
    points = [
        point
        for point in route.route_points
        if isinstance(point, dict) and "lat" in point and "lon" in point
    ]
    if not points:
        return """
<section class="map-empty">
  <div>
    <strong>Координаты маршрута пока не добавлены</strong>
    <p>Добавьте поле route_points в JSON, чтобы увидеть трек на карте.</p>
  </div>
</section>"""

    return track_map(str(route.id), points)


def track_map(
    route_id: str,
    points: list[dict],
    obstacles: list[dict] | None = None,
    diagnostics: dict | None = None,
) -> str:
    map_id = f"route-map-{route_id}"
    encoded_points = json.dumps(points, ensure_ascii=False).replace("</", "<\\/")
    encoded_obstacles = json.dumps(obstacles or [], ensure_ascii=False).replace("</", "<\\/")
    encoded_diagnostics = json.dumps(diagnostics, ensure_ascii=False).replace("</", "<\\/")
    return f"""
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<section id="{map_id}" class="route-map" aria-label="Карта маршрута"></section>
<section id="{map_id}-diagnostics" class="surface-diagnostics" {"hidden" if diagnostics is None else ""}>
<h2>Диагностика поверхности</h2><p class="diagnostic-summary"></p>
<div class="diagnostic-filters" aria-label="Причины неизвестной поверхности"></div>
<div class="diagnostic-table"><table><thead><tr><th>Участок</th><th>От старта, км</th><th>Длина, м</th><th>Причина</th></tr></thead><tbody></tbody></table></div>
</section>
<style>
.surface-diagnostics {{padding:20px 0;border-bottom:1px solid var(--line)}}
.diagnostic-filters {{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}}
.diagnostic-filters label {{display:flex;align-items:center;gap:6px;overflow-wrap:anywhere}}
.diagnostic-swatch {{width:20px;height:4px;flex-shrink:0}}
.diagnostic-table {{overflow:auto;max-height:320px}} .diagnostic-table table {{width:100%;border-collapse:collapse;text-align:left;min-width:540px}}
.diagnostic-table th,.diagnostic-table td {{padding:8px;border-bottom:1px solid var(--line)}}
.diagnostic-table button {{padding:6px 10px;white-space:nowrap}} .diagnostic-table tr[hidden] {{display:none}}
</style>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
(function () {{
  const points = {encoded_points};
  const latLngs = points.map((point) => [Number(point.lat), Number(point.lon)]);
  const map = L.map('{map_id}', {{ scrollWheelZoom: false }});
  L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
    maxZoom: 18,
    attribution: '&copy; OpenStreetMap contributors'
  }}).addTo(map);
  const line = L.polyline(latLngs, {{ color: '#1f7a5b', weight: 5, opacity: 0.9 }}).addTo(map);
  L.marker(latLngs[0]).addTo(map).bindPopup('Старт');
  L.marker(latLngs[latLngs.length - 1]).addTo(map).bindPopup('Финиш');
  points.forEach((point) => {{
    if (point.title) {{
      L.circleMarker([Number(point.lat), Number(point.lon)], {{
        radius: 5,
        color: '#145940',
        fillColor: '#ffffff',
        fillOpacity: 1,
        weight: 2
      }}).addTo(map).bindPopup(String(point.title));
    }}
  }});
  map.fitBounds(line.getBounds(), {{ padding: [24, 24] }});
  const diagnostics = {encoded_diagnostics};
  if(diagnostics) {{
    const panel=document.getElementById('{map_id}-diagnostics');
    const unknown=diagnostics.reasons.reduce((sum,r)=>sum+r.distanceM,0);
    panel.querySelector('.diagnostic-summary').textContent=diagnostics.totalDistanceM ? 'Неизвестная поверхность: '+(unknown/diagnostics.totalDistanceM*100).toFixed(1)+'% · '+unknown.toFixed(0)+' м из '+diagnostics.totalDistanceM.toFixed(0)+' м. Исходный трек показан зелёным.' : 'Опубликованные OSM-сегменты отсутствуют.';
    const layers={{}}, rows={{}};
    diagnostics.reasons.forEach(reason=>{{
      layers[reason.key]=L.layerGroup().addTo(map); rows[reason.key]=[];
      const label=document.createElement('label'), check=document.createElement('input'), swatch=document.createElement('span'), text=document.createElement('span');
      check.type='checkbox'; check.checked=true; check.setAttribute('aria-label',reason.label);
      swatch.className='diagnostic-swatch'; swatch.style.backgroundColor=reason.color;
      text.textContent=reason.label+' · '+reason.distanceM.toFixed(0)+' м ('+reason.percentage.toFixed(1)+'%)';
      label.append(check,swatch,text); panel.querySelector('.diagnostic-filters').append(label);
      check.addEventListener('change',()=>{{if(check.checked) layers[reason.key].addTo(map); else map.removeLayer(layers[reason.key]); rows[reason.key].forEach(row=>row.hidden=!check.checked);}});
    }});
    diagnostics.groups.forEach((group,index)=>{{
      const reason=diagnostics.reasons.find(r=>r.key===group.reason);
      const popup=document.createElement('div');
      const title=document.createElement('strong'); title.textContent='Участок '+(index+1)+': '+reason.label; popup.append(title);
      const info=document.createElement('p'); info.textContent='От старта: '+(group.startDistanceM/1000).toFixed(2)+'–'+(group.endDistanceM/1000).toFixed(2)+' км · '+group.distanceM.toFixed(0)+' м'; popup.append(info);
      if(group.osmWayIds.length) {{const osm=document.createElement('p'); osm.textContent='OSM way: '+group.osmWayIds.join(', '); popup.append(osm);}}
      if(group.rawSurfaces.length) {{const raw=document.createElement('p'); raw.textContent='surface: '+group.rawSurfaces.join(', '); popup.append(raw);}}
      const layer=L.geoJSON(group.geometry,{{style:{{color:reason.color,weight:7,opacity:0.95,dashArray:reason.dashArray}}}}).addTo(layers[group.reason]);
      layer.bindPopup(popup);
      const row=document.createElement('tr'), cell=document.createElement('td'), button=document.createElement('button');
      button.type='button'; button.textContent='Участок '+(index+1); button.setAttribute('aria-label','Показать участок '+(index+1)+' на карте');
      button.addEventListener('click',()=>{{map.fitBounds(layer.getBounds(),{{padding:[40,40],maxZoom:17}}); layer.openPopup(); document.getElementById('{map_id}').scrollIntoView({{block:'center',behavior:'smooth'}});}});
      cell.append(button); row.append(cell);
      [(group.startDistanceM/1000).toFixed(2)+'–'+(group.endDistanceM/1000).toFixed(2),group.distanceM.toFixed(0),reason.label].forEach(text=>{{const td=document.createElement('td'); td.textContent=text; row.append(td);}});
      rows[group.reason].push(row); panel.querySelector('tbody').append(row);
    }});
  }}
  ({encoded_obstacles}).forEach(obstacle => {{
    const layer = L.geoJSON(obstacle.geometry);
    const center = obstacle.geometry.type === 'Point'
      ? [obstacle.geometry.coordinates[1], obstacle.geometry.coordinates[0]] : layer.getBounds().getCenter();
    const popup = document.createElement('span');
    popup.textContent = obstacle.type + ' · ' + obstacle.verificationStatus;
    L.circleMarker(center, {{radius:6,color:'#a14718',fillColor:'#f6c959',fillOpacity:1}})
      .addTo(map).bindPopup(popup);
  }});
}})();
</script>"""


def sample_json() -> str:
    return """{
  "routes": [
    {
      "name": "Софийские озера: трек из долины Архыза",
      "region": "Карачаево-Черкесия",
      "description": "Демо-маршрут по Софийскому направлению Архыза: туристы стартуют из долины, постепенно набирают высоту вдоль ручьев и водопадных ступеней, выходят к озерной зоне и возвращаются по безопасной линии спуска.",
      "duration_days": 3,
      "distance_km": 28.5,
      "elevation_gain_m": 1450,
      "difficulty_score": 5,
      "difficulty_label": "средний",
      "season": "июнь-сентябрь",
      "has_guide": true,
      "day_plan": [
        {"title": "Старт и подход по долине", "distance_km": 8.5, "elevation_gain_m": 420, "notes": "Плавный набор высоты, проверка темпа группы, движение вдоль долины без резких участков."},
        {"title": "Выход к озерной зоне", "distance_km": 12, "elevation_gain_m": 680, "notes": "Самый нагрузочный день: переход через водопадную ступень, верхний цирк и осмотр озер."},
        {"title": "Спуск", "distance_km": 8, "elevation_gain_m": 350, "notes": "Возвращение по линии спуска с контрольными остановками и запасом времени на погоду."}
      ],
      "route_points": [
        {"lat": 43.5651, "lon": 41.2806, "title": "Старт: Софийская поляна"},
        {"lat": 43.5662, "lon": 41.2821},
        {"lat": 43.5674, "lon": 41.2838},
        {"lat": 43.5689, "lon": 41.285},
        {"lat": 43.5701, "lon": 41.2866, "title": "Вход в долину"},
        {"lat": 43.5716, "lon": 41.2888},
        {"lat": 43.573, "lon": 41.2906},
        {"lat": 43.5747, "lon": 41.292},
        {"lat": 43.5762, "lon": 41.2939, "title": "Привал у ручья"},
        {"lat": 43.5778, "lon": 41.2962},
        {"lat": 43.5794, "lon": 41.2986},
        {"lat": 43.581, "lon": 41.3011},
        {"lat": 43.5828, "lon": 41.3034, "title": "Водопадная ступень"},
        {"lat": 43.5845, "lon": 41.3056},
        {"lat": 43.586, "lon": 41.3079},
        {"lat": 43.5875, "lon": 41.3102},
        {"lat": 43.5888, "lon": 41.3127, "title": "Верхний цирк"},
        {"lat": 43.5903, "lon": 41.3151},
        {"lat": 43.5917, "lon": 41.3173, "title": "Озерная группа"},
        {"lat": 43.5908, "lon": 41.3156},
        {"lat": 43.5892, "lon": 41.3134},
        {"lat": 43.5878, "lon": 41.3108},
        {"lat": 43.5863, "lon": 41.3082},
        {"lat": 43.5847, "lon": 41.306, "title": "Начало спуска"},
        {"lat": 43.5825, "lon": 41.3031},
        {"lat": 43.5803, "lon": 41.3001},
        {"lat": 43.5784, "lon": 41.297},
        {"lat": 43.5764, "lon": 41.294},
        {"lat": 43.5741, "lon": 41.2913},
        {"lat": 43.5719, "lon": 41.2887},
        {"lat": 43.5694, "lon": 41.286},
        {"lat": 43.5671, "lon": 41.2833},
        {"lat": 43.5651, "lon": 41.2806, "title": "Финиш"}
      ],
      "tags": ["горы", "с гидом", "новый регион"],
      "source": "manual MVP seed; approximate demo track, not navigation-grade GPX"
    }
  ]
}"""
