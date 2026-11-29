# Промпт для агента: фінбот v1 (окремий проєкт)

Скопіюй цей блок у новий чат / новий репозиторій фінансового Telegram-бота.
Джерело перевикористання: існуючий складський бот `car-wheel-bot` (Роман, Windows + інколи macOS).
**Не мерджити в car-wheel-bot** — окремий бот, окремий токен, окреме репо.

---

## Роль і мета

Зроби **окремий** Telegram-бот для особистого + робочого фін обліку (ТЗ v1.0).
Головний сценарій: голос → AI/парсер → підтвердження кнопками → запис.
Не відкривати таблицю вручну для кожної операції.

Повний ТЗ користувача (скорочено):
- 4 рахунки: особисті/робочі × готівка/безготівка
- типи: витрата, дохід, переказ між рахунками
- категорії (особисті / робочі), прив’язка до авто
- підтвердження перед збереженням
- баланс, місячний звіт, виправлення/видалення останньої або за ID
- сховище: **нормальна БД** + опційно дзеркало в Google Sheets
- мови фраз: українська / російська / німецька (як у складі)

---

## Що МОЖНА взяти з `car-wheel-bot`

Шлях на машині розробника (орієнтир):
`C:\Users\Roma\Developer\car-wheel-bot`

### 1. Голос / Whisper (найцінніше)

| Файл / місце | Що взяти |
|---|---|
| `voice_handler.py` | завантаження ogg з Telegram → `ffmpeg` → wav; singleton `openai-whisper`; lock на модель; background `asyncio` щоб не блокувати polling |
| `VOICE.md` | інструкція встановлення на macOS 12 + Python 3.9: **не** `faster-whisper`, а `openai-whisper==20240930`, `numpy<2`, `torch` у вузькому діапазоні, `pip install --no-build-isolation` |
| `requirements.txt` | рядки whisper / torch / numpy / setuptools |
| `config.py` | `WHISPER_MODEL`, `ALLOWED_USER_IDS`, `VOICE_CHAT_IDS` (патерн доступу) |

**Не копіюй сліпо** парсер інтентів складу (`продано`, пошук шин, `set_status`) — він про Tires, не про фінанси. Візьми лише пайплайн ASR + UX підтвердження.

Корисні фрагменти UX зі складу:
- повідомлення «⏳…» під час розпізнавання
- inline `[✅] [❌]` / confirm callback
- обмеження `ALLOWED_USER_IDS`

Числівники UK/RU/DE/EN у `voice_handler.py` (`_ONES`, `_TEENS`, `_TENS`) — **можна адаптувати** для сум («сімдесят євро»), але для v1 надійніше: Whisper → текст → LLM (Gemini/Anthropic уже є в стеку складу).

### 2. Каркас Telegram-бота

| Файл | Що взяти |
|---|---|
| `bot.py` | `python-telegram-bot` v21+: `Application`, `ConversationHandler` (мінімально), `CallbackQueryHandler`, `MessageHandler(VOICE)`, `_is_allowed`, concurrent_updates |
| `config.py` | `.env` через `python-dotenv`, список user id |
| `.env.example` | шаблон секретів (новий `TELEGRAM_BOT_TOKEN` для фінбота!) |

### 3. Google Sheets (як дзеркало, не як primary DB)

| Файл | Що взяти |
|---|---|
| `sheets.py` | gspread + service account; `_append_row_no_autodetect` з **охороною рядка 1** і `SHEET_FIRST_DATA_ROW=3` (у складі був баг: лот у перший рядок) |
| `config.py` | `GOOGLE_SHEETS_ID`, `GOOGLE_CREDENTIALS_FILE`, `SHEET_HEADER_ROW`, `SHEET_FIRST_DATA_ROW` |
| `apps_script/Helper.gs` + `Main.gs` | ідеї меню, `canonStatus` / підписи UK — за аналогією для типів операцій; **не** копіювати логіку Tires↔Диски |

Вже є зародок аркуша `Бухгалтерія` (`add_expense`, колонки Date/Type/Item_ID/Amount/Note/Status) — **занадто вузький** (anzeige/boost). Для фінбота спроєктуй **нову** таблицю операцій (див. схему нижче), старий `add_expense` лише як референс формату дати/append.

