from __future__ import annotations

import json
from datetime import date
from html import escape

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from v_pohod.capability.service import profile_view
from v_pohod.db.session import get_db
from v_pohod.models.capability import CapabilityProfile
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.ui.html import layout

router = APIRouter(include_in_schema=False)
QUESTIONS = [
    (
        "comfortableDistance",
        "Комфортная дистанция за день",
        [
            ("UP_TO_5", "До 5 км"),
            ("5_10", "5–10 км"),
            ("10_15", "10–15 км"),
            ("15_20", "15–20 км"),
            ("OVER_20", "Более 20 км"),
        ],
    ),
    (
        "comfortableDuration",
        "Продолжительность активной ходьбы",
        [
            ("UP_TO_2", "До 2 часов"),
            ("2_4", "2–4 часа"),
            ("4_6", "4–6 часов"),
            ("6_8", "6–8 часов"),
            ("OVER_8", "Более 8 часов"),
        ],
    ),
    (
        "activityFrequency",
        "Физическая активность",
        [
            ("LESS_THAN_WEEKLY", "Реже раза в неделю"),
            ("1_PER_WEEK", "Раз в неделю"),
            ("2_3_PER_WEEK", "2–3 раза в неделю"),
            ("4_PLUS_PER_WEEK", "4+ раза в неделю"),
        ],
    ),
    (
        "perceivedExertion",
        "Нагрузка привычной прогулки",
        [
            ("EASY", "Легко"),
            ("MODERATE", "Умеренно"),
            ("HARD", "Тяжело"),
            ("VERY_HARD", "Очень тяжело"),
        ],
    ),
    (
        "hikesLastYear",
        "Однодневные походы за последний год",
        [
            ("UNKNOWN", "Не помню"),
            ("0", "0"),
            ("1_2", "1–2"),
            ("3_5", "3–5"),
            ("6_10", "6–10"),
            ("OVER_10", "Более 10"),
        ],
    ),
    (
        "maxElevation",
        "Максимальный набор высоты",
        [
            ("UNKNOWN", "Не знаю"),
            ("UP_TO_300", "До 300 м"),
            ("300_600", "300–600 м"),
            ("600_1000", "600–1000 м"),
            ("OVER_1000", "Более 1000 м"),
        ],
    ),
    (
        "consecutiveDays",
        "Ходовые дни подряд",
        [
            ("UNKNOWN", "Не помню"),
            ("NONE", "Нет многодневного опыта"),
            ("2", "2 дня"),
            ("3_4", "3–4 дня"),
            ("5_PLUS", "5+ дней"),
        ],
    ),
    (
        "backpackExperience",
        "Рюкзак при продолжительной ходьбе",
        [
            ("UNKNOWN", "Не знаю"),
            ("UP_TO_5", "До 5 кг"),
            ("5_10", "5–10 кг"),
            ("10_15", "10–15 кг"),
            ("OVER_15", "Более 15 кг"),
        ],
    ),
]
SKILLS = [
    ("markedTrailsExperience", "Маркированные тропы"),
    ("unmarkedTrailsExperience", "Немаркированные тропы"),
    ("rockyTerrainExperience", "Каменистые участки"),
    ("steepDescentExperience", "Крутые спуски"),
    ("fordCrossingExperience", "Броды"),
]
LABELS = {
    "INITIAL": "Первичная анкета",
    "OBSERVED": "Есть наблюдение",
    "UPDATED": "Актуализирован",
    "LOW": "Низкая",
    "MEDIUM": "Средняя",
    "HIGH": "Высокая",
    "COMFORTABLE": "Лёгкая",
    "MODERATE": "Умеренная",
    "HIGH_LOAD": "Высокая",
    "PHYSICAL_DIFFICULTY": "Физические трудности",
    "INCONCLUSIVE": "Внешняя / неизвестная причина",
    "RECENT": "До 3 месяцев",
    "CURRENT": "3–12 месяцев",
    "HISTORICAL": "1–2 года",
    "OUTDATED": "Более 2 лет",
}


