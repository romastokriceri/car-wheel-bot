// =============================================================================
//  Main.gs — onEdit / onOpen / архів / меню / ціни Tires↔Диски / Markt
// =============================================================================

function onEdit(e) {
 if (!e) return;
 var sheet     = e.range.getSheet();
 var sheetName = sheet.getName();
 var range     = e.range;
 var row       = range.getRow();
 var col       = range.getColumn();
 // Dropdown інколи дає e.value=undefined — беремо з клітинки
 var value = (e.value !== undefined && e.value !== null)
   ? String(e.value).trim()
   : String(range.getDisplayValue() || range.getValue() || "").trim();

 if (row < 3) return; // дані з рядка 3 і в Tires, і в Диски
 if (sheetName !== SOURCE && sheetName !== SOURCE_DISKS) return;

 // ── 1. Автодата + дзеркало статусу для листа ШИН ──
 if (sheetName === SOURCE && col === (T_STATUS + 1)) {
   var dateCell = sheet.getRange(row, T_DATUM_VERK + 1);
   if (isSoldStatus(value)) {
     if (!dateCell.getValue()) dateCell.setValue(new Date());
   } else if (!value || value === "undefined" || isActiveStock(value) || isGrauStatus(value)) {
     if (!isSoldStatus(value)) dateCell.setValue("");
   }
   syncStatusToTwinSheet_(SOURCE, row, value);
   try { colorSourceStatusRow_(sheet, row, value); } catch (cErr) {}
 }

 // ── 2. Автодата та синхронізація для листа ДИСКІВ ──
 if (sheetName === SOURCE_DISKS) {
   var statusChanged = (col === (D_STATUS + 1));
   var priceEntered  = (col === (D_VERKAUF + 1));

   if ((statusChanged && isSoldStatus(value)) || (priceEntered && value !== "")) {
     var dDateCell = sheet.getRange(row, D_VERKAUF_DAT + 1);
     if (!dDateCell.getValue()) {
       dDateCell.setValue(new Date());
     }
     syncSingleDiskRowWithTires(sheet, row);
   } else if (statusChanged && (!value || value === "undefined" || isActiveStock(value) || isGrauStatus(value))) {
     if (!isSoldStatus(value)) sheet.getRange(row, D_VERKAUF_DAT + 1).setValue("");
   }
   if (statusChanged) {
     syncStatusToTwinSheet_(SOURCE_DISKS, row, value);
     try { colorSourceStatusRow_(sheet, row, value); } catch (cErr2) {}
   }
 }

 // ── 3. ✅ Tires головна — і закупівельна, і продажна ціна шини
 // "перебивають" відповідні ціни диска з тим самим ID.
 if (sheetName === SOURCE && (col === (T_EINKAUF + 1) || col === (T_VERKAUF + 1))) {
   var tId = sheet.getRange(row, T_ID + 1).getValue();
   var curEinkauf = sheet.getRange(row, T_EINKAUF + 1).getValue();
   var curVerkauf = sheet.getRange(row, T_VERKAUF + 1).getValue();
   syncDiskPricesFromTires(tId, curEinkauf, curVerkauf);
 }

 // ── 3b. Підсвітка Preis: лише червоний, якщо вище Markt_max ──
 if (sheetName === SOURCE && (
     col === (T_VERKAUF + 1) ||
     col === (T_MARKT_MIN + 1) ||
     col === (T_MARKT_ZIEL + 1) ||
     col === (T_MARKT_MAX + 1)
 )) {
   try { highlightPreisRow_(sheet, row); } catch (hlErr) {}
 }

 // ── 4. Оновлюємо сайт першим і незалежно від зведеної бази. ──
 try {
   if (typeof syncToWebsite === "function") syncToWebsite(true, e.source);
 } catch (siteErr) {
   console.error("Синхронізація Шини_сайт не вдалась: " + siteErr.message);
 }
 try {
   if (typeof syncAllToUnified === "function") syncAllToUnified();
 } catch (err) {
   console.error("Синхронізація Зведена_База не вдалась: " + err.message);
 }
}

