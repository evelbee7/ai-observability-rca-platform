# План виконання (Development Plan)

> Детальний робочий план до `README.md`. Кожен етап: ціль → задачі → критерії виходу.
> Припущення: парт-тайм ~10–15 год/тиждень. Оцінки кожного етапу включають буфер на rabbit holes.
> Правило: не переходимо до наступного етапу, поки не виконані критерії виходу поточного.

---

## Репозиторій (структура з першого дня)

```text
rca-platform/
├── docker/
│   ├── docker-compose.yml        # dev-оточення: clickhouse, redpanda (етап 3), otel-collector, ollama
│   └── otel-collector.yaml       # конфіг колектора
├── db/
│   └── migrations/               # DDL ClickHouse: 001_logs.sql, 002_metrics.sql, ...
├── services/
│   ├── generators/               # order, payment, inventory, auth — генератори телеметрії
│   ├── ingestion/                # воркери: logs / metrics / traces
│   ├── anomaly-detector/
│   ├── rca-engine/               # ЯДРО: контекст, промпти, LLM, structured output
│   ├── chaos-orchestrator/       # ін'єкція відмов для benchmark і демо
│   └── api/                      # FastAPI backend
├── benchmark/
│   ├── scenarios/                # YAML-сценарії з ground truth
│   └── runner/                   # прогін, оцінка, звіт accuracy
├── frontend/                     # React + Vite + TS
└── docs/                         # демо-скрипт, ADR-нотатки рішень
```

Спільний Python-пакет `common/` (клієнти ClickHouse/LLM, схеми pydantic) — щоб не дублювати код між сервісами.

---

## Етап 0 — Вертикальний зріз (1–2 тижні)

**Мета:** довести весь ланцюжок `Generator → OTel Collector → ClickHouse → RCA-скрипт → консоль` на мінімальному пайплайні. Без Redpanda, без мікросервісної розбивки, без фронтенду.

### Задачі

- [ ] **0.1. Оточення (Windows):** WSL2 + Docker Desktop; всередині WSL — Python 3.12, uv (або poetry), git. Перевірити, що `docker compose` і мережа між контейнерами працюють.
- [ ] **0.2. Скелет репо + docker-compose:** контейнери `clickhouse` (з persist-волюмом) і `otel-collector` (contrib-образ). Healthchecks.
- [ ] **0.3. Схема ClickHouse (`db/migrations/`):**

  ```sql
  -- 001_logs.sql
  CREATE TABLE logs (
      timestamp    DateTime64(3),
      service      LowCardinality(String),
      severity     Enum8('DEBUG'=1,'INFO'=2,'WARN'=3,'ERROR'=4),
      trace_id     String,
      span_id      String,
      body         String,
      attributes   Map(String, String)
  ) PARTITION BY toYYYYMMDD(timestamp)
    ORDER BY (service, severity, timestamp)
    TTL timestamp + INTERVAL 30 DAY;

  -- 002_metrics.sql
  CREATE TABLE metrics (
      timestamp   DateTime64(3),
      service     LowCardinality(String),
      metric_name LowCardinality(String),
      value       Float64,
      labels      Map(String, String)
  ) PARTITION BY toYYYYMMDD(timestamp)
    ORDER BY (service, metric_name, timestamp);

  -- 003_spans.sql
  CREATE TABLE spans (
      timestamp      DateTime64(3),
      trace_id       String,
      span_id        String,
      parent_span_id String,
      service        LowCardinality(String),
      span_name      LowCardinality(String),
      duration_ms    Float64,
      status_code    Enum8('UNSET'=0,'OK'=1,'ERROR'=2)
  ) PARTITION BY toYYYYMMDD(timestamp)
    ORDER BY (service, timestamp);
  ```

  Плюс MV `mv_errors_per_service` (кількість ERROR по хвилинах). Ознайомитись зі схемами SigNoz перед фіналізацією — запозичити перевірене, не копіювати всліпу.
