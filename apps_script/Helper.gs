// =============================================================================
//  Helper.gs — спільні утиліти (статуси, дати, ціни, архів)
// =============================================================================

function canonStatus(raw) {
  var s = String(raw || "").trim().toLowerCase();
  // Порожній статус = lager («Доступно») — як було до змін
  if (!s) return "lager";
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
  return String(raw || "").trim() || "Доступно";
}

// =============================================================================
//  🩶 МІТКА «БУВ СІРИМ» — для бухгалтерії (Dashboard → «Продано сірих»)
//  Зберігається в колонці Notiz (Tires U, Диски R) у вигляді [сірий→0003]
//  (0003 — ID аналога з Coment) або [сірий], якщо аналог не знайдено.
//  Notiz переїжджає в Archive / Архів_диски, тож мітка не втрачається.
// =============================================================================
var GREY_MARK_RE = /\s*\[сірий[^\]]*\]/g;

function hasGreyMark_(note) {
  return String(note || "").indexOf("[сірий") !== -1;
}

/** Шукає в Coment ID аналога, який існує в Tires (ігнорує «4 шт»). */
function findGreyAnalogId_(comment, ownKey, tireKeys) {
  var tokens = String(comment || "").split(/[\s,;:|()\[\]{}№#]+/).filter(Boolean);
  var best = "", bestLen = 0;
  for (var i = 0; i < tokens.length; i++) {
    var digits = tokens[i].replace(/^id/i, "");
    if (!/^\d{1,4}$/.test(digits)) continue;
    if (/^(шт|stk|st|pcs|x)\.?$/i.test(tokens[i + 1] || "")) continue;
    var key = padId4(digits);
    if (key !== ownKey && tireKeys[key] && digits.length > bestLen) { best = key; bestLen = digits.length; }
  }
  return best;
}

/** Ставить/знімає мітку в Notiz усіх рядків Tires і Диски з цим ID. */
function applyGreyMark_(ss, id, on, analogId) {
  var key = idKey(id);
  if (!key) return;
  var mark = analogId ? "[сірий→" + analogId + "]" : "[сірий]";
  [[SOURCE, T_ID, T_PHOTO], [SOURCE_DISKS, D_ID, D_PHOTO]].forEach(function(cfg) {
    var sh = ss.getSheetByName(cfg[0]);
    if (!sh || sh.getLastRow() < 3) return;
    var ids = sh.getRange(3, cfg[1] + 1, sh.getLastRow() - 2, 1).getValues();
    for (var i = 0; i < ids.length; i++) {
      if (idKey(ids[i][0]) !== key) continue;
      var cell = sh.getRange(i + 3, cfg[2] + 1);
      var clean = String(cell.getValue() || "").replace(GREY_MARK_RE, "").trim();
      cell.setValue(on ? (clean ? clean + " " + mark : mark) : clean);
    }
  });
}

/**
 * Викликається з onEdit при зміні Status (ручна правка одного рядка).
 * сірий → Продано : дописує мітку; Продано → щось інше : знімає.
 * e.oldValue є лише для ручної правки однієї клітинки — запис ботом через
 * Sheets API onEdit не викликає, там мітку має ставити бот.
 */
function trackGreySale_(ss, sheet, row, sheetName, oldValue, newValue) {
  if (oldValue === undefined || oldValue === null) return;
  var wasGrey = isGrauStatus(oldValue) && String(oldValue).trim() !== "";
  var wasSold = isSoldStatus(oldValue);
  var isSold  = isSoldStatus(newValue);
  if (!(wasGrey && isSold) && !(wasSold && !isSold)) return;

  var idCol = (sheetName === SOURCE) ? T_ID : D_ID;
  var id = sheet.getRange(row, idCol + 1).getValue();
  if (wasGrey && isSold) {
    var analog = "";
    var tires = ss.getSheetByName(SOURCE);
    if (tires && tires.getLastRow() >= 3) {
      var tData = tires.getRange(3, 1, tires.getLastRow() - 2, T_COMENT + 1).getValues();
      var keys = {}, comment = "", ownKey = idKey(id);
      tData.forEach(function(r) {
        var k = idKey(r[T_ID]);
        if (!k) return;
        keys[k] = true;
        if (k === ownKey && !comment) comment = r[T_COMENT];
      });
      analog = findGreyAnalogId_(comment, ownKey, keys);
    }
    applyGreyMark_(ss, id, true, analog);
  } else {
    applyGreyMark_(ss, id, false);
  }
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
