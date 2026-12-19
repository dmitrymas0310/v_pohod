from __future__ import annotations

import json
from datetime import date
from html import escape
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from v_pohod.db.session import get_db
from v_pohod.matching.config import rules
from v_pohod.matching.service import match_routes, options_view, requirements_view
from v_pohod.models.capability import CapabilityProfile
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.ui.capability import select_field
from v_pohod.ui.html import layout

router = APIRouter(include_in_schema=False)
TERRAINS = [
    ("MARKED_TRAIL", "Маркированная тропа"),
    ("UNMARKED_TRAIL", "Немаркированная тропа"),
    ("ROCKY", "Каменистый рельеф"),
    ("STEEP_DESCENT", "Крутой спуск"),
    ("FORD", "Брод"),
    ("FOREST", "Лес"),
    ("MOUNTAIN", "Горы"),
]
OBSTACLES = [
    ("FORD", "Броды"),
    ("ROCKY", "Каменистые участки"),
    ("STEEP_DESCENT", "Крутые спуски"),
    ("STEPS", "Ступени"),
    ("GATE", "Ворота"),
    ("FENCE", "Ограждения"),
    ("WETLAND", "Заболоченные участки"),
]
REGIONS = [
    ("UNKNOWN", "Не известно"),
    ("SAINT_PETERSBURG", "Санкт-Петербург"),
    ("LENINGRAD_OBLAST", "Ленинградская область"),
    ("OTHER", "Другой регион"),
]
ROUTE_TYPES = [
    ("UNKNOWN", "Не известно"),
    ("LOOP", "Кольцевой"),
    ("LINEAR", "Линейный"),
    ("OUT_AND_BACK", "Туда и обратно"),
]
STYLE = """<style>
.matching-section {border-top:1px solid var(--line);padding:24px 0}
.matching-fields {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-bottom:16px}
.matching-fields label {display:flex;flex-direction:column;gap:6px;min-width:0}
.matching-fields input,.matching-fields select,.matching-fields textarea {width:100%;min-width:0;padding:10px;font:inherit;border:1px solid var(--line);border-radius:4px;background:white}
.matching-fields textarea {min-height:90px}
.matching-checks {display:flex;flex-wrap:wrap;gap:12px;margin-bottom:16px}
.matching-checks label {display:flex;align-items:center;gap:6px}
.matching-route {background:white;border:1px solid var(--line);border-radius:6px;padding:16px;margin-bottom:12px;overflow-wrap:anywhere}
.matching-route h3 {font-size:20px} .matching-meta {display:flex;gap:12px;flex-wrap:wrap;margin-bottom:12px}
.matching-route table {border-collapse:collapse;min-width:540px;width:100%;text-align:left}
.matching-route th,.matching-route td {padding:8px;border-bottom:1px solid var(--line)}
.matching-route details {margin-top:12px} .matching-route summary {cursor:pointer}
.matching-route .status {font-weight:650}
.matching-route[data-status=MATCH] .status {color:#146448}
.matching-route[data-status=EXCLUDED] .status,.matching-route[data-status=SIGNIFICANTLY_ABOVE] .status {color:#a32e38}
.matching-route[data-status=NEEDS_VERIFICATION] .status,.matching-route[data-status=INSUFFICIENT_DATA] .status {color:#8b5b0a}
#match-message,#requirements-message {margin-top:12px;color:var(--warning);overflow-wrap:anywhere}
.matching-actions {display:flex;gap:12px;flex-wrap:wrap;align-items:center}
fieldset {border:0;padding:0;margin:0 0 16px;min-width:0} legend {margin-bottom:8px}
@media(max-width:600px) {.matching-fields {grid-template-columns:1fr}}
</style>"""


def encode(value):
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def checks(name, choices, selected):
    return (
        '<div class="matching-checks">'
        + "".join(
            f'<label><input type="checkbox" name="{name}" value="{key}" {"checked" if key in selected else ""}>{escape(label)}</label>'
            for key, label in choices
        )
        + "</div>"
    )


