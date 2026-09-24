// =============================================================================
//  Sync photos from cloudinary.gs — аркуш Photos з Cloudinary
//
//  Примітка: бот при натисканні «ℹ️ Склад / фото» робить той самий синк
//  через Python (photos_sheet.sync_photos_from_cloudinary). Цей скрипт —
//  ручний запуск з редактора Apps Script, якщо треба без бота.
//  Used_In_Post зберігається за Cloudinary_ID (раніше завжди скидався в FALSE).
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

 var usedMap = readUsedInPostMap_();

 var rows = resources
   .map(function(r) { return parseResource_(r, usedMap); })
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

/** Мапа Cloudinary_ID → Used_In_Post зі старого аркуша (щоб не затерти TRUE). */
function readUsedInPostMap_() {
 var ss    = SpreadsheetApp.getActiveSpreadsheet();
 var sheet = ss.getSheetByName(PHOTOS_SHEET);
 var map   = {};
 if (!sheet) return map;
 var values = sheet.getDataRange().getValues();
 var headerRow = findPhotosHeaderRow_(values);
 for (var i = headerRow; i < values.length; i++) {
   // 0-based: A=0 B=1 C=2 D=3 … G=6 Used_In_Post
   var cloudId = String(values[i][3] || "").trim();
   var used    = String(values[i][6] || "").trim().toUpperCase();
   if (cloudId && (used === "TRUE" || used === "1" || used === "YES")) {
     map[cloudId] = "TRUE";
   }
 }
 return map;
}

function findPhotosHeaderRow_(values) {
 for (var i = 0; i < values.length; i++) {
   var cell = String(values[i][1] || "").trim().toLowerCase();
   if (cell === "tire_id" || cell === "tire id") return i;
 }
 return Math.max(0, (PHOTOS_HEADER_ROW || 3) - 1);
}

// ── Парсимо public_id → Tire_ID / Type / Index ──────────────────────────────
// public_id виглядає як "tires/0052/0052_quick" або "tires/0052/0052_3"
function parseResource_(resource, usedMap) {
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
 var used = (usedMap && usedMap[resource.public_id] === "TRUE") ? "TRUE" : "FALSE";

 return [
   tireId,
   type,
   resource.public_id,
   resource.secure_url,
   uploadedAt,
   used,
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

// ── Перезаписуємо аркуш Photos (заголовок знаходимо динамічно) ───────────────
function writeToSheet_(rows) {
 var ss    = SpreadsheetApp.getActiveSpreadsheet();
 var sheet = ss.getSheetByName(PHOTOS_SHEET);
 if (!sheet) throw new Error("Аркуш \"" + PHOTOS_SHEET + "\" не знайдено в цій таблиці");

 var values = sheet.getDataRange().getValues();
 var headerIdx0 = findPhotosHeaderRow_(values); // 0-based
 var headerRow  = headerIdx0 + 1;               // 1-based
 var firstData  = headerRow + 1;

 // Заголовок B–I
 sheet.getRange(headerRow, 2, 1, 8).setValues([[
   "Tire_ID", "Type", "Cloudinary_ID", "URL",
   "Uploaded_At", "Used_In_Post", "Index", "KA_Ready"
 ]]);

 var lastRow = sheet.getLastRow();
 if (lastRow >= firstData) {
   sheet.getRange(firstData, 1, lastRow - firstData + 1, sheet.getLastColumn())
     .clearContent();
 }

 if (rows.length === 0) {
   Logger.log("⚠️ Жодного валідного файлу не знайдено — нічого записувати.");
   return;
 }

 // Записуємо з колонки B (колонка A лишається порожньою службовою)
 sheet.getRange(firstData, 2, rows.length, rows[0].length).setValues(rows);
}
