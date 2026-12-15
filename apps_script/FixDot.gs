// =============================================================================
//  FixDot.gs — відновлює нуль на початку DOT у аркуші Tires (колонка H).
//
//  Проблема: «0320» у таблиці стало числом 320, нуль загубився.
//  320 завжди означає тиждень 03 (бо тиждень у DOT два символи), тож
//  відновлення однозначне: 320 → 0320.
//
//  Порядок роботи:
//    1. dotFixDryRun()  — нічого не змінює, показує що буде виправлено.
//    2. dotFixApply()   — робить бекап колонки в новий аркуш і виправляє.
//
//  Запускати можна з редактора Apps Script. Вікон (getUi) не використовуємо:
//  з редактора вони недоступні. Повідомлення йдуть у журнал і у toast таблиці.
//
//  Диски DOT не мають, тож працюємо лише з Tires.
// =============================================================================

var DOTFIX_SHEET = "Tires";
var DOTFIX_COL = 8;        // H — DOT
var DOTFIX_FIRST_ROW = 3;  // 1 — службовий, 2 — заголовки, дані з 3-го

function dotFixNotify_(msg) {
  Logger.log(msg);
  try {
    SpreadsheetApp.getActiveSpreadsheet().toast(msg, "DOT", 15);
  } catch (e) {
    // немає активної таблиці (запуск без прив'язки) — лишається журнал
  }
}

function dotFixScan_() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = ss.getSheetByName(DOTFIX_SHEET);
  if (!sheet) throw new Error('Лист "' + DOTFIX_SHEET + '" не знайдено');

  var last = sheet.getLastRow();
  var changes = [];
  var problems = [];
  if (last < DOTFIX_FIRST_ROW) return { sheet: sheet, changes: changes, problems: problems };

  var values = sheet.getRange(DOTFIX_FIRST_ROW, DOTFIX_COL, last - DOTFIX_FIRST_ROW + 1, 1).getValues();
  var currentYear = new Date().getFullYear();

  for (var i = 0; i < values.length; i++) {
    var row = DOTFIX_FIRST_ROW + i;
    var raw = values[i][0];
    if (raw === "" || raw === null) continue;

    var s = String(raw).trim();
    if (!/^\d+$/.test(s)) {
      problems.push("рядок " + row + ": «" + s + "» — не цифри, перевір вручну");
      continue;
    }
    if (s.length === 4) continue;              // вже правильно
    if (s.length !== 3) {
      problems.push("рядок " + row + ": «" + s + "» (" + s.length + " цифр) — перевір вручну");
      continue;
    }

    var fixed = "0" + s;
    var week = parseInt(fixed.substr(0, 2), 10);
    var year = 2000 + parseInt(fixed.substr(2, 2), 10);
    if (week < 1 || week > 53 || year > currentYear) {
      problems.push("рядок " + row + ": «" + fixed + "» — тиждень або рік некоректні, не змінено");
      continue;
    }
    changes.push({ row: row, from: s, to: fixed });
  }
  return { sheet: sheet, changes: changes, problems: problems };
}

function dotFixDryRun() {
  var r = dotFixScan_();
  r.changes.forEach(function (c) {
    Logger.log("рядок " + c.row + ": " + c.from + " → " + c.to);
  });
  r.problems.forEach(function (p) { Logger.log(p); });

  dotFixNotify_(
    "DRY-RUN. Буде виправлено: " + r.changes.length +
    ". Перевірити вручну: " + r.problems.length +
    ". Деталі: Перегляд → Журнал. Якщо все добре, запустіть dotFixApply()."
  );
}

// Запускати тільки після dotFixDryRun() і перевірки списку.
function dotFixApply() {
  var r = dotFixScan_();

  if (!r.changes.length) {
    dotFixNotify_("Нічого виправляти.");
    return;
  }

  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var stamp = Utilities.formatDate(new Date(), "Europe/Berlin", "yyyyMMdd_HHmm");
  var backup = ss.insertSheet("DOT_backup_" + stamp);
  var original = r.sheet.getRange(DOTFIX_FIRST_ROW, DOTFIX_COL, r.sheet.getLastRow() - DOTFIX_FIRST_ROW + 1, 1)
    .getValues();
  backup.getRange(1, 1, 1, 2).setValues([["Рядок", "DOT (до змін)"]]);
  backup.getRange(2, 1, original.length, 2).setNumberFormat("@").setValues(
    original.map(function (v, i) { return [DOTFIX_FIRST_ROW + i, String(v[0])]; })
  );

  // Спочатку текстовий формат, інакше Sheets знову перетворить на число
  var lastRow = r.sheet.getMaxRows();
  r.sheet.getRange(DOTFIX_FIRST_ROW, DOTFIX_COL, lastRow - DOTFIX_FIRST_ROW + 1, 1).setNumberFormat("@");

  r.changes.forEach(function (c) {
    r.sheet.getRange(c.row, DOTFIX_COL).setValue(c.to);
  });

  var msg = "Виправлено: " + r.changes.length + ". Бекап: " + backup.getName();
  if (r.problems.length) msg += ". Перевірити вручну: " + r.problems.length + " (див. Журнал)";
  r.problems.forEach(function (p) { Logger.log(p); });
  dotFixNotify_(msg);
}
