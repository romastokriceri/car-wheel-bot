// =============================================================================
//  Base.gs — Зведена_База (syncAllToUnified)
// =============================================================================

function tireRowToUnified(row) {
 var status = statusLabelUk(row[T_STATUS]);

 var belast = String(row[T_BELAST] || "").trim();
 var geschw = String(row[T_GESCHW] || "").trim();
 var coment = String(row[T_COMENT] || "").trim();
 var extraInfo = [belast, geschw].filter(Boolean).join("/");
 if (extraInfo && coment.indexOf(extraInfo) === -1) {
   coment = coment ? coment + " | " + extraInfo : extraInfo;
 }
 coment = coment ? "[🛞] " + coment : "[🛞]";

 var r = new Array(18).fill("");
 r[UNIFIED_STATUS]       = status;
 r[UNIFIED_ID]           = row[T_ID]         || "";
 r[UNIFIED_MARKE]        = row[T_MARKE]      || "";
 r[UNIFIED_MODELL]       = row[T_MODELL]     || "";
 r[UNIFIED_GROSSE]       = joinGrosse(row[T_GROSSE], row[T_ZOLL]);
 r[UNIFIED_ZOLL]         = row[T_ZOLL]       || "";
 r[UNIFIED_SET]          = row[T_SET]        || "";
 r[UNIFIED_DOT]          = row[T_DOT]        || "";
 r[UNIFIED_SAISON]       = row[T_SAISON]     || "";
 r[UNIFIED_DURCHSCHNITT] = row[T_DURCHSCHN]  || "";
 r[UNIFIED_FELGEN]       = row[T_FELGEN]     || "";
 r[UNIFIED_COMENT]       = coment;
 r[UNIFIED_EINKAUF]      = row[T_EINKAUF]    || "";
 r[UNIFIED_PREIS]        = row[T_VERKAUF]    || "";
 r[UNIFIED_CLIENT]       = row[T_CLIENT]     || "";
 r[UNIFIED_EINKAUF_DAT]  = row[T_DATUM_EINK] || "";
 r[UNIFIED_VERKAUF_DAT]  = row[T_DATUM_VERK] || "";
 r[UNIFIED_PHOTO]        = row[T_PHOTO]      || "";
 return r;
}

// ── ДИСКИ → рядок Зведеної Бази ─────────────────────────────────────────────
// ✅ ПЕРЕРОБЛЕНО: реальна структура — Status окрема колонка B, далі
// ID, Reifen, Modell, Set, Einkauf, Preis, Größe, PCD, ET, Zoll, DIA, Löcher,
// Einkaufsdatum, Client, Verkaufsdatum, Photo_Folder.
// Жодного "вгадування" статусу по тексту ID більше не потрібно.
function diskRowToUnified(row) {
 var status = statusLabelUk(row[D_STATUS]);

 var pcd     = row[D_PCD]     || "-";
 var et      = row[D_ET]      || "-";
 var dia     = row[D_DIA]     || "-";
 var loecher = row[D_LOECHER] || "-";
 var coment  = "[🔩] PCD:" + pcd + " ET:" + et + " DIA:" + dia + " L:" + loecher;

 var r = new Array(18).fill("");
 r[UNIFIED_STATUS]       = status;
 r[UNIFIED_ID]           = row[D_ID]          || "";
 r[UNIFIED_MARKE]        = row[D_REIFEN]      || "";
 r[UNIFIED_MODELL]       = row[D_MODELL]      || "";
 r[UNIFIED_GROSSE]       = row[D_GROSSE]      || "";
 r[UNIFIED_ZOLL]         = row[D_ZOLL]        || "";
 r[UNIFIED_SET]          = row[D_SET]         || "";
 r[UNIFIED_DOT]          = "";
 r[UNIFIED_SAISON]       = "";
 r[UNIFIED_DURCHSCHNITT] = "";
 r[UNIFIED_FELGEN]       = "";
 r[UNIFIED_COMENT]       = coment;
 r[UNIFIED_EINKAUF]      = row[D_EINKAUF]     || "";
 r[UNIFIED_PREIS]        = row[D_VERKAUF]     || "";
 r[UNIFIED_CLIENT]       = row[D_CLIENT]      || "";
 r[UNIFIED_EINKAUF_DAT]  = row[D_EINKAUF_DAT] || "";
 r[UNIFIED_VERKAUF_DAT]  = row[D_VERKAUF_DAT] || "";
 r[UNIFIED_PHOTO]        = row[D_PHOTO]       || "";
 return r;
}

// ── ЧИТАННЯ АРХІВНОГО ЛИСТА ──────────────────────────────────────────────────
// ✅ ВИНЕСЕНО в archive_helpers_v1.js: readArchiveRows() тепер читає
// ЗА НАЗВОЮ ЗАГОЛОВКА (а не фіксованою позицією), бо реальний порядок
// колонок в Archive/Архів_диски не збігається з UNIFIED_HEADERS позиційно.