// =============================================================================
//  💶 СИНХРОНІЗАЦІЯ ЦІН: Tires → Диски (Tires завжди головна)
//  Синхронізується і Einkaufspreis (закупівля), і Preis (продаж).
// =============================================================================

/** Оновлює Einkaufspreis і Preis у ВСІХ рядках Диски з тим самим ID — викликається при правці однієї шини. */
function syncDiskPricesFromTires(tId, newEinkaufPrice, newVerkaufPrice) {
 var idNorm = idKey(tId);
 if (!idNorm) return;

 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var disksSheet = ss.getSheetByName(SOURCE_DISKS);
 if (!disksSheet || disksSheet.getLastRow() < 3) return;

 var data = disksSheet.getRange(3, 1, disksSheet.getLastRow() - 2, disksSheet.getLastColumn()).getValues();
 for (var i = 0; i < data.length; i++) {
   var dId = idKey(data[i][D_ID]);
   if (dId === idNorm) {
     var rowNum = i + 3;
     if (newEinkaufPrice !== "" && newEinkaufPrice !== undefined && newEinkaufPrice !== null) {
       disksSheet.getRange(rowNum, D_EINKAUF + 1).setValue(newEinkaufPrice);
     }
     if (newVerkaufPrice !== "" && newVerkaufPrice !== undefined && newVerkaufPrice !== null) {
       disksSheet.getRange(rowNum, D_VERKAUF + 1).setValue(newVerkaufPrice);
     }
   }
 }
}

/** Одноразова масова синхронізація — підтягує Einkaufspreis і Preis для ВСІХ дисків, де ID збігається з Tires. */
function syncAllDiskPricesFromTires() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var tiresSheet = ss.getSheetByName(SOURCE);
 var disksSheet = ss.getSheetByName(SOURCE_DISKS);

 if (!tiresSheet || !disksSheet) {
   SpreadsheetApp.getUi().alert("❌ Лист Tires або Диски не знайдено.");
   return;
 }
 if (tiresSheet.getLastRow() < 3 || disksSheet.getLastRow() < 3) {
   SpreadsheetApp.getUi().alert("ℹ️ Немає даних для синхронізації.");
   return;
 }

 // Карта ID(шини) → { einkauf, verkauf }
 var tMap = {};
 var tData = tiresSheet.getRange(3, 1, tiresSheet.getLastRow() - 2, tiresSheet.getLastColumn()).getValues();
 tData.forEach(function(row) {
   var id = idKey(row[T_ID]);
   if (id) {
     tMap[id] = { einkauf: row[T_EINKAUF], verkauf: row[T_VERKAUF] };
   }
 });

 var dData = disksSheet.getRange(3, 1, disksSheet.getLastRow() - 2, disksSheet.getLastColumn()).getValues();
 var updatedEinkauf = 0, updatedVerkauf = 0;

 for (var i = 0; i < dData.length; i++) {
   var dId = idKey(dData[i][D_ID]);
   if (!dId || !tMap.hasOwnProperty(dId)) continue;

   var rowNum = i + 3;
   var tPrices = tMap[dId];

   if (tPrices.einkauf !== "" && tPrices.einkauf !== undefined &&
       parsePrice(dData[i][D_EINKAUF]) !== parsePrice(tPrices.einkauf)) {
     disksSheet.getRange(rowNum, D_EINKAUF + 1).setValue(tPrices.einkauf);
     updatedEinkauf++;
   }
   if (tPrices.verkauf !== "" && tPrices.verkauf !== undefined &&
       parsePrice(dData[i][D_VERKAUF]) !== parsePrice(tPrices.verkauf)) {
     disksSheet.getRange(rowNum, D_VERKAUF + 1).setValue(tPrices.verkauf);
     updatedVerkauf++;
   }
 }

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "✅ Синхронізовано (Tires → Диски): Einkaufspreis " + updatedEinkauf + " шт. | Preis " + updatedVerkauf + " шт.",
   "Готово", 6
 );
}

