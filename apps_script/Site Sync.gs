// =============================================================================
//  Site Sync.gs — лист «Шини_сайт» (публічний CSV для сайту)
// =============================================================================

function syncToWebsite(silent, spreadsheet) {
 var lock = LockService.getScriptLock();
 if (!lock.tryLock(5000)) throw new Error("Синхронізація сайту вже виконується; повторить наступний запуск.");
 try {
   syncToWebsiteLocked_(silent, spreadsheet || SpreadsheetApp.getActiveSpreadsheet());
 } finally {
   lock.releaseLock();
 }
}

function syncToWebsiteLocked_(silent, ss) {
 if (!ss) throw new Error("Не вдалося визначити таблицю для синхронізації сайту.");
 var tiresSheet = ss.getSheetByName(SOURCE);

 var siteSheet = ss.getSheetByName(TARGET);
 if (!siteSheet) siteSheet = ss.insertSheet(TARGET);

 var data = tiresSheet && tiresSheet.getLastRow() > 2
   ? tiresSheet.getRange(3, 1, tiresSheet.getLastRow() - 2, tiresSheet.getLastColumn()).getValues()
   : [];
 var output = [];
 var tireCount = 0;
 var diskCount = 0;

 data.forEach(function(row) {
   var id = String(row[T_ID] || "").trim();
   if (!id) return;
   if (!isOnWebsite(row[T_STATUS])) return;

   var preisVal = parsePrice(row[T_VERKAUF]);
   var preisFormatted = preisVal > 0 ? preisVal.toFixed(2).replace(".", ",") + "€" : "";

   output.push([
     statusLabelUk(row[T_STATUS]),
     padId4(id),
     row[T_MARKE]     || "",
     row[T_MODELL]    || "",
     joinGrosse(row[T_GROSSE], row[T_ZOLL]),
     row[T_ZOLL]      || "",
     row[T_DOT]       || "",
     row[T_SAISON]    || "",
     row[T_SET]       || "",
     row[T_DURCHSCHN] || "",
     preisFormatted,
     "Reifen"
   ]);
   tireCount++;
 });

 // Публікуємо також окремі диски: раніше синхронізація читала лише Tires.
 var disksSheet = ss.getSheetByName(SOURCE_DISKS);
 if (disksSheet && disksSheet.getLastRow() > 2) {
   var diskData = disksSheet.getRange(3, 1, disksSheet.getLastRow() - 2, disksSheet.getLastColumn()).getValues();
   diskData.forEach(function(row) {
     var id = String(row[D_ID] || "").trim();
     if (!id || !isOnWebsite(row[D_STATUS])) return;
     var price = parsePrice(row[D_VERKAUF]);
     output.push([
       statusLabelUk(row[D_STATUS]), padId4(id), row[D_REIFEN] || "", row[D_MODELL] || "",
       row[D_GROSSE] || "", row[D_ZOLL] || "", "", "", row[D_SET] || "", "",
       price > 0 ? price.toFixed(2).replace(".", ",") + "€" : "", "Диск"
     ]);
     diskCount++;
   });
 }

 // Очищаємо та перезаписуємо ціль лише після успішного читання обох джерел.
 siteSheet.clearContents();
 siteSheet.getRange(1, 1, 1, SITE_HEADERS.length)
   .setValues([SITE_HEADERS])
   .setFontWeight("bold")
   .setBackground("#37474f")
   .setFontColor("#ffffff");
 siteSheet.setFrozenRows(1);

 if (output.length > 0) {
   // IDs must remain text so 4-digit inventory IDs keep their leading zeroes.
   siteSheet.getRange(2, 2, output.length, 1).setNumberFormat("@");
   siteSheet.getRange(2, 1, output.length, SITE_HEADERS.length).setValues(output);
 }

 Logger.log("syncToWebsite: %s шин, %s дисків, %s всього", tireCount, diskCount, output.length);
 if (!silent) ss.toast("✅ Шини_сайт: " + tireCount + " шин + " + diskCount + " дисків синхронізовано", "Готово", 6);
}



// Backwards-compatible menu/trigger name. All paths use the same sync logic.
function oneTimeSyncToWebsite() {
  syncToWebsite();
}

// Запусти один раз через меню таблиці. Записи бота через Sheets API не
// викликають onEdit, тому time-driven trigger підхопить їх максимум за 5 хв.
function setupWebsiteSyncTrigger() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 if (!ss) throw new Error("Відкрий таблицю й повтори запуск із меню.");
 PropertiesService.getScriptProperties().setProperty("WEBSITE_SYNC_SPREADSHEET_ID", ss.getId());
 ScriptApp.getProjectTriggers().forEach(function(trigger) {
   if (trigger.getHandlerFunction() === "scheduledSyncToWebsite") ScriptApp.deleteTrigger(trigger);
 });
 ScriptApp.newTrigger("scheduledSyncToWebsite").timeBased().everyMinutes(5).create();
 ss.toast("Автооновлення сайту ввімкнено: синхронізація кожні 5 хвилин.", "Готово", 6);
}

function scheduledSyncToWebsite() {
 var spreadsheetId = PropertiesService.getScriptProperties().getProperty("WEBSITE_SYNC_SPREADSHEET_ID");
 if (!spreadsheetId) throw new Error("Спочатку запусти setupWebsiteSyncTrigger з меню таблиці.");
 syncToWebsite(true, SpreadsheetApp.openById(spreadsheetId));
}
