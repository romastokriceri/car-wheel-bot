// =============================================================================
//  Clients.gs — CRM (аркуш Clients)
// =============================================================================

function genKundenId() {
 return "CL-" + Date.now().toString().slice(-6);
}

function normTel(tel) {
 if (!tel) return "";
 return String(tel).replace(/\s/g, "");
}

function getRueckrufdatum(kaufDat, saison) {
 var d    = kaufDat instanceof Date ? kaufDat : new Date();
 var jahr = d.getFullYear();
 if (saison === "Sommer") return new Date(jahr + 1, 2, 1);
 if (saison === "Winter") {
   var rufJahr = d.getMonth() >= 9 ? jahr + 1 : jahr;
   return new Date(rufJahr, 8, 1);
 }
 var r = new Date(d);
 r.setMonth(r.getMonth() + 11);
 return r;
}

function getEntfernungKm(stadt) {
 if (!stadt) return 999;
 var nahOrte = ["Berlin", "Potsdam", "Hamburg"];
 return nahOrte.indexOf(stadt) !== -1 ? 15 : 80;
}

function berechnePrio(verkaufPreis, istWiederholungFlag, entfernungKm) {
 if (istWiederholungFlag) return "VIP";
 var score = 0;
 if      (verkaufPreis >= 500) score += 4;
 else if (verkaufPreis >= 300) score += 3;
 else if (verkaufPreis >= 150) score += 2;
 else                          score += 1;
 if      (entfernungKm <= 15) score += 3;
 else if (entfernungKm <= 40) score += 2;
 else if (entfernungKm <= 80) score += 1;
 if (score >= 6) return "HIGH";
 if (score >= 4) return "MED";
 return "LOW";
}

function zeileFaerben(sheet, row, prio) {
 var farben = { VIP: "#e8d5f5", HIGH: "#fce8e6", MED: "#fff8e1", LOW: "#f1f8e9" };
 var bg = farben[prio] || null;
 if (bg) sheet.getRange(row, 1, 1, 19).setBackground(bg);
}

function istWiederholung(kundenSheet, tel) {
 if (!tel) return false;
 var norm = normTel(tel);
 var data = kundenSheet.getDataRange().getValues();
 for (var i = 1; i < data.length; i++) {
   if (normTel(String(data[i][K_TEL - 1])) === norm) return true;
 }
 return false;
}

function reifenIdExistiert(kundenSheet, reifenId) {
 if (!reifenId) return false;
 var data = kundenSheet.getDataRange().getValues();
 for (var i = 1; i < data.length; i++) {
   if (String(data[i][K_REIFEN_ID - 1]) === String(reifenId)) return true;
 }
 return false;
}

// ════════════════════════════════════════════════════════════
//  ВИПРАВЛЕНО: нормалізація рядків перед порівнянням
// ════════════════════════════════════════════════════════════

function getRohgewinn(ss, reifenId) {
 if (!reifenId) return "";

 var tires = ss.getSheetByName(SOURCE);
 if (tires) {
   var td = tires.getDataRange().getValues();
   for (var i = 1; i < td.length; i++) {
     if (String(td[i][T_ID]) === String(reifenId)) {
       var vk = parsePrice(td[i][T_VERKAUF]);
       var ek = parsePrice(td[i][T_EINKAUF]);
       return (vk > 0 || ek > 0) ? vk - ek : "";
     }
   }
 }

 var archiv = ss.getSheetByName(ARCHIV_SHEET);
 if (archiv) {
   var ad = archiv.getDataRange().getValues();
   for (var j = 1; j < ad.length; j++) {
     if (String(ad[j][T_ID]) === String(reifenId)) {
       var avk = parsePrice(ad[j][T_VERKAUF]);
       var aek = parsePrice(ad[j][T_EINKAUF]);
       return (avk > 0 || aek > 0) ? avk - aek : "";
     }
   }
 }

 return "";
}