- [ ] **0.4. Генератор-сервіс v0 (один):** FastAPI-застосунок з 2–3 endpoints (наприклад, `/checkout` викликає "payment" через HTTP). OTel SDK: structured JSON-логи, метрики (latency histogram, error counter, memory), трейси через AutoInstrumentation. Режими відмов керуються env: `FAILURE_MODE=none|errors|slow|leak`, `ERROR_RATE=0.3`.
- [ ] **0.5. OTel Collector:** OTLP receiver → batch processor → **clickhouse exporter** (logs/metrics/traces у відповідні таблиці). Перевірити мапінг полів — тут найімовірніше місце для першого rabbit hole.
- [ ] **0.6. LLM-провайдер за абстракцією:** `common/llm.py` — OpenAI-сумісний клієнт, `LLM_BASE_URL` з env (Ollama за замовчуванням). Встановити Ollama у WSL, витягнути `qwen2.5:7b-instruct` (fallback `:14b`, якщо VRAM дозволяє).
- [ ] **0.7. RCA-скрипт v0 (`scripts/rca_cli.py`):** за останні 10 хв — топ ERROR-логів + хвилинні метрики + 5 найдовших трейсів → простий промпт → відповідь LLM у консоль.
- [ ] **0.8. Smoke-тест вручну:** `FAILURE_MODE=errors` → у ClickHouse видно логи/метрики/спани → скрипт називає проблемний сервіс і правдоподібну причину.

### Критерії виходу
- `docker compose up` піднімає систему однією командою; телеметрія трьох типів видно в ClickHouse.
- Скрипт з `FAILURE_MODE=errors` повертає висновок, де вказано правильний сервіс.
- Зафіксовано перші метрики: латентність LLM-виклику, розмір контексту в токенах.

---

## Етап 1 — RCA-ядро (2–3 тижні)

**Мета:** з "сирого дампу в LLM" перейти до куйрованого, evidence-based аналізу з structured output. Це серце проєкту — тут витрачаємо найбільше уваги.

### Задачі

- [ ] **1.1. Drain3 кластеризація:** на цьому етапі — на льоту при збірці контексту (fit на вікні логів): рядки → шаблони з параметрами. Порахувати і зафіксувати стиснення (напр., "50k рядків → 210 шаблонів").
- [ ] **1.2. Збірник контексту (`rca_engine/context.py`):** блоки з пріоритетами під бюджет токенів (почати з ~6–8k):
  1. аномальні метрики (хвилинні агрегати, відхилення);
  2. топ-K ERROR-шаблонів (шаблон + count + 1 приклад);
  3. найдовші/помилкові трейси проблемного сервіса (span-breakdown);
  4. події змін (deployment/config — поки мок-таблиця `events`).
  Budget manager: обрізає від хвоста пріоритетів.
- [ ] **1.3. Схема інциденту (pydantic):** `Incident {detected_at, service, root_cause, cause_category, propagation_chain[], evidence[{type, ref, excerpt}], confidence, suggested_action}`. Валідація відповіді LLM + 1 retry з повідомленням про помилку схеми.
- [ ] **1.4. Промпти (`rca_engine/prompts.py`):** system prompt (роль SRE, вимога "кожен висновок — з evidence", вивід строго JSON); 2–3 few-shot міні-кейси: timeout-ланцюжок, memory leak, поганий деплой. Промпти — у файлах/шаблонах, версовані, щоб A/B-порівнювати в benchmark.
- [ ] **1.5. Небезпека галюцинацій:** усі числа в інциденті (error rates, латентності) заповнюються **кодом з ClickHouse**, LLM дає тільки текст/категорії/ланцюжок — схему проєктуємо так, щоб LLM не генерував числові значення.
- [ ] **1.6. Логи аналізу:** таблиця `rca_runs` (prompt version, контекст розмір, латентність, сирова відповідь) — база для порівняння ітерацій.

