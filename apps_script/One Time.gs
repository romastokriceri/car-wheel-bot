// =============================================================================
//  One Time.gs — діагностика / разові перевірки
// =============================================================================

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
