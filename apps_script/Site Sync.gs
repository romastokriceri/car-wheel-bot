// =============================================================================
//  Site Sync.gs — лист «Шини_сайт» (публічний CSV для сайту)
// =============================================================================

function syncToWebsite() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var tiresSheet = ss.getSheetByName(SOURCE);
 if (!tiresSheet) return;

 var siteSheet = ss.getSheetByName(TARGET);
 if (!siteSheet) siteSheet = ss.insertSheet(TARGET);

 // ✅ Повне очищення листа — щоб не накопичувалось старе сміття
 siteSheet.clear();
 siteSheet.getRange(1, 1, 1, SITE_HEADERS.length)
   .setValues([SITE_HEADERS])
   .setFontWeight("bold")
   .setBackground("#37474f")
   .setFontColor("#ffffff");
 siteSheet.setFrozenRows(1);

 if (tiresSheet.getLastRow() <= 2) {
   ss.toast("⚠️ Шини_сайт: немає даних у Tires для синхронізації.", "Увага", 5);
   return;
 }

 var data = tiresSheet.getRange(3, 1, tiresSheet.getLastRow() - 2, tiresSheet.getLastColumn()).getValues();
 var output = [];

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
     preisFormatted
   ]);
 });

 if (output.length > 0) {
   siteSheet.getRange(2, 1, output.length, SITE_HEADERS.length).setValues(output);
 }

 siteSheet.autoResizeColumns(1, SITE_HEADERS.length);

 ss.toast("✅ Шини_сайт оновлено: " + output.length + " активних позицій (сірі та продані сховані)", "Готово", 6);
}