### 4. AI-стек (для розбору вільної мови)

| Файл | Що взяти |
|---|---|
| `vision.py` / `valuation.py` | патерн виклику Gemini (`google-generativeai`) і/або Anthropic: JSON schema у відповіді, без markdown |
| `.env` ключі | `GEMINI_API_KEY` / anthropic — ті самі ключі можна шарити між ботами |

Використай LLM щоб з транскрипту дістати:
`type` (expense|income|transfer), `amount`, `currency` (EUR), `category`, `car`, `account` / `from_account`+`to_account`, `note`, `confidence`.

Regex-only недостатньо для ТЗ («сьогодні заправив Туарег…»).

### 5. Інше дрібне

- `format_sheet_date()` / DD.MM.YYYY зі `sheets.py`
- стиль логування, `@auth` / `_is_allowed`
- ігнорувати: Cloudinary, Photos, пости KA, наліпки, Opera extension, Apps Script архіву шин

---

## Що НЕ брати / не змішувати

- Парсери голосу під склад (`intent sold`, пошук розміру шин)
- `set_status`, Tires/Диски sync, Photo_Folder, Cloudinary
- Один `TELEGRAM_BOT_TOKEN` на обидва боти — **окремий бот у BotFather**
- Писати фін-операції в аркуш Tires або стару «Бухгалтерія» без нової схеми

---

## Цільова архітектура v1 (рекомендація)

```
finance-bot/
  bot.py              # handlers, меню балансу/звіту
  voice_pipeline.py   # download → whisper → text (з car-wheel)
  nlp_finance.py      # LLM → FinanceOp dataclass
  db.py               # SQLite або Postgres (source of truth)
  sheets_mirror.py    # опційний append у Sheets (патерн зі складу)
  config.py
  requirements.txt
  PROMPT_TZ.md        # повне ТЗ користувача
```

### Рахунки (фіксовані id)

1. `personal_cash` — особисті готівка  
2. `personal_bank` — особисті безготівка  
3. `work_cash` — робочі готівка  
4. `work_bank` — робочі безготівка  

### Операція (БД)

`id`, `created_at`, `type`, `amount_eur`, `category`, `car` (nullable),  
`account` (для expense/income), `from_account`, `to_account` (для transfer),  
`note`, `raw_transcript`, `status` (confirmed|void)

Переказ = дві ноги в балансі або один рядок type=transfer (баланс рахунків перераховувати з журналу).

### UX підтвердження (як у ТЗ)

```
🔴 Витрата — 70 €
⛽ Топливо · 🚙 Touareg · 👤 Особисті · 💵 Готівка
[✅ Записати] [✏️ Змінити] [❌ Скасувати]
```

Мінімум меню; баланс / місяць / «видали останню» — команди або короткі голоси.

---

## Порядок реалізації

1. Нове репо + токен + `ALLOWED_USER_IDS`  
2. Скопіювати/адаптувати Whisper-пайплайн з `voice_handler.py` + нотатки з `VOICE.md`  
3. LLM-парсер фінансів + confirm keyboard  
4. SQLite журнал + функції балансу / місяць  
5. Дзеркало в Google Sheets (окремий spreadsheet, first_data_row≥3)  
6. edit/delete last + by id  
7. (Пізніше) міст зі складом: продаж лота → підказка доходу у фінботі  

---

## Контекст власника

- Ім’я: Роман, software engineer, любить працювати прямо в коді.  
- Мова відповідей агента: українська, коротко.  
- Не комітити без явного прохання.  
- Не чіпати рядок 1 таблиць Sheets (у складі вже горіли).  

---

## Перше повідомлення агенту після створення репо

«Створи каркас finance-bot за `FINANCE_BOT_SEED_PROMPT.md` зі складу car-wheel-bot: витягни лише Whisper + PTB + gspread-патерн з охороною рядка 1. Primary storage — SQLite. Реалізуй голос → LLM JSON → confirm → запис витрати/доходу/переказу та команду балансу.»
