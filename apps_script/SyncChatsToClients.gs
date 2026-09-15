// =============================================================================
//  SyncChatsToClients.gs — Chats → Clients
//  Константи колонок Chats — у Config.gs
// =============================================================================

function syncChatsToClients() {
 var ss          = SpreadsheetApp.getActiveSpreadsheet();
 var chatsSheet  = ss.getSheetByName(CHATS_SHEET);
 var kundenSheet = ss.getSheetByName(KUNDEN_SHEET);

 if (!chatsSheet)  { SpreadsheetApp.getUi().alert("❌ Аркуш '" + CHATS_SHEET  + "' не знайдено."); return; }
 if (!kundenSheet) { SpreadsheetApp.getUi().alert("❌ Аркуш '" + KUNDEN_SHEET + "' не знайдено."); return; }

 var chatsData  = chatsSheet.getDataRange().getValues();
 var kundenData = kundenSheet.getDataRange().getValues();

 // ── Індекс: conv_id → рядок в Clients (шукаємо в колонці P "Notizen" де зберігаємо conv_id як тег) ──
 // Зберігаємо conv_id в кінці Notizen як "[cid:abc123]" — непомітно для користувача
 var existingConvIds = {};
 for (var i = 1; i < kundenData.length; i++) {
   var notiz = String(kundenData[i][K_NOTIZEN - 1] || "");
   var m = notiz.match(/\[cid:([^\]]+)\]/);
   if (m) existingConvIds[m[1]] = i + 1;
 }

 // ── Генератор CL-000001 ───────────────────────────────────
 var maxClNum = 0;
 for (var j = 1; j < kundenData.length; j++) {
   var cm = String(kundenData[j][0] || "").match(/^CL-(\d+)$/);
   if (cm) { var cn = parseInt(cm[1], 10); if (cn > maxClNum) maxClNum = cn; }
 }
 function nextKundenId() {
   maxClNum++;
   return "CL-" + padLeft(maxClNum, 6);
 }

 var hinzu = 0, updated = 0, skipped = 0;

 for (var r = 1; r < chatsData.length; r++) {
   var row = chatsData[r];

   // Фільтр ACTIVE / PAUSED
   var adStatus = String(row[C_AD_STATUS] || "").trim().toUpperCase();
   if (adStatus !== "ACTIVE" && adStatus !== "PAUSED") { skipped++; continue; }

   var convId      = String(row[C_CONV_ID]      || "").trim();
   var kaLink      = String(row[C_KA_LINK]      || "").trim();
   var outcome     = String(row[C_CHAT_OUTCOME] || "Offen").trim();
   var status      = OUTCOME_TO_STATUS[outcome] || "Neu";
   var prio        = OUTCOME_TO_PRIO[outcome]   || "LOW";
   var name        = String(row[C_CONTACT_NAME] || "").trim();
   var telefon     = String(row[C_TELEFON]      || "").trim();
   var plz         = String(row[C_PLZ]          || "").trim();
   var adTitle     = String(row[C_AD_TITLE]     || "").trim();
   var adId        = String(row[C_AD_ID]        || "").trim();
   var lastDate    = String(row[C_LAST_DATE]    || "").trim();
   var verhandlung = String(row[C_VERHANDLUNG]  || "").trim();
   var lastMsg     = String(row[C_LAST_MESSAGE] || "").trim();
   var unread      = Number(row[C_UNREAD] || 0);

   var kaufDat  = lastDate ? new Date(lastDate) : new Date();
   var rueckruf = new Date(kaufDat);
   rueckruf.setMonth(rueckruf.getMonth() + 11);

   var grosse      = extrahiereGrosse(adTitle) || "";
   var angebot     = grosse || adTitle.substring(0, 50);
   var lager       = grosse ? aufLager(ss, grosse) : "⏳ Prüfen";
   var wunschpreis = verhandlung ? parseFloat(verhandlung.replace(",", ".")) : "";
   var internalId = _findTiresId(ss, adTitle, grosse);

   // conv_id тегуємо в кінці нотатки (непомітно)
   var notizenBase = unread > 0 ? ("📬 " + unread + " ungelesen | " + lastMsg) : lastMsg;
   var notizen     = convId ? (notizenBase + " [cid:" + convId + "]") : notizenBase;

   if (convId && convId in existingConvIds) {
     // ── Оновлення ────────────────────────────────────────
     var tr = existingConvIds[convId];
     kundenSheet.getRange(tr, K_NAME,        1, 1).setValue(name);
     kundenSheet.getRange(tr, K_TEL,         1, 1).setValue(telefon);
     kundenSheet.getRange(tr, K_LINK,        1, 1).setValue(kaLink);
     kundenSheet.getRange(tr, K_STADT,       1, 1).setValue(plz);
     kundenSheet.getRange(tr, K_REIFEN_ID,   1, 1).setValue(internalId);
     kundenSheet.getRange(tr, K_GEKAUFT,     1, 1).setValue(adTitle);
     kundenSheet.getRange(tr, K_KAUFDAT,     1, 1).setValue(kaufDat).setNumberFormat("dd.mm.yyyy");
     kundenSheet.getRange(tr, K_RUECKRUF,    1, 1).setValue(rueckruf).setNumberFormat("dd.mm.yyyy");
     kundenSheet.getRange(tr, K_ANGEBOT,     1, 1).setValue(angebot);
     kundenSheet.getRange(tr, K_LAGER,       1, 1).setValue(lager);
     kundenSheet.getRange(tr, K_PRIO,        1, 1).setValue(prio);
     kundenSheet.getRange(tr, K_STATUS,      1, 1).setValue(status);
     kundenSheet.getRange(tr, K_NOTIZEN,     1, 1).setValue(notizen);
     kundenSheet.getRange(tr, K_WUNSCHPREIS, 1, 1).setValue(wunschpreis).setNumberFormat('0.00"€"');
     _syncColor(kundenSheet, tr, prio);
     updated++;

   } else {
     // ── Новий рядок ──────────────────────────────────────
     var zeile = [
       nextKundenId(),  // A  CL-000001
       name,            // B  Name
       telefon,         // C  Telefon
       kaLink,          // D  KA-Link
       plz,             // E  Stadt
       "",              // F  KBA
       internalId,      // G  Reifen-ID
       adTitle,         // H  Gekaufte Reifen
       kaufDat,         // I  Kaufdatum
       rueckruf,        // J  Rückrufdatum
       angebot,         // K  Angebot
       lager,           // L  Auf Lager
       prio,            // M  Priorität
       "Kleinanzeigen", // N  Quelle
       status,          // O  Status
       notizen,         // P  Notizen (містить [cid:...] тег)
       wunschpreis,     // Q  Wunschpreis (€)
       "",              // R  Rohgewinn (€)
       "",              // S  Zahlungsart
     ];

     kundenSheet.appendRow(zeile);
     var ir = kundenSheet.getLastRow();
     kundenSheet.getRange(ir, K_KAUFDAT).setNumberFormat("dd.mm.yyyy");
     kundenSheet.getRange(ir, K_RUECKRUF).setNumberFormat("dd.mm.yyyy");
     kundenSheet.getRange(ir, K_WUNSCHPREIS).setNumberFormat('0.00"€"');
     _syncColor(kundenSheet, ir, prio);

     if (convId) existingConvIds[convId] = ir;
     hinzu++;
   }
 }

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "✅ Додано: " + hinzu + " | Оновлено: " + updated + " | Пропущено (DELETED): " + skipped,
   "Chats → Clients", 7
 );
 Logger.log("syncChatsToClients: +" + hinzu + " new, " + updated + " updated, " + skipped + " skipped");
}

