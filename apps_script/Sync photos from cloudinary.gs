// =============================================================================
//  Sync photos from cloudinary.gs — аркуш Photos з Cloudinary
// =============================================================================

function syncPhotosFromCloudinary() {
 var props      = PropertiesService.getScriptProperties();
 var cloudName  = props.getProperty("CLOUDINARY_CLOUD_NAME");
 var apiKey     = props.getProperty("CLOUDINARY_API_KEY");
 var apiSecret  = props.getProperty("CLOUDINARY_API_SECRET");

 if (!cloudName || !apiKey || !apiSecret) {
   throw new Error(
     "Встанови CLOUDINARY_CLOUD_NAME / CLOUDINARY_API_KEY / CLOUDINARY_API_SECRET " +
     "у Project Settings → Script Properties перед запуском."
   );
 }

 Logger.log("Запитую список файлів у Cloudinary (tires/)...");
 var resources = fetchAllCloudinaryResources_(cloudName, apiKey, apiSecret);
 Logger.log("Знайдено " + resources.length + " файлів у Cloudinary.");

 var rows = resources
   .map(parseResource_)
   .filter(Boolean)
   .sort(sortRows_);

 Logger.log("З них валідних (відповідають патерну tires/{id}/{id}_{quick|N}): " + rows.length);

 writeToSheet_(rows);
 Logger.log("✅ Готово. Аркуш \"" + PHOTOS_SHEET + "\" перезаписано — " + rows.length + " рядків.");
}

// ── Пагінований запит до Cloudinary Admin API ───────────────────────────────
function fetchAllCloudinaryResources_(cloudName, apiKey, apiSecret) {
 var authHeader = "Basic " + Utilities.base64Encode(apiKey + ":" + apiSecret);
 var allResources  = [];
 var nextCursor    = null;
 var page          = 0;

 do {
   page++;
   var url = "https://api.cloudinary.com/v1_1/" + cloudName + "/resources/image"
     + "?type=upload&prefix=" + encodeURIComponent(FOLDER_PREFIX) + "&max_results=500";
   if (nextCursor) url += "&next_cursor=" + encodeURIComponent(nextCursor);

   var resp = UrlFetchApp.fetch(url, {
     method: "get",
     headers: { Authorization: authHeader },
     muteHttpExceptions: true
   });

   if (resp.getResponseCode() !== 200) {
     throw new Error(
       "Cloudinary API error (сторінка " + page + "): " + resp.getResponseCode() + " " + resp.getContentText()
     );
   }

   var data = JSON.parse(resp.getContentText());
   allResources = allResources.concat(data.resources || []);
   nextCursor   = data.next_cursor || null;

   Logger.log("  Сторінка " + page + ": +" + ((data.resources || []).length) + " файлів" +
              (nextCursor ? " (є ще)" : " (остання)"));

 } while (nextCursor);

 return allResources;
}

// ── Парсимо public_id → Tire_ID / Type / Index ──────────────────────────────
// public_id виглядає як "tires/0052/0052_quick" або "tires/0052/0052_3"
function parseResource_(resource) {
 var m = resource.public_id.match(/^tires\/(\d+)\/\d+_(quick|\d+)$/i);
 if (!m) {
   Logger.log("  ⚠️ Пропущено (не відповідає патерну): " + resource.public_id);
   return null;
 }

 var folderId = m[1];
 var suffix    = m[2];
 var tireId    = padId4(folderId);
 var type      = suffix === "quick" ? "quick" : "gallery";
 var index     = suffix === "quick" ? 0 : parseInt(suffix, 10);

 var uploadedAt = resource.created_at
   ? Utilities.formatDate(new Date(resource.created_at), "GMT", "yyyy-MM-dd HH:mm")
   : "";

 var kaReady = (resource.width === 1600 && resource.height === 1200) ? "TRUE" : "FALSE";

 return [
   tireId,
   type,
   resource.public_id,
   resource.secure_url,
   uploadedAt,
   "FALSE",
   index,
   kaReady
 ];
}

// ── Сортуємо: за Tire_ID (числово), потім quick перед gallery, потім за Index ─
function sortRows_(a, b) {
 var idA = parseInt(a[0], 10), idB = parseInt(b[0], 10);
 if (idA !== idB) return idA - idB;
 if (a[1] !== b[1]) return a[1] === "quick" ? -1 : 1;
 return a[6] - b[6];
}

// ── Перезаписуємо аркуш Photos (зберігаючи заголовок на рядку 3) ───────────
function writeToSheet_(rows) {
 var ss    = SpreadsheetApp.getActiveSpreadsheet();
 var sheet = ss.getSheetByName(PHOTOS_SHEET);
 if (!sheet) throw new Error("Аркуш \"" + PHOTOS_SHEET + "\" не знайдено в цій таблиці");

 // Очищаємо всі дані ПІСЛЯ заголовка (рядок 3), лишаємо заголовок і
 // порожні рядки 1-2 недоторканими
 var lastRow = sheet.getLastRow();
 if (lastRow >= FIRST_DATA_ROW) {
   sheet.getRange(FIRST_DATA_ROW, 1, lastRow - FIRST_DATA_ROW + 1, sheet.getLastColumn())
     .clearContent();
 }

 if (rows.length === 0) {
   Logger.log("⚠️ Жодного валідного файлу не знайдено — нічого записувати.");
   return;
 }

 // Записуємо з колонки B (колонка A лишається порожньою службовою —
 // саме так влаштовані старі коректні рядки в таблиці)
 sheet.getRange(FIRST_DATA_ROW, 2, rows.length, rows[0].length).setValues(rows);
}


/**
* ── Допоміжна функція: перевірити, скільки і яких файлів бачить Cloudinary,
*    БЕЗ запису в таблицю. Корисно прогнати перед реальним sync.