function syncSingleDiskRowWithTires(disksSheet, row) {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var tiresSheet = ss.getSheetByName(SOURCE);
 if (!tiresSheet) return;

 var dId = idKey(disksSheet.getRange(row, D_ID + 1).getValue());
 if (!dId) return;

 var tiresData = tiresSheet.getDataRange().getValues();
 for (var i = 1; i < tiresData.length; i++) {
   var tId = idKey(tiresData[i][T_ID]);
   if (tId === dId) {
     var tDate    = tiresData[i][T_DATUM_VERK];
     var tEinkauf = tiresData[i][T_EINKAUF];
     var tVerkauf = tiresData[i][T_VERKAUF];

     if (tDate)    disksSheet.getRange(row, D_VERKAUF_DAT + 1).setValue(tDate);
     if (tEinkauf && !disksSheet.getRange(row, D_EINKAUF + 1).getValue())
       disksSheet.getRange(row, D_EINKAUF + 1).setValue(tEinkauf);
     if (tVerkauf && !disksSheet.getRange(row, D_VERKAUF + 1).getValue())
       disksSheet.getRange(row, D_VERKAUF + 1).setValue(tVerkauf);
     break;
   }
 }
}


/**
 * Масова синхронізація комплектів: статуси Tires ↔ Диски за спільним ID,
 * нормалізація ID до 4 цифр, порожній статус диска ← з шини (і навпаки),
 * чистка застарілих tires_/felgen_ шляхів у Notiz.
 * Пріоритет статусу: Продано > Сірий > В очікуванні > Доступно; непорожній б'є порожній.
 */
