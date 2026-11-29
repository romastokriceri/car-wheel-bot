// =============================================================================
//  Dashboard.gs — updateDashboard()
//  Перша колонка (A) навмисно порожня — вивід зсунутий на DASH_COL_OFFSET.
// =============================================================================

function dc(n) { return n + DASH_COL_OFFSET; }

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
 var soldGrey = [];      // продані «колись сірі» (мітка [сірий…] у Notiz) — окрема бухгалтерія
 var greyKits = 0;       // диски, що пішли в комплекті з сірою шиною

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

     var tireGrey = hasGreyMark_(row[T_PHOTO]);
     if (idLower) soldTiresIds[idLower] = { salePrice: salePrice, buyPrice: buyPrice, date: date, grey: tireGrey };
     (tireGrey ? soldGrey : soldTires).push({ id: idLower, date: date, salePrice: salePrice, buyPrice: buyPrice });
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

     var archGrey = hasGreyMark_(r[UNIFIED_PHOTO]);
     if (idLower) soldTiresIds[idLower] = { salePrice: preis, buyPrice: einkauf, date: aDate, grey: archGrey };
     (archGrey ? soldGrey : soldTires).push({ id: idLower, date: aDate, salePrice: preis, buyPrice: einkauf });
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
         if (soldTiresIds[dIdLower].grey) greyKits++; else duplicateKitsCount++;

         if (!diskDate && soldTiresIds[dIdLower].date) {
           diskDate = soldTiresIds[dIdLower].date;
           disksSheet.getRange(d + 1, D_VERKAUF_DAT + 1).setValue(diskDate);
         }
       }

       if (!diskDate || isNaN(diskDate.getTime())) {
         diskDate = new Date();
         disksSheet.getRange(d + 1, D_VERKAUF_DAT + 1).setValue(diskDate);
       }

       if (isDuplicate && soldTiresIds[dIdLower].grey) {
         // диск у комплекті з сірою шиною — гроші вже в «Продано сірих» по шині
       } else if (!isDuplicate && hasGreyMark_(dRow[D_PHOTO])) {
         soldGrey.push({ id: dId, date: diskDate, salePrice: finalSalePrice, buyPrice: finalBuyPrice });
       } else {
         soldDisks.push({ id: dId, date: diskDate, salePrice: finalSalePrice, buyPrice: finalBuyPrice, isDuplicate: isDuplicate });
       }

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
       if (soldTiresIds[idLower].grey) greyKits++; else duplicateKitsCount++;
       if (!aDate && soldTiresIds[idLower].date) aDate = soldTiresIds[idLower].date;
     }
     if (isDuplicate && soldTiresIds[idLower].grey) return;
     if (!isDuplicate && hasGreyMark_(r[UNIFIED_PHOTO])) {
       soldGrey.push({ id: String(r[UNIFIED_ID]), date: aDate, salePrice: finalSalePrice, buyPrice: finalBuyPrice });
       return;
     }
     soldDisks.push({ id: String(r[UNIFIED_ID]), date: aDate, salePrice: finalSalePrice, buyPrice: finalBuyPrice, isDuplicate: isDuplicate });
   });
 }

 // ── 3. ГРУПУВАННЯ ПО МІСЯЦЯХ (з лічильником комплектів) ──
 var monthMap = {};

 soldTires.forEach(function(item) {
   var key = item.date.getFullYear() + "-" + padLeft(item.date.getMonth() + 1, 2);
   if (!monthMap[key]) monthMap[key] = { revenue: 0, cost: 0, count: 0, kits: 0, gRevenue: 0, gCost: 0, gCount: 0 };
   monthMap[key].revenue += item.salePrice;
   monthMap[key].cost    += item.buyPrice;
   monthMap[key].count++;
 });

 soldGrey.forEach(function(item) {
   var key = item.date.getFullYear() + "-" + padLeft(item.date.getMonth() + 1, 2);
   if (!monthMap[key]) monthMap[key] = { revenue: 0, cost: 0, count: 0, kits: 0, gRevenue: 0, gCost: 0, gCount: 0 };
   monthMap[key].gRevenue += item.salePrice;
   monthMap[key].gCost    += item.buyPrice;
   monthMap[key].gCount++;
 });

 soldDisks.forEach(function(item) {
   var key = item.date.getFullYear() + "-" + padLeft(item.date.getMonth() + 1, 2);
   if (!monthMap[key]) monthMap[key] = { revenue: 0, cost: 0, count: 0, kits: 0, gRevenue: 0, gCost: 0, gCount: 0 };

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

 var greyRevenue = soldGrey.reduce(function(s, i) { return s + i.salePrice; }, 0);
 var greyCost    = soldGrey.reduce(function(s, i) { return s + i.buyPrice;  }, 0);
 var greyGross   = greyRevenue - greyCost;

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

 sectionHeader(4, "🔢 Загальний підсумок (Шини + Диски, без сірих)");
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

 sectionHeader(32, "🩶 Продано сірих (окрема бухгалтерія)");
 var greySummary = [
   ["Продано сірих лотів:",              soldGrey.length + " шт." + (greyKits > 0 ? " (+" + greyKits + " диск(ів) у комплекті)" : "")],
   ["Виручка (сірі):",                   greyRevenue.toFixed(2) + "€"],
   ["Собівартість (сірі):",              greyCost.toFixed(2) + "€"],
   ["Валовий прибуток (сірі):",          greyGross.toFixed(2) + "€"],
   ["Разом із сірими — валовий:",        (grandGross + greyGross).toFixed(2) + "€"],
   ["Разом із сірими — чистий:",         (grandNet + greyGross).toFixed(2) + "€"],
 ];
 greySummary.forEach(function(row, idx) {
   write(33 + idx, 1, row[0]);
   write(33 + idx, 2, row[1]);
 });
 style(36, 2, 1, 1, { bold: true, color: greyGross >= 0 ? "#2e7d32" : "#c62828" });

 var accNow = new Date();
 var accMonth = accNow.getFullYear() + "-" + padLeft(accNow.getMonth() + 1, 2);
 var accMonthCosts = getAccountingCosts(ss, accMonth);
 var accAll = listAccountingTotals_(ss);
 sectionHeader(40, "💶 Бухгалтерія (оголошення / буст) + сірий резерв");
 var accSummary = [
   ["Сірий резерв усього (шини+диски):", (tiresGrau + disksGrau) + " шт."],
   ["Гроші в сірому резерві:",           (tiresGrauValue + disksGrauValue).toFixed(2) + "€"],
   ["Витрати на пости цей місяць:",      accMonthCosts.toFixed(2) + "€"],
   ["Витрати на пости (усі часи):",      accAll.toFixed(2) + "€"],
   ["Аркуш:",                            ACCOUNTING_SHEET + " (Date / Type / Item_ID / Amount / Note / Status)"],
 ];
 accSummary.forEach(function(row, idx) {
   write(41 + idx, 1, row[0]);
   write(41 + idx, 2, row[1]);
 });

 var mStart = 48;
 sectionHeader(mStart, "📅 Загальна статистика по місяцях");
 var mHeaders = ["Місяць", "Продано лотів", "з них Комплектів", "Виручка", "Собівартість", "Непр. витрати", "Валовий прибуток", "Чистий прибуток", "Сер. чек", "Сірих лотів", "Сірі: виручка", "Сірі: собівартість"];
 dash.getRange(mStart + 1, dc(1), 1, mHeaders.length)
   .setValues([mHeaders]).setBackground("#455a64").setFontColor("white").setFontWeight("bold");

 months.forEach(function(month, idx) {
   var m        = monthMap[month];
   var indirect = getIndirectCosts(ss, month);
   var gross    = m.revenue - m.cost;
   var net      = gross - indirect;
   var r        = mStart + 2 + idx;

   var avgCheck = (m.count > 0 && m.revenue > 0) ? (m.revenue / m.count).toFixed(2) + "€" : "—";

   dash.getRange(r, dc(1), 1, 12).setValues([[
     month, m.count, m.kits > 0 ? m.kits + " шт." : "—", m.revenue.toFixed(2) + "€", m.cost.toFixed(2) + "€",
     indirect > 0 ? indirect.toFixed(2) + "€" : "—", gross.toFixed(2) + "€", net.toFixed(2) + "€",
     avgCheck,
     m.gCount > 0 ? m.gCount : "—", m.gCount > 0 ? m.gRevenue.toFixed(2) + "€" : "—", m.gCount > 0 ? m.gCost.toFixed(2) + "€" : "—"
   ]]);

   dash.getRange(r, dc(7)).setFontColor(gross >= 0 ? "#2e7d32" : "#c62828").setFontWeight("bold");
   dash.getRange(r, dc(8)).setFontColor(net   >= 0 ? "#2e7d32" : "#c62828").setFontWeight("bold");

   if (m.count > 0 && m.revenue === 0) dash.getRange(r, dc(4)).setBackground("#fff9c4");
   if (idx % 2 === 0) dash.getRange(r, dc(1), 1, 2).setBackground("#f5f5f5");
 });

 dash.autoResizeColumns(dc(1), 12);

 var toastMsg = "✅ Дашборд оновлено.";
 if (disksMissingPrice.length > 0) toastMsg += " ⚠️ " + disksMissingPrice.length + " диск(ів) без ціни продажу!";
 ss.toast(toastMsg, "Готово", 7);
}
