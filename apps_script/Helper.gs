// =============================================================================
//  Helper.gs — спільні утиліти (статуси, дати, ціни, архів, Markt підсвітка)
// =============================================================================

function canonStatus(raw) {
  var s = String(raw || "").trim().toLowerCase();
  // Порожній = «нульовий» статус (до викладки) — НЕ lager / НЕ «Доступно»
  if (!s) return "";
  // «сіре/сірий/grau/gray/резерв» — також часткові збіги (dropdown інколи дає зайві пробіли/форми)
  if (["verkauft", "продано", "sold", "продан"].indexOf(s) !== -1 || s.indexOf("прода") === 0) return "verkauft";
  if (
    ["grau", "сірий", "сіре", "сірі", "серый", "серое", "серые", "gray", "grey", "резерв", "в резерві"].indexOf(s) !== -1 ||
    /с[іі]р|сер[ыи]|grau|gr[ae]y|резерв/.test(s)
  ) return "grau";
  if (["pending", "в очікуванні", "в очiкуваннi", "warten"].indexOf(s) !== -1) return "pending";
  if (["lager", "доступно", "available", "verfügbar", "verfuegbar"].indexOf(s) !== -1) return "lager";
  return s;
}

function isSoldStatus(raw)     { return canonStatus(raw) === "verkauft"; }
function isGrauStatus(raw)     { return canonStatus(raw) === "grau"; }
function isActiveStock(raw)    { return canonStatus(raw) === "lager"; }
function isOnWebsite(raw)      { return canonStatus(raw) === "lager"; }

function statusLabelUk(raw) {
  var c = canonStatus(raw);
  if (c === "verkauft") return "Продано";
  if (c === "grau")     return "Сірий";
  if (c === "pending")  return "В очікуванні";
  if (c === "lager")    return "Доступно";
  return String(raw || "").trim();
}

/** Фарбує рядок Tires/Диски за статусом — лише до Notiz (без Markt_*). */
function colorSourceStatusRow_(sheet, row, status) {
  if (!sheet || row < 3) return;
  var name = sheet.getName();
  var paintLast = (name === SOURCE_DISKS)
    ? STATUS_COLOR_LAST_COL_DISKS
    : STATUS_COLOR_LAST_COL_TIRES;
  var sheetLast = sheet.getLastColumn();
  var label = statusLabelUk(status);
  var bg = STATUS_COLORS[label] || STATUS_COLORS[canonStatus(status)] || null;
  var rng = sheet.getRange(row, 1, 1, paintLast);
  if (bg) {
    rng.setBackground(bg);
  } else {
    rng.setBackground(null);
  }
  // Прибрати старе «довге» фарбування з-під Markt_* і далі
  if (sheetLast > paintLast) {
    sheet.getRange(row, paintLast + 1, 1, sheetLast - paintLast).setBackground(null);
  }
}

/** Разова / меню: перефарбувати всі рядки Tires і Диски за Status. */
function colorAllStatusRows() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheets = [ss.getSheetByName(SOURCE), ss.getSheetByName(SOURCE_DISKS)];
  var painted = 0;
  for (var s = 0; s < sheets.length; s++) {
    var sheet = sheets[s];
    if (!sheet || sheet.getLastRow() < 3) continue;
    var statusCol = (sheet.getName() === SOURCE) ? (T_STATUS + 1) : (D_STATUS + 1);
    var last = sheet.getLastRow();
    for (var r = 3; r <= last; r++) {
      var st = sheet.getRange(r, statusCol).getValue();
      if (!String(sheet.getRange(r, (sheet.getName() === SOURCE ? T_ID : D_ID) + 1).getValue() || "").trim()) continue;
      colorSourceStatusRow_(sheet, r, st);
      painted++;
    }
  }
  SpreadsheetApp.getUi().alert("Перефарбовано рядків: " + painted);
}