function syncKomplettStatuses() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var tiresSheet = ss.getSheetByName(SOURCE);
 var disksSheet = ss.getSheetByName(SOURCE_DISKS);
 if (!tiresSheet || !disksSheet) {
   SpreadsheetApp.getUi().alert("❌ Лист Tires або Диски не знайдено.");
   return;
 }
 if (tiresSheet.getLastRow() < 3 || disksSheet.getLastRow() < 3) {
   SpreadsheetApp.getUi().alert("ℹ️ Немає даних.");
   return;
 }

 function rank(raw) {
   var c = canonStatus(raw);
   // порожній у таблиці — окремий ранг (нижчий за lager)
   if (!String(raw || "").trim()) return 0;
   if (c === "verkauft") return 40;
   if (c === "grau") return 30;
   if (c === "pending") return 20;
   if (c === "lager") return 10;
   return 5;
 }

 function pickStatus(a, b) {
   // Обидва порожні → лишаємо порожнім (нульовий статус), не підставляємо «Доступно»
   if (!String(a || "").trim() && !String(b || "").trim()) return "";
   if (rank(a) >= rank(b)) return statusLabelUk(a || b);
   return statusLabelUk(b || a);
 }

 // Tires: idKey → { row, status, rawId }
 var tMap = {};
 var tLast = tiresSheet.getLastRow();
 var tIds = tiresSheet.getRange(3, T_ID + 1, tLast - 2, 1).getValues();
 var tSts = tiresSheet.getRange(3, T_STATUS + 1, tLast - 2, 1).getValues();
 for (var i = 0; i < tIds.length; i++) {
   var raw = String(tIds[i][0] || "").trim();
   var key = idKey(raw);
   if (!key) continue;
   tMap[key] = { row: i + 3, status: String(tSts[i][0] || "").trim(), rawId: raw };
   if (/^\d+$/.test(raw) && raw !== padId4(raw)) {
     tiresSheet.getRange(i + 3, T_ID + 1).setValue(padId4(raw));
   }
 }

 var dLast = disksSheet.getLastRow();
 var dIds = disksSheet.getRange(3, D_ID + 1, dLast - 2, 1).getValues();
 var dSts = disksSheet.getRange(3, D_STATUS + 1, dLast - 2, 1).getValues();
 var dNotiz = disksSheet.getRange(3, D_PHOTO + 1, dLast - 2, 1).getValues();

 var synced = 0, padded = 0, filledEmpty = 0, clearedNotiz = 0, twins = 0;

 for (var j = 0; j < dIds.length; j++) {
   var dRaw = String(dIds[j][0] || "").trim();
   var dKey = idKey(dRaw);
   if (!dKey) continue;
   var dRow = j + 3;
   var dStatus = String(dSts[j][0] || "").trim();

   if (/^\d+$/.test(dRaw) && dRaw !== padId4(dRaw)) {
     disksSheet.getRange(dRow, D_ID + 1).setValue(padId4(dRaw));
     padded++;
   }

   var note = String(dNotiz[j][0] || "").trim();
   if (/^(tires|felgen)\/\d+\/?$/i.test(note) || note === "F") {
     disksSheet.getRange(dRow, D_PHOTO + 1).setValue("");
     clearedNotiz++;
   }

   var twin = tMap[dKey];
   if (!twin) continue;
   twins++;

   var winner = pickStatus(twin.status, dStatus);
   // якщо відрізняються — ставимо winner в обидва
   if (statusLabelUk(twin.status) !== winner || statusLabelUk(dStatus) !== winner || !dStatus || !twin.status) {
     if (String(tiresSheet.getRange(twin.row, T_STATUS + 1).getValue()) !== winner) {
       tiresSheet.getRange(twin.row, T_STATUS + 1).setValue(winner);
       try { colorSourceStatusRow_(tiresSheet, twin.row, winner); } catch (e1) {}
       synced++;
     }
     if (String(disksSheet.getRange(dRow, D_STATUS + 1).getValue()) !== winner) {
       disksSheet.getRange(dRow, D_STATUS + 1).setValue(winner);
       try { colorSourceStatusRow_(disksSheet, dRow, winner); } catch (e2) {}
       if (!dStatus) filledEmpty++;
       else synced++;
     }
   }
 }

 SpreadsheetApp.getUi().alert(
   "✅ Комплекти синхронізовано\n\n" +
   "Спільних ID (Tires∩Диски): " + twins + "\n" +
   "Оновлено статусів: " + synced + "\n" +
   "Заповнено порожніх статусів дисків: " + filledEmpty + "\n" +
   "ID диска → 4 цифри: " + padded + "\n" +
   "Очищено Notiz (tires/felgen/F): " + clearedNotiz
 );
}