// ════════════════════════════════════════════════════════════
//  📋 ІНІЦІАЛІЗАЦІЯ АРКУША CLIENTS
// ════════════════════════════════════════════════════════════
function kundenSheetInitialisieren() {
 var ss       = SpreadsheetApp.getActiveSpreadsheet();
 var existing = ss.getSheetByName(KUNDEN_SHEET);

 if (existing) {
   var ui  = SpreadsheetApp.getUi();
   var res = ui.alert(
     "⚠️ Аркуш вже існує",
     "Аркуш '" + KUNDEN_SHEET + "' буде ВИДАЛЕНО і створено заново. Продовжити?",
     ui.ButtonSet.YES_NO
   );
   if (res !== ui.Button.YES) return;
   ss.deleteSheet(existing);
 }

 var sheet = ss.insertSheet(KUNDEN_SHEET);

 var header = [
   "Kunden-ID", "Name", "Telefon", "KA-Link", "Stadt", "KBA",
   "Reifen-ID", "Gekaufte Reifen", "Kaufdatum", "Rückrufdatum",
   "Angebot", "Auf Lager", "Priorität", "Quelle", "Status",
   "Notizen", "Wunschpreis (€)", "Rohgewinn (€)",
 ];

 var headerRange = sheet.getRange(1, 1, 1, header.length);
 headerRange.setValues([header])
   .setBackground("#263238")
   .setFontColor("#ffffff")
   .setFontWeight("bold")
   .setFontSize(10);

 var breiten = [100, 150, 130, 220, 100, 100, 100, 220, 100, 110, 180, 90, 80, 130, 120, 200, 110, 110];
 breiten.forEach(function(b, i) { sheet.setColumnWidth(i + 1, b); });
 sheet.setFrozenRows(1);

 sheet.getRange(2, K_STATUS, 1000, 1).setDataValidation(
   SpreadsheetApp.newDataValidation()
     .requireValueInList(["Neu", "Lead", "Kontaktiert", "Verkauft", "Kein Interesse"], true).build()
 );
 sheet.getRange(2, K_PRIO, 1000, 1).setDataValidation(
   SpreadsheetApp.newDataValidation()
     .requireValueInList(["VIP", "HIGH", "MED", "LOW"], true).build()
 );
 sheet.getRange(2, K_QUELLE, 1000, 1).setDataValidation(
   SpreadsheetApp.newDataValidation()
     .requireValueInList(["Kleinanzeigen", "Freund", "Direkt", "Sonstige"], true).build()
 );

 sheet.getRange(2, K_KAUFDAT,      1000, 1).setNumberFormat("dd.mm.yyyy");
 sheet.getRange(2, K_RUECKRUF,     1000, 1).setNumberFormat("dd.mm.yyyy");
 sheet.getRange(2, K_WUNSCHPREIS,  1000, 1).setNumberFormat("0.00\"€\"");
 sheet.getRange(2, K_ROHGEWINN,    1000, 1).setNumberFormat("0.00\"€\"");

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "✅ Аркуш '" + KUNDEN_SHEET + "' успішно створено.",
   "Clients CRM", 4
 );
}