function oneTimeSyncToWebsite() {
 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var sourceSheet = ss.getSheetByName(SOURCE_SHEET_NAME);
  if (!sourceSheet) {
   throw new Error("Не знайдено головний лист з назвою '" + SOURCE_SHEET_NAME + "'");
 }

 // 1. Читаємо ВСІ дані з листа Tires
 var fullData = sourceSheet.getDataRange().getValues();
 if (fullData.length < 2) {
   ss.toast("Немає даних для копіювання", "Помилка");
   return;
 }

 // 2. Автоматично шукаємо рядок заголовка в Tires
 var headerRowIdx = -1;
 for (var i = 0; i < fullData.length; i++) {
   if (fullData[i].indexOf("ID") !== -1 || fullData[i].indexOf("Marke") !== -1) {
     headerRowIdx = i;
     break;
   }
 }

 if (headerRowIdx === -1) {
   throw new Error("Не вдалося автоматично знайти рядок заголовків у листі " + SOURCE_SHEET_NAME);
 }

 var sourceHeaders = fullData[headerRowIdx].map(function(h) { return String(h).trim(); });

 // Функція для пошуку індексу колонки
 var col = function(name) {
   var idx = sourceHeaders.indexOf(name);
   if (idx === -1) {
     if (name === "Größe") idx = sourceHeaders.indexOf("Grossee") !== -1 ? sourceHeaders.indexOf("Grossee") : sourceHeaders.indexOf("Große");
     if (name === "Zoll") idx = sourceHeaders.indexOf("Felgentyp") !== -1 ? sourceHeaders.indexOf("Felgentyp") : sourceHeaders.indexOf("RType");
     if (name === "Anzahl im Set") idx = sourceHeaders.indexOf("Set") !== -1 ? sourceHeaders.indexOf("Set") : sourceHeaders.indexOf("Количество");
     if (name === "Durchschnitt") idx = sourceHeaders.indexOf("Durchschnitt") !== -1 ? sourceHeaders.indexOf("Durchschnitt") : sourceHeaders.indexOf("Глубина");
     if (name === "Preis") idx = sourceHeaders.indexOf("Verkauf") !== -1 ? sourceHeaders.indexOf("Verkauf") : sourceHeaders.indexOf("Цена");
   }
   return idx;
 };

 var iStatus = col("Status");
 var iID     = col("ID");
 var iMarke   = col("Marke");
 var iModell  = col("Modell");
 var iGrosse  = col("Größe");
 var iZoll    = col("Zoll");
 var iDot     = col("Dot");
 var iSaison  = col("Saison");
 var iSet     = col("Anzahl im Set");
 var iDurch   = col("Durchschnitt");
 var iPreis   = col("Preis");

 if (iID === -1) throw new Error("В таблиці джерела не знайдено обов'язкову колонку 'ID'");

 // 3. Формуємо масив даних лише з потрібними сайту полями
 var output = [];
  for (var r = headerRowIdx + 1; r < fullData.length; r++) {
   var row = fullData[r];
   if (!row || row.length === 0) continue;

   var id = String(row[iID] || "").trim();
   if (!id) continue; // Пропускаємо порожні рядки

   // Очищення та нормалізація статусу
   var rawStatus = iStatus !== -1 ? String(row[iStatus] || "").trim() : "";
   if (isSoldStatus(rawStatus) || isGrauStatus(rawStatus)) continue;
   var finalStatus = statusLabelUk(rawStatus);

   var rawPreis = iPreis !== -1 ? row[iPreis] : "";
   var preisFormatted = "";
   if (rawPreis !== "") {
     var numPrice = parseFloat(String(rawPreis).replace(",", ".").replace(/[^\d.]/g, ""));
     if (!isNaN(numPrice) && numPrice > 0) {
       preisFormatted = numPrice.toFixed(2).replace(".", ",") + "€";
     } else {
       preisFormatted = String(rawPreis).trim();
     }
   }

   // Додаємо рядок
   output.push([
     finalStatus,
     id,
     iMarke  !== -1 ? String(row[iMarke]).trim()  : "",
     iModell !== -1 ? String(row[iModell]).trim() : "",
     joinGrosse(iGrosse !== -1 ? String(row[iGrosse]).trim() : "", iZoll !== -1 ? String(row[iZoll]).trim() : ""),
     iZoll   !== -1 ? String(row[iZoll]).trim()   : "",
     iDot    !== -1 ? String(row[iDot]).trim()    : "",
     iSaison !== -1 ? String(row[iSaison]).trim() : "",
     iSet    !== -1 ? String(row[iSet]).trim()    : "",
     iDurch  !== -1 ? String(row[iDurch]).trim()  : "",
     preisFormatted
   ]);
 }

 // 4. Записуємо результат у лист "Шини_сайт"
 var targetSheet = ss.getSheetByName(TARGET_SHEET_NAME);
 if (!targetSheet) {
   targetSheet = ss.insertSheet(TARGET_SHEET_NAME);
 }

 // Повне очищення перед новим записом
 targetSheet.clear();
  // Запис шапки із зсувом: починаємо з Рядка 1, Колонки 2 (це колонка B)
 targetSheet.getRange(1, 2, 1, SITE_HEADERS.length)
   .setValues([SITE_HEADERS])
   .setFontWeight("bold")
   .setBackground("#2c3e50")
   .setFontColor("#ffffff");
 targetSheet.setFrozenRows(1);

 // Запис очищених та провалідованих даних (починаємо з Рядка 2, Колонки 2 -> B2)
 if (output.length > 0) {
   targetSheet.getRange(2, 2, output.length, SITE_HEADERS.length).setValues(output);
   // Робимо колонку ID (тепер це колонка C, тобто 3-тя) текстовою
   targetSheet.getRange(2, 3, output.length, 1).setNumberFormat("@");
 }

 // Автоматично підганяємо ширину колонок починаючи з B (колонка 2)
 targetSheet.autoResizeColumns(2, SITE_HEADERS.length);

 ss.toast("Positions moved to column B! Перенесено " + output.length + " активних позицій праворуч.", "Готово", 8);
}
