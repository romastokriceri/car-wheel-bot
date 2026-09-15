// =============================================================================
//  CarWheelSheets.gs — логіка Google Таблиці, узгоджена з Python-ботом
//
//  Вставка: Extensions → Apps Script → ВИДАЛИТИ старі файли (Helper.gs,
//  Dashboard.gs, Main.gs, …) і залишити ОДИН цей файл. Інакше дашборд
//  з старого Dashboard.gs кличе parsePrice, якого вже немає.
//  Project Settings → Runtime: Chrome V8 (рекомендовано).
//  Меню таблиці: Reifen-Tools → Створити аркуш Бухгалтерія (Date/Type/Item_ID/Amount/Note/Status).
//  Бот пише витрати в той самий аркуш; Dashboard підсумовує anzeige/boost як непрямі витрати.
// =============================================================================
// =============================================================================Config.gs
//  ⚙️ ГЛОБАЛЬНІ НАЛАШТУВАННЯ ТА КОНСТАНТИ — v3
//  Індекси ДИСКІВ повністю перероблені під реальну структуру листа "Диски"
// =============================================================================

// ── Назви листів ──────────────────────────────────────────────────────────────
var SOURCE        = "Tires";
var SOURCE_DISKS  = "Диски";
var TARGET        = "Шини_сайт";
var KUNDEN_SHEET  = "Clients";
var ARCHIV_SHEET  = "Archive";
var ARCHIV_DISKS  = "Архів_диски";
var UNIFIED_SHEET = "Зведена_База";
var ACCOUNTING_SHEET = "Бухгалтерія";
var PHOTOS_SHEET     = "Photos";
var CACHE_KEY     = "tires_id_map";
var CACHE_TTL     = 300;

// =============================================================================
//  Статуси — спільні з Python-ботом (sheets.py / bot.py)
//  Бот пише: lager | grau | verkauft
//  Старі рядки таблиці: Доступно | Продано | В очікуванні
// =============================================================================

