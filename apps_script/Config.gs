// =============================================================================
//  Config.gs — назви аркушів, індекси колонок, константи
// =============================================================================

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
var T_PHOTO      = 20;  // U — Notiz (колишній Photo_Folder; шлях більше не пишемо)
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
//  P(15)=Client         Q(16)=Verkaufsdatum         R(17)=Notiz (був Photo_Folder)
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
var D_PHOTO       = 17;  // R — Notiz (колишній Photo_Folder)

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
 "Einkaufspreis", "Preis", "Client", "Einkaufsdatum", "Verkaufsdatum", "Notiz"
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
 "Доступно":     "#2e7d32",
 "lager":        "#2e7d32",
 "Продано":      "#ffcdd2",
 "verkauft":     "#ffcdd2",
 "В очікуванні": "#fff9c4",
 "pending":      "#fff9c4",
 "Сірий":        "#c4c7c5",
 "grau":         "#c4c7c5",
 "В резерві":    "#c4c7c5",
};

// Фарбуємо статус лише до Notiz (U/R) — без Markt_* (V–Y) і далі
var STATUS_COLOR_LAST_COL_TIRES = T_PHOTO + 1;  // U
var STATUS_COLOR_LAST_COL_DISKS = D_PHOTO + 1;  // R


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

var DASH_COL_OFFSET = 1;
var SOURCE_SHEET_NAME = "Tires";

var SITE_HEADERS = [
 "Status", "ID", "Marke", "Modell", "Größe", "Zoll",
 "Dot", "Saison", "Anzahl im Set", "Durchschnitt", "Preis", "Typ"
];

var PHOTOS_HEADER_ROW = 3;
var FIRST_DATA_ROW = PHOTOS_HEADER_ROW + 1;
var FOLDER_PREFIX = "tires/";

// Markt_* — лише червоний текст у Preis, якщо ціна ВИЩЕ ринку.
// Зелений/жовтий/bold більше не ставимо (ціни актуальні вручну).
var MARKT_FG_HIGH = "#c62828";
var MARKT_FG_CLR  = null;
