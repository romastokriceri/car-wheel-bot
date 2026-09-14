const statusEl = document.getElementById("status");

function setStatus(t) {
  statusEl.textContent = t;
}

async function saveDraft(draft) {
  if (!draft || draft.source !== "carwheel-bot") {
    throw new Error("Це не чернетка CarWheel");
  }
  await chrome.storage.local.set({ kaDraft: draft });
  setStatus("Чернетка #" + draft.id + " збережена");
}

document.getElementById("file").addEventListener("change", async (e) => {
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  try {
    const draft = JSON.parse(await file.text());
    await saveDraft(draft);
  } catch (err) {
    setStatus(String(err.message || err));
  }
});

document.getElementById("clip").addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    await saveDraft(JSON.parse(text));
  } catch (err) {
    setStatus("Буфер порожній або це не JSON");
  }
});

document.getElementById("copy").addEventListener("click", async () => {
  const { kaDraft } = await chrome.storage.local.get("kaDraft");
  if (!kaDraft) {
    setStatus("Немає чернетки — спочатку файл або буфер");
    return;
  }
  try {
    await navigator.clipboard.writeText(JSON.stringify(kaDraft));
    setStatus("JSON скопійовано");
  } catch (err) {
    setStatus("Не вдалось записати в буфер");
  }
});

document.getElementById("fill").addEventListener("click", async () => {
  const { kaDraft } = await chrome.storage.local.get("kaDraft");
  if (!kaDraft) {
    setStatus("Спочатку завантаж JSON");
    return;
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id || !/kleinanzeigen\.de/i.test(tab.url || "")) {
    setStatus("Відкрий вкладку kleinanzeigen.de");
    return;
  }
  try {
    await chrome.tabs.sendMessage(tab.id, { type: "FILL_KA_DRAFT", draft: kaDraft });
    setStatus("Заповнюю форму…");
  } catch (err) {
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content.js"],
    });
    await chrome.tabs.sendMessage(tab.id, { type: "FILL_KA_DRAFT", draft: kaDraft });
    setStatus("Заповнюю форму…");
  }
});