### Критерії виходу
- Інцидент-JSON валідується, 3 ручні сценарії відмов (errors / slow / leak) → правильний root cause з evidence.
- Контекст типовного вікна вписується в бюджет; стиснення Drain3 зафіксоване числом.

---

## Етап 2 — Fault Injection Benchmark (2 тижні)

**Мета:** чесна метрика accuracy. З цього моменту будь-яка зміна промпту/контексту перевіряється прогоном, а не "на око".

### Задачі

- [ ] **2.1. Chaos-orchestrator (сервіс):** HTTP API `POST /scenarios/{name}/start|stop`. Реалізації ін'єкцій: `errors` (toggle генератора), `slow` (штучна латентність), `cpu` (навантаження в контейнері), `leak` (алокації), `netlat`/`nettimeout` (toxiproxy-проксі між сервісами).
- [ ] **2.2. Формат сценарію (`benchmark/scenarios/*.yaml`):**

  ```yaml
  name: payment_netlat_cascade
  injection: {type: netlat, target: payment, latency_ms: 800, duration: 10m}
  expected:
    root_service: payment
    cause_category: network_latency
    propagation: [order → payment, order timeouts]
  detection_window: 15m
  ```
- [ ] **2.2a. Мінімум 5 сценаріїв** з розділу 6 README (CPU, memory leak, netlat, поганий деплой, cascading).
- [ ] **2.3. Runner (`benchmark/runner/`):** стартує сценарій → чекає детекції RCA → звіряє з ground truth: (а) root service — точний збіг; (б) cause_category — збіг; (в) propagation — перегляд за чек-листом (спочатку ручний протокол, пізніше можна LLM-as-judge з суворим промптом).
- [ ] **2.4. Звіт:** markdown-таблиця "сценарій → pass/fail → що LLM назвала"; зведена accuracy. Історія прогонів зберігається (`benchmark/runs/`).
- [ ] **2.5. Ітерація:** прогін → аналіз фейлів → правка промпту/контексту → повторний прогон. Зафіксувати baseline-число.

### Критерії виходу
- `make benchmark` запускає всі сценарії однією командою і пише accuracy.
- Baseline зафіксовано (навіть якщо поки ~60% — це чесна стартова точка).

---

## Етап 3 — Масштабування пайплайну (3 тижні)

**Мета:** з "скрипта наcron" — до потокової системи: Redpanda, ingestion workers, детектор аномалій як тригер.

### Задачі

- [ ] **3.1. Redpanda** у compose; OTel Collector → kafka exporter, топіки `otel_logs` / `otel_metrics` / `otel_traces`.
- [ ] **3.2. Ingestion workers:** споживач OTLP-записів → batch-insert у ClickHouse (async_insert). Logs-воркер переносить Drain3 на ingestion-час (persist стан шаблонів), зберігає `template_id` в `logs`. Ідемпотентність за (timestamp, service, trace_id, span_id) — щоб рести не дублювали.
- [ ] **3.3. Генератори ×3–4:** `order → payment → inventory` (+ `auth`), реалістичні залежності; кожен з failure-режимами. Сценарії cascading налаштовані на ці ланцюжки.
- [ ] **3.4. Anomaly Detector:** хвилинний job: z-score (пороги калібруємо на "тихих" даних) + EWMA по latency/error_rate/memory кожного сервіса → аномалія → виклик RCA Engine (in-process або через чергу) → інцидент у БД. debounce: не запускати повторний RCA для того ж сервіса, поки триває інцидент.
- [ ] **3.5. Стійкість:** пауза Redpanda/CH під навантаженням → відновлення без втрат; DLQ для кривих записів; лінти на backlog lag.

### Критерії виходу
- Benchmark з етапу 2 проходить на новому пайплайні з accuracy не гіршою за baseline.
- Вбивство ingestion-воркера mid-flight не втрачає дані після рестарту.

---

## Етап 4 — Backend API (2 тижні)