// =============================================================================
//  📦 АРХІВАЦІЯ ПРОДАНИХ ТОВАРІВ
// =============================================================================
function archiveSold() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var tiresSheet        = ss.getSheetByName(SOURCE);
 var disksSheet        = ss.getSheetByName(SOURCE_DISKS);
 var archiveTiresSheet = ss.getSheetByName(ARCHIV_SHEET);
 var archiveDisksSheet = ss.getSheetByName(ARCHIV_DISKS);

 if (tiresSheet && !archiveTiresSheet) {
   archiveTiresSheet = ss.insertSheet(ARCHIV_SHEET);
   archiveTiresSheet.getRange(1, 2, 1, UNIFIED_HEADERS.length)
     .setValues([UNIFIED_HEADERS]).setBackground("#37474f").setFontColor("white").setFontWeight("bold");
 }
 if (disksSheet && !archiveDisksSheet) {
   archiveDisksSheet = ss.insertSheet(ARCHIV_DISKS);
   archiveDisksSheet.getRange(1, 2, 1, UNIFIED_HEADERS.length)
     .setValues([UNIFIED_HEADERS]).setBackground("#37474f").setFontColor("white").setFontWeight("bold");
 }

 var archivedCount = 0;
 var tiresPriceMap = {};
 var missingPriceWarnings = [];

 // ── ШИНИ ──
 if (tiresSheet) {
   var tiresData = tiresSheet.getDataRange().getValues();
   var tiresRowsToDelete = [];

   for (var i = 1; i < tiresData.length; i++) {
     var tId = idKey(tiresData[i][T_ID]);
     if (tId) {
       tiresPriceMap[tId] = {
         einkauf: parsePrice(tiresData[i][T_EINKAUF]),
         verkauf: parsePrice(tiresData[i][T_VERKAUF]),
         date:    tiresData[i][T_DATUM_VERK]
       };
     }
   }

   for (var i = tiresData.length - 1; i >= 1; i--) {
     if (isSoldStatus(tiresData[i][T_STATUS])) {
       var salePrice = parsePrice(tiresData[i][T_VERKAUF]);
       if (salePrice === 0) missingPriceWarnings.push("Шини, рядок " + (i + 1) + ", ID: " + tiresData[i][T_ID]);

       var mappedRow = new Array(18).fill("");
       mappedRow[UNIFIED_STATUS]       = tiresData[i][T_STATUS];
       mappedRow[UNIFIED_ID]           = tiresData[i][T_ID];
       mappedRow[UNIFIED_MARKE]        = tiresData[i][T_MARKE];
       mappedRow[UNIFIED_MODELL]       = tiresData[i][T_MODELL];
       mappedRow[UNIFIED_GROSSE]       = tiresData[i][T_GROSSE];
       mappedRow[UNIFIED_ZOLL]         = tiresData[i][T_ZOLL];
       mappedRow[UNIFIED_SET]          = tiresData[i][T_SET];
       mappedRow[UNIFIED_DOT]          = tiresData[i][T_DOT];
       mappedRow[UNIFIED_SAISON]       = tiresData[i][T_SAISON];
       mappedRow[UNIFIED_DURCHSCHNITT] = tiresData[i][T_DURCHSCHN];
       mappedRow[UNIFIED_FELGEN]       = tiresData[i][T_FELGEN];
       mappedRow[UNIFIED_COMENT]       = "[🛞] " + (tiresData[i][T_COMENT] || "");
       mappedRow[UNIFIED_EINKAUF]      = parsePrice(tiresData[i][T_EINKAUF]);
       mappedRow[UNIFIED_PREIS]        = salePrice;
       mappedRow[UNIFIED_CLIENT]       = tiresData[i][T_CLIENT]     || "";
       mappedRow[UNIFIED_EINKAUF_DAT]  = tiresData[i][T_DATUM_EINK] || "";
       mappedRow[UNIFIED_VERKAUF_DAT]  = tiresData[i][T_DATUM_VERK] || "";
       mappedRow[UNIFIED_PHOTO]        = tiresData[i][T_PHOTO]      || "";

       var newTiresArchRow = appendArchiveRowFromUnified(archiveTiresSheet, mappedRow);
       archiveTiresSheet.getRange(newTiresArchRow, 1, 1, archiveTiresSheet.getLastColumn()).setBackground("#f4cccc");
       tiresRowsToDelete.push(i + 1);
       archivedCount++;
     }
   }
   tiresRowsToDelete.forEach(function(rowNum) { tiresSheet.deleteRow(rowNum); });
 }

 // ── ДИСКИ ──
 if (disksSheet) {
   var disksData = disksSheet.getDataRange().getValues();
   var disksRowsToDelete = [];

   for (var d = disksData.length - 1; d >= 1; d--) {
     var dRow = disksData[d];
     var dId  = String(dRow[D_ID] || "").trim();
     var dIdKey = idKey(dId);

     var isDiskSold = isSoldStatus(dRow[D_STATUS]);

     if (isDiskSold) {
       var diskSalePrice = parsePrice(dRow[D_VERKAUF]);
       if (diskSalePrice === 0) missingPriceWarnings.push("Диски, рядок " + (d + 1) + ", ID: " + dId);

       var pcd     = dRow[D_PCD]     || "-";
       var et      = dRow[D_ET]      || "-";
       var dia     = dRow[D_DIA]     || "-";
       var loecher = dRow[D_LOECHER] || "-";
       var finalComment = "[🔩] PCD:" + pcd + " ET:" + et + " DIA:" + dia + " L:" + loecher;

       var finalEinkauf = parsePrice(dRow[D_EINKAUF]);
       var finalPreis   = diskSalePrice;
       var finalDate    = dRow[D_VERKAUF_DAT];

       if (dIdKey && tiresPriceMap[dIdKey]) {
         finalEinkauf = tiresPriceMap[dIdKey].einkauf;
         finalPreis   = tiresPriceMap[dIdKey].verkauf;
         if (!finalDate && tiresPriceMap[dIdKey].date) finalDate = tiresPriceMap[dIdKey].date;
       }
       if (!finalDate) finalDate = new Date();

       var mappedDisk = new Array(18).fill("");
       mappedDisk[UNIFIED_STATUS]      = statusLabelUk("verkauft");
       mappedDisk[UNIFIED_ID]          = dId;
       mappedDisk[UNIFIED_MARKE]       = dRow[D_REIFEN];
       mappedDisk[UNIFIED_MODELL]      = dRow[D_MODELL];
       mappedDisk[UNIFIED_GROSSE]      = dRow[D_GROSSE];
       mappedDisk[UNIFIED_ZOLL]        = dRow[D_ZOLL];
       mappedDisk[UNIFIED_SET]         = dRow[D_SET];
       mappedDisk[UNIFIED_COMENT]      = finalComment;
       mappedDisk[UNIFIED_EINKAUF]     = finalEinkauf;
       mappedDisk[UNIFIED_PREIS]       = finalPreis;
       mappedDisk[UNIFIED_CLIENT]      = dRow[D_CLIENT] || "";
       mappedDisk[UNIFIED_EINKAUF_DAT] = dRow[D_EINKAUF_DAT] || "";
       mappedDisk[UNIFIED_VERKAUF_DAT] = finalDate;
       mappedDisk[UNIFIED_PHOTO]       = dRow[D_PHOTO] || "";

       var newDisksArchRow = appendArchiveRowFromUnified(archiveDisksSheet, mappedDisk);
       archiveDisksSheet.getRange(newDisksArchRow, 1, 1, archiveDisksSheet.getLastColumn()).setBackground("#dee2e6");
       disksRowsToDelete.push(d + 1);
       archivedCount++;
     }
   }
   disksRowsToDelete.forEach(function(rowNum) { disksSheet.deleteRow(rowNum); });
 }

 if (missingPriceWarnings.length > 0) {
   SpreadsheetApp.getUi().alert(
     "⚠️ УВАГА! Архівовано з ціною продажу = 0€:\n\n" + missingPriceWarnings.join("\n")
   );
 }

 if (archivedCount === 0) {
   SpreadsheetApp.getUi().alert("ℹ️ Немає рядків зі статусом продано (Продано / verkauft) для архівації.");
 } else {
   SpreadsheetApp.getUi().alert("✅ Успішно архівовано " + archivedCount + " позицій.");
 }
}