// ════════════════════════════════════════════════════════════
//  🔄 СИНХРОНІЗАЦІЯ ПРОДАЖІВ TIRES → CLIENTS
// ════════════════════════════════════════════════════════════
function verkaeufeSynchronisieren() {
 var ss          = SpreadsheetApp.getActiveSpreadsheet();
 var tiresSheet  = ss.getSheetByName(SOURCE);
 var kundenSheet = ss.getSheetByName(KUNDEN_SHEET);

 if (!tiresSheet) {
   SpreadsheetApp.getUi().alert("❌ Аркуш '" + SOURCE + "' не знайдено."); return;
 }
 if (!kundenSheet) {
   SpreadsheetApp.getUi().alert("❌ Аркуш '" + KUNDEN_SHEET + "' не знайдено. Спочатку ініціалізуйте його."); return;
 }

 var tiresData = tiresSheet.getDataRange().getValues();
 var hinzu     = 0;

 for (var i = 1; i < tiresData.length; i++) {
   var row = tiresData[i];
   if (!isSoldStatus(row[T_STATUS])) continue;

   var reifenId = String(row[T_ID] || "").trim();
   if (!reifenId || reifenIdExistiert(kundenSheet, reifenId)) continue;

   var kaufDat   = row[T_DATUM_VERK] ? new Date(row[T_DATUM_VERK]) : new Date();
   var saison    = String(row[T_SAISON]  || "");
   var grosse    = String(row[T_GROSSE]  || "").trim();
   var marke     = String(row[T_MARKE]   || "").trim();
   var modell    = String(row[T_MODELL]  || "").trim();
   var kaLink    = String(row[T_KA_LINK] || "").trim();
   var vkPreis   = parsePrice(row[T_VERKAUF]);
   var ekPreis   = parsePrice(row[T_EINKAUF]);
   var rohgewinn = (vkPreis > 0 || ekPreis > 0) ? (vkPreis - ekPreis) : "";

   var rueckruf  = getRueckrufdatum(kaufDat, saison);
   var lager     = aufLager(ss, grosse);
   var angebot   = (saison === "Sommer" ? "Winter" : "Sommer") + " " + grosse;
   var prio      = berechnePrio(vkPreis, false, 999);
   var quelle    = kaLink.indexOf("kleinanzeigen.de") !== -1 ? "Kleinanzeigen" : "Sonstige";

   var neueZeile = [
     genKundenId(), "", "", kaLink, "", "", reifenId,
     [marke, modell, grosse].filter(Boolean).join(" "),
     kaufDat, rueckruf, angebot, lager, prio, quelle,
     "Neu", "", "", rohgewinn,
   ];

   kundenSheet.appendRow(neueZeile);
   var insertedRow = kundenSheet.getLastRow();
   zeileFaerben(kundenSheet, insertedRow, prio);

   if (kaLink && kaLink.indexOf("kleinanzeigen.de") !== -1) {
     try { kundeAnreichernByRow(kundenSheet, insertedRow, kaLink, ss); }
     catch (err) { Logger.log("KA Enrich Fehler: " + err); }
   }

   hinzu++;
 }

 var lastRow = Math.max(kundenSheet.getLastRow() - 1, 1);
 kundenSheet.getRange(2, K_KAUFDAT,  lastRow, 1).setNumberFormat("dd.mm.yyyy");
 kundenSheet.getRange(2, K_RUECKRUF, lastRow, 1).setNumberFormat("dd.mm.yyyy");

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "Додано клієнтів: " + hinzu,
   "Синхронізація завершена", 5
 );
}


// ════════════════════════════════════════════════════════════
//  📦 ОНОВЛЕННЯ ЗАЛИШКІВ НА СКЛАДІ
//  ВИПРАВЛЕНО: використовуємо extrahiereGrosse() замість .split(" ").pop()
// ════════════════════════════════════════════════════════════
function lagerbestandAktualisieren() {
 var ss          = SpreadsheetApp.getActiveSpreadsheet();
 var kundenSheet = ss.getSheetByName(KUNDEN_SHEET);
 if (!kundenSheet) return;

 var data = kundenSheet.getDataRange().getValues();
 for (var i = 1; i < data.length; i++) {
   var grosse = null;

   // 1) Шукаємо розмір у колонці Angebot (наприклад "Winter 245/45 R18")
   var angebotText = String(data[i][K_ANGEBOT - 1] || "");
   grosse = extrahiereGrosse(angebotText);

   // 2) Якщо не знайшли — шукаємо в Gekaufte Reifen (наприклад "Bridgestone Turanza T005 245/45 R18")
   if (!grosse) {
     var reifenText = String(data[i][K_GEKAUFT - 1] || "");
     grosse = extrahiereGrosse(reifenText);
   }

   if (!grosse) continue;
   kundenSheet.getRange(i + 1, K_LAGER).setValue(aufLager(ss, grosse));
 }

 SpreadsheetApp.getActiveSpreadsheet().toast("✅ Залишки оновлено!", "Clients CRM", 3);
}