// ── ІНІЦІАЛІЗАЦІЯ ЛИСТА ──────────────────────────────────────────────────────
function initUnifiedSheet(ss) {
 var sheet = ss.getSheetByName(UNIFIED_SHEET);
 if (!sheet) sheet = ss.insertSheet(UNIFIED_SHEET);

 sheet.getRange(1, 1, 1, 18)
   .merge()
   .setValue("📋 Зведена База — Шини та Диски")
   .setBackground("#1a237e")
   .setFontColor("#ffffff")
   .setFontWeight("bold")
   .setFontSize(13)
   .setHorizontalAlignment("center");

 sheet.getRange(2, 1, 1, 18)
   .setValues([UNIFIED_HEADERS])
   .setBackground("#37474f")
   .setFontColor("#ffffff")
   .setFontWeight("bold")
   .setHorizontalAlignment("center");

 sheet.setFrozenRows(2);
 return sheet;
}

function checkAndCreateUnifiedSheet(ss) {
 return initUnifiedSheet(ss || SpreadsheetApp.getActiveSpreadsheet());
}

// ── КОЛЬОРУВАННЯ РЯДКІВ ──────────────────────────────────────────────────────
function colorUnifiedRow(sheet, rowNum, status) {
 var label = statusLabelUk(status);
 var bg = STATUS_COLORS[label] || STATUS_COLORS[canonStatus(status)] || null;
 sheet.getRange(rowNum, 1, 1, 18).setBackground(bg).setFontColor(null).setFontWeight("normal");
 if (bg) sheet.getRange(rowNum, 1).setFontWeight("bold").setHorizontalAlignment("center");
}

function _colorUnifiedRow(sheet, row, status) {
 colorUnifiedRow(sheet, row, status);
}

// =============================================================================
//  🔄 ГОЛОВНА ФУНКЦІЯ СИНХРОНІЗАЦІЇ
// =============================================================================
function syncAllToUnified() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var toAppend = [];

 // ── 1. TIRES (активні, дані з рядка 3) ──
 var tiresSheet = ss.getSheetByName(SOURCE);
 if (tiresSheet && tiresSheet.getLastRow() > 2) {
   var tData = tiresSheet.getRange(3, 1, tiresSheet.getLastRow() - 2, tiresSheet.getLastColumn()).getValues();
   tData.forEach(function(row) {
     var id = String(row[T_ID] || "").trim();
     if (!id) return;
     toAppend.push(tireRowToUnified(row));
   });
 }

 // ── 2. ДИСКИ (активні, дані з рядка 3) ──
 // ✅ ВИПРАВЛЕНО: D_ID тепер правильна колонка C (раніше плутались з B=Status)
 var disksSheet = ss.getSheetByName(SOURCE_DISKS);
 if (disksSheet && disksSheet.getLastRow() > 2) {
   var dData = disksSheet.getRange(3, 1, disksSheet.getLastRow() - 2, disksSheet.getLastColumn()).getValues();
   dData.forEach(function(row) {
     var id = String(row[D_ID] || "").trim();
     if (!id) return;
     toAppend.push(diskRowToUnified(row));
   });
 }

 // ── 3. АРХІВ ШИН ──
 var archTiresSheet = ss.getSheetByName(ARCHIV_SHEET);
 readArchiveRows(archTiresSheet, "[🛞]").forEach(function(r) { toAppend.push(r); });

 // ── 4. АРХІВ ДИСКІВ ──
 var archDisksSheet = ss.getSheetByName(ARCHIV_DISKS);
 readArchiveRows(archDisksSheet, "[🔩]").forEach(function(r) { toAppend.push(r); });

 // ── 5. ЗАПИС У ЗВЕДЕНУ БАЗУ ──
 var unified = initUnifiedSheet(ss);
 var lastRow = unified.getLastRow();

 if (lastRow > 2) {
   unified.getRange(3, 1, lastRow - 2, 18)
     .clearContent().setBackground(null).setFontColor(null).setFontWeight("normal");
 }

 if (toAppend.length === 0) {
   ss.toast("⚠️ Нічого не знайдено. Перевір назви листів у конфігу.", "Увага", 8);
   return;
 }

 unified.getRange(3, 1, toAppend.length, 18).setValues(toAppend);

 var missingPrice = 0;
 for (var i = 0; i < toAppend.length; i++) {
   var rowNum = i + 3;
   var status = String(toAppend[i][UNIFIED_STATUS]).trim();
   colorUnifiedRow(unified, rowNum, status);

   var preis = parsePrice(toAppend[i][UNIFIED_PREIS]);
   if (isSoldStatus(status) && preis === 0) {
     unified.getRange(rowNum, UNIFIED_PREIS + 1)
       .setBackground("#ff6f00").setFontColor("#ffffff").setValue("⚠️ ЦІНА?");
     missingPrice++;
   }
 }

 unified.autoResizeColumns(1, 18);

 var tiresCount = toAppend.filter(function(r) { return String(r[UNIFIED_COMENT]).indexOf("[🛞]") !== -1; }).length;
 var disksCount = toAppend.filter(function(r) { return String(r[UNIFIED_COMENT]).indexOf("[🔩]") !== -1; }).length;
 var soldCount  = toAppend.filter(function(r) { return isSoldStatus(r[UNIFIED_STATUS]); }).length;
 var grauCount  = toAppend.filter(function(r) { return isGrauStatus(r[UNIFIED_STATUS]); }).length;

 var msg = "✅ Зведена_База: " + toAppend.length + " позицій" +
           " | 🛞 " + tiresCount + " шин | 🔩 " + disksCount + " дисків" +
           " | Продано: " + soldCount + " | Сірий: " + grauCount;
 if (missingPrice > 0) msg += " | ⚠️ Без ціни: " + missingPrice;
 ss.toast(msg, "Готово", 8);
}


// =============================================================================
