function setNativeValue(el, value) {
  if (!el) return false;
  const proto =
    el.tagName === "TEXTAREA"
      ? HTMLTextAreaElement.prototype
      : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
  if (setter) setter.call(el, value);
  else el.value = value;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  el.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true }));
  return true;
}

function visible(el) {
  if (!el) return false;
  const s = getComputedStyle(el);
  return s.display !== "none" && s.visibility !== "hidden" && el.offsetParent !== null;
}

function byLabel(re, tag) {
  const nodes = document.querySelectorAll("label, span, p, div, legend");
  for (const n of nodes) {
    const t = (n.textContent || "").trim();
    if (!re.test(t) || t.length > 80) continue;
    const id = n.getAttribute("for");
    if (id) {
      const el = document.getElementById(id);
      if (el && (!tag || el.tagName === tag)) return el;
    }
    const wrap = n.closest("div, label, fieldset") || n.parentElement;
    if (!wrap) continue;
    const el = wrap.querySelector(tag === "TEXTAREA" ? "textarea" : "input:not([type=hidden])");
    if (el && (!tag || el.tagName === tag) && visible(el)) return el;
  }
  return null;
}

function firstMatch(selectors) {
  for (const s of selectors) {
    const el = document.querySelector(s);
    if (el && visible(el)) return el;
  }
  return null;
}

function fillText(selectors, labelRe, value, tag) {
  if (value === undefined || value === null || value === "") return false;
  const el = firstMatch(selectors) || byLabel(labelRe, tag);
  return setNativeValue(el, String(value));
}

function clickIfLabel(re) {
  const buttons = document.querySelectorAll("button, [role=button], label, span");
  for (const b of buttons) {
    if (re.test((b.textContent || "").trim()) && visible(b)) {
      b.click();
      return true;
    }
  }
  return false;
}

async function attachPhotos(urls) {
  if (!urls || !urls.length) return 0;
  const input = document.querySelector('input[type="file"]');
  if (!input) return 0;
  const files = [];
  for (let i = 0; i < urls.length; i++) {
    try {
      const res = await fetch(urls[i]);
      const blob = await res.blob();
      const name = "ka_" + (i + 1) + ".jpg";
      files.push(new File([blob], name, { type: blob.type || "image/jpeg" }));
    } catch (e) {
      console.warn("KA photo fetch failed", urls[i], e);
    }
  }
  if (!files.length) return 0;
  const dt = new DataTransfer();
  files.forEach((f) => dt.items.add(f));
  input.files = dt.files;
  input.dispatchEvent(new Event("change", { bubbles: true }));
  input.dispatchEvent(new Event("input", { bubbles: true }));
  return files.length;
}

async function fillDraft(draft) {
  const titleOk = fillText(
    ['input[name*="title" i]', "#title", 'input[id*="title" i]', 'input[placeholder*="Titel" i]'],
    /^(titel|title)\b/i,
    draft.title,
    "INPUT"
  );
  const descOk = fillText(
    ['textarea[name*="desc" i]', "textarea#description", 'textarea[placeholder*="Beschreib" i]'],
    /beschreib/i,
    draft.description,
    "TEXTAREA"
  );
  const priceOk = fillText(
    ['input[name*="price" i]', 'input[id*="price" i]', 'input[inputmode="decimal"]', 'input[placeholder*="Preis" i]'],
    /^preis\b/i,
    draft.price ? String(draft.price) : "",
    "INPUT"
  );
  const zipOk = fillText(
    ['input[name*="zip" i]', 'input[name*="plz" i]', 'input[id*="zip" i]', 'input[autocomplete="postal-code"]'],
    /^(plz|postleitzahl)\b/i,
    draft.zip,
    "INPUT"
  );

  clickIfLabel(/gebraucht/i);
  if (/versand/i.test(draft.shipping || "")) clickIfLabel(/versand/i);
  clickIfLabel(/abholung/i);

  const photos = await attachPhotos(draft.photos || []);
  return { titleOk, descOk, priceOk, zipOk, photos };
}

async function importClipboardDraft() {
  let text;
  try {
    text = await navigator.clipboard.readText();
  } catch (e) {
    return { ok: false, msg: "Немає доступу до буфера: " + e.message };
  }

  let draft;
  try {
    draft = JSON.parse(text);
  } catch (e) {
    return { ok: false, msg: "У буфері не JSON. Скопіюйте чернетку з Telegram ще раз." };
  }

  if (!draft || typeof draft !== "object" || !draft.title) {
    return { ok: false, msg: "JSON без поля title. Перевірте чернетку." };
  }

  await chrome.storage.local.set({ kaDraft: draft });
  return { ok: true, title: draft.title };
}

function ensureBar() {
  if (document.getElementById("carwheel-ka-bar")) return;
  const bar = document.createElement("div");
  bar.id = "carwheel-ka-bar";
  bar.style.cssText =
    "position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#111;color:#fff;" +
    "padding:10px 14px;border-radius:12px;font:13px/1.3 sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.3);";
  bar.innerHTML =
    '<div style="margin-bottom:6px">CarWheel KA</div>' +
    '<button id="carwheel-ka-fill" style="padding:6px 10px;border:0;border-radius:8px;cursor:pointer;margin-right:6px">Заповнити</button>' +
    '<button id="carwheel-ka-json" title="Завантажити чернетку JSON з буфера обміну" style="padding:6px 10px;border:0;border-radius:8px;cursor:pointer">JSON</button>';
  document.body.appendChild(bar);

  document.getElementById("carwheel-ka-fill").addEventListener("click", async () => {
    const { kaDraft } = await chrome.storage.local.get("kaDraft");
    if (!kaDraft) {
      alert("Спочатку натисни JSON і завантаж чернетку з буфера обміну.");
      return;
    }
    const r = await fillDraft(kaDraft);
    alert(
      "Готово.\nTitel: " + (r.titleOk ? "так" : "ні") +
      "\nТекст: " + (r.descOk ? "так" : "ні") +
      "\nPreis: " + (r.priceOk ? "так" : "ні") +
      "\nPLZ: " + (r.zipOk ? "так" : "ні") +
      "\nФото: " + r.photos +
      "\n\nПеревір категорію і оплати буст сам."
    );
  });
  document.getElementById("carwheel-ka-json").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      const text = await navigator.clipboard.readText();
      if (!text.trim()) throw new Error("Буфер обміну порожній.");

      const draft = JSON.parse(text);
      if (!draft || typeof draft !== "object" || Array.isArray(draft) ||
          draft.source !== "carwheel-bot" || !String(draft.id || "").trim() ||
          !String(draft.title || "").trim() || !String(draft.description || "").trim()) {
        throw new Error("У буфері немає коректної чернетки CarWheel.");
      }

      await chrome.storage.local.set({ kaDraft: draft });
      const originalLabel = button.textContent;
      button.textContent = `JSON #${draft.id} ✓`;
      window.setTimeout(() => { button.textContent = originalLabel; }, 2500);
    } catch (e) {
      alert(e instanceof SyntaxError
        ? "У буфері немає коректного JSON. Скопіюй JSON-чернетку з Telegram і спробуй ще раз."
        : (e.message || "Не вдалось прочитати JSON з буфера."));
    }
  });
}

chrome.runtime.onMessage.addListener((msg, _s, sendResponse) => {
  if (msg && msg.type === "FILL_KA_DRAFT") {
    fillDraft(msg.draft).then(sendResponse);
    return true;
  }
});

ensureBar();