// ════════════════════════════════════════════════════════════
//  💰 ОНОВЛЕННЯ ВАЛОВОГО ПРИБУТКУ
// ════════════════════════════════════════════════════════════
function rohgewinnAktualisieren() {
 var ss          = SpreadsheetApp.getActiveSpreadsheet();
 var kundenSheet = ss.getSheetByName(KUNDEN_SHEET);
 if (!kundenSheet) return;

 var data    = kundenSheet.getDataRange().getValues();
 var updated = 0;

 for (var i = 1; i < data.length; i++) {
   var reifenId = String(data[i][K_REIFEN_ID - 1] || "").trim();
   if (!reifenId) continue;
   var gewinn = getRohgewinn(ss, reifenId);
   kundenSheet.getRange(i + 1, K_ROHGEWINN).setValue(gewinn);
   if (gewinn !== "") updated++;
 }

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "✅ Валовий прибуток оновлено: " + updated + " записів",
   "Clients CRM", 3
 );
}


// ════════════════════════════════════════════════════════════
//  🔍 ПЕРЕВІРКА БАЖАНОЇ ЦІНИ + EMAIL
// ════════════════════════════════════════════════════════════
function wunschpreisMatchPruefen() {
 var ss          = SpreadsheetApp.getActiveSpreadsheet();
 var kundenSheet = ss.getSheetByName(KUNDEN_SHEET);
 var tiresSheet  = ss.getSheetByName(SOURCE);
 if (!kundenSheet || !tiresSheet) return;

 var kundenData = kundenSheet.getDataRange().getValues();
 var tiresData  = tiresSheet.getDataRange().getValues();

 // Індекс доступних шин: { grosseNorm → [{marke, modell, preis, id, grosseOrig}] }
 var verfuegbar = {};
 for (var t = 1; t < tiresData.length; t++) {
   var tRow = tiresData[t];
   if (isActiveStock(tRow[T_STATUS])) {
   var tGrosse = String(tRow[T_GROSSE] || "").trim();
   if (!tGrosse) continue;
   // ВИПРАВЛЕНО: нормалізуємо ключ
   var tGrosseNorm = tGrosse.replace(/\s+/g, "").toLowerCase();
   var tPreis = parsePrice(tRow[T_VERKAUF]);
   if (!verfuegbar[tGrosseNorm]) verfuegbar[tGrosseNorm] = [];
   verfuegbar[tGrosseNorm].push({
     marke:      String(tRow[T_MARKE]  || "").trim(),
     modell:     String(tRow[T_MODELL] || "").trim(),
     preis:      tPreis,
     id:         String(tRow[T_ID]     || "").trim(),
     grosseOrig: tGrosse,
   });
   }
 }

 var treffer = [];

 for (var k = 1; k < kundenData.length; k++) {
   var kRow    = kundenData[k];
   var kStatus = String(kRow[K_STATUS - 1] || "");
   if (kStatus === "Verkauft" || kStatus === "Kein Interesse") continue;

   var kWunsch = parsePrice(kRow[K_WUNSCHPREIS - 1]);
   if (kWunsch <= 0) continue;

   var grosse = extrahiereGrosse(String(kRow[K_ANGEBOT - 1] || ""))
             || extrahiereGrosse(String(kRow[K_NOTIZEN - 1] || ""));
   if (!grosse) continue;

   // ВИПРАВЛЕНО: нормалізуємо при пошуку
   var grosseNorm = grosse.replace(/\s+/g, "").toLowerCase();
   var passend = (verfuegbar[grosseNorm] || []).filter(function(r) {
     return r.preis > 0 && r.preis <= kWunsch;
   });
   if (passend.length === 0) continue;

   kundenSheet.getRange(k + 1, K_LAGER).setValue("✅ Ja");

   passend.forEach(function(r) {
     treffer.push({
       name:     String(kRow[K_NAME - 1] || "Unbekannt").trim(),
       tel:      String(kRow[K_TEL  - 1] || "—").trim(),
       grosse:   r.grosseOrig,
       wunsch:   kWunsch,
       marke:    r.marke,
       modell:   r.modell,
       preis:    r.preis,
       reifenId: r.id,
     });
   });
 }

 if (treffer.length === 0) {
   SpreadsheetApp.getActiveSpreadsheet().toast("Збігів не знайдено.", "Перевірка цін", 4);
   return;
 }

 // Email
 var betreff = "🔔 CRM: " + treffer.length + " Reifen-Treffer für Leads";
 var body    = "Hallo,\n\nFolgende Leads haben passende Reifen im Lager:\n\n";
 body += "─────────────────────────────────\n";
 treffer.forEach(function(t) {
   body += "👤 Kunde:     " + t.name    + "\n";
   body += "📞 Telefon:   " + t.tel     + "\n";
   body += "🔍 Wunsch:    " + t.grosse  + " bis " + t.wunsch.toFixed(2)  + "€\n";
   body += "✅ Verfügbar: " + t.marke   + " " + t.modell + " " + t.grosse + " — " + t.preis.toFixed(2) + "€\n";
   body += "🆔 Reifen-ID: " + t.reifenId + "\n";
   body += "─────────────────────────────────\n";
 });
 body += "\nBitte Kunden kontaktieren!\n\nDein CRM-System";

 var html = "<h2>🔔 " + treffer.length + " Reifen-Treffer</h2>";
 html += "<table border='1' cellpadding='6' cellspacing='0' style='border-collapse:collapse;font-family:Arial;font-size:13px'>";
 html += "<tr style='background:#263238;color:white'><th>Kunde</th><th>Telefon</th><th>Größe</th><th>Wunschpreis</th><th>Verfügbar</th><th>Preis</th><th>ID</th></tr>";
 treffer.forEach(function(t, idx) {
   var bg = idx % 2 === 0 ? "#f5f5f5" : "#ffffff";
   html += "<tr style='background:" + bg + "'><td>" + t.name + "</td><td>" + t.tel + "</td><td>" + t.grosse + "</td>";
   html += "<td>" + t.wunsch.toFixed(2) + "€</td><td>" + t.marke + " " + t.modell + "</td>";
   html += "<td style='color:green;font-weight:bold'>" + t.preis.toFixed(2) + "€</td><td>" + t.reifenId + "</td></tr>";
 });
 html += "</table><br><p>Bitte Kunden kontaktieren! ✅</p>";

 try { MailApp.sendEmail({ to: NOTIFY_EMAIL, subject: betreff, body: body, htmlBody: html }); }
 catch (err) { Logger.log("E-Mail Fehler: " + err); }

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "✅ Знайдено " + treffer.length + " збігів. Лист надіслано на: " + NOTIFY_EMAIL,
   "Перевірка цін", 6
 );
}