function resyncChatsToClients() { syncChatsToClients(); }

function _syncColor(sheet, row, prio) {
 var bg = SYNC_FARBEN[prio] || null;
 if (bg) sheet.getRange(row, 1, 1, 19).setBackground(bg);
}

// ════════════════════════════════════════════════════════════
//  🔍 _findTiresId — пошук внутрішнього ID з Tires
//  adTitle: "4x Bridgestone 245/45 R18 100Y Sommerreifen"
//  → Bridgestone + 245/45 R18 → шукає в Tires → повертає ID (6, 33...)
// ════════════════════════════════════════════════════════════
function _findTiresId(ss, adTitle, grosse) {
 var tiresSheet = ss.getSheetByName(SOURCE);
 if (!tiresSheet || !adTitle) return "";

 var title = adTitle.toLowerCase().trim();
 var data  = tiresSheet.getDataRange().getValues();

 // ── Нормалізація розміру: "245/45 R18" і "245/45R18" → "245/45r18" ──────
 function normGrosse(s) {
   return String(s || "").toLowerCase()
     .replace(/\s+/g, "")   // прибираємо всі пробіли
     .replace(/zr/g, "r");  // ZR → R (Tracmax 205/45 ZR16)
 }

 var grosseNorm = normGrosse(grosse);

 // ── Витягуємо розмір прямо з adTitle якщо grosse порожній ────────────────
 if (!grosseNorm) {
   var sizeMatch = title.match(/(\d{3}\/\d{2,3}\s*[zr]{0,1}r\d{2})/i);
   if (sizeMatch) grosseNorm = normGrosse(sizeMatch[1]);
 }

 // ── Список відомих марок ──────────────────────────────────────────────────
 var marken = [
   "michelin", "bridgestone", "continental", "goodyear", "hankook",
   "pirelli", "dunlop", "falken", "kumho", "yokohama", "nokian", "toyo",
   "vredestein", "cooper", "uniroyal", "nexen", "barum", "semperit",
   "linglong", "tracmax", "goodride", "pereli", "artec", "maxxis",
   "goodride", "bfgoodrich", "kleber"
 ];

 var matchedMarke = "";
 for (var m = 0; m < marken.length; m++) {
   if (title.indexOf(marken[m]) !== -1) {
     matchedMarke = marken[m];
     break;
   }
 }

 // ── Також пробуємо витягти Modell з adTitle ───────────────────────────────
 // "Hankook Ventus Prime 4" → "ventus prime 4"
 // "Bridgestone Turanza T005" → "turanza t005"
 var matchedModell = "";
 if (matchedMarke) {
   var afterMarke = title.split(matchedMarke)[1] || "";
   // Беремо перші 1-3 слова після марки (до розміру або цифр типу "4x")
   var modellMatch = afterMarke.trim().match(/^([a-zäöüß\s\-]{3,30}?)(?=\s*\d{3}\/|\s*\d+x|\s*$)/i);
   if (modellMatch) matchedModell = modellMatch[1].trim().toLowerCase();
 }

 var bestRow   = null;
 var bestScore = -1;

 for (var i = 1; i < data.length; i++) {
   var tId     = String(data[i][T_ID]     || "").trim();
   var tMarke  = String(data[i][T_MARKE]  || "").toLowerCase().trim();
   var tModell = String(data[i][T_MODELL] || "").toLowerCase().trim();
   var tGrosse = normGrosse(data[i][T_GROSSE]);
   var tStatus = String(data[i][T_STATUS] || "").toLowerCase();

   if (!tId) continue;

   var score = 0;

   // Збіг розміру — найважливіший критерій
   if (grosseNorm && tGrosse === grosseNorm) score += 4;

   // Збіг марки
   if (matchedMarke && tMarke === matchedMarke) score += 3;

   // Збіг моделі (часткове співпадіння)
   if (matchedModell && tModell && tModell.indexOf(matchedModell.split(" ")[0]) !== -1) score += 2;

   // Нічого не знайшли — пропускаємо
   if (score === 0) continue;

   // Перевага: шина не продана
   if (tStatus !== "продано" && tStatus !== "sold") score += 1;

   if (score > bestScore) {
     bestScore = score;
     bestRow   = tId;
   }
 }

 return bestRow || "";
}