/** "195/60" + "R18" → "195/60 R18" (як join_grosse у Python). */
function joinGrosse(size, felgentyp) {
  size = String(size || "").trim();
  felgentyp = String(felgentyp || "").trim();
  if (size && felgentyp) {
    if (size.toUpperCase().indexOf(felgentyp.toUpperCase()) !== -1) return size;
    return size + " " + felgentyp;
  }
  return size || felgentyp;
}

function padLeft(n, width) {
  var s = String(n);
  while (s.length < width) s = "0" + s;
  return s;
}

function padId4(id) {
  var s = String(id || "").replace(/\D/g, "");
  if (!s) return String(id || "").trim();
  return padLeft(s, 4);
}

/** Ключ порівняння ID: "82" і "0082" → однаковий ("0082"). */
function idKey(id) {
  var raw = String(id || "").trim();
  if (!raw) return "";
  if (/^\d+$/.test(raw)) return padId4(raw);
  return raw.toLowerCase();
}

function parsePrice(val) {
  if (!val && val !== 0) return 0;
  var clean = String(val).trim().replace(/[€\s]/g, "").replace(",", ".");
  var n = parseFloat(clean);
  return isNaN(n) ? 0 : n;
}

function parseSheetDate(val) {
  if (!val) return null;
  if (val instanceof Date) return isNaN(val.getTime()) ? null : val;
  var s = String(val).trim();
  var iso = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (iso) {
    var di = new Date(Number(iso[1]), Number(iso[2]) - 1, Number(iso[3]));
    return isNaN(di.getTime()) ? null : di;
  }
  var parts = s.split(".");
  if (parts.length === 2) {
    return new Date(new Date().getFullYear(), Number(parts[1]) - 1, Number(parts[0]));
  }
  if (parts.length === 3) {
    var y = parts[2].length === 2 ? Number("20" + parts[2]) : Number(parts[2]);
    return new Date(y, Number(parts[1]) - 1, Number(parts[0]));
  }
  var d = new Date(val);
  return isNaN(d.getTime()) || d.getFullYear() < 2000 ? null : d;
}

/** Дзеркало статусу Tires ↔ Диски для того самого ID (як set_status у Python). */
function syncStatusToTwinSheet_(sourceName, row, rawStatus) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var src = ss.getSheetByName(sourceName);
  if (!src) return;
  var idCol = sourceName === SOURCE ? (T_ID + 1) : (D_ID + 1);
  var id = idKey(src.getRange(row, idCol).getValue());
  if (!id) return;
  var twinName = sourceName === SOURCE ? SOURCE_DISKS : SOURCE;
  var twin = ss.getSheetByName(twinName);
  if (!twin || twin.getLastRow() < 3) return;
  var twinIdCol = twinName === SOURCE ? (T_ID + 1) : (D_ID + 1);
  var twinStatusCol = twinName === SOURCE ? (T_STATUS + 1) : (D_STATUS + 1);
  var vals = twin.getRange(3, twinIdCol, twin.getLastRow() - 2, 1).getValues();
  var label = statusLabelUk(rawStatus);
  for (var i = 0; i < vals.length; i++) {
    if (idKey(vals[i][0]) === id) {
      var r = i + 3;
      if (String(twin.getRange(r, twinStatusCol).getValue()) !== label) {
        twin.getRange(r, twinStatusCol).setValue(label);
      }
      try { colorSourceStatusRow_(twin, r, label); } catch (e) {}
      break;
    }
  }
}

function ensureAccountingSheet() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var ws = ss.getSheetByName(ACCOUNTING_SHEET);
  if (!ws) {
    ws = ss.insertSheet(ACCOUNTING_SHEET);
    ws.getRange(1, 1, 1, 6)
      .setValues([["Date", "Type", "Item_ID", "Amount", "Note", "Status"]])
      .setFontWeight("bold")
      .setBackground("#263238")
      .setFontColor("white");
    ws.setFrozenRows(1);
    ss.toast("Створено аркуш " + ACCOUNTING_SHEET, "Бухгалтерія", 5);
  }
  return ws;
}

