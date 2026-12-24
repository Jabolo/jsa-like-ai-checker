"""Additional reviewer controls for standalone full reports."""

REVIEW_TOOLS = r"""
<style>
.review-tools { position:relative; }
.review-tools > summary { cursor:pointer; padding:6px 10px; border:1px solid #aeb8c4; border-radius:6px; }
.review-tools-panel { position:absolute; z-index:20; right:0; min-width:220px; padding:10px; background:white; color:#17212b; border:1px solid #aeb8c4; border-radius:6px; box-shadow:0 3px 12px #0002; display:grid; gap:7px; }
.review-tools-panel button { width:100%; }
.review-tools-message { margin:0; font-size:12px; }
.review-note { display:block; margin-top:10px; font-size:13px; }
.review-note > summary { cursor:pointer; }
.review-note textarea { display:block; box-sizing:border-box; width:100%; min-height:64px; margin-top:4px; padding:6px; resize:vertical; font:inherit; }
#review-print-summary { display:none; }
@media (max-width:600px) { .review-tools-panel { right:0; left:auto; box-sizing:border-box; width:min(240px, 85vw); min-width:0; } }
@media print {
  html:has(body.review-summary-print), body.review-summary-print { height:auto !important; min-height:0 !important; overflow:visible !important; background:white !important; }
  body.review-summary-print > :not(#review-print-summary) { display:none !important; }
  body.review-summary-print #review-print-summary { display:block !important; color:#000; background:#fff; font:11pt/1.4 sans-serif; }
  #review-print-summary h1 { font-size:18pt; }
  #review-print-summary h2 { font-size:13pt; margin-top:1em; }
  #review-print-summary li { break-inside:avoid; white-space:pre-wrap; overflow-wrap:anywhere; }
}
</style>
<script>
(() => {
  if (!full) return;
  const ids = new Set(DATA.paragraphs.map(p => p.id));
  const runId = typeof DATA.meta.run_id === "string" && DATA.meta.run_id ? DATA.meta.run_id : null;
  const noteKey = runId && storageKey ? storageKey + "-notes-v1" : null;
  const notes = new Map();
  const isRecord = value => value !== null && typeof value === "object" && !Array.isArray(value);
  function validNotes(value) {
    return isRecord(value) && Object.entries(value).every(([id, note]) => ids.has(id) && typeof note === "string" && note.length <= 20000);
  }
  function validStatuses(value) {
    return isRecord(value) && Object.entries(value).every(([id, status]) => ids.has(id) && allowedStatuses.has(status));
  }
  if (noteKey) {
    try {
      const saved = JSON.parse(localStorage.getItem(noteKey) || "{}");
      if (validNotes(saved)) for (const [id, note] of Object.entries(saved)) if (note) notes.set(id, note);
    } catch { /* Pamięć może być niedostępna. */ }
  }
  function saveNotes() {
    if (!noteKey) return;
    try { localStorage.setItem(noteKey, JSON.stringify(Object.fromEntries(notes))); }
    catch { const notice = el("storage-notice"); if (notice) notice.textContent = "Postęp jest dostępny w tej karcie. Możesz go wyeksportować."; }
  }
  const tools = document.createElement("details");
  tools.className = "review-tools";
  const heading = document.createElement("summary");
  heading.textContent = "Postęp i podsumowanie";
  const panel = document.createElement("div");
  panel.className = "review-tools-panel";
  const exportButton = el("btn-export-state");
  exportButton.parentNode.insertBefore(tools, exportButton);
  tools.append(heading, panel);
  panel.append(exportButton);
  const importButton = document.createElement("button");
  importButton.type = "button";
  importButton.textContent = "Importuj postęp";
  const printButton = document.createElement("button");
  printButton.type = "button";
  printButton.textContent = "Drukuj podsumowanie / PDF";
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "application/json,.json";
  input.hidden = true;
  const message = document.createElement("p");
  message.className = "review-tools-message";
  message.setAttribute("role", "status");
  panel.append(importButton, printButton, input, message);
  if (!runId) {
    exportButton.disabled = true;
    importButton.disabled = true;
    message.textContent = "Brak identyfikatora analizy. Import i eksport postępu są niedostępne.";
  }
  exportButton.onclick = () => {
    const cleanStatuses = Object.fromEntries([...statuses].filter(([id, status]) => ids.has(id) && allowedStatuses.has(status)));
    const payload = {version: 1, run_id: DATA.meta.run_id, statuses: cleanStatuses, notes: Object.fromEntries(notes)};
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], {type:"application/json"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = "postep_przegladu.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  };
  importButton.onclick = () => input.click();
  input.onchange = async () => {
    const file = input.files && input.files[0];
    if (!file) return;
    try {
      // JSON can encode one UTF-16 code unit as six ASCII bytes (\\uXXXX).
      // Account for every maximum-length note, both ID maps, and formatting.
      const maxBytes = 1024 + runId.length * 6 + [...ids].reduce((sum, id) => sum + 120000 + String(id).length * 12 + 128, 0);
      if (file.size > maxBytes) throw new Error("Plik jest zbyt duży.");
      const payload = JSON.parse(await file.text());
      if (!isRecord(payload) || payload.version !== 1 || typeof payload.run_id !== "string" || payload.run_id !== DATA.meta.run_id)
        throw new Error("Plik ma nieobsługiwany format lub pochodzi z innej analizy.");
      if (!validStatuses(payload.statuses) || !validNotes(payload.notes))
        throw new Error("Plik zawiera nieznane identyfikatory, statusy lub nieprawidłowe notatki.");
      statuses.clear();
      for (const [id, status] of Object.entries(payload.statuses)) statuses.set(id, status);
      notes.clear();
      for (const [id, note] of Object.entries(payload.notes)) if (note) notes.set(id, note);
      saveStatuses();
      saveNotes();
      render();
      message.textContent = "Zaimportowano postęp i notatki.";
    } catch (error) {
      message.textContent = error instanceof SyntaxError ? "Nieprawidłowy plik JSON." : (error.message || "Nie udało się odczytać pliku.");
    } finally { input.value = ""; }
  };
  function attachNotes() {
    for (const card of el("main-content").querySelectorAll(".p-card")) {
      if (card.querySelector(".review-note")) continue;
      const actions = card.querySelector(".p-actions[data-pid]");
      const id = actions && actions.dataset.pid;
      if (!ids.has(id)) continue;
      const label = document.createElement("details");
      label.className = "review-note";
      label.open = notes.has(id);
      const noteHeading = document.createElement("summary");
      noteHeading.textContent = "Notatka recenzenta · " + id;
      label.append(noteHeading);
      const field = document.createElement("textarea");
      field.maxLength = 20000;
      field.value = notes.get(id) || "";
      field.placeholder = "Dodaj notatkę do akapitu…";
      field.setAttribute("aria-label", "Notatka recenzenta · " + id);
      field.addEventListener("input", () => {
        if (field.value) notes.set(id, field.value); else notes.delete(id);
        saveNotes();
        for (const other of el("main-content").querySelectorAll(".p-card")) {
          const otherActions = other.querySelector(".p-actions[data-pid]");
          const otherField = other.querySelector(".review-note textarea");
          if (other !== card && otherActions && otherActions.dataset.pid === id && otherField) otherField.value = field.value;
        }
      });
      label.append(field);
      card.append(label);
    }
  }
  attachNotes();
  new MutationObserver(attachNotes).observe(el("main-content"), {childList:true, subtree:true});
  function preparePrint() {
    let summary = document.getElementById("review-print-summary");
    if (!summary) { summary = document.createElement("section"); summary.id = "review-print-summary"; document.body.append(summary); }
    summary.replaceChildren();
    function add(tag, text, parent = summary) { const node = document.createElement(tag); node.textContent = text; parent.append(node); return node; }
    add("h1", "Podsumowanie przeglądu pracy");
    add("p", "Źródło: " + (DATA.meta.source_file || "Nie podano") + " · Identyfikator analizy: " + (DATA.meta.run_id || "brak"));
    const scored = DATA.paragraphs.filter(isScored);
    const selected = DATA.paragraphs.filter(p => Number.isInteger(p.review_series));
    const words = rows => rows.reduce((sum, p) => sum + (Number.isFinite(p.word_count) ? p.word_count : 0), 0);
    const selectedWords = words(selected), scoredWords = words(scored);
    const share = scoredWords ? new Intl.NumberFormat("pl-PL", {maximumFractionDigits:1}).format(100 * selectedWords / scoredWords) + "%" : "—";
    add("p", `Akapity w seriach: ${selected.length} z ${scored.length} ocenionych. Słowa w seriach: ${selectedWords} z ${scoredWords} ocenionych (${share}).`);
    add("h2", "Serie do przeczytania");
    const series = new Map();
    for (const p of selected) { if (!series.has(p.review_series)) series.set(p.review_series, []); series.get(p.review_series).push(p); }
    if (!series.size) add("p", "Brak serii.");
    else {
      const list = add("ul", "");
      for (const [number, paragraphs] of series) add("li", `Seria ${number} · ${sectionMap.get(paragraphs[0].section_id)?.title || "Bez sekcji"} · ${paragraphs.map(p => p.id).join(", ")}`, list);
    }
    add("h2", "Decyzje i notatki recenzenta");
    const reviewed = DATA.paragraphs.filter(p => statuses.has(p.id) || notes.has(p.id));
    if (!reviewed.length) add("p", "Brak decyzji i notatek.");
    else {
      const list = add("ul", "");
      for (const p of reviewed) add("li", `${p.id} · ${sectionMap.get(p.section_id)?.title || "Bez sekcji"} · ${{todo:"Do przejrzenia", reviewed:"Przejrzano"}[statuses.get(p.id)] || "Bez decyzji"}${notes.has(p.id) ? "\nNotatka: " + notes.get(p.id) : ""}`, list);
    }
    add("p", "Wyniki wskazują fragmenty do lektury. Nie ustalają autorstwa ani nie podają procentu tekstu AI; częstość błędów nie jest znana.");
    document.body.classList.add("review-summary-print");
  }
  window.addEventListener("beforeprint", preparePrint);
  window.addEventListener("afterprint", () => document.body.classList.remove("review-summary-print"));
  printButton.onclick = () => window.print();
})();
</script>
"""
