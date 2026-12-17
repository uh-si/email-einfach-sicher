/* Briefkopf-Gestalter: speichert automatisch und zeigt eine Vorschau (Musterbrief, erste Seite). */
(function () {
  "use strict";
  const root = document.querySelector("[data-lh-editor]");
  if (!root) return;
  const id = root.dataset.id;
  const form = root.querySelector("[data-lh-form]");
  const title = document.getElementById("lh-title");
  const status = root.querySelector("[data-savestatus]");
  const pstatus = root.querySelector("[data-prevstatus]");
  const img = root.querySelector("[data-preview]");
  const csrf = () => (document.querySelector('meta[name="csrf"]') || {}).content || "";
  if (!form) return;

  let timer = null, saving = null, last = "", dirty = false;
  form.addEventListener("submit", (e) => { e.preventDefault(); save(); });

  function collect() {
    const d = {};
    form.querySelectorAll("input[name], select[name], textarea[name]").forEach((el) => {
      if (el.name === "shared") return;
      if (el.type === "radio") { if (el.checked) d[el.name] = el.value; }
      else if (el.type === "checkbox") d[el.name] = el.checked;
      else if (el.type !== "file") d[el.name] = el.value;
    });
    const sh = form.querySelector("[data-shared]");
    return { title: title.value, data: d, shared: sh ? sh.checked : undefined };
  }
  function setStatus(t, cls) { status.textContent = t; status.className = "savestatus " + (cls || ""); }

  function changed() {
    dirty = JSON.stringify(collect()) !== last;
    if (!dirty) return;
    setStatus("Nicht gespeichert …", "dirty");
    clearTimeout(timer);
    timer = setTimeout(save, 700);
  }

  async function save() {
    clearTimeout(timer);
    if (saving) await saving;
    const payload = collect();
    const body = JSON.stringify(payload);
    if (body === last) return true;
    setStatus("Wird gespeichert …", "busy");
    if (pstatus) pstatus.textContent = "wird aktualisiert …";
    saving = (async () => {
      try {
        const r = await fetch("/api/letterheads/" + id, { method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf() },
          body: JSON.stringify(Object.assign({ preview: true }, payload)) });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.error || "Fehler " + r.status);
        last = body; dirty = JSON.stringify(collect()) !== last;
        setStatus("✓ Gespeichert", "ok");
        if (j.png) img.src = j.png;
        if (pstatus) pstatus.textContent = j.preview_error ? "nicht verfügbar" : "";
        return true;
      } catch (e) {
        setStatus("⚠ Nicht gespeichert: " + e.message, "err");
        if (pstatus) pstatus.textContent = "";
        return false;
      } finally { saving = null; }
    })();
    return saving;
  }

  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  title.addEventListener("input", changed);
  last = JSON.stringify(collect());

  // Platzhalter in den Informationsblock einfügen
  const info = form.querySelector('textarea[name="info"]');
  form.querySelectorAll("[data-insert]").forEach((b) => b.addEventListener("click", () => {
    const t = b.dataset.insert, s = info.selectionStart ?? info.value.length, e = info.selectionEnd ?? s;
    info.value = info.value.slice(0, s) + t + info.value.slice(e);
    info.focus(); info.selectionStart = info.selectionEnd = s + t.length;
    changed();
  }));

  // Eigenes Logo: im Browser verkleinern und als Bild übernehmen
  const file = form.querySelector("[data-logo-file]");
  const logoImg = form.querySelector('input[name="logo_img"]');
  const custom = form.querySelector('input[name="logo"][value="custom"]');
  if (file) file.addEventListener("change", () => {
    const f = file.files && file.files[0];
    if (!f) return;
    if (!/^image\/(png|jpeg|gif|webp)$/.test(f.type)) { alert("Bitte ein Bild im Format PNG, JPG, GIF oder WEBP wählen."); return; }
    const fr = new FileReader();
    fr.onload = () => {
      const im = new Image();
      im.onload = () => {
        const max = 1000, k = Math.min(1, max / Math.max(im.width, im.height));
        const c = document.createElement("canvas");
        c.width = Math.max(1, Math.round(im.width * k)); c.height = Math.max(1, Math.round(im.height * k));
        const g = c.getContext("2d");
        const keepAlpha = f.type !== "image/jpeg";
        if (!keepAlpha) { g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); }
        g.drawImage(im, 0, 0, c.width, c.height);
        const url = keepAlpha ? c.toDataURL("image/png") : c.toDataURL("image/jpeg", 0.9);
        if (url.length > 2.7 * 1024 * 1024) { alert("Das Bild ist zu groß."); return; }
        logoImg.value = url; custom.disabled = false; custom.checked = true; file.value = "";
        changed();
      };
      im.onerror = () => alert("Das Bild konnte nicht gelesen werden.");
      im.src = fr.result;
    };
    fr.readAsDataURL(f);
  });

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
  });
  window.addEventListener("beforeunload", (e) => { if (dirty || saving) { e.preventDefault(); e.returnValue = ""; } });
  root.querySelectorAll("form[data-leave]").forEach((f) => f.addEventListener("submit", async (e) => {
    if (dirty || saving) { e.preventDefault(); if (await save()) { dirty = false; f.submit(); } }
  }));
})();