/** Витрати з Бухгалтерія: anzeige / boost / sonstiges (einkauf не дублюємо — він уже в собівартості). */
function getAccountingCosts(ss, yearMonth) {
  var ws = ss.getSheetByName(ACCOUNTING_SHEET);
  if (!ws || ws.getLastRow() < 2) return 0;
  var data = ws.getDataRange().getValues();
  var total = 0;
  for (var i = 1; i < data.length; i++) {
    var typ = String(data[i][1] || "").trim().toLowerCase();
    if (typ === "einkauf") continue;
    var d = parseSheetDate(data[i][0]);
    if (!d) continue;
    var key = d.getFullYear() + "-" + padLeft(d.getMonth() + 1, 2);
    if (key === yearMonth) total += parsePrice(data[i][3]);
  }
  return total;
}

function listAccountingTotals_(ss) {
  var ws = ss.getSheetByName(ACCOUNTING_SHEET);
  if (!ws || ws.getLastRow() < 2) return 0;
  var data = ws.getDataRange().getValues();
  var total = 0;
  for (var i = 1; i < data.length; i++) {
    var typ = String(data[i][1] || "").trim().toLowerCase();
    if (typ === "einkauf") continue;
    total += parsePrice(data[i][3]);
  }
  return total;
}

function getIndirectCosts(ss, yearMonth) {
 var total = 0;
 var costSheet = ss.getSheetByName("Fixed_Costs");
 if (costSheet) {
   var data = costSheet.getDataRange().getValues();
   for (var i = 2; i < data.length; i++) {
     var date = parseSheetDate(data[i][1]);
     if (!date) continue;
     if ((date.getFullYear() + "-" + padLeft(date.getMonth() + 1, 2)) === yearMonth) {
       total += parsePrice(data[i][3]);
     }
   }
 }
 total += getAccountingCosts(ss, yearMonth);
 return total;
}

function getArchiveHeaderMap(sheet) {
 var lastCol = sheet.getLastColumn();
 if (lastCol < 1) return {};
 var headers = sheet.getRange(1, 1, 1, lastCol).getValues()[0];
 var map = {};
 headers.forEach(function(h, i) {
   if (h) map[String(h).trim().toLowerCase()] = i;
 });
 return map;
}

function archiveGetVal(row, map, name) {
 var idx = map[name.toLowerCase()];
 return (idx !== undefined && row[idx] !== undefined) ? row[idx] : "";
}

/** Дописує рядок у архів за назвою заголовка. unifiedRow — масив 18 елементів у порядку UNIFIED_HEADERS. */
function appendArchiveRowFromUnified(sheet, unifiedRow) {
 var headerMap = getArchiveHeaderMap(sheet);
 var lastCol   = Math.max(sheet.getLastColumn(), 19);
 var newRow    = new Array(lastCol).fill("");

 UNIFIED_HEADERS.forEach(function(label, idx) {
   var colIdx = headerMap[label.toLowerCase()];
   if (colIdx === undefined) colIdx = idx + 1; // якщо заголовка нема — стандартна позиція B,C,D...
   newRow[colIdx] = unifiedRow[idx];
 });

 sheet.appendRow(newRow);
 return sheet.getLastRow();
}

