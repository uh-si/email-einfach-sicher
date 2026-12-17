// Unterschreiben lassen: Position wählen (Absender) und Unterschrift zeichnen (unterzeichnende Person)
(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  // Markierung „Unterschrift“ auf einer Seite anzeigen
  function showMarker(page, pl, label) {
    $$(".sigmark").forEach((m) => m.remove());
    if (!page || !pl) return;
    const m = document.createElement("div");
    m.className = "sigmark";
    m.style.left = (pl.x * 100) + "%"; m.style.top = (pl.y * 100) + "%"; m.style.width = (pl.w * 100) + "%";
    m.textContent = label || "✍ Unterschrift";
    page.appendChild(m);
  }

  // ---------------------------------------------------------------- Absender: Anfrage vorbereiten
  const form = $("[data-signedit]");
  if (form) {
    const pick = $("[data-signpick]", form);
    if (pick) pick.addEventListener("change", () => {
      const o = pick.selectedOptions[0];
      if (o && o.value) { $("#semail").value = o.value; if (o.dataset.name) $("#sname").value = o.dataset.name; }
    });
    const field = $("[data-placement]", form), size = $("[data-sigsize]", form);
    const hint = $("[data-placehint]", form), sizeSel = $("[data-sizesel]", form);
    let pl = null;
    const mode = () => ($$("[data-where]", form).find((r) => r.checked) || {}).value;
    const update = () => {
      const place = mode() === "place";
      hint.hidden = !place; sizeSel.hidden = !place;
      if (place && pl) {
        pl.w = parseFloat(size.value);
        pl.x = Math.min(pl.x, 1 - pl.w);
        const pg = $(`[data-page="${pl.page}"]`, form), pr = pg && pg.getBoundingClientRect();
        if (pr && pr.height) pl.y = Math.min(pl.y, Math.max(0, 1 - (pl.w * pr.width * 0.46) / pr.height - 0.01));
        field.value = JSON.stringify(pl);
        showMarker($(`[data-page="${pl.page}"]`, form), pl);
      } else { field.value = ""; showMarker(null); }
    };
    $$("[data-where]", form).forEach((r) => r.addEventListener("change", () => {
      update();
      if (mode() === "place" && !pl) $("[data-signpages]", form).scrollIntoView({ behavior: "smooth", block: "start" });
    }));
    size.addEventListener("change", update);
    $$(".signpage", form).forEach((page) => page.addEventListener("click", (e) => {
      const r = page.getBoundingClientRect();
      const w = parseFloat(size.value);
      const maxY = Math.max(0, 1 - (w * r.width * 0.46) / r.height - 0.01); // Kasten muss ganz auf die Seite passen
      pl = { page: +page.dataset.page, x: Math.max(0, Math.min((e.clientX - r.left) / r.width, 1 - w)),
             y: Math.max(0, Math.min((e.clientY - r.top) / r.height, maxY)), w: w };
      $$("[data-where]", form).forEach((x) => { x.checked = x.value === "place"; });
      update();
    }));
    form.addEventListener("submit", (e) => {
      if (mode() === "place" && !field.value) {
        e.preventDefault();
        alert("Bitte tippen Sie im Dokument auf die Stelle, an der die Unterschrift stehen soll – oder wählen Sie „Auf einem Unterschriftenblatt am Ende“.");
      }
    });
    update();
  }

  // Markierung in der Ansicht (Absender: Details; unterzeichnende Person)
  $$("[data-showmark]").forEach((el) => {
    try {
      const pl = JSON.parse(el.dataset.showmark);
      showMarker($(`[data-page="${pl.page}"]`), pl, el.dataset.label);
    } catch (e) { /* keine Position */ }
  });

  // ---------------------------------------------------------------- Unterzeichnende Person: Unterschrift zeichnen
  const sf = $("[data-signform]");
  if (sf) {
    const cv = $("canvas", sf), g = cv.getContext("2d"), field = $('input[name="signature"]', sf);
    let drawing = false, drawn = false, last = null;
    const fit = () => { // Zeichenfläche in Bildschirmauflösung (scharfe Linien auf dem Smartphone)
      const r = cv.getBoundingClientRect(), k = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.round(r.width * k), h = Math.round(r.height * k);
      if (w && (cv.width !== w || cv.height !== h)) {
        const old = drawn ? cv.toDataURL() : null;
        cv.width = w; cv.height = h;
        g.lineCap = "round"; g.lineJoin = "round"; g.strokeStyle = "#1a2b6d";
        if (old) { const im = new Image(); im.onload = () => g.drawImage(im, 0, 0, w, h); im.src = old; }
      }
    };
    fit(); window.addEventListener("resize", fit);
    const pos = (e) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
    cv.addEventListener("pointerdown", (e) => { drawing = true; last = pos(e); cv.setPointerCapture(e.pointerId); e.preventDefault(); });
    cv.addEventListener("pointermove", (e) => {
      if (!drawing) return;
      const p = pos(e), base = cv.width / 300;
      g.lineWidth = Math.max(2, base * (e.pointerType === "pen" && e.pressure ? 0.8 + e.pressure * 1.6 : 1.4));
      g.beginPath(); g.moveTo(last[0], last[1]); g.lineTo(p[0], p[1]); g.stroke(); last = p; drawn = true; e.preventDefault();
    });
    ["pointerup", "pointercancel"].forEach((t) => cv.addEventListener(t, () => { drawing = false; }));
    $("[data-sigclear]", sf).addEventListener("click", () => { g.clearRect(0, 0, cv.width, cv.height); drawn = false; });
    const trimmed = () => {
      const d = g.getImageData(0, 0, cv.width, cv.height).data;
      let x0 = cv.width, y0 = cv.height, x1 = -1, y1 = -1;
      for (let y = 0; y < cv.height; y++) for (let x = 0; x < cv.width; x++) {
        if (d[(y * cv.width + x) * 4 + 3] > 16) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      }
      if (x1 < 0 || (x1 - x0 < 12 && y1 - y0 < 12)) return ""; // ein Punkt ist keine Unterschrift
      const pad = 6; x0 = Math.max(0, x0 - pad); y0 = Math.max(0, y0 - pad); x1 = Math.min(cv.width - 1, x1 + pad); y1 = Math.min(cv.height - 1, y1 + pad);
      const k = Math.min(1, 900 / (x1 - x0 + 1), 360 / (y1 - y0 + 1));
      const c = document.createElement("canvas"); c.width = Math.round((x1 - x0 + 1) * k); c.height = Math.round((y1 - y0 + 1) * k);
      c.getContext("2d").drawImage(cv, x0, y0, x1 - x0 + 1, y1 - y0 + 1, 0, 0, c.width, c.height);
      return c.toDataURL("image/png");
    };
    sf.addEventListener("submit", (e) => {
      field.value = drawn ? trimmed() : "";
      const msg = !$('input[name="name"]', sf).value.trim() ? sf.dataset.errName
        : !field.value ? sf.dataset.errSig : !$('input[name="consent"]', sf).checked ? sf.dataset.errConsent : "";
      if (msg) { e.preventDefault(); alert(msg); return; }
      const b = $("button[type=submit], button:not([type])", sf);
      if (b) { b.dataset.label = b.dataset.label || b.textContent; b.disabled = true; b.textContent = "…"; }
    });
    // Zurück-Taste: Seite kommt aus dem Browser-Zwischenspeicher – Schaltfläche wieder freigeben
    window.addEventListener("pageshow", (e) => {
      const b = $("button[type=submit], button:not([type])", sf);
      if (e.persisted && b && b.dataset.label) { b.disabled = false; b.textContent = b.dataset.label; }
    });
  }
})();