def select_field(name, label, options, current=None, required=True):
    choices = '<option value="">Выберите</option>' if required else ""
    for value, text in options:
        selected = " selected" if str(current) == value else ""
        choices += f'<option value="{escape(value)}"{selected}>{escape(text)}</option>'
    return f'<label>{escape(label)}<select name="{name}" {"required" if required else ""}>{choices}</select></label>'


def metric(value, suffix):
    return "Не указано" if value is None else f"{value:.1f} {suffix}"


@router.get("/profile", response_class=HTMLResponse)
def capability_page(db: Session = Depends(get_db)):
    profile = db.get(CapabilityProfile, "local")
    view = profile_view(db, profile) if profile else None
    q = view["questionnaire"] if view else {}
    fields = "".join(
        select_field(name, label, options, q.get(name)) for name, label, options in QUESTIONS
    )
    skills = "".join(
        select_field(
            "skill_" + name,
            label,
            [("UNKNOWN", "Не знаю"), ("YES", "Есть опыт"), ("NO", "Нет опыта")],
            q.get("technicalSkills", {}).get(name, "UNKNOWN"),
        )
        for name, label in SKILLS
    )
    routes = db.scalars(
        select(ProcessedRoute)
        .where(ProcessedRoute.status.in_(("READY", "PARTIALLY_PROCESSED")))
        .order_by(ProcessedRoute.uploaded_at.desc())
    ).all()
    route_options = [(route.id, route.name) for route in routes]
    history = view["completionHistory"] if view else []
    rows = "".join(
        f'<tr><td>{escape(item["completedAt"])}</td><td><a href="/tracks/{item["routeId"]}">'
        f"{escape(item['routeName'])}</a></td><td>{escape(LABELS[item['loadClassification']])}</td>"
        f"<td>{metric(item['actualMetrics']['distanceKm'], 'км')}</td>"
        f"<td>{metric(item['actualMetrics']['elevationGainM'], 'м')}</td>"
        f"<td>{metric(item['actualMetrics']['durationH'], 'ч')}</td>"
        f'<td>{LABELS[item["recency"]]}</td><td><button type="button" class="small secondary" '
        f'data-edit="{item["completionId"]}">Изменить</button> '
        f'<button type="button" class="small secondary" data-delete="{item["completionId"]}">Удалить</button></td></tr>'
        for item in history
    )
    summary = '<p class="muted">Анкета не заполнена</p>'
    if view:
        groups = view["observedCapability"]
        elevation = q.get("comfortableElevationM")
        elevation_summary = (
            f"{metric(elevation['min'], 'м')} - {metric(elevation['max'], 'м') if elevation['max'] is not None else 'без верхней границы'}"
            if elevation
            else "Не указано"
        )
        summary = f"""<div class="cp-summary">
<div><span class="muted">Статус</span><strong>{LABELS[view["profileStatus"]]}</strong></div>
<div><span class="muted">Полнота данных</span><strong>{LABELS[view["dataCompleteness"]]}</strong></div>
<div><span class="muted">Привычный набор высоты</span><strong>{elevation_summary}</strong><a href="#comfortable-elevation">Уточнить</a></div>
<div><span class="muted">Комфортные наблюдения</span><strong>{len(groups["comfortableObservations"])}</strong></div>
<div><span class="muted">Высокая нагрузка</span><strong>{len(groups["highLoadObservations"])}</strong></div>
<div><span class="muted">Физические трудности</span><strong>{len(groups["negativeObservations"])}</strong></div>
</div><p class="muted">Версия {view["profileVersion"]} · {escape(view["profileMetadata"]["updatedAt"])}</p>"""
    completion_fields = select_field("routeId", "Маршрут", route_options)
    completion_fields += f'<label>Дата прохождения<input type="date" name="completedAt" max="{date.today()}" value="{date.today()}" required></label>'
    completion_fields += select_field(
        "completionStatus",
        "Результат",
        [
            ("COMPLETED", "Полностью пройден"),
            ("PARTIAL", "Пройден частично"),
            ("NOT_COMPLETED", "Не завершён"),
        ],
        "COMPLETED",
    )
    completion_fields += select_field(
        "perceivedExertion",
        "Субъективная нагрузка",
        [
            ("1", "1 · Легко"),
            ("2", "2 · Небольшая нагрузка"),
            ("3", "3 · Умеренно"),
            ("4", "4 · Тяжело"),
            ("5", "5 · Очень тяжело"),
        ],
    )
    completion_fields += select_field(
        "completionReason",
        "Причина неполного прохождения",
        [
            ("", "Не применимо"),
            ("PHYSICAL_FATIGUE", "Физическая усталость"),
            ("WEATHER", "Погода"),
            ("TIME", "Недостаток времени"),
            ("NAVIGATION", "Навигация"),
            ("EQUIPMENT", "Снаряжение"),
            ("OTHER", "Другая причина"),
            ("UNKNOWN", "Не знаю"),
        ],
        required=False,
    )
    completion_fields += select_field(
        "talkTest",
        "Разговор при нагрузке",
        [
            ("UNKNOWN", "Не помню"),
            ("EASY_CONVERSATION", "Свободно разговаривал"),
            ("SHORT_PHRASES", "Короткие фразы"),
            ("FEW_WORDS", "Несколько слов"),
        ],
        "UNKNOWN",
    )
    completion_fields += select_field(
        "nextLoadPreference",
        "Следующая нагрузка",
        [("LESS", "Меньше"), ("SAME", "Такая же"), ("MORE", "Больше"), ("UNKNOWN", "Не знаю")],
    )
    for name, label, minimum in [
        ("distanceKm", "Фактическая дистанция, км", "0"),
        ("elevationGainM", "Фактический набор высоты, м", "0"),
        ("durationH", "Фактическое время ходьбы, ч", "0.01"),
    ]:
        completion_fields += f'<label>{label}<input type="number" name="{name}" min="{minimum}" step="any" placeholder="Не известно"></label>'
    completion_fields += select_field(
        "actualTrackId", "Записанный трек", [("", "Не указан")] + route_options, required=False
    )
    factors = "".join(
        f'<label class="check"><input type="checkbox" name="hardestFactors" value="{value}">{label}</label>'
        for value, label in [
            ("DISTANCE", "Дистанция"),
            ("ELEVATION", "Набор высоты"),
            ("DURATION", "Время"),
            ("TERRAIN", "Рельеф"),
            ("BACKPACK", "Рюкзак"),
            ("WEATHER", "Погода"),
            ("OTHER", "Другое"),
        ]
    )
    terrain = "".join(
        f'<label class="check"><input type="checkbox" name="terrainTypes" value="{value}">{label}</label>'
        for value, label in [
            ("MARKED_TRAIL", "Маркированные тропы"),
            ("UNMARKED_TRAIL", "Немаркированные тропы"),
            ("ROCKY", "Камни"),
            ("STEEP_DESCENT", "Крутой спуск"),
            ("FORD", "Брод"),
            ("FOREST", "Лес"),
            ("MOUNTAIN", "Горы"),
        ]
    )
    encoded = json.dumps(history, ensure_ascii=False).replace("</", "<\\/")
    encoded_q = json.dumps(q, ensure_ascii=False).replace("</", "<\\/")
    comfortable_elevation = q.get("comfortableElevationM") or {}
    elevation_fields = "".join(
        f'<label>{label}<input name="{name}" type="number" min="0" step="any" value="{comfortable_elevation.get(key) if comfortable_elevation.get(key) is not None else ""}"></label>'
        for key, name, label in [
            ("min", "elevationMin", "Привычный набор высоты: от, м"),
            ("max", "elevationMax", "Привычный набор высоты: до, м"),
        ]
    )
    body = f"""
<section class="page-title"><h1>Профиль туриста</h1><a href="/tracks">Маршруты</a></section>
{summary}
<nav class="cp-tabs" aria-label="Разделы профиля"><a href="#questionnaire">Анкета</a><a href="#completion">Прохождение</a><a href="#history">История</a></nav>
<section id="questionnaire" class="cp-section"><h2>Анкета</h2>
<form id="questionnaire-form"><div class="cp-fields">{fields}</div>
<details id="technical-experience"><summary>Заявленный технический опыт</summary><div class="cp-fields">{skills}</div></details>
<fieldset id="comfortable-elevation"><legend>Привычный набор высоты</legend><div class="cp-fields">{elevation_fields}</div>
<p class="muted">Комфортный суммарный подъём за поход, м. Максимальный набор в прошлом учитывается отдельно.</p></fieldset>
<button type="submit">Сохранить анкету</button><p role="status" id="questionnaire-message"></p></form></section>
<section id="completion" class="cp-section"><h2 id="completion-title">Новое прохождение</h2>
<form id="completion-form"><fieldset {"disabled" if not view else ""}>
<div class="cp-fields">{completion_fields}</div>
<fieldset><legend>Что было сложнее всего</legend><div class="cp-checks">{factors}</div></fieldset>
<fieldset><legend>Пройденный рельеф</legend><div class="cp-checks">{terrain}</div></fieldset>
<button type="submit">Сохранить прохождение</button> <button type="button" class="secondary" id="cancel-edit" hidden>Отменить</button>
</fieldset><p role="status" id="completion-message"></p></form></section>
<section id="history" class="cp-section"><h2>История прохождений</h2>
<div class="cp-table"><table><thead><tr><th>Дата</th><th>Маршрут</th><th>Нагрузка</th><th>Дистанция</th><th>Набор</th><th>Время</th><th>Актуальность</th><th>Действия</th></tr></thead>
<tbody>{rows or '<tr><td colspan="8">Прохождений пока нет</td></tr>'}</tbody></table></div></section>
<style>
.cp-section {{border-top:1px solid var(--line);padding:24px 0;scroll-margin-top:16px}}
.cp-tabs {{width:100%;justify-content:flex-start;border-bottom:1px solid var(--line);flex-wrap:wrap}}
.cp-fields {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-bottom:20px}}
.cp-fields label {{display:flex;flex-direction:column;gap:6px;min-width:0}}
.cp-fields input,.cp-fields select {{width:100%;min-width:0;padding:10px;border:1px solid var(--line);border-radius:4px;font:inherit;background:white}}
.cp-summary {{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:16px;margin-bottom:12px}}
.cp-summary strong {{display:block;font-size:18px;overflow-wrap:anywhere}}
.cp-table {{overflow:auto}} .cp-table table {{border-collapse:collapse;width:100%;text-align:left}}
.cp-table td,.cp-table th {{padding:12px 8px;border-bottom:1px solid var(--line);vertical-align:top;min-width:100px}}
.cp-table td:nth-child(2) {{min-width:200px}} .cp-table td:last-child {{min-width:220px}}
fieldset {{border:0;padding:0;margin:0 0 16px;min-width:0}}
legend {{margin-bottom:8px}} .cp-checks {{display:flex;gap:12px;flex-wrap:wrap}}
.check {{display:flex;align-items:center;gap:6px}} details {{margin-bottom:20px}} details summary {{cursor:pointer;margin-bottom:12px}}
button.secondary {{background:white;color:var(--accent-strong)}} button.small {{font-size:14px;padding:6px 8px}}
button:disabled {{opacity:.55;cursor:wait}} [role=status] {{margin-top:12px;color:var(--warning);overflow-wrap:anywhere}}
#cancel-edit[hidden] {{display:none}}
@media(max-width:600px) {{.cp-fields {{grid-template-columns:1fr}} h1 {{font-size:26px}} .page-title {{flex-wrap:wrap}}}}
</style>
<script>
function revealTechnicalExperience() {{
 if(location.hash==='#technical-experience') document.getElementById('technical-experience').open=true;
}}
window.addEventListener('hashchange',revealTechnicalExperience);
revealTechnicalExperience();
const api = '/api/v1/users/local';
const historyData = {encoded};
const originalQuestionnaire = {encoded_q};
let editing = null;
let eventId = crypto.randomUUID();
async function request(path, method, data) {{
 const response = await fetch(api + path, {{method, headers:{{'Content-Type':'application/json'}}, body:data ? JSON.stringify(data) : undefined}});
 if (response.status === 204) return null;
 const result = await response.json();
 if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Проверьте заполненные поля');
 return result;
}}
async function submit(form, messageId, action) {{
 const button = form.querySelector('button[type=submit]'); button.disabled = true;
 const message = document.getElementById(messageId); message.textContent = 'Сохранение...';
 try {{await action(); location.reload();}} catch(error) {{message.textContent = error.message; button.disabled = false;}}
}}
document.getElementById('questionnaire-form').addEventListener('submit', event => {{
 event.preventDefault(); const form = event.target; const data = {{...originalQuestionnaire, technicalSkills:{{}}}};
 const questionnaireFormData = new FormData(form);
 questionnaireFormData.forEach((value,key) => {{if(key.startsWith('skill_')) data.technicalSkills[key.slice(6)] = value; else if(!key.startsWith('elevation')) data[key] = value;}});
 const min = questionnaireFormData.get('elevationMin'), max = questionnaireFormData.get('elevationMax');
 if (min === '' && max !== '') {{document.getElementById('questionnaire-message').textContent = 'Укажите нижнюю границу привычного набора высоты'; return;}}
 data.comfortableElevationM = min === '' ? null : {{min:Number(min), max:max === '' ? null : Number(max), source:'QUESTIONNAIRE'}};
 submit(form, 'questionnaire-message', () => request({'"/questionnaire"' if view else '"/capability-profile"'}, {'"PUT"' if view else '"POST"'}, data));
}});
const completionForm = document.getElementById('completion-form');
completionForm.addEventListener('submit', event => {{
 event.preventDefault(); const form = event.target; const fd = new FormData(form);
 const number = key => fd.get(key) === '' ? null : Number(fd.get(key));
 const payload = {{eventId, routeId:fd.get('routeId'), completedAt:fd.get('completedAt'), completionStatus:fd.get('completionStatus'),
  perceivedExertion:Number(fd.get('perceivedExertion')), hardestFactors:fd.getAll('hardestFactors'), talkTest:fd.get('talkTest'),
  completionReason:fd.get('completionReason') || null, nextLoadPreference:fd.get('nextLoadPreference'),
  actualTrackId:fd.get('actualTrackId') || null, actualMetrics:{{distanceKm:number('distanceKm'), elevationGainM:number('elevationGainM'), durationH:number('durationH'), terrainTypes:fd.getAll('terrainTypes')}}}};
 submit(form, 'completion-message', () => request('/completions' + (editing ? '/' + editing : ''), editing ? 'PUT' : 'POST', payload));
}});
document.querySelectorAll('[data-edit]').forEach(button => button.addEventListener('click', () => {{
 const item = historyData.find(item => item.completionId === button.dataset.edit); editing = item.completionId; eventId = item.eventId;
 completionForm.reset();
 ['routeId','completedAt','completionStatus','perceivedExertion','completionReason','talkTest','nextLoadPreference','actualTrackId'].forEach(key => completionForm.elements[key].value = item[key] ?? '');
 ['distanceKm','elevationGainM','durationH'].forEach(key => completionForm.elements[key].value = item.reportedMetrics[key] ?? '');
 ['hardestFactors','terrainTypes'].forEach(key => completionForm.querySelectorAll('input[name="' + key + '"]').forEach(input => input.checked = (key === 'terrainTypes' ? item.reportedMetrics.terrainTypes : item[key]).includes(input.value)));
 document.getElementById('completion-title').textContent = 'Изменить прохождение'; document.getElementById('cancel-edit').hidden = false;
 location.hash = 'completion';
}}));
document.getElementById('cancel-edit').addEventListener('click', () => {{editing = null; eventId = crypto.randomUUID(); completionForm.reset(); document.getElementById('completion-title').textContent = 'Новое прохождение'; document.getElementById('cancel-edit').hidden = true;}});
document.querySelectorAll('[data-delete]').forEach(button => button.addEventListener('click', async () => {{
 if (!confirm('Удалить это прохождение?')) return;
 button.disabled = true;
 try {{await request('/completions/' + button.dataset.delete, 'DELETE'); location.reload();}}
 catch(error) {{document.getElementById('completion-message').textContent = error.message; button.disabled = false;}}
}}));
completionForm.elements.completionStatus.addEventListener('change', () => {{
 const completed = completionForm.elements.completionStatus.value === 'COMPLETED';
 completionForm.elements.completionReason.required = !completed;
 if (completed) completionForm.elements.completionReason.value = '';
}});
</script>"""
    return HTMLResponse(layout("Профиль туриста", body))