// ════════════════════════════════════════════════════════════
//  🤖 KA ENRICH — ЗБАГАЧЕННЯ З KLEINANZEIGEN ЧЕРЕЗ AWS
// ════════════════════════════════════════════════════════════
function fetchSellerFromKA(profileUrl) {
 if (!profileUrl) return null;
 try {
   var resp = UrlFetchApp.fetch(AWS_URL + "/parse-seller", {
     method:             "POST",
     contentType:        "application/json",
     payload:            JSON.stringify({ profile_url: profileUrl }),
     muteHttpExceptions: true,
   });
   if (resp.getResponseCode() !== 200) {
     SpreadsheetApp.getActiveSpreadsheet().toast(
       "❌ AWS parser недоступний (код: " + resp.getResponseCode() + ")",
       "KA Enrich", 5
     );
     return null;
   }
   return JSON.parse(resp.getContentText());
 } catch (e) {
   Logger.log("AWS Fehler: " + e);
   SpreadsheetApp.getActiveSpreadsheet().toast("❌ AWS недоступний: " + e, "KA Enrich", 5);
   return null;
 }
}

function kundeAnreichern(kundenZeile, profileUrl) {
 var ss          = SpreadsheetApp.getActiveSpreadsheet();
 var kundenSheet = ss.getSheetByName(KUNDEN_SHEET);
 if (!kundenSheet || !profileUrl) return;
 kundeAnreichernByRow(kundenSheet, kundenZeile, profileUrl, ss);
}