function archiveSoldAll() {
 archiveSold();
 try {
   if (typeof syncToWebsite === "function") syncToWebsite(true);
 } catch (siteErr) {
   console.error("Синхронізація Шини_сайт після архівації не вдалась: " + siteErr.message);
 }
 try {
   if (typeof syncAllToUnified === "function") syncAllToUnified();
 } catch (err) {
   console.error("Синхронізація Зведена_База після архівації не вдалась: " + err.message);
 }
}

// =============================================================================
//  🔧 МЕНЮ
// =============================================================================
function onOpen() {
 try { ensureAccountingSheet(); } catch (e) {}
 var menu = SpreadsheetApp.getUi().createMenu("🔧 Reifen-Tools")
   .addItem("📦 Архівувати продані (шини + диски)", "archiveSoldAll")
   .addItem("📊 Оновити Dashboard", "updateDashboard")
   .addItem("💶 Синхронізувати ціни (Tires → Диски)", "syncAllDiskPricesFromTires")
   .addItem("🔗 Синхронізувати статуси комплектів", "syncKomplettStatuses")
   .addItem("📒 Створити аркуш Бухгалтерія", "ensureAccountingSheet")
   .addItem("🔴 Червоний Preis якщо вище ринку", "preisMarktHighlight")
   .addItem("📐 Заповнити Markt_* (формула, без AI)", "marktBandsAuffuellenFormula")
   .addItem("🎨 Перефарбувати статуси (сірий/продано…)", "colorAllStatusRows");

 if (typeof syncAllToUnified === "function") {
   menu.addItem("🔄 Синхронізувати → Зведена_База", "syncAllToUnified");
 }
 if (typeof oneTimeSyncToWebsite === "function") {
   menu.addItem("🌐 Оновити Шини_сайт", "oneTimeSyncToWebsite");
 }
 menu.addItem("⏱ Увімкнути автооновлення сайту (5 хв)", "setupWebsiteSyncTrigger");

 menu.addToUi();
}