/** Читає архівний лист (з рядка 2) і повертає масив рядків у стандартному UNIFIED_* форматі. */
function readArchiveRows(sheet, typeTag) {
 var result = [];
 if (!sheet || sheet.getLastRow() < 2) return result;

 var headerMap = getArchiveHeaderMap(sheet);
 var lastCol   = sheet.getLastColumn();
 if (lastCol < 1) return result;

 var data = sheet.getRange(2, 1, sheet.getLastRow() - 1, lastCol).getValues();

 data.forEach(function(row) {
   var status = String(archiveGetVal(row, headerMap, "status") || "").trim();
   var id     = String(archiveGetVal(row, headerMap, "id")     || "").trim();
   if (!id || !status || id.toLowerCase() === "id") return;

   var r = new Array(18).fill("");
   r[UNIFIED_STATUS]       = status;
   r[UNIFIED_ID]           = id;
   r[UNIFIED_MARKE]        = archiveGetVal(row, headerMap, "marke");
   r[UNIFIED_MODELL]       = archiveGetVal(row, headerMap, "modell");
   r[UNIFIED_GROSSE]       = archiveGetVal(row, headerMap, "größe") || archiveGetVal(row, headerMap, "grosse");
   r[UNIFIED_ZOLL]         = archiveGetVal(row, headerMap, "zoll");
   r[UNIFIED_SET]          = archiveGetVal(row, headerMap, "set");
   r[UNIFIED_DOT]          = archiveGetVal(row, headerMap, "dot");
   r[UNIFIED_SAISON]       = archiveGetVal(row, headerMap, "saison");
   r[UNIFIED_DURCHSCHNITT] = archiveGetVal(row, headerMap, "durchschnitt");
   r[UNIFIED_FELGEN]       = archiveGetVal(row, headerMap, "felgen");
   r[UNIFIED_COMENT]       = archiveGetVal(row, headerMap, "coment") || archiveGetVal(row, headerMap, "comment");
   r[UNIFIED_EINKAUF]      = archiveGetVal(row, headerMap, "einkaufspreis");
   r[UNIFIED_PREIS]        = archiveGetVal(row, headerMap, "preis");
   r[UNIFIED_CLIENT]       = archiveGetVal(row, headerMap, "client");
   r[UNIFIED_EINKAUF_DAT]  = archiveGetVal(row, headerMap, "einkaufsdatum");
   r[UNIFIED_VERKAUF_DAT]  = archiveGetVal(row, headerMap, "verkaufsdatum");
   r[UNIFIED_PHOTO]        = archiveGetVal(row, headerMap, "notiz")
     || archiveGetVal(row, headerMap, "photo_folder");

   if (typeTag && String(r[UNIFIED_COMENT]).indexOf(typeTag) === -1) {
     r[UNIFIED_COMENT] = r[UNIFIED_COMENT] ? typeTag + " " + r[UNIFIED_COMENT] : typeTag;
   }
   result.push(r);
 });

 return result;
}

function ensureMarktHeaders_() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var sheet = ss.getSheetByName(SOURCE);
 if (!sheet) return;
 var headers = [
   [T_MARKT_MIN + 1, "Markt_min"],
   [T_MARKT_ZIEL + 1, "Markt_ziel"],
   [T_MARKT_MAX + 1, "Markt_max"],
   [T_MARKT_SRC + 1, "Markt_src"]
 ];
 for (var i = 0; i < headers.length; i++) {
   var col = headers[i][0];
   var name = headers[i][1];
   var cell = sheet.getRange(1, col);
   if (!String(cell.getValue() || "").trim()) cell.setValue(name);
 }
}

/**
 * Підсвітка Preis vs Markt_*: лише червоний текст, якщо Preis > Markt_max.
 * Не ставить зелений/жовтий/bold і не чіпає клітинку, якщо вже в нормі
 * або користувач уже виставив свій колір/ціну в межах ринку.
 */
function highlightPreisRow_(sheet, row) {
  var cell = sheet.getRange(row, T_VERKAUF + 1);
  var preis = parsePrice(cell.getValue());
  var lo = parsePrice(sheet.getRange(row, T_MARKT_MIN + 1).getValue());
  var hi = parsePrice(sheet.getRange(row, T_MARKT_MAX + 1).getValue());
  if (!(hi > 0) || !(preis > 0)) return;
  if (preis > hi) {
    cell.setFontColor(MARKT_FG_HIGH);
  }
  // Якщо ціна в межах або нижче max — нічого не змінюємо (ручні правки лишаються).
}