function canonStatus(raw) {
  var s = String(raw || "").trim().toLowerCase();
  if (!s) return "lager";
  if (["verkauft", "продано", "sold", "продан"].indexOf(s) !== -1) return "verkauft";
  if (["grau", "сірий", "сіре", "сірі", "gray", "grey", "резерв"].indexOf(s) !== -1) return "grau";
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
  var id = String(src.getRange(row, idCol).getValue() || "").trim().toLowerCase();
  if (!id) return;
  var twinName = sourceName === SOURCE ? SOURCE_DISKS : SOURCE;
  var twin = ss.getSheetByName(twinName);
  if (!twin || twin.getLastRow() < 3) return;
  var twinIdCol = twinName === SOURCE ? (T_ID + 1) : (D_ID + 1);
  var twinStatusCol = twinName === SOURCE ? (T_STATUS + 1) : (D_STATUS + 1);
  var vals = twin.getRange(3, twinIdCol, twin.getLastRow() - 2, 1).getValues();
  for (var i = 0; i < vals.length; i++) {
    if (String(vals[i][0] || "").trim().toLowerCase() === id) {
      var r = i + 3;
      if (String(twin.getRange(r, twinStatusCol).getValue()) !== rawStatus) {
        twin.getRange(r, twinStatusCol).setValue(rawStatus);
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

// =============================================================================
//  🛞 ІНДЕКСИ ШИНИ — Tires (0-based, зріз від стовпця A) — БЕЗ ЗМІН
// =============================================================================
var T_STATUS     = 1;   // B — Status
var T_ID         = 2;   // C — ID
var T_MARKE      = 3;   // D — Marke
var T_MODELL     = 4;   // E — Modell
var T_GROSSE     = 5;   // F — Größe
var T_ZOLL       = 6;   // G — Zoll
var T_DOT        = 7;   // H — Dot
var T_SAISON     = 8;   // I — Saison
var T_SET        = 9;   // J — Set
var T_DURCHSCHN  = 10;  // K — Durchschnitt
var T_DUNCHSCHN  = 10;  // K — дублікат для сумісності
var T_BELAST     = 11;  // L — Belastungsindex
var T_GESCHW     = 12;  // M — Geschwindigkeitsindex
var T_FELGEN     = 13;  // N — Felgen
var T_COMENT     = 14;  // O — Coment
var T_EINKAUF    = 15;  // P — Einkaufspreis
var T_VERKAUF    = 16;  // Q — Preis (ціна продажу)
var T_CLIENT     = 17;  // R — Client
var T_DATUM_VERK = 18;  // S — Verkaufsdatum
var T_DATUM_EINK = 19;  // T — Einkaufsdatum
var T_PHOTO      = 20;  // U — Photo_Folder
var T_MARKT_MIN  = 21;  // V — Markt_min
var T_MARKT_ZIEL = 22;  // W — Markt_ziel
var T_MARKT_MAX  = 23;  // X — Markt_max
var T_MARKT_SRC  = 24;  // Y — Markt_src

var COL_STATUS         = 2;   // B — Status (1-based)
var COL_DATE_SOLD      = 19;  // S — Verkaufsdatum (1-based)
var COL_DATE_PURCHASED = 20;  // T — Einkaufsdatum (1-based)

// =============================================================================
//  🔩 ІНДЕКСИ ДИСКИ — Диски (0-based, зріз від стовпця A)
//  ✅ ПОВНІСТЮ ОНОВЛЕНО за реальною структурою листа (скріншот 19.06.2026)
//
//  A(0)=порожня         B(1)=Status (dropdown)    C(2)=ID
//  D(3)=Reifen (марка)  E(4)=Modell                F(5)=Set
//  G(6)=Einkaufspreis   H(7)=Preis (ціна продажу)  I(8)=Größe
//  J(9)=PCD             K(10)=ET                    L(11)=Zoll
//  M(12)=DIA            N(13)=Löcher                O(14)=Einkaufsdatum
//  P(15)=Client         Q(16)=Verkaufsdatum         R(17)=Photo_Folder
//
//  ⚠️ Колонки PCD/ET/Zoll/DIA/Löcher ідуть в ІНШОМУ порядку, ніж у шинах!
//  ⚠️ Окремого поля "Coment" в листі Диски НЕМАЄ — коментар будується
//     автоматично з PCD/ET/DIA/Löcher під час синхронізації.
// =============================================================================
var D_STATUS      = 1;   // B — Status
var D_ID          = 2;   // C — ID
var D_REIFEN      = 3;   // D — Reifen (марка)
var D_MODELL      = 4;   // E — Modell
var D_SET         = 5;   // F — Set
var D_EINKAUF     = 6;   // G — Einkaufspreis
var D_VERKAUF     = 7;   // H — Preis (ціна продажу)
var D_GROSSE      = 8;   // I — Größe
var D_PCD         = 9;   // J — PCD
var D_ET          = 10;  // K — ET
var D_ZOLL        = 11;  // L — Zoll
var D_DIA         = 12;  // M — DIA
var D_LOECHER     = 13;  // N — Löcher
var D_EINKAUF_DAT = 14;  // O — Einkaufsdatum
var D_CLIENT      = 15;  // P — Client
var D_VERKAUF_DAT = 16;  // Q — Verkaufsdatum
var D_PHOTO       = 17;  // R — Photo_Folder

// Колонки Диски (1-based, для getRange/setRange)
var COL_D_STATUS    = 2;   // B — Status
var COL_D_PRICE     = 8;   // H — Preis
var COL_D_DATE_SOLD = 17;  // Q — Verkaufsdatum

// =============================================================================
//  📋 ЗВЕДЕНА БАЗА / АРХІВ — Unified (0-based, 18 колонок з A) — БЕЗ ЗМІН
// =============================================================================
var UNIFIED_STATUS       = 0;   // A
var UNIFIED_ID           = 1;   // B
var UNIFIED_MARKE        = 2;   // C
var UNIFIED_MODELL       = 3;   // D
var UNIFIED_GROSSE       = 4;   // E
var UNIFIED_ZOLL         = 5;   // F
var UNIFIED_SET          = 6;   // G
var UNIFIED_DOT          = 7;   // H
var UNIFIED_SAISON       = 8;   // I
var UNIFIED_DURCHSCHNITT = 9;   // J
var UNIFIED_FELGEN       = 10;  // K
var UNIFIED_COMENT       = 11;  // L
var UNIFIED_EINKAUF      = 12;  // M
var UNIFIED_PREIS        = 13;  // N
var UNIFIED_CLIENT       = 14;  // O
var UNIFIED_EINKAUF_DAT  = 15;  // P
var UNIFIED_VERKAUF_DAT  = 16;  // Q
var UNIFIED_PHOTO        = 17;  // R

var UNIFIED_HEADERS = [
 "Status", "ID", "Marke", "Modell", "Größe", "Zoll", "Set",
 "Dot", "Saison", "Durchschnitt", "Felgen", "Coment",
 "Einkaufspreis", "Preis", "Client", "Einkaufsdatum", "Verkaufsdatum", "Photo_Folder"
];

var UNIFIED_COLS = {
 STATUS: UNIFIED_STATUS, ID: UNIFIED_ID, MARKE: UNIFIED_MARKE, MODELL: UNIFIED_MODELL,
 GROSSE: UNIFIED_GROSSE, ZOLL: UNIFIED_ZOLL, SET: UNIFIED_SET, DOT: UNIFIED_DOT,
 SAISON: UNIFIED_SAISON, DURCHSCHN: UNIFIED_DURCHSCHNITT, FELGEN: UNIFIED_FELGEN,
 COMENT: UNIFIED_COMENT, EINKAUF: UNIFIED_EINKAUF, PREIS: UNIFIED_PREIS,
 CLIENT: UNIFIED_CLIENT, EINKAUF_DAT: UNIFIED_EINKAUF_DAT, VERKAUF_DAT: UNIFIED_VERKAUF_DAT,
 PHOTO: UNIFIED_PHOTO
};

var STATUS_COLORS = {
 "Доступно":     "#e8f5e9",
 "lager":        "#e8f5e9",
 "Продано":      "#ffcdd2",
 "verkauft":     "#ffcdd2",
 "В очікуванні": "#fff9c4",
 "pending":      "#fff9c4",
 "Сірий":        "#eceff1",
 "grau":         "#eceff1",
};

// ============================================================================= Clients.gs
//  👥 КОЛОНКИ CLIENTS (1-based) — БЕЗ ЗМІН
// =============================================================================
var K_ID          = 1;
var K_NAME        = 2;
var K_TEL         = 3;
var K_LINK        = 4;
var K_STADT       = 5;
var K_KBA         = 6;
var K_REIFEN_ID   = 7;
var K_GEKAUFT     = 8;
var K_KAUFDAT     = 9;
var K_RUECKRUF    = 10;
var K_ANGEBOT     = 11;
var K_LAGER       = 12;
var K_PRIO        = 13;
var K_QUELLE      = 14;
var K_STATUS      = 15;
var K_NOTIZEN     = 16;
var K_WUNSCHPREIS = 17;
var K_ROHGEWINN   = 18;
var K_ZAHLUNGSART = 19;

// =============================================================================
//  🌐 ІНШЕ
// =============================================================================
var NOTIFY_EMAIL = Session.getActiveUser().getEmail();
var AWS_URL      = "https://closes-asks-polo-websites.trycloudflare.com";

// =============================================================================
//  ⚡ MAIN.GS — onEdit / архівація / меню
//  ✅ Функції з Dashboard.gs (updateDashboard) тут НЕ дублюються —
//  кожна функція проєкту визначена рівно в одному файлі.
//  Спільні утиліти (parsePrice, readArchiveRows...) живуть у Helper.gs.
// =============================================================================

function onEdit(e) {
 if (!e) return;
 var sheet     = e.source.getActiveSheet();
 var sheetName = sheet.getName();
 var range     = e.range;
 var row       = range.getRow();
 var col       = range.getColumn();
 var value     = String(e.value || "").trim();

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
   if (statusChanged) syncStatusToTwinSheet_(SOURCE_DISKS, row, value);
 }

 // ── 3. ✅ Tires головна — і закупівельна, і продажна ціна шини
 // "перебивають" відповідні ціни диска з тим самим ID.
 if (sheetName === SOURCE && (col === (T_EINKAUF + 1) || col === (T_VERKAUF + 1))) {
   var tId = sheet.getRange(row, T_ID + 1).getValue();
   var curEinkauf = sheet.getRange(row, T_EINKAUF + 1).getValue();
   var curVerkauf = sheet.getRange(row, T_VERKAUF + 1).getValue();
   syncDiskPricesFromTires(tId, curEinkauf, curVerkauf);
 }

 // ── 3b. Підсвітка Preis vs Markt_* ──
 if (sheetName === SOURCE && (
     col === (T_VERKAUF + 1) ||
     col === (T_MARKT_MIN + 1) ||
     col === (T_MARKT_ZIEL + 1) ||
     col === (T_MARKT_MAX + 1)
 )) {
   try { highlightPreisRow_(sheet, row); } catch (hlErr) {}
 }

 // ── 4. Автосинхронізація → Зведена_База / Шини_сайт ──
 // ✅ ВИПРАВЛЕНО: реальна назва функції сайту — oneTimeSyncToWebsite (з Site Sync.gs),
 // а не syncToWebsite — раніше виклик тихо пропускався через typeof-перевірку.
 try {
   if (typeof syncAllToUnified === "function") syncAllToUnified();
   if (sheetName === SOURCE && typeof oneTimeSyncToWebsite === "function") oneTimeSyncToWebsite();
 } catch (err) {
   console.error("Автосинхронізація не вдалась: " + err.message);
 }
}

// =============================================================================
//  💶 СИНХРОНІЗАЦІЯ ЦІН: Tires → Диски (Tires завжди головна)
//  Синхронізується і Einkaufspreis (закупівля), і Preis (продаж).
// =============================================================================

/** Оновлює Einkaufspreis і Preis у ВСІХ рядках Диски з тим самим ID — викликається при правці однієї шини. */
function syncDiskPricesFromTires(tId, newEinkaufPrice, newVerkaufPrice) {
 var idNorm = String(tId || "").trim().toLowerCase();
 if (!idNorm) return;

 var ss = SpreadsheetApp.getActiveSpreadsheet();
 var disksSheet = ss.getSheetByName(SOURCE_DISKS);
 if (!disksSheet || disksSheet.getLastRow() < 3) return;

 var data = disksSheet.getRange(3, 1, disksSheet.getLastRow() - 2, disksSheet.getLastColumn()).getValues();
 for (var i = 0; i < data.length; i++) {
   var dId = String(data[i][D_ID] || "").trim().toLowerCase();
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
   var id = String(row[T_ID] || "").trim().toLowerCase();
   if (id) {
     tMap[id] = { einkauf: row[T_EINKAUF], verkauf: row[T_VERKAUF] };
   }
 });

 var dData = disksSheet.getRange(3, 1, disksSheet.getLastRow() - 2, disksSheet.getLastColumn()).getValues();
 var updatedEinkauf = 0, updatedVerkauf = 0;

 for (var i = 0; i < dData.length; i++) {
   var dId = String(dData[i][D_ID] || "").trim().toLowerCase();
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

 var dId = String(disksSheet.getRange(row, D_ID + 1).getValue() || "").trim().toLowerCase();
 if (!dId) return;

 var tiresData = tiresSheet.getDataRange().getValues();
 for (var i = 1; i < tiresData.length; i++) {
   var tId = String(tiresData[i][T_ID] || "").trim().toLowerCase();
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
     var tId = String(tiresData[i][T_ID] || "").trim().toLowerCase();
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
     var dIdLower = dId.toLowerCase();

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

       if (dIdLower && tiresPriceMap[dIdLower]) {
         finalEinkauf = tiresPriceMap[dIdLower].einkauf;
         finalPreis   = tiresPriceMap[dIdLower].verkauf;
         if (!finalDate && tiresPriceMap[dIdLower].date) finalDate = tiresPriceMap[dIdLower].date;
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
 if (typeof syncAllToUnified === "function")      syncAllToUnified();
 if (typeof oneTimeSyncToWebsite === "function")  oneTimeSyncToWebsite();
}

// =============================================================================
//  🔧 МЕНЮ
// =============================================================================
function onOpen() {
 try { ensureAccountingSheet(); } catch (e) {}
 try { ensureMarktHeaders_(); } catch (e) {}
 var menu = SpreadsheetApp.getUi().createMenu("🔧 Reifen-Tools")
   .addItem("📦 Архівувати продані (шини + диски)", "archiveSoldAll")
   .addItem("📊 Оновити Dashboard", "updateDashboard")
   .addItem("💶 Синхронізувати ціни (Tires → Диски)", "syncAllDiskPricesFromTires")
   .addItem("📒 Створити аркуш Бухгалтерія", "ensureAccountingSheet")
   .addItem("🎯 Підсвітити Preis vs ринок", "preisMarktHighlight")
   .addItem("📐 Заповнити Markt_* (формула, без AI)", "marktBandsAuffuellenFormula");

 if (typeof syncAllToUnified === "function") {
   menu.addItem("🔄 Синхронізувати → Зведена_База", "syncAllToUnified");
 }
 if (typeof oneTimeSyncToWebsite === "function") {
   menu.addItem("🌐 Оновити Шини_сайт", "oneTimeSyncToWebsite");
 }

 menu.addToUi();
}


// =============================================================================
//  📊 DASHBOARD.GS — тільки updateDashboard() і нічого більше
//  ✅ Перша колонка (A) навмисно ПОРОЖНЯ — весь вивід зсунутий на +1 колонку
//  (B замість A, C замість B, і т.д.) — як просив користувач.
//  Спільні утиліти (parsePrice, readArchiveRows...) беруться з Helper.gs.
// =============================================================================

var DASH_COL_OFFSET = 1; // ← тут керується зсув. 1 = перша колонка порожня.
function dc(n) { return n + DASH_COL_OFFSET; } // dash-column helper

function updateDashboard() {
 var ss                = SpreadsheetApp.getActiveSpreadsheet();
 var tiresSheet        = ss.getSheetByName(SOURCE);
 var archiveTiresSheet = ss.getSheetByName(ARCHIV_SHEET);
 var disksSheet        = ss.getSheetByName(SOURCE_DISKS);
 var archiveDisksSheet = ss.getSheetByName(ARCHIV_DISKS);

 if (!tiresSheet) {
   SpreadsheetApp.getUi().alert('❌ Лист "Tires" не знайдено!');
   return;
 }

 var dash = ss.getSheetByName("Dashboard");
 if (!dash) dash = ss.insertSheet("Dashboard");
 dash.clearContents();
 dash.clearFormats();

 var soldTiresIds = {};

 // ── 1. ПРОДАНІ ШИНИ (активні + архів, читання за назвою заголовка) ──
 var soldTires = [];
 var tiresData = tiresSheet.getDataRange().getValues();

 for (var i = 1; i < tiresData.length; i++) {
   var row = tiresData[i];
   if (isSoldStatus(row[T_STATUS]) && row[T_DATUM_VERK]) {
     var date = parseSheetDate(row[T_DATUM_VERK]);
     if (!date || isNaN(date.getTime())) continue;
     var idLower   = String(row[T_ID] || "").trim().toLowerCase();
     var salePrice = parsePrice(row[T_VERKAUF]);
     var buyPrice  = parsePrice(row[T_EINKAUF]);

     if (idLower) soldTiresIds[idLower] = { salePrice: salePrice, buyPrice: buyPrice, date: date };
     soldTires.push({ id: idLower, date: date, salePrice: salePrice, buyPrice: buyPrice });
   }
 }

 if (archiveTiresSheet) {
   var archRows = readArchiveRows(archiveTiresSheet, null);
   archRows.forEach(function(r) {
     if (!isSoldStatus(r[UNIFIED_STATUS]) || !r[UNIFIED_VERKAUF_DAT]) return;
     var aDate = parseSheetDate(r[UNIFIED_VERKAUF_DAT]);
     if (!aDate || isNaN(aDate.getTime())) return;

     var idLower = String(r[UNIFIED_ID]).toLowerCase();
     var preis   = parsePrice(r[UNIFIED_PREIS]);
     var einkauf = parsePrice(r[UNIFIED_EINKAUF]);

     if (idLower) soldTiresIds[idLower] = { salePrice: preis, buyPrice: einkauf, date: aDate };
     soldTires.push({ id: idLower, date: aDate, salePrice: preis, buyPrice: einkauf });
   });
 }

 // Склад шин: активні (lager) окремо від сірого резерву
 var tiresInStock = 0, tiresStockValue = 0, tiresGrau = 0, tiresGrauValue = 0;
 for (var i = 1; i < tiresData.length; i++) {
   if (!(tiresData[i][T_ID] || tiresData[i][T_MARKE])) continue;
   if (isSoldStatus(tiresData[i][T_STATUS])) continue;
   if (isGrauStatus(tiresData[i][T_STATUS])) {
     tiresGrau++;
     tiresGrauValue += parsePrice(tiresData[i][T_EINKAUF]);
   } else if (isActiveStock(tiresData[i][T_STATUS])) {
     tiresInStock++;
     tiresStockValue += parsePrice(tiresData[i][T_EINKAUF]);
   }
 }

 // ── 2. ДИСКИ (активні + архів) ──
 var soldDisks = [], disksInStock = 0, disksStockValue = 0, duplicateKitsCount = 0;
 var disksGrau = 0, disksGrauValue = 0;
 var disksMissingPrice = [];

 if (disksSheet) {
   var disksData = disksSheet.getDataRange().getValues();
   for (var d = 1; d < disksData.length; d++) {
     var dRow     = disksData[d];
     var dId      = String(dRow[D_ID] || "").trim();
     var dIdLower = dId.toLowerCase();

     var isDiskSold = isSoldStatus(dRow[D_STATUS]);

     if (isDiskSold) {
       var finalSalePrice = parsePrice(dRow[D_VERKAUF]);
       var finalBuyPrice  = parsePrice(dRow[D_EINKAUF]);
       var isDuplicate    = false;
       var diskDate       = parseSheetDate(dRow[D_VERKAUF_DAT]);

       if (finalSalePrice === 0) disksMissingPrice.push("Рядок " + (d + 1) + " (ID: " + dId + ")");

       if (dIdLower && soldTiresIds[dIdLower]) {
         finalSalePrice = soldTiresIds[dIdLower].salePrice;
         finalBuyPrice  = soldTiresIds[dIdLower].buyPrice;
         isDuplicate    = true;
         duplicateKitsCount++;

         if (!diskDate && soldTiresIds[dIdLower].date) {
           diskDate = soldTiresIds[dIdLower].date;
           disksSheet.getRange(d + 1, D_VERKAUF_DAT + 1).setValue(diskDate);
         }
       }

       if (!diskDate || isNaN(diskDate.getTime())) {
         diskDate = new Date();
         disksSheet.getRange(d + 1, D_VERKAUF_DAT + 1).setValue(diskDate);
       }

       soldDisks.push({ id: dId, date: diskDate, salePrice: finalSalePrice, buyPrice: finalBuyPrice, isDuplicate: isDuplicate });

     } else if (dId || dRow[D_REIFEN]) {
       if (isGrauStatus(dRow[D_STATUS])) {
         disksGrau++;
         disksGrauValue += parsePrice(dRow[D_EINKAUF]);
       } else {
         disksInStock++;
         disksStockValue += parsePrice(dRow[D_EINKAUF]);
       }
     }
   }
 }

 if (archiveDisksSheet) {
   var archDisksRows = readArchiveRows(archiveDisksSheet, null);
   archDisksRows.forEach(function(r) {
     if (!isSoldStatus(r[UNIFIED_STATUS]) || !r[UNIFIED_VERKAUF_DAT]) return;
     var aDate = parseSheetDate(r[UNIFIED_VERKAUF_DAT]);
     if (!aDate || isNaN(aDate.getTime())) return;

     var idLower        = String(r[UNIFIED_ID]).toLowerCase();
     var finalSalePrice = parsePrice(r[UNIFIED_PREIS]);
     var finalBuyPrice  = parsePrice(r[UNIFIED_EINKAUF]);
     var isDuplicate    = false;

     if (idLower && soldTiresIds[idLower]) {
       finalSalePrice = soldTiresIds[idLower].salePrice;
       finalBuyPrice  = soldTiresIds[idLower].buyPrice;
       isDuplicate    = true;
       duplicateKitsCount++;
       if (!aDate && soldTiresIds[idLower].date) aDate = soldTiresIds[idLower].date;
     }
     soldDisks.push({ id: String(r[UNIFIED_ID]), date: aDate, salePrice: finalSalePrice, buyPrice: finalBuyPrice, isDuplicate: isDuplicate });
   });
 }

 // ── 3. ГРУПУВАННЯ ПО МІСЯЦЯХ (з лічильником комплектів) ──
 var monthMap = {};

 soldTires.forEach(function(item) {
   var key = item.date.getFullYear() + "-" + padLeft(item.date.getMonth() + 1, 2);
   if (!monthMap[key]) monthMap[key] = { revenue: 0, cost: 0, count: 0, kits: 0 };
   monthMap[key].revenue += item.salePrice;
   monthMap[key].cost    += item.buyPrice;
   monthMap[key].count++;
 });

 soldDisks.forEach(function(item) {
   var key = item.date.getFullYear() + "-" + padLeft(item.date.getMonth() + 1, 2);
   if (!monthMap[key]) monthMap[key] = { revenue: 0, cost: 0, count: 0, kits: 0 };

   if (item.isDuplicate) {
     monthMap[key].kits++;
   } else {
     monthMap[key].revenue += item.salePrice;
     monthMap[key].cost    += item.buyPrice;
     monthMap[key].count++;
   }
 });

 var months = Object.keys(monthMap).sort();

 var tiresTotalRevenue  = soldTires.reduce(function(s, i) { return s + i.salePrice; }, 0);
 var tiresTotalCost     = soldTires.reduce(function(s, i) { return s + i.buyPrice;  }, 0);
 var tiresTotalIndirect = months.reduce(function(s, m) { return s + getIndirectCosts(ss, m); }, 0);

 var disksTotalRevenue = soldDisks.reduce(function(s, i) { return s + (i.isDuplicate ? 0 : i.salePrice); }, 0);
 var disksTotalCost    = soldDisks.reduce(function(s, i) { return s + (i.isDuplicate ? 0 : i.buyPrice);  }, 0);

 var grandRevenue = tiresTotalRevenue + disksTotalRevenue;
 var grandCost    = tiresTotalCost    + disksTotalCost;
 var grandGross   = grandRevenue - grandCost;
 var grandNet     = grandGross   - tiresTotalIndirect;

 // ── 4. ВІДОБРАЖЕННЯ (усе через dc() — зсунуто на +1 колонку) ──
 function write(r, c, val) { dash.getRange(r, dc(c)).setValue(val); }
 function style(r, c, w, h, opts) {
   var rng = dash.getRange(r, dc(c), h || 1, w || 1);
   if (opts.bold)  rng.setFontWeight("bold");
   if (opts.size)  rng.setFontSize(opts.size);
   if (opts.color) rng.setFontColor(opts.color);
   if (opts.bg)    rng.setBackground(opts.bg);
 }
 function sectionHeader(r, text) {
   write(r, 1, text);
   style(r, 1, 6, 1, { bold: true, size: 12, bg: "#263238", color: "#ffffff" });
   dash.getRange(r, dc(1), 1, 6).merge();
 }

 write(1, 1, "📊 Dashboard — Reifen & Диски");
 style(1, 1, 1, 1, { bold: true, size: 16 });
 write(2, 1, "Оновлено: " + new Date().toLocaleString("uk-UA") + " | 📦 Комплектів (Шини+Диски): " + duplicateKitsCount);
 style(2, 1, 1, 1, { color: "#888888" });

 if (disksMissingPrice.length > 0) {
   write(3, 1, "⚠️ УВАГА! Диски продано без ціни: " + disksMissingPrice.join("; "));
   style(3, 1, 6, 1, { bold: true, color: "#b71c1c", bg: "#ffebee" });
   dash.getRange(3, dc(1), 1, 6).merge();
 }

 sectionHeader(4, "🔢 Загальний підсумок (Шини + Диски)");
 var grandSummary = [
   ["Продано лотів (унікальних):",  (soldTires.length + soldDisks.length - duplicateKitsCount) + " шт."],
   ["Загальна виручка:",            grandRevenue.toFixed(2) + "€"],
   ["Загальна собівартість:",       grandCost.toFixed(2) + "€"],
   ["Валовий прибуток:",            grandGross.toFixed(2) + "€"],
   ["Непрямі витрати:",             tiresTotalIndirect.toFixed(2) + "€"],
   ["Чистий прибуток:",             grandNet.toFixed(2) + "€"],
 ];
 grandSummary.forEach(function(row, idx) {
   write(5 + idx, 1, row[0]);
   write(5 + idx, 2, row[1]);
 });
 style(8,  2, 1, 1, { bold: true, color: grandGross >= 0 ? "#2e7d32" : "#c62828" });
 style(10, 2, 1, 1, { bold: true, color: grandNet   >= 0 ? "#2e7d32" : "#c62828" });

 sectionHeader(13, "🛞 Шини (Tires + Archive)");
 var tiresSummary = [
   ["Продано лотів шин:",       soldTires.length + " шт."],
   ["Виручка:",                 tiresTotalRevenue.toFixed(2) + "€"],
   ["Валовий прибуток шин:",    (tiresTotalRevenue - tiresTotalCost).toFixed(2) + "€"],
   ["В наявності на складі:",   tiresInStock],
   ["Гроші в товарі (склад):",  tiresStockValue.toFixed(2) + "€"],
   ["Сірий резерв (не реклама):", tiresGrau + " шт. / " + tiresGrauValue.toFixed(2) + "€"],
 ];
 tiresSummary.forEach(function(row, idx) {
   write(14 + idx, 1, row[0]);
   write(14 + idx, 2, row[1]);
 });

 sectionHeader(21, "🔩 Диски (Розширений аналіз лотів)");
 var disksSummary = [
   ["Продано дисків (Всього):",            soldDisks.length + " шт."],
   ["— з них як окремі лоти:",             (soldDisks.length - duplicateKitsCount) + " шт."],
   ["— з них у комплектах з шинами:",      duplicateKitsCount + " шт."],
   ["Виручка (чисті диски):",              disksTotalRevenue.toFixed(2) + "€"],
   ["Валовий прибуток (чисті диски):",     (disksTotalRevenue - disksTotalCost).toFixed(2) + "€"],
   ["В наявності на складі:",              disksInStock],
   ["Гроші в товарі (склад дисків):",      disksStockValue.toFixed(2) + "€"],
   ["Сірий резерв дисків:",                disksGrau + " шт. / " + disksGrauValue.toFixed(2) + "€"],
 ];
 disksSummary.forEach(function(row, idx) {
   write(22 + idx, 1, row[0]);
   write(22 + idx, 2, row[1]);
 });

 var accNow = new Date();
 var accMonth = accNow.getFullYear() + "-" + padLeft(accNow.getMonth() + 1, 2);
 var accMonthCosts = getAccountingCosts(ss, accMonth);
 var accAll = listAccountingTotals_(ss);
 sectionHeader(32, "💶 Бухгалтерія (оголошення / буст) + сірий резерв");
 var accSummary = [
   ["Сірий резерв усього (шини+диски):", (tiresGrau + disksGrau) + " шт."],
   ["Гроші в сірому резерві:",           (tiresGrauValue + disksGrauValue).toFixed(2) + "€"],
   ["Витрати на пости цей місяць:",      accMonthCosts.toFixed(2) + "€"],
   ["Витрати на пости (усі часи):",      accAll.toFixed(2) + "€"],
   ["Аркуш:",                            ACCOUNTING_SHEET + " (Date / Type / Item_ID / Amount / Note / Status)"],
 ];
 accSummary.forEach(function(row, idx) {
   write(33 + idx, 1, row[0]);
   write(33 + idx, 2, row[1]);
 });

 var mStart = 40;
 sectionHeader(mStart, "📅 Загальна статистика по місяцях");
 var mHeaders = ["Місяць", "Продано лотів", "з них Комплектів", "Виручка", "Собівартість", "Непр. витрати", "Валовий прибуток", "Чистий прибуток", "Сер. чек"];
 dash.getRange(mStart + 1, dc(1), 1, mHeaders.length)
   .setValues([mHeaders]).setBackground("#455a64").setFontColor("white").setFontWeight("bold");

 months.forEach(function(month, idx) {
   var m        = monthMap[month];
   var indirect = getIndirectCosts(ss, month);
   var gross    = m.revenue - m.cost;
   var net      = gross - indirect;
   var r        = mStart + 2 + idx;

   var avgCheck = (m.count > 0 && m.revenue > 0) ? (m.revenue / m.count).toFixed(2) + "€" : "—";

   dash.getRange(r, dc(1), 1, 9).setValues([[
     month, m.count, m.kits > 0 ? m.kits + " шт." : "—", m.revenue.toFixed(2) + "€", m.cost.toFixed(2) + "€",
     indirect > 0 ? indirect.toFixed(2) + "€" : "—", gross.toFixed(2) + "€", net.toFixed(2) + "€",
     avgCheck
   ]]);

   dash.getRange(r, dc(7)).setFontColor(gross >= 0 ? "#2e7d32" : "#c62828").setFontWeight("bold");
   dash.getRange(r, dc(8)).setFontColor(net   >= 0 ? "#2e7d32" : "#c62828").setFontWeight("bold");

   if (m.count > 0 && m.revenue === 0) dash.getRange(r, dc(4)).setBackground("#fff9c4");
   if (idx % 2 === 0) dash.getRange(r, dc(1), 1, 2).setBackground("#f5f5f5");
 });

 dash.autoResizeColumns(dc(1), 9);

 var toastMsg = "✅ Дашборд оновлено.";
 if (disksMissingPrice.length > 0) toastMsg += " ⚠️ " + disksMissingPrice.length + " диск(ів) без ціни продажу!";
 ss.toast(toastMsg, "Готово", 7);
}


// ════════════════════════════════════════════════════════════
//  👥 CRM — ДОПОМІЖНІ ФУНКЦІЇ
// ════════════════════════════════════════════════════════════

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


// ════════════════════════════════════════════════════════════
//  🔄 SyncChatsToClients.gs
//  Chats → Clients
//  Фільтр: ACTIVE або PAUSED
//  Ключ дедуплікації: conv_id (колонка A в Chats)
//  conv_id НЕ зберігається в Clients — тільки як ключ пошуку
//  Kunden-ID: CL-000001, CL-000002 ...
// ════════════════════════════════════════════════════════════

var CHATS_SHEET = "Chats";

// ── Колонки Chats (0-based) ──────────────────────────────────
var C_CONV_ID      = 0;   // A conv_id
var C_AD_ID        = 1;   // B ad_id
var C_KA_LINK      = 2;   // C ka_link
var C_AD_TITLE     = 3;   // D Titel
var C_AD_STATUS    = 4;   // E Ad-Status
var C_AD_PRICE     = 5;   // F Preis (€)
var C_ROLE         = 6;   // G Rolle
var C_CONTACT_NAME = 7;   // H Kontakt
var C_TELEFON      = 8;   // I Telefon
var C_PLZ          = 9;   // J PLZ
var C_CHAT_OUTCOME = 10;  // K Chat-Outcome
var C_VERHANDLUNG  = 11;  // L Verhandlungspreis
var C_MSG_COUNT    = 12;  // M Nachrichten
var C_LAST_MESSAGE = 13;  // N Letzte Nachricht
var C_LAST_DIR     = 14;  // O Letzte Richtung
var C_LAST_DATE    = 15;  // P Letztes Datum
var C_UNREAD       = 19;  // T Ungelesen

// ── Маппінг ──────────────────────────────────────────────────
var OUTCOME_TO_STATUS = {
 "Deal":      "Verkauft",
 "Termin":    "Lead",
 "Interesse": "Lead",
 "Negativ":   "Kein Interesse",
 "Offen":     "Neu",
};
var OUTCOME_TO_PRIO = {
 "Deal":      "HIGH",
 "Termin":    "MED",
 "Interesse": "MED",
 "Negativ":   "LOW",
 "Offen":     "LOW",
};
var SYNC_FARBEN = { VIP: "#e8d5f5", HIGH: "#fce8e6", MED: "#fff8e1", LOW: "#f1f8e9" };

// ════════════════════════════════════════════════════════════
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


// =============================================================================Base.gs
//  📋 ЗВЕДЕНА БАЗА — syncAllToUnified v3
//  Джерела: Tires (активні) + Диски (активні) + Archive (шини) + Архів_диски
//  ✅ ОНОВЛЕНО: маппінг дисків під реальну структуру листа "Диски"
// =============================================================================

// ── ШИНИ → рядок Зведеної Бази ──────────────────────────────────────────────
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
//  🛠️ HELPER.GS — parsePrice / parseSheetDate оголошені НА ПОЧАТКУ файлу
//  (Apps Script ламається, якщо дубль-функції стоять вище і «з’їдають» хвіст файлу)
// =============================================================================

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

// =============================================================================
//  🗂️ АРХІВ — читання/запис ЗА НАЗВОЮ ЗАГОЛОВКА (не за позицією колонки)
//  Реальний порядок колонок в Archive/Архів_диски може не збігатись з
//  UNIFIED_HEADERS позиційно — тому скрізь шукаємо по тексту заголовка.
// =============================================================================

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
   r[UNIFIED_PHOTO]        = archiveGetVal(row, headerMap, "photo_folder");

   if (typeTag && String(r[UNIFIED_COMENT]).indexOf(typeTag) === -1) {
     r[UNIFIED_COMENT] = r[UNIFIED_COMENT] ? typeTag + " " + r[UNIFIED_COMENT] : typeTag;
   }
   result.push(r);
 });

 return result;
}


// =============================================================================Site Sync.gs
//  🌐 СИНХРОНІЗАЦІЯ З ЛИСТОМ "Шини_сайт" (публічний CSV для сайту)
//  Сайт читає колонки СУВОРО за назвою заголовка:
//  Status, ID, Marke, Modell, Größe, Zoll, Dot, Saison,
//  Anzahl im Set, Durchschnitt, Preis
//
//  ✅ Лист ПОВНІСТЮ перебудовується щоразу (clear + rewrite) —
//  це усуває накопичення сміття з ручних правок/старих імпортів.
//  Статус "Продано" НЕ фільтрується тут навмисно — сайтовий JS сам
//  ховає продані лоти (`if (status === 'Продано') continue;`),
//  тому простіше віддати дзеркало Tires, а фільтрацію лишити сайту.
// =============================================================================

var SITE_HEADERS = [
 "Status", "ID", "Marke", "Modell", "Größe", "Zoll",
 "Dot", "Saison", "Anzahl im Set", "Durchschnitt", "Preis"
];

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


// Назви листів One Time.gs
var SOURCE_SHEET_NAME = "Tires";
var TARGET_SHEET_NAME = "Шини_сайт";

// Заголовки, які СУВОРO очікує ваш сайт
var SITE_HEADERS = [
 "Status", "ID", "Marke", "Modell", "Größe", "Zoll",
 "Dot", "Saison", "Anzahl im Set", "Durchschnitt", "Preis"
];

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


/**
* sync_photos_from_cloudinary.gs
* ════════════════════════════════
* Повністю перебудовує аркуш "Photos" на основі реальних файлів у Cloudinary
* (а не навпаки). Вирішує одразу дві проблеми:
*   1. Фото, які є в Cloudinary, але відсутні в таблиці (бо завантажені до
*      того, як бот почав логувати в Sheets, або з якоїсь іншої причини).
*   2. Зміщення колонок — оскільки скрипт ПЕРЕЗАПИСУЄ дані наново у
*      правильному, послідовному форматі, всі старі "криві" рядки зникають.
*
* ⚠️ Це НЕ вирішує проблему "нові фото продовжують ламати структуру" —
* для цього треба знайти і виправити код, який бот використовує, щоб
* дописувати рядки в Photos (ймовірно sheets.py або bot.py). Цей скрипт
* можна просто перезапускати періодично (вручну або по тригеру), поки
* корінь не знайдений.
*
*
* ── ВСТАНОВЛЕННЯ ──────────────────────────────────────────────────────────
* 1. Відкрий Google Таблицю → Розширення (Extensions) → Apps Script
* 2. Видали весь дефолтний код, встав цей файл повністю
* 3. Зліва: іконка з шестернею (Project Settings) → Script Properties →
*    Add script property, додай три значення:
*      CLOUDINARY_CLOUD_NAME = dsy5k7snv   (твій реальний cloud_name)
*      CLOUDINARY_API_KEY    = ...          (з Cloudinary Dashboard → Settings → API Keys)
*      CLOUDINARY_API_SECRET = ...
* 4. Зверху обери функцію "syncPhotosFromCloudinary" у випадаючому списку
* 5. Натисни ▶ Run. Перший раз попросить авторизацію — дозволь.
* 6. Перевір вкладку "Виконання" (Executions) або Logger.log, щоб
*    побачити скільки файлів знайдено й записано.
*
* Можна налаштувати на запуск по розкладу: іконка годинника (Triggers) →
* Add Trigger → syncPhotosFromCloudinary → Time-driven → раз на день.
*/

var PHOTOS_HEADER_ROW = 3;
var FIRST_DATA_ROW = PHOTOS_HEADER_ROW + 1;
var FOLDER_PREFIX = "tires/";

/**
* ── Діагностика: показує, які Script Properties зараз встановлені.
*    Запусти ЦЮ функцію першою, якщо отримуєш помилку про відсутні
*    CLOUDINARY_*. Подивись результат у View → Logs (або Виконання).
*/
function checkProperties() {
 var props = PropertiesService.getScriptProperties();
 var all = props.getProperties();

 var keys = Object.keys(all);
 if (keys.length === 0) {
   Logger.log("❌ Жодної Script Property не знайдено взагалі.");
   Logger.log("Перевір: ⚙️ (Налаштування проєкту) зліва → розділ");
   Logger.log("'Властивості скрипту' (Script Properties) → Add script property.");
   Logger.log("Після додавання кожної властивості — обов'язково натисни 'Зберегти властивості скрипту'.");
   return;
 }

 Logger.log("Знайдено " + keys.length + " властивостей:");
 keys.forEach(function(k) {
   var v = all[k];
   var masked = (k.indexOf("SECRET") !== -1 || k.indexOf("KEY") !== -1)
     ? v.slice(0, 3) + "***" + v.slice(-2)
     : v;
   Logger.log("  " + k + " = \"" + masked + "\"  (довжина: " + v.length + ")");
 });

 var required = ["CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"];
 var missing = required.filter(function(k) { return !all[k]; });
 if (missing.length) {
   Logger.log("❌ Відсутні: " + missing.join(", "));
 } else {
   Logger.log("✅ Усі три властивості на місці.");
 }
}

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
*/
function dryRunPreview() {
 var props      = PropertiesService.getScriptProperties();
 var cloudName  = props.getProperty("CLOUDINARY_CLOUD_NAME");
 var apiKey     = props.getProperty("CLOUDINARY_API_KEY");
 var apiSecret  = props.getProperty("CLOUDINARY_API_SECRET");

 var resources = fetchAllCloudinaryResources_(cloudName, apiKey, apiSecret);
 var rows = resources.map(parseResource_).filter(Boolean).sort(sortRows_);

 var byTire = {};
 rows.forEach(function(r) {
   byTire[r[0]] = byTire[r[0]] || [];
   byTire[r[0]].push(r[1] === "quick" ? "quick" : "g" + r[6]);
 });

 Logger.log("Знайдено фото для " + Object.keys(byTire).length + " товарів:");
 Object.keys(byTire).sort(function(a, b) { return (+a) - (+b); }).forEach(function(id) {
   Logger.log("  #" + id + ": " + byTire[id].join(", "));
 });
}


// =============================================================================
//  🎯 Markt_* — підсвітка Preis (занизько / ок / зависоко)
//  Колонки V–Y: Markt_min / Markt_ziel / Markt_max / Markt_src
//  Пише бот після Gemini або меню «Заповнити Markt_* (формула)».
// =============================================================================

var MARKT_FG_LOW  = "#b8860b"; // жовтий/золотий текст — нижче ринку
var MARKT_FG_OK   = "#1b7a3d"; // зелений текст — у діапазоні
var MARKT_FG_HIGH = "#c62828"; // червоний текст — вище ринку
var MARKT_FG_CLR  = null;      // скинути до стандартного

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

function highlightPreisRow_(sheet, row) {
 var preis = parsePrice(sheet.getRange(row, T_VERKAUF + 1).getValue());
 var lo = parsePrice(sheet.getRange(row, T_MARKT_MIN + 1).getValue());
 var hi = parsePrice(sheet.getRange(row, T_MARKT_MAX + 1).getValue());
 var cell = sheet.getRange(row, T_VERKAUF + 1);
 // Текст, не фон; старий фон знімаємо, якщо був.
 cell.setBackground(null);
 if (!(lo > 0) || !(hi > 0) || !(preis > 0)) {
   cell.setFontColor(MARKT_FG_CLR);
   cell.setFontWeight("normal");
   return;
 }
 if (preis < lo) {
   cell.setFontColor(MARKT_FG_LOW).setFontWeight("bold");
 } else if (preis > hi) {
   cell.setFontColor(MARKT_FG_HIGH).setFontWeight("bold");
 } else {
   cell.setFontColor(MARKT_FG_OK).setFontWeight("bold");
 }
}

/** Меню: підсвітити всі Preis у Tires за Markt_*. */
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
 SpreadsheetApp.getUi().alert("Готово: Preis підсвічено по Markt_* (" + (last - 2) + " рядків).");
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
