// Serienbrief: Empfänger suchen und auswählen, Ausgabeart umschalten
(function () {
  "use strict";
  const form = document.querySelector("[data-serial]");
  if (!form) return;
  const $ = (s) => form.querySelector(s), $$ = (s) => Array.from(form.querySelectorAll(s));
  const MAX = +form.dataset.max || 500, LETTER = form.dataset.letter === "1";
  const rows = $$("[data-row]"), search = $("[data-serialsearch]");
  const mode = () => ($$("[data-mode]").find((r) => r.checked) || {}).value || "print";
  const box = (r) => r.querySelector("input[type=checkbox]");
  const checked = () => rows.filter((r) => box(r).checked);

  function update() {
    const m = mode();
    $$("[data-for]").forEach((el) => { el.hidden = el.dataset.for !== m; });
    const subj = $("#subj"); if (subj) subj.required = m === "mail";
    const sel = checked(), n = sel.length;
    const count = $("[data-selcount]");
    if (count) count.textContent = n ? `(${n} ausgewählt)` : "";
    const skip = m === "mail" ? sel.filter((r) => r.dataset.mail !== "1").length
      : (LETTER ? sel.filter((r) => r.dataset.addr !== "1").length : 0);
    const hint = $("[data-skiphint]");
    if (hint) {
      hint.textContent = skip ? `${skip} der ausgewählten Empfänger ${skip === 1 ? "hat" : "haben"} ` +
        `${m === "mail" ? "keine E-Mail-Adresse" : "keine Postanschrift"} und ${skip === 1 ? "wird" : "werden"} übersprungen.` : "";
    }
    const go = $("[data-serialgo]"), k = n - skip;
    if (go && !go.dataset.busy) go.textContent = n ? `📬 Serienbrief erstellen (${k} ${k === 1 ? "Brief" : "Briefe"})` : "📬 Serienbrief erstellen";
  }
  function filter() {
    const q = (search ? search.value : "").trim().toLowerCase();
    rows.forEach((r) => { r.hidden = !!q && !r.textContent.toLowerCase().includes(q); });
  }
  if (search) search.addEventListener("input", filter);
  const all = $("[data-selall]"), none = $("[data-selnone]");
  if (all) all.addEventListener("click", () => {
    let n = checked().length;
    for (const r of rows) {
      if (r.hidden || box(r).checked) continue;
      if (n >= MAX) { alert(`Höchstens ${MAX} Empfänger je Serienbrief.`); break; }
      box(r).checked = true; n++;
    }
    update();
  });
  if (none) none.addEventListener("click", () => { rows.forEach((r) => { if (!r.hidden) box(r).checked = false; }); update(); });
  form.addEventListener("change", update);
  form.addEventListener("submit", (e) => {
    const n = checked().length;
    if (!n) { e.preventDefault(); alert("Bitte wählen Sie mindestens einen Empfänger aus."); return; }
    if (n > MAX) { e.preventDefault(); alert(`Höchstens ${MAX} Empfänger je Serienbrief.`); return; }
    const go = $("[data-serialgo]");
    if (go) { go.dataset.busy = "1"; setTimeout(() => { go.disabled = true; go.textContent = "Wird gestartet …"; }, 0); }
  });
  // Zurück-Taste: Seite kommt aus dem Browser-Zwischenspeicher – Schaltfläche wieder freigeben
  window.addEventListener("pageshow", (e) => {
    const go = $("[data-serialgo]");
    if (e.persisted && go && go.dataset.busy) { delete go.dataset.busy; go.disabled = false; }
    update(); // auch vom Browser wiederhergestellte Häkchen mitzählen
  });
  filter(); update();
})();