- [ ] FastAPI + SQLAlchemy/pydantic-settings; CORS для фронтенду.
- [ ] Ендпоінти: `GET /incidents`, `GET /incidents/{id}` (з evidence), `GET /services`, `GET /services/{name}/metrics?from&to`, `POST /chat` (сторінковий/потоковий), `POST /scenarios/{name}/start|stop` (проксі до chaos — для кнопки демо).
- [ ] Шар запитів до ClickHouse: параметризовані, з таймаутами; кеш хвилинних агрегатів (in-memory TTL — достатньо).
- [ ] Чат: пошук близького інциденту за часом/сервісом → відповідь з нього; інакше — ad-hoc збірка контексту + LLM (ліміт частоти викликів).
- [ ] OpenAPI-схема — фронтенду одразу контракт.

**Вихід:** фронтенд-команда (тобто ви ж через тиждень) може працювати лише по OpenAPI.

---

## Етап 5 — Фронтенд (3 тижні)

- [ ] React + Vite + TS, Plotly, Cytoscape.js. Без UI-фреймворку на старті (MUI/antd — за смаком).
- [ ] **Екран інциденту (головний):** root cause, confidence, propagation-таймлайн, evidence-картки (лог-шаблон / спан / метрика з міні-графіком), suggested action. Цей екран — 50% цінності фронтенду.
- [ ] Список інцидентів (фільтри за сервісом/часом/статусом).
- [ ] Service Map: вузли-сервіси, ребра зі spans; колір за error rate (ранжування кодом).
- [ ] Чат-панель.
- [ ] **Кнопка "Inject failure"** (виклик chaos через API) — для самодемо.

**Вихід:** повний демо-сценарій проходить з браузера без консолі.

---

## Етап 6 — K8s + упаковка (2 тижні)

- [ ] Multi-stage Dockerfiles усіх сервісів (slim, non-root).
- [ ] k3d-кластер; маніфести або простий Helm-чарт (deployment + service на кожен компонент; OTel Collector як Deployment). Redpanda single-node для демо.
- [ ] `docker compose up` залишається швидким шляхом для тих, хто хоче запустити проєкт (рекрутера) — README quickstart обох варіантів.
- [ ] GitHub Actions: лінт + тести + (опційно) скорочений benchmark-прогін на PR.
- [ ] README: архітектурна схема, gif/відео демо, інструкція "5 хвилин до запуску".

---

## Етап 7 — Бонуси (2–3 тижні, за залишком сил)

- [ ] Postmortem Generator: з інциденту → Markdown (таймлайн, evidence, дії) — Template з Google SRE.
- [ ] Сповіщення Slack/Telegram webhook при створенні інциденту.
- [ ] Remediation proposal: LLM генерує diff ConfigMap / `kubectl patch` команду; UI-кнопка "Approve" лише копіює команду (human-in-the-loop, нічого не застосовує сама).
- [ ] (опційно) Прогнозування: лінійна екстраполяція тренду пам'яті → попередження "закінчиться через X хв".

---

## Ризики та запобіжники

| Ризик | Запобіжник |
|-------|-----------|
| OTel↔ClickHouse мапінг полів (етап 0) | Перша ж задача 0.5 — окремий день на неї; fallback: власний writer у воркері |
| LLM не тримає JSON-схему | Retry з feedback, температура 0, коротша схема; benchmark ловить |
| Benchmark "натягнутий" (LLM вгадує шаблон сценарію) | Ротувати параметри ін'єкцій (сервіс, інтенсивність), мінімум 2 варіанти на сценарій |
| Rabbit hole в K8s на етапі 6 | Строго після робочого MVP; compose-шлях завжди живий |
| 7B не дотягує якість RCA | Абстракція LLM дозволяє підключити 14B/32B/хмару для порівняння в benchmark — і це теж результат |

## Кольорові цілі (якщо час стискається)

- **Мінімум (етапи 0–2):** работаючий RCA + benchmark = уже сильне портфоліо-ядро.
- **Ціль (0–5):** повний продукт з UI і демо.
- **Максимум (0–7):** K8s + бонуси.