@router.get("/matching", response_class=HTMLResponse)
def matching_page(db: Session = Depends(get_db)):
    profile = db.get(CapabilityProfile, "local")
    routes = db.scalars(
        select(ProcessedRoute).order_by(ProcessedRoute.name, ProcessedRoute.id).limit(100)
    ).all()
    saved = (
        options_view(db, "local")["options"]
        if profile
        else {"constraints": {}, "preferences": {}, "navigationExperience": "UNKNOWN"}
    )
    constraints, preferences = saved["constraints"], saved["preferences"]
    numeric = "".join(
        f'<label>{label}<input type="number" name="{name}" min="{minimum}" step="any" value="{constraints.get(name) if constraints.get(name) is not None else ""}"></label>'
        for name, label, minimum in [
            ("maxDistanceKm", "Максимальная дистанция, км", "0.01"),
            ("maxDurationH", "Максимальное время с отдыхом, ч", "0.01"),
            ("maxElevationGainM", "Максимальный набор высоты, м", "0"),
        ]
    )
    numeric += select_field(
        "navigationExperience",
        "Заявленный опыт ориентирования",
        [("UNKNOWN", "Не известно"), ("YES", "Есть опыт"), ("NO", "Нет опыта")],
        saved["navigationExperience"],
    )
    route_choices = "".join(
        f'<label><input type="checkbox" name="routeIds" value="{route.id}" checked>{escape(route.name)}</label>'
        for route in routes
    )
    initial = (
        match_routes(db, "local", [route.id for route in routes]).model_dump(
            mode="json", by_alias=True
        )
        if profile and routes
        else None
    )
    body = f"""<section class="page-title"><h1>Подбор маршрутов</h1><a href="/profile">Профиль туриста</a></section>
{"" if profile else '<p class="message"><a href="/profile">Заполнить анкету</a></p>'}
<form id="matching-form"><fieldset {"" if profile else "disabled"}>
<section class="matching-section"><h2>Обязательные ограничения</h2><div class="matching-fields">{numeric}</div>
{("<fieldset><legend>Исключить препятствия</legend>" + checks("excludedObstacles", OBSTACLES, constraints.get("excludedObstacles", [])) + "</fieldset>") if rules.osm_obstacles_enabled else ""}
<fieldset><legend>Исключить рельеф</legend>{checks("excludedTerrain", TERRAINS, constraints.get("excludedTerrain", []))}</fieldset>
<label><input type="checkbox" name="allowPermitRequired" {"checked" if constraints.get("allowPermitRequired") else ""}> Допускается маршрут с разрешением на доступ</label></section>
<section class="matching-section"><h2>Предпочтения</h2>
<fieldset><legend>Тип маршрута</legend>{checks("routeTypes", ROUTE_TYPES[1:], preferences.get("routeTypes", []))}</fieldset>
<fieldset><legend>Рельеф</legend>{checks("terrainTypes", TERRAINS, preferences.get("terrainTypes", []))}</fieldset>
<fieldset><legend>Регион</legend>{checks("regions", REGIONS[1:3], preferences.get("regions", []))}</fieldset></section>
<section class="matching-section"><h2>Маршруты</h2><div class="matching-checks">{route_choices or "<p>Треки пока не загружены</p>"}</div>
<button type="submit">Оценить маршруты</button></section></fieldset><p id="match-message" role="status"></p></form>
<section class="matching-section"><div class="matching-actions"><h2>Результаты</h2>
<label>Выдача <select id="result-filter"><option value="ALL">Все результаты</option><option value="RECOMMENDED">Рекомендации</option><option value="REVIEW">Требуют проверки</option><option value="UNSUITABLE">Существенное несоответствие</option><option value="EXCLUDED">Исключены</option></select></label></div>
<p id="matching-summary" role="status"></p><p id="matching-version" class="muted"></p><div id="match-results"></div></section>
{"" if rules.osm_obstacles_enabled else '<p class="muted">В MVP препятствия не оцениваются. Результат подбора не подтверждает безопасность маршрута.</p>'}
{STYLE}
<script>
const initialMatches = {encode(initial)};
const statusLabels = {{MATCH:'В пределах известных возможностей',ABOVE_USUAL_LOAD:'Выше привычной нагрузки',SIGNIFICANTLY_ABOVE:'Существенное несоответствие',INSUFFICIENT_DATA:'Недостаточно данных',NEEDS_VERIFICATION:'Требуется проверка',EXCLUDED:'Исключён'}};
const dimensionLabels = {{MATCH:'В пределах нагрузки',SLIGHTLY_ABOVE:'Небольшое превышение',ABOVE:'Заметное превышение',SIGNIFICANTLY_ABOVE:'Существенное превышение',UNKNOWN:'Не известно'}};
const reasons = {{WALKING_ONLY:'Только пешие маршруты',MVP_REGION:'Регион MVP',ONE_DAY_ONLY:'Однодневный маршрут',ROUTE_AVAILABILITY:'Доступность маршрута',ROUTE_ACCESS:'Право доступа',ROUTE_REVIEW_CURRENT:'Актуальность проверки',DISTANCE_LIMIT_EXCEEDED:'Ограничение дистанции',DURATION_LIMIT_EXCEEDED:'Ограничение времени',ELEVATION_LIMIT_EXCEEDED:'Ограничение набора высоты',DISTANCE_WITHIN_CAPABILITY:'Дистанция в пределах нагрузки',ELEVATION_WITHIN_CAPABILITY:'Набор в пределах нагрузки',DURATION_WITHIN_CAPABILITY:'Время в пределах нагрузки',DISTANCE_ABOVE_CAPABILITY:'Дистанция выше привычной',ELEVATION_ABOVE_CAPABILITY:'Набор выше привычного',DURATION_ABOVE_CAPABILITY:'Время выше привычного',DISTANCE_UNKNOWN:'Недостаточно данных о дистанции',ELEVATION_UNKNOWN:'Недостаточно данных о привычном наборе',DURATION_UNKNOWN:'Недостаточно данных о времени',SKILL_NOT_CONFIRMED:'Не подтверждён необходимый опыт',SKILL_INSUFFICIENT:'Нет необходимого навыка',HISTORY_COMFORTABLE:'Сопоставимое комфортное прохождение',HISTORY_HIGH_LOAD:'Сопоставимое тяжёлое прохождение',HISTORY_PHYSICAL_DIFFICULTY:'Физические трудности в похожем походе'}};
let latestMatches = initialMatches;
const skillLabels = {{FORD:'прохождение бродов',MARKED_TRAIL:'маркированные тропы',UNMARKED_TRAIL:'немаркированные тропы',ROCKY:'каменистые участки',STEEP_DESCENT:'крутые спуски',NAVIGATION:'ориентирование',FOREST:'лес',MOUNTAIN:'горы',ROUTE_REQUIREMENTS:'требования маршрута'}};
function factorTitle(f) {{
 const skill=skillLabels[f.routeValue] || f.routeValue;
 if(f.code==='SKILL_NOT_CONFIRMED') return 'Не указан необходимый опыт: '+skill;
 if(f.code==='SKILL_INSUFFICIENT') return 'Указано отсутствие необходимого опыта: '+skill;
 if(f.code==='UNVERIFIED_ROUTE_OBSTACLE') return 'Возможное препятствие по OSM: '+(skillLabels[f.routeValue] || f.routeValue)+'. Наличие на маршруте требует проверки';
 return reasons[f.code] || (f.code.startsWith('EXCLUDED_OBSTACLE_') ? 'Запрещённое препятствие: '+f.userReferenceValue : f.code.startsWith('EXCLUDED_TERRAIN_') ? 'Запрещённый рельеф: '+f.userReferenceValue : f.code);
}}
function node(tag, text, parent) {{const el=document.createElement(tag); if(text!==undefined) el.textContent=text; if(parent) parent.append(el); return el;}}
function format(value) {{return value===null || value===undefined ? 'Не известно' : Number(value).toFixed(2);}}
function resultGroup(item) {{
 if(item.rank!==null) return 'RECOMMENDED';
 if(item.matchStatus==='EXCLUDED') return 'EXCLUDED';
 if(item.eligibilityStatus==='NEEDS_VERIFICATION' || ['NEEDS_VERIFICATION','INSUFFICIENT_DATA'].includes(item.matchStatus)) return 'REVIEW';
 return 'UNSUITABLE';
}}
function displayMatches(data) {{
 latestMatches=data; const root=document.getElementById('match-results'); root.replaceChildren();
 if(!data) return;
 document.getElementById('matching-version').textContent='Правила '+data.matchingVersion+' · Профиль '+data.profileVersion+' · '+data.evaluatedAt;
 const recommended=data.results.filter(item=>resultGroup(item)==='RECOMMENDED');
 document.getElementById('matching-summary').textContent=recommended.length ? 'Рекомендаций: '+recommended.length+' из '+data.results.length+'. Остальные маршруты не участвуют в рейтинге.' : 'Из '+data.results.length+' маршрутов пока ни один не рекомендован. Наиболее подходящий маршрут не определён.';
 const filter=document.getElementById('result-filter').value;
 const groupOrder=['RECOMMENDED','REVIEW','UNSUITABLE','EXCLUDED'];
 const visible=data.results.filter(item => filter==='ALL' || resultGroup(item)===filter).sort((a,b)=>groupOrder.indexOf(resultGroup(a))-groupOrder.indexOf(resultGroup(b)) || (a.rank ?? Infinity)-(b.rank ?? Infinity));
 if(!visible.length) node('p','Маршрутов в этой категории нет',root);
 let previousGroup=null;
 visible.forEach(item => {{
  const group=resultGroup(item);
  if(group!==previousGroup) {{
   node('h2',{{RECOMMENDED:'Рекомендации',REVIEW:'Требуют проверки',UNSUITABLE:'Существенное несоответствие',EXCLUDED:'Исключены'}}[group],root);
   node('p',group==='RECOMMENDED' ? 'Порядок: соответствие привычной нагрузке, совпадение предпочтений, достаточность данных. При равенстве этих факторов маршруты равноценны для текущей оценки; порядок технический.' : 'Без места в рейтинге: порядок карточек не означает соответствие вашим возможностям.',root).className='muted';
   previousGroup=group;
  }}
  const article=node('article',undefined,root); article.className='matching-route'; article.dataset.status=item.matchStatus;
  const heading=node('h3',undefined,article); const link=node('a',(item.routeName || item.routeId),heading); link.href='/tracks/'+item.routeId;
  const meta=node('div',undefined,article); meta.className='matching-meta'; node('span',statusLabels[item.matchStatus],meta).className='status';
  node('span',item.rank!==null ? 'Место в подборе: '+item.rank : 'Не участвует в рейтинге',meta);
  node('span','Достаточность данных: '+({{LOW:'низкая',MEDIUM:'средняя',HIGH:'высокая'}}[item.confidence]),meta);
  const editor=node('a','Сведения о маршруте',meta); editor.href='/tracks/'+item.routeId+'/requirements';
  if(item.rank!==null) node('p','Совпадений с предпочтениями: '+item.rankingFactors.preferenceMatches,article);
  const blockers=item.explanationFactors.filter(f=>['NEGATIVE','UNCERTAINTY'].includes(f.impact));
  if(blockers.length) {{
   const issues=node('ul',undefined,article);
   blockers.forEach(f=>{{
    const check=item.constraintChecks.find(c=>c.code===f.code);
    const li=node('li',factorTitle(f)+(check ? (check.status==='UNKNOWN' ? ' — не подтверждено' : ' — не соответствует') : ''),issues);
    if(f.code.startsWith('SKILL_') && f.routeValue!=='ROUTE_REQUIREMENTS') {{node('span',' · ',li); node('a','Уточнить опыт',li).href='/profile#technical-experience';}}
   }});
  }}
  const overflow=node('div',undefined,article); overflow.style.overflowX='auto'; overflow.hidden=Object.keys(item.dimensions).length===0; const table=node('table',undefined,overflow);
  const head=node('tr',undefined,node('thead',undefined,table)); ['Параметр','Маршрут','Привычная нагрузка','Коэффициент','Оценка'].forEach(text=>node('th',text,head));
  const body=node('tbody',undefined,table);
  Object.entries(item.dimensions).forEach(([key,dim]) => {{
   const row=node('tr',undefined,body); const ref=dim.userReferenceValue;
   const interval=ref ? format(ref.min)+'–'+(ref.max===null ? 'без верхней границы' : format(ref.max)) : 'Не известно';
   const ratios=dim.ratio!==null ? format(dim.ratio) : (dim.ratioMin===null && dim.ratioMax===null ? 'Не известно' : format(dim.ratioMin)+'–'+format(dim.ratioMax));
   [{{distance:'Дистанция, км',elevation:'Набор, м',duration:'Время с отдыхом, ч'}}[key],format(dim.routeValue),interval,ratios,dimensionLabels[dim.status]].forEach(text=>node('td',text,row));
  }});
  if(item.dimensions.elevation && item.dimensions.elevation.userReferenceValue===null) {{
   const missing=node('p','Привычный набор высоты не указан. ',article);
   node('a','Указать в профиле, м',missing).href='/profile#comfortable-elevation';
  }}
  const details=node('details',undefined,article); node('summary','Причины и источники',details);
  const list=node('ul',undefined,details); item.explanationFactors.forEach(f => {{
   const title=factorTitle(f);
   const numeric = typeof f.routeValue==='number' && typeof f.userReferenceValue==='number' ? ' · маршрут: '+format(f.routeValue)+', предел: '+format(f.userReferenceValue) : '';
   node('li',title+numeric+(f.code.startsWith('SKILL_') ? ' · '+f.routeValue : ''),list);
  }});
  if(Object.keys(item.dimensions).length) node('p','Опыт: '+({{CONFIRMED:'подтверждён',DECLARED:'заявлен вами, независимо не подтверждён',NOT_CONFIRMED:'не указан полностью',INSUFFICIENT:'недостаточен',NOT_REQUIRED:'специальные навыки не требуются'}}[item.skillsStatus]),article);
  node('p','Аналогов в истории: '+item.historicalEvidence.length,details);
  if(item.warnings.length) node('p',item.warnings.map(w=>w==='OBSTACLE_ASSESSMENT_DISABLED' ? 'Препятствия не оцениваются в MVP' : w).join(' · '),details);
 }});
}}
document.getElementById('result-filter').addEventListener('change',()=>displayMatches(latestMatches));
document.getElementById('matching-form').addEventListener('submit',async event=>{{
 event.preventDefault(); const form=event.target, button=form.querySelector('button[type=submit]'), message=document.getElementById('match-message');
 const fd=new FormData(form); const numeric=key=>fd.get(key)==='' ? null : Number(fd.get(key));
 const options={{constraints:{{maxDistanceKm:numeric('maxDistanceKm'),maxDurationH:numeric('maxDurationH'),maxElevationGainM:numeric('maxElevationGainM'),excludedObstacles:{"fd.getAll('excludedObstacles')" if rules.osm_obstacles_enabled else encode(constraints.get("excludedObstacles", []))},excludedTerrain:fd.getAll('excludedTerrain'),allowPermitRequired:fd.has('allowPermitRequired')}},preferences:{{routeTypes:fd.getAll('routeTypes'),terrainTypes:fd.getAll('terrainTypes'),regions:fd.getAll('regions')}},navigationExperience:fd.get('navigationExperience')}};
 if(!fd.getAll('routeIds').length) {{message.textContent='Выберите хотя бы один маршрут'; return;}}
 button.disabled=true; message.textContent='Оценка...';
 try {{
  const saved=await fetch('/api/v1/users/local/matching-options',{{method:'PUT',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(options)}});
  if(!saved.ok) throw new Error('Не удалось сохранить ограничения');
  const response=await fetch('/api/v1/users/local/matches',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{routeIds:fd.getAll('routeIds')}})}});
  if(!response.ok) throw new Error('Не удалось выполнить оценку');
  displayMatches(await response.json()); message.textContent='Оценка обновлена';
 }} catch(error) {{message.textContent=error.message;}} finally {{button.disabled=false;}}
}});
displayMatches(initialMatches);
</script>"""
    return HTMLResponse(layout("Подбор маршрутов", body))


