// =============================================================================
//  StockDays.gs — дві колонки в аркуші Tires:
//    V — «Дата приходу» (вводите самі, скрипт тільки задає формат дати)
//    W — «Днів без продажу» (формула: сьогодні − дата приходу)
//
//  Запуск: setupStockDays() один раз з редактора Apps Script.
//  Повторний запуск безпечний: значення в V не змінює, лише перевизначає W.
//
//  Правило W: порожньо, якщо лот проданий (статус або дата продажу в S)
//  або немає ID. Якщо дати приходу немає, пишемо «дата?».
// =============================================================================

var STOCKDAYS_SHEET = "Tires";
var STOCKDAYS_HEADER_ROW = 2;
var STOCKDAYS_FIRST_ROW = 3;
var STOCKDAYS_COL_ARRIVAL = 22; // V
var STOCKDAYS_COL_DAYS = 23;    // W

function setupStockDays() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = ss.getSheetByName(STOCKDAYS_SHEET);
  if (!sheet) throw new Error('Лист "' + STOCKDAYS_SHEET + '" не знайдено');

  var lastRow = Math.max(sheet.getLastRow(), STOCKDAYS_FIRST_ROW);
  var rows = lastRow - STOCKDAYS_FIRST_ROW + 1;

  sheet.getRange(STOCKDAYS_HEADER_ROW, STOCKDAYS_COL_ARRIVAL).setValue("Дата приходу");
  sheet.getRange(STOCKDAYS_HEADER_ROW, STOCKDAYS_COL_DAYS).setValue("Днів без продажу");

  // Формат дати для V; самі значення не чіпаємо
  sheet.getRange(STOCKDAYS_FIRST_ROW, STOCKDAYS_COL_ARRIVAL, rows, 1).setNumberFormat("dd.MM.yyyy");

  var formulas = [];
  for (var r = STOCKDAYS_FIRST_ROW; r <= lastRow; r++) {
    formulas.push([
      '=IF(OR($C' + r + '="",$S' + r + '<>"",REGEXMATCH(LOWER($B' + r + '),"прода|sold|verkauf")),"",' +
      'IF($V' + r + '="","дата?",TODAY()-$V' + r + '))'
    ]);
  }
  sheet.getRange(STOCKDAYS_FIRST_ROW, STOCKDAYS_COL_DAYS, rows, 1)
    .setFormulas(formulas)
    .setNumberFormat("0");

  Logger.log("Готово: колонки V і W, рядків з формулою: " + rows);
  ss.toast("Колонки «Дата приходу» і «Днів без продажу» готові.", "Склад", 10);
}
