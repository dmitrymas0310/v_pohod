import json
from html import escape

from v_pohod.osm.config import osm_settings
from v_pohod.repositories.osm import enrichment_view

LABELS = {
    "NOT_STARTED": "Не запущено",
    "PENDING": "В очереди",
    "RUNNING": "Обработка OSM",
    "COMPLETED": "Готово",
    "COMPLETE": "Полные данные",
    "PARTIAL": "Частичные данные",
    "REVIEW_REQUIRED": "Нужна проверка",
    "FAILED": "Ошибка",
    "UNKNOWN": "Неизвестно",
    "ASPHALT": "Асфальт",
    "CONCRETE": "Бетон",
    "PAVING_STONES": "Брусчатка",
    "GRAVEL": "Гравий",
    "FINE_GRAVEL": "Мелкий гравий",
    "COMPACTED": "Уплотнённое покрытие",
    "GROUND": "Грунт",
    "DIRT": "Земля",
    "GRASS": "Трава",
    "SAND": "Песок",
    "MUD": "Грязь",
    "FORD": "Брод",
    "STEPS": "Ступени",
    "GATE": "Ворота",
    "STILE": "Перелаз",
    "FENCE": "Ограда",
    "SCREE": "Осыпь",
    "BARE_ROCK": "Скалы",
    "WETLAND": "Заболоченный участок",
    "UNKNOWN_WATER_CROSSING": "Водное пересечение, тип неизвестен",
    "BRIDGE_CROSSING": "Пересечение по мосту",
    "GRADE_SEPARATED_CROSSING": "Разноуровневое пересечение",
    "UNVERIFIED": "Не проверено",
    "VERIFIED": "Подтверждено",
    "REJECTED": "Отклонено",
}


def label(value):
    return escape(LABELS.get(value, value or "Нет данных"))


def osm_section(db, route_id):
    view, run = enrichment_view(db, route_id)
    result = view.get("result") or {}
    matching = result.get("mapMatching", {})
    active = view["status"] in ("PENDING", "RUNNING")
    distributions = ""
    for key, title in (
        ("surfaces", "Покрытие"),
        ("sacScale", "Сложность тропы SAC"),
        ("trailVisibility", "Видимость тропы"),
    ):
        data = result.get(key, {})
        rows = "".join(
            f"<tr><td>{label(row['type'])}</td><td>{row['distanceM'] / 1000:.2f} км</td>"
            f"<td>{row['percentage']:.1f}%</td></tr>"
            for row in data.get("distribution", [])
            if row["distanceM"] > 0
        )
        distributions += (
            f'<div><h3>{title}</h3><p class="muted">Данные: {data.get("coverage", 0) * 100:.1f}%</p>'
            f"<table><tbody>{rows or '<tr><td>Нет данных</td></tr>'}</tbody></table></div>"
        )
    previous = (
        '<p class="message">Показан предыдущий опубликованный результат.</p>'
        if view.get("isPreviousResult")
        else ""
    )
    notices = sorted(
        set(view.get("warnings", []) + result.get("warnings", []))
        - {"UNVERIFIED_OBSTACLE", "UNKNOWN_WATER_CROSSING"}
    )
    data_status = (
        (
            "REVIEW_REQUIRED"
            if matching.get("ambiguousDistanceM", 0)
            or matching.get("coverage", 0) < osm_settings.minimum_matching_coverage
            else "PARTIAL"
            if notices
            or any(
                result.get(k, {}).get("coverage", 0) < 1
                for k in ("surfaces", "sacScale", "trailVisibility")
            )
            else "COMPLETE"
        )
        if result
        else "UNKNOWN"
    )
    errors = "".join(
        f"<p>{escape(e['code'])}: {escape(e['message'])}</p>" for e in view.get("errors", [])
    )
    source = result.get("source", {})
    dates = ", ".join(source.get("retrievedAt", [])) or "Нет данных"
    html = f"""
<section id="osm-enrichment" style="border-top:1px solid var(--line);padding-top:24px;margin-top:24px">
<div class="page-title"><div><h2>Поверхность и тропы</h2>
<p id="osm-status" role="status">{label(view["status"])} · {label(data_status)}</p></div>
<button id="osm-reprocess" {"disabled" if active else ""}>Обновить OSM</button></div>
{previous}<div id="osm-error" role="status">{errors}</div>
<p>Сопоставлено: {matching.get("coverage", 0) * 100:.1f}% · Неоднозначно: {matching.get("ambiguousDistanceM", 0) / 1000:.2f} км ·
Не сопоставлено: {matching.get("unmatchedDistanceM", 0) / 1000:.2f} км</p>
<div class="osm-distributions">{distributions}</div>
<details><summary>Качество и источник</summary><p>Версия результата: {view.get("publishedVersion") or "Нет опубликованной версии"}.
Алгоритм: {escape(result.get("algorithmVersion", "—"))}.</p>
<p>Получено: {escape(dates)}</p><p>{escape(", ".join(notices)) or "Предупреждений нет."}</p>
<p><a href="/api/v1/routes/{route_id}/segments">Участки</a></p></details>
<p class="muted"><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a> · ODbL.
Данные поверхности не являются оценкой безопасности маршрута.</p></section>
<style>.osm-distributions {{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px}}
#osm-enrichment table {{width:100%;border-collapse:collapse;text-align:left}}
#osm-enrichment td,#osm-enrichment th {{padding:10px 8px;border-bottom:1px solid var(--line);overflow-wrap:anywhere}}
#osm-enrichment p {{overflow-wrap:anywhere}} @media(max-width:700px){{.osm-distributions {{grid-template-columns:1fr}}}}</style>
<script>
const osmLabels = {json.dumps(LABELS, ensure_ascii=False)};
async function pollOsm() {{
  try {{const response = await fetch('/api/v1/routes/{route_id}/osm-enrichment');
    if (!response.ok) throw new Error('Статус OSM недоступен');
    const data = await response.json();
    if (!['PENDING','RUNNING'].includes(data.status)) {{location.reload();return;}}
    document.querySelector('#osm-status').textContent = osmLabels[data.status] + ' · ' + data.currentStep;
  }} catch(error) {{document.querySelector('#osm-error').textContent = error.message;}}
  setTimeout(pollOsm, 3000);
}}
{"setTimeout(pollOsm,3000);" if active else ""}
document.querySelector('#osm-reprocess').addEventListener('click', async event => {{
  event.target.disabled = true;
  try {{const response = await fetch('/api/v1/routes/{route_id}/osm-enrichment', {{method:'POST'}});
    if (!response.ok) throw new Error('Не удалось запустить OSM-обогащение');location.reload();
  }} catch(error) {{document.querySelector('#osm-error').textContent = error.message;event.target.disabled = false;}}
}});
</script>"""
    return html, run