@router.get("/tracks/{route_id}/requirements", response_class=HTMLResponse)
def requirements_page(route_id: UUID, db: Session = Depends(get_db)):
    route = db.get(ProcessedRoute, str(route_id))
    if route is None:
        raise HTTPException(404, "Маршрут не найден.")
    view = requirements_view(db, str(route_id))
    data = view["requirements"]
    obstacle_forms = []
    for item in view["osmObstacles"]:
        obstacle = item["obstacle"]
        review = item["review"] or {}
        coordinates = obstacle.get("geometry", {}).get("coordinates")
        location = (
            f"<p>Координаты: {coordinates[1]:.6f}, {coordinates[0]:.6f}</p>"
            if obstacle.get("geometry", {}).get("type") == "Point" and coordinates
            else ""
        )
        title = dict(OBSTACLES).get(
            obstacle["type"],
            "Возможное пересечение воды"
            if obstacle["type"] == "UNKNOWN_WATER_CROSSING"
            else obstacle["type"],
        )
        history = "".join(
            f"<li>{escape(h['reviewedAt'])}: {escape({'CONFIRMED': 'Наличие подтверждено', 'REJECTED': 'Находка отклонена', 'UNRESOLVED': 'Требуется проверка'}[h['decision']])} · {escape(h['sourceNote'])} · OSM {h['osmVersion']}</li>"
            for h in item["history"]
        )
        obstacle_forms.append(f'''<article class="matching-route"><h3>{escape(title)}</h3>
<p>Объект: {escape(obstacle["id"])} · OSM {item["osmVersion"]}</p>{location}
<form class="obstacle-review-form" data-obstacle-id="{escape(obstacle["id"], quote=True)}" data-osm-version="{item["osmVersion"]}" data-fingerprint="{item["fingerprint"]}">
<div class="matching-fields">{select_field("decision", "Результат проверки", [("UNRESOLVED", "Требуется проверка"), ("CONFIRMED", "Наличие на маршруте подтверждено"), ("REJECTED", "Находка не относится к маршруту / препятствия нет")], review.get("decision", "UNRESOLVED"))}
<label>Дата проверки<input name="reviewedAt" type="date" required max="{date.today()}" value="{review.get("reviewedAt", date.today().isoformat())}"></label>
<label style="grid-column:1/-1">Основание и источник проверки<textarea name="sourceNote" required minlength="3" maxlength="1000">{escape(review.get("sourceNote", ""))}</textarea></label></div>
<button type="submit">Сохранить проверку</button><p role="status" class="review-message"></p></form>
<details><summary>История проверок ({len(item["history"])})</summary><ul>{history}</ul></details></article>''')
    fields = "".join(
        select_field(key, label, choices, data[key])
        for key, label, choices in [
            (
                "activity",
                "Формат",
                [
                    ("UNKNOWN", "Не известно"),
                    ("WALKING", "Пеший"),
                    ("WATER", "Водный"),
                    ("CYCLING", "Велосипедный"),
                    ("OTHER", "Другой"),
                ],
            ),
            ("region", "Регион", REGIONS),
            (
                "routeStatus",
                "Доступность",
                [
                    ("UNKNOWN", "Не известно"),
                    ("OPEN", "Открыт"),
                    ("CLOSED", "Закрыт"),
                    ("SEASONAL", "Зависит от сезона"),
                ],
            ),
            (
                "access",
                "Право доступа",
                [
                    ("UNKNOWN", "Не известно"),
                    ("PUBLIC", "Свободный доступ"),
                    ("PERMIT_REQUIRED", "Нужно разрешение"),
                    ("PROHIBITED", "Доступ запрещён"),
                ],
            ),
            (
                "navigationDifficulty",
                "Ориентирование",
                [
                    ("UNKNOWN", "Не известно"),
                    ("MARKED", "Маркирован"),
                    ("UNMARKED", "Без маркировки"),
                    ("DIFFICULT", "Сложное ориентирование"),
                ],
            ),
            ("routeType", "Тип маршрута", ROUTE_TYPES),
        ]
    )
    fields += f'<label>Ходовых дней<input name="durationDays" type="number" min="1" step="1" value="{data["durationDays"] or ""}"></label>'
    fields += f'<label>Дата проверки<input name="reviewedAt" type="date" value="{data["reviewedAt"] or ""}"></label>'
    fields += select_field(
        "terrainKnown",
        "Список рельефа",
        [("NO", "Не проверен"), ("YES", "Проверен")],
        "NO" if data["terrainTypes"] is None else "YES",
    )
    obstacle_field = select_field(
        "obstaclesKnown",
        "Список препятствий",
        [("NO", "Не проверен"), ("YES", "Проверен")],
        "NO" if data["technicalObstacles"] is None else "YES",
    )
    if rules.osm_obstacles_enabled:
        fields += obstacle_field
    fields += f'<label style="grid-column:1/-1">Источник сведений<textarea name="sourceNote" maxlength="1000">{escape(data["sourceNote"])}</textarea></label>'
    body = f"""<section class="page-title"><h1>{escape(route.name)}</h1><a href="/tracks/{route.id}">Карта и параметры</a></section>
<section class="matching-section"><h2>Сведения для подбора</h2>
<form id="requirements-form"><div class="matching-fields">{fields}</div>
<fieldset><legend>Рельеф</legend>{checks("terrainTypes", TERRAINS, data["terrainTypes"] or [])}</fieldset>
{("<fieldset><legend>Препятствия</legend>" + checks("technicalObstacles", OBSTACLES, data["technicalObstacles"] or []) + "</fieldset>") if rules.osm_obstacles_enabled else ""}
<div class="matching-actions"><button type="submit">Сохранить сведения</button><a href="/matching">Подбор маршрутов</a></div>
<p id="requirements-message" role="status"></p></form></section>
{('<section class="matching-section"><h2>Проверка препятствий OSM</h2>' + "".join(obstacle_forms) + "</section>") if rules.osm_obstacles_enabled else ""}{STYLE}
<script>
document.querySelectorAll('.obstacle-review-form').forEach(form=>form.addEventListener('submit',async event=>{{
 event.preventDefault(); const fd=new FormData(form), button=form.querySelector('button'), message=form.querySelector('.review-message');
 button.disabled=true; message.textContent='Сохранение...';
 try {{
  const response=await fetch('/api/v1/routes/{route.id}/obstacle-reviews',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{obstacleId:form.dataset.obstacleId,osmVersion:Number(form.dataset.osmVersion),fingerprint:form.dataset.fingerprint,decision:fd.get('decision'),reviewedAt:fd.get('reviewedAt'),sourceNote:fd.get('sourceNote')}})}});
  if(!response.ok) {{const error=await response.json(); throw new Error(typeof error.detail==='string' ? error.detail : 'Проверьте дату и основание проверки');}}
  location.reload();
 }} catch(error) {{message.textContent=error.message; button.disabled=false;}}
}}));
document.getElementById('requirements-form').addEventListener('submit',async event=>{{
 event.preventDefault(); const form=event.target, fd=new FormData(form), button=form.querySelector('button'), message=document.getElementById('requirements-message');
 const payload={{}}; ['activity','region','routeStatus','access','navigationDifficulty','routeType','sourceNote'].forEach(key=>payload[key]=fd.get(key));
 payload.durationDays=fd.get('durationDays')==='' ? null : Number(fd.get('durationDays')); payload.reviewedAt=fd.get('reviewedAt') || null;
 payload.terrainTypes=fd.get('terrainKnown')==='YES' ? fd.getAll('terrainTypes') : null;
 payload.technicalObstacles={"fd.get('obstaclesKnown')==='YES' ? fd.getAll('technicalObstacles') : null" if rules.osm_obstacles_enabled else encode(data["technicalObstacles"])};
 button.disabled=true; message.textContent='Сохранение...';
 try {{const response=await fetch('/api/v1/routes/{route.id}/matching-requirements',{{method:'PUT',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(payload)}});
  if(!response.ok) throw new Error('Проверьте заполненные поля'); message.textContent='Сведения сохранены';
 }} catch(error) {{message.textContent=error.message;}} finally {{button.disabled=false;}}
}});
</script>"""
    return HTMLResponse(layout("Сведения для подбора", body))