// ════════════════════════════════════════════════════════════
//  📐 extrahiereGrosse — витягує розмір з назви оголошення
//  "4x Bridgestone 245/45 R18 100Y Sommerreifen" → "245/45 R18"
// ════════════════════════════════════════════════════════════
function extrahiereGrosse(adTitle) {
 if (!adTitle) return "";
 // Шукаємо паттерн: 205/55 R16 або 205/55R16 або 205/45 ZR16
 var m = adTitle.match(/(\d{3}\/\d{2,3}\s*[ZzRr]{0,2}[Rr]\d{2})/);
 return m ? m[1].trim() : "";
}

// ════════════════════════════════════════════════════════════
//  🏭 aufLager — перевіряє чи є такий розмір в Tires (статус ≠ Продано)
// ════════════════════════════════════════════════════════════
function aufLager(ss, grosse) {
 if (!grosse) return "⏳ Prüfen";
 var tiresSheet = ss.getSheetByName(SOURCE);
 if (!tiresSheet) return "⏳ Prüfen";

 function normG(s) {
   return String(s || "").toLowerCase().replace(/\s+/g, "").replace(/zr/g, "r");
 }

 var grosseNorm = normG(grosse);
 var data = tiresSheet.getDataRange().getValues();

 for (var i = 1; i < data.length; i++) {
   var tStatus = String(data[i][T_STATUS] || "").toLowerCase();
   var tGrosse = normG(joinGrosse(data[i][T_GROSSE], data[i][T_ZOLL]));
   if (tGrosse === grosseNorm && isActiveStock(data[i][T_STATUS])) {
     return "✅ Ja";
   }
 }
 return "❌ Nein";
}