function kundeAnreichernByRow(kundenSheet, kundenZeile, profileUrl, ss) {
 var data = fetchSellerFromKA(profileUrl);
 if (!data || data.error) return;

 var name  = data.name  || "";
 var phone = data.phone || "";
 var city  = data.city  || "";

 if (name)  kundenSheet.getRange(kundenZeile, K_NAME).setValue(name);
 if (phone) kundenSheet.getRange(kundenZeile, K_TEL).setValue(phone);
 if (city && !kundenSheet.getRange(kundenZeile, K_STADT).getValue()) {
   kundenSheet.getRange(kundenZeile, K_STADT).setValue(city);
 }
 kundenSheet.getRange(kundenZeile, K_QUELLE).setValue("Kleinanzeigen");

 var rowData  = kundenSheet.getRange(kundenZeile, 1, 1, 19).getValues()[0];
 var reifenId = String(rowData[K_REIFEN_ID - 1] || "");
 var isRepeat = istWiederholung(kundenSheet, phone);
 var distanz  = getEntfernungKm(city);

 var vkPreis = 0;
 var tires   = ss.getSheetByName(SOURCE);
 if (tires) {
   var td = tires.getDataRange().getValues();
   for (var i = 1; i < td.length; i++) {
     if (String(td[i][T_ID]) === reifenId) {
       vkPreis = parsePrice(td[i][T_VERKAUF]);
       break;
     }
   }
 }

 var prio = berechnePrio(vkPreis, isRepeat, distanz);
 kundenSheet.getRange(kundenZeile, K_PRIO).setValue(prio);
 zeileFaerben(kundenSheet, kundenZeile, prio);

 var gewinn = getRohgewinn(ss, reifenId);
 if (gewinn !== "") kundenSheet.getRange(kundenZeile, K_ROHGEWINN).setValue(gewinn);

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "Клієнт: " + (name || "?") + " | " + (phone || "—") + " | " + prio,
   "KA Parser", 5
 );
}


// ════════════════════════════════════════════════════════════
//  🔍 ЗАПОВНЕННЯ GRÖSSE ЗА REIFEN-ID
// ════════════════════════════════════════════════════════════
function grosseNachIdAktualisieren() {
 var ss          = SpreadsheetApp.getActiveSpreadsheet();
 var kundenSheet = ss.getSheetByName(KUNDEN_SHEET);
 if (!kundenSheet) return;

 var data    = kundenSheet.getDataRange().getValues();
 var updated = 0;

 for (var i = 1; i < data.length; i++) {
   var reifenId = String(data[i][K_REIFEN_ID - 1] || "").trim();
   if (!reifenId) continue;

   var currentAngebot = String(data[i][K_ANGEBOT - 1] || "").trim();
   if (extrahiereGrosse(currentAngebot)) continue;

   var grosse = _findGrosseById(ss, reifenId);
   if (!grosse) continue;

   var saison  = _findSaisonById(ss, reifenId);
   var angebot = saison ? saison + " " + grosse : grosse;
   kundenSheet.getRange(i + 1, K_ANGEBOT).setValue(angebot);
   kundenSheet.getRange(i + 1, K_LAGER).setValue(aufLager(ss, grosse));

   updated++;
 }

 SpreadsheetApp.getActiveSpreadsheet().toast(
   "✅ Größe заповнено для " + updated + " клієнтів",
   "Clients CRM", 4
 );
}

function _findGrosseById(ss, reifenId) {
 var sheets = [ss.getSheetByName(SOURCE), ss.getSheetByName(ARCHIV_SHEET)];
 for (var s = 0; s < sheets.length; s++) {
   if (!sheets[s]) continue;
   var data = sheets[s].getDataRange().getValues();
   for (var i = 1; i < data.length; i++) {
     if (String(data[i][T_ID]) === reifenId) {
       return String(data[i][T_GROSSE] || "").trim();
     }
   }
 }
 return null;
}

function _findSaisonById(ss, reifenId) {
 var sheets = [ss.getSheetByName(SOURCE), ss.getSheetByName(ARCHIV_SHEET)];
 for (var s = 0; s < sheets.length; s++) {
   if (!sheets[s]) continue;
   var data = sheets[s].getDataRange().getValues();
   for (var i = 1; i < data.length; i++) {
     if (String(data[i][T_ID]) === reifenId) {
       return String(data[i][T_SAISON] || "").trim();
     }
   }
 }
 return null;
}
