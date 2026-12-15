# car-wheel-bot на macOS

Команди для Терміналу. Файли однакові для Windows і macOS, змінюються тільки команди.

## 1. Python

```
python3 --version
pip3 install rapidfuzz python-dotenv
```

Якщо `python3` немає, встановіть його через `brew install python` або з python.org.

## 2. База сумісності

Папка `WheelAds` має лежати поруч з `car-wheel-bot` (спільна батьківська папка). Скрипт пише JSON туди.

```
cd ~/Developer/car-wheel-bot
python3 export_wheel_db.py
```

## 3. Тести валідації

```
cd ~/Developer/car-wheel-bot
python3 test_ka.py
```

Очікуємо: `Усі тести пройшли: 12`.

## 4. Деплой сайту

Одноразово:
```
cd ~/Developer/WheelAds
chmod +x deploy.command
```

Далі двічі клацніть `deploy.command` у Finder або запустіть `./deploy.command`.

Git на Mac має бути авторизований у GitHub (наприклад, через `gh auth login`). Без цього пуш не пройде.

## 5. Розширення Chrome

1. Відкрийте `chrome://extensions`.
2. Увімкніть «Режим розробника».
3. «Завантажити розпаковане» → виберіть папку `car-wheel-bot/ka_extension`.

Після змін у розширенні натисніть «Оновити» на його картці.

## 6. Apps Script

`apps_script/*.gs` однакові для будь-якої ОС. Вставляйте в редактор Apps Script у браузері через Розширення → Apps Script.
