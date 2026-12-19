# Tech Context

## Current State

Репозиторий находится на стадии инициализации backend. Есть паспорт проекта в Excel, на основе которого сформирован этот банк памяти. Для первого backend-прототипа выбран стек Python + FastAPI + Pydantic + SQLAlchemy.

## Technology Stack

Зафиксированный backend-стек MVP:

- Language: Python 3.9+.
- GPX: gpxpy>=1.6,<2 (установлен 1.6.2 в .venv-modern), предварительная XML-проверка defusedxml.
- API framework: FastAPI.
- Data validation and schemas: Pydantic v2.
- Settings: pydantic-settings.
- ORM: SQLAlchemy 2.x.
- Migrations: Alembic.
- Initial local database: SQLite for fast development.
- Target production database: PostgreSQL.
- ASGI server: Uvicorn.
- Route Processing: defusedxml, GeographicLib, httpx, python-multipart; настройки с префиксом `RP_`.
- OSM: Overpass, Valhalla pedestrian trace_attributes, Shapely, pyproj, polyline, NumPy; настройки `OSM_`. SQLite versioned JSON snapshots и persistent cache. Для внешней Valhalla используется `.venv-modern` Python 3.12/OpenSSL; старый macOS Python/LibreSSL несовместим с TLS сервера.
- Matching: matching/rules.json (Pydantic validation + SHA-256 + package data), чистое ядро без сетевых вызовов; отдельные SQLAlchemy options/requirements, API batch до 100, UI /matching. Версии capability/options/DEM/OSM входят в provenance результата.
- Локальная `.venv` установлена через `pip install -e '.[dev]'`; тесты pytest, lint Ruff. Запуск: `.venv/bin/uvicorn v_pohod.main:app --host 127.0.0.1 --port 8000`.

Потенциальный frontend-стек остается открытым:

- Frontend: TypeScript, React/Next.js.
- Styling/UI: Tailwind CSS или готовая компонентная библиотека с аккуратной кастомизацией.

Интеграции и доменные технологии:

- Geo data: GPX parsing, SRTM/elevation data, OpenStreetMap-based data where appropriate.
- Maps: Yandex Maps API или 2GIS для российского контекста; альтернативы - Mapbox/Google Maps при необходимости.
- Weather: Yandex Weather или Open-Meteo.
- AI explanation: OpenAI-compatible API или другой LLM provider, с шаблонным fallback.
- Auth: email/password, magic link или OAuth на более позднем этапе.

## Technology Decisions From Project Passport

- Matching Engine: rule-based + weighted scoring, а не ML-рекомендательная модель на старте.
- Backend implementation: Python + FastAPI.
- Contracts and validation: Pydantic schemas.
- Persistence layer: SQLAlchemy ORM, with PostgreSQL as target database.
- Route Processing: собственная обработка GPX и расчетов, а не тяжелые GIS-системы.
- Risk Engine: rule-based анализ, а не ML-модель риска.
- Explanation Service: LLM + fallback.
- Maps: предпочтительно российские картографические сервисы из-за стабильности и доступности для РФ.
- Elevation: локальные SRTM-данные предпочтительнее постоянной зависимости от API высот.
- По ТЗ KML MVP использует OpenTopoData/srtm90m; локальный версионированный DEM остаётся следующим улучшением. Интерфейс провайдера позволяет подмену.
- Monetization: freemium, подписка, пакеты лимитов и партнерские ссылки.
- Support: Telegram + форма как простой MVP-канал.

## Development Constraints

- На старте важнее быстро проверить ценность продукта, чем строить сложную ML-инфраструктуру.
- Нужно избегать непрозрачных рекомендаций по безопасности.
- Необходимо отделять расчетную логику от генерации текстовых объяснений.
- Нужен управляемый набор тестовых маршрутов с проверенными параметрами.
- Ключевые пользовательские метрики должны быть заложены в продукт с первых прототипов.

## Data Needs

- GPX-треки маршрутов.
- Регион, длительность, сезонность, сложность, формат тура.
- Дневная структура маршрута.
- Набор/сброс высоты и дистанция по дням.
- Уровень автономности, удаленность, погодные факторы.
- Описания маршрутов и требования к подготовке.
- Пользовательские профили и результаты тестовых оценок.

## Quality Targets

- Основные пользовательские экраны: целевая загрузка до 2-3 секунд.
- Понятность оценки сложности: не менее 70-85% пользователей корректно интерпретируют результат на тестах.
- Понятность персональной рекомендации: не менее 70% пользователей понимают статус "подходит / рискованно / не подходит".
- Корректность обработки маршрута: целевой уровень не менее 95% для расчетов на тестовом наборе.
- Доверие к объяснению: целевой уровень не менее 55-70% на ранних тестах.
