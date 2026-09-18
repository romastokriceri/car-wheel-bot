# Голосовий склад — як увімкнути

Бот слухає голосові (і кружечки) у **приваті** та в групі, транскрибує **локально Whisper** і:

1. **Пошук** — одразу відповідь як кнопка «Пошук» (без запису в таблицю).
2. **Продано / статус** — показує розбір і пише в таблицю **лише після кнопки «Записати»**.

## Локальна перевірка в особистому чаті

1. У `.env` твій Telegram user id у `ALLOWED_USER_IDS=...` (число з `@userinfobot`).
2. Запусти бота локально: `python bot.py` (або як зазвичай з `.venv`).
3. Відкрий бота в Telegram **особистим повідомленням** (не група) і надішли голосове.
4. У логах шукай: `Whisper lang=... text=...` — це сирий розпізнаний текст.

Група `VOICE_CHAT_IDS` **не потрібна** для привату — достатньо `ALLOWED_USER_IDS`.  
Потрібні: `ffmpeg`, `openai-whisper` (не faster-whisper), модель Whisper (перший раз скачається).

Швидкий тест **без мікрофона** (парсер):

```bash
python -c "from voice_handler import parse_voice_command, build_search_query as b; print(b('пошук 195 на 60 на ер17 з дисками')); print(parse_voice_command('восемьдесят продано семьдесят евро Маркус'))"
```

## Що сказати в ГС

### Пошук (як модуль `/find`)

Тригер 4 мовами: **пошук / поиск / suchen / search** (+ шукай, найди, finde…).

Типові фрази (суржик ок):

- «пошук 195 на 60 на ер17»
- «поиск 225 на 45 на r17 felgen»
- «suchen 205/55 R16 Winter»
- «search 195/60 R17 диски»

Російською команди, німецькі терміни (`Felgen`, `Winterreifen`, `R17`) — нормально в одній фразі.  
Сезон (зима/літо/Winter/Sommer) — рідше, теж підхоплюється.  
Відповідь **така сама**, як у кнопки «Пошук».

### Продано

- «вісімдесят продано сімдесят євро Маркусу»
- «восемьдесят продано семьдесят евро Маркусу»
- «achtzig verkauft siebzig euro Markus»

Після «Записати»: статус `verkauft`, клієнт, коментар з транскриптом, дата продажу.  
Якщо ціна **інша**, ніж у таблиці — **Preis оновлюється**; якщо збігається — лишається.

Також: сірий / grau, назад на склад.

Whisper: `WHISPER_LANGUAGE` порожньо = авто (uk/ru/de/en).

## Telegram (група, опційно)

1. BotFather → **Group Privacy → Turn off**
2. Бот адмін у групі
3. `VOICE_CHAT_IDS=-100...` у `.env`

## Програми

macOS 12 + Python 3.9 (без faster-whisper / ctranslate2):

```bash
brew install ffmpeg
python3 -m pip install --upgrade "pip<25" setuptools wheel
pip install "torch>=1.13.1,<2.3"
pip install "openai-whisper==20231117"
# або все з requirements:
pip install -r requirements.txt
```

У `.env`: `WHISPER_MODEL=small` (або `base` — легше на старому Mac), `WHISPER_DEVICE=cpu`.

Перший ГС скачає модель (~500 MB для small).

## Запис у таблицю (лише після «Записати»)

- Status, Preis (якщо відрізняється), Client, Comment (хто + транскрипт)
- Verkaufsdatum — сьогодні, якщо продано

Автозапису без кнопки немає навмисно.