function preisMarktHighlight() {
 ensureMarktHeaders_();
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var sheet = ss.getSheetByName(SOURCE);
 if (!sheet || sheet.getLastRow() < 3) {
   SpreadsheetApp.getUi().alert("Немає даних у Tires.");
   return;
 }
 var last = sheet.getLastRow();
 for (var r = 3; r <= last; r++) {
   highlightPreisRow_(sheet, r);
 }
 SpreadsheetApp.getUi().alert(
   "Готово: червоним лише Preis > Markt_max (" + (last - 2) + " рядків). Інші ціни не чіпав."
 );
}

/**
 * Меню: для активних лотів без Markt_* — проста формула по радіусу
 * (без Gemini, щоб не навантажувати бот). Потім підсвітка.
 */
function marktBandsAuffuellenFormula() {
 ensureMarktHeaders_();
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var sheet = ss.getSheetByName(SOURCE);
 if (!sheet || sheet.getLastRow() < 3) return;

 var baseByR = {15: 100, 16: 160, 17: 250, 18: 380, 19: 550, 20: 650};
 var last = sheet.getLastRow();
 var filled = 0;
 for (var r = 3; r <= last; r++) {
   var status = String(sheet.getRange(r, T_STATUS + 1).getValue() || "").toLowerCase();
   if (isSoldStatus(status)) continue;
   var hasZiel = parsePrice(sheet.getRange(r, T_MARKT_ZIEL + 1).getValue()) > 0;
   if (hasZiel) continue;

   var zoll = String(sheet.getRange(r, T_ZOLL + 1).getValue() || "");
   var grosse = String(sheet.getRange(r, T_GROSSE + 1).getValue() || "");
   var m = (zoll + " " + grosse).toUpperCase().match(/R\s*(\d{2})/);
   if (!m) continue;
   var radius = parseInt(m[1], 10);
   var base = baseByR[radius] || 200;
   var marke = String(sheet.getRange(r, T_MARKE + 1).getValue() || "").toLowerCase();
   var mult = 1.0;
   if (/michelin|continental|pirelli|goodyear|bridgestone/.test(marke)) mult = 1.2;
   else if (/triangle|linglong|wanli|goodride|imperial/.test(marke)) mult = 0.8;
   var ziel = Math.round(base * mult);
   sheet.getRange(r, T_MARKT_MIN + 1).setValue(Math.round(ziel * 0.85));
   sheet.getRange(r, T_MARKT_ZIEL + 1).setValue(ziel);
   sheet.getRange(r, T_MARKT_MAX + 1).setValue(Math.round(ziel * 1.15));
   sheet.getRange(r, T_MARKT_SRC + 1).setValue("formula");
   filled++;
 }
 preisMarktHighlight();
 SpreadsheetApp.getUi().alert("Заповнено формулою: " + filled + " рядків (без AI).");
}
