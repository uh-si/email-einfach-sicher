/* email. einfach. sicher. – Browserlogik (ohne externe Bibliotheken) */
(function () {
  "use strict";
  const CHUNK = 8 * 1024 * 1024; // muss Vielfaches von 1 MiB sein (Server-Verschluesselung)
  const csrf = () => (document.querySelector('meta[name="csrf"]') || {}).content || "";

  function fmtSize(n) {
    const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(1).replace(".", ",") : n) + " " + u[i];
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Verständliche Meldung, wenn statt der erwarteten Antwort z. B. eine Fehlerseite eines Proxys ankommt
  function httpMessage(status) {
    if (status === 401 || status === 403) return "Keine Berechtigung (Fehler " + status + "). Bitte Seite neu laden und erneut anmelden.";
    if (status === 413) return "Die Anfrage ist zu groß für den Server oder einen vorgeschalteten Proxy (Fehler 413). Bitte den Administrator informieren.";
    if (status === 502 || status === 503 || status === 504) return "Der Server ist gerade nicht erreichbar (Fehler " + status + "). Bitte in einer Minute erneut versuchen.";
    if (status >= 500) return "Fehler auf dem Server (Fehler " + status + "). Bitte erneut versuchen.";
    if (status === 0) return "Keine Verbindung zum Server. Bitte die Seite neu laden.";
    return "Unerwartete Antwort vom Server (Fehler " + status + "). Bitte Seite neu laden und erneut versuchen.";
  }
  // Liest eine JSON-Antwort; kommt etwas anderes (HTML-Fehlerseite, leere Antwort), gibt es eine deutsche Meldung
  async function readJson(r) {
    const text = await r.text().catch(() => "");
    try { const j = JSON.parse(text); if (j && typeof j === "object") return j; } catch (e) { /* kein JSON */ }
    return { error: r.ok ? "Unerwartete Antwort vom Server (Status " + r.status + "). Möglicherweise stört ein vorgeschalteter Proxy. Bitte den Administrator informieren."
      : httpMessage(r.status), _notJson: true };
  }
  const T = (el, key, fallback) => (el && el.dataset[key]) || fallback;

  /* ---------------- Fortsetzbarer Upload ---------------- */
  function initUploader(root) {
    const endpoint = root.dataset.endpoint;
    const hidden = root.querySelector('input[type=hidden]');
    const input = root.querySelector('input[type=file]');
    const drop = root.querySelector(".drop");
    const list = root.querySelector(".uplist");
    const form = root.closest("form");
    const items = [];
    let running = false;

    // bereits fertige Uploads (z. B. nach Fehlermeldung im Formular)
    list.querySelectorAll("li[data-id]").forEach((li) => {
      const it = { id: li.dataset.id, done: true, li };
      li.querySelector("button").onclick = () => removeItem(it);
      items.push(it);
    });
    sync();

    function sync() {
      hidden.value = items.filter((i) => i.done && i.id).map((i) => i.id).join(",");
      const busy = items.some((i) => !i.done && !i.failed);
      if (form) form.querySelectorAll("[data-needs-uploads]").forEach((b) => (b.disabled = busy));
      const w = form && form.querySelector("[data-upload-wait]");
      if (w) w.hidden = !busy;
    }

    // Anfrage mit Zeitlimit: Eine hängende Verbindung soll nicht endlos „wartet …“ zeigen
    function api(method, url, body, headers, timeoutMs) {
      const ctl = typeof AbortController === "function" ? new AbortController() : null;
      const timer = ctl ? setTimeout(() => ctl.abort(), timeoutMs || 60000) : null;
      return fetch(url, { method, body, credentials: "same-origin", signal: ctl ? ctl.signal : undefined,
        headers: Object.assign({ "X-CSRF-Token": csrf() }, headers || {}) })
        .finally(() => { if (timer) clearTimeout(timer); });
    }

    // Teil der Datei lesen; Dateien aus Netzwerkfreigaben oder der Cloud liefert das Gerät manchmal nicht
    function readChunk(blob, timeoutMs) {
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error("timeout")), timeoutMs);
        blob.arrayBuffer().then((b) => { clearTimeout(timer); resolve(b); }, (e) => { clearTimeout(timer); reject(e); });
      });
    }
    const UNREADABLE = "Die Datei lässt sich nicht lesen. Liegt sie auf einer Netzwerkfreigabe oder in der Cloud, " +
      "bitte zuerst auf dem Gerät speichern (z. B. in der Dateien-App unter „Auf meinem iPhone“) und dann erneut auswählen.";

    function addFiles(files) {
      for (const f of files) {
        const li = document.createElement("li");
        li.innerHTML = '<span class="n"></span><span class="st">wartet …</span><button type="button" title="Entfernen">✕</button><div class="bar"><span></span></div>';
        li.querySelector(".n").textContent = f.name + " (" + fmtSize(f.size) + ")";
        list.appendChild(li);
        const it = { file: f, li, done: false, failed: false, id: null, cancelled: false };
        li.querySelector("button").onclick = () => removeItem(it);
        items.push(it);
      }
      sync();
      run();
    }

    async function removeItem(it) {
      it.cancelled = true;
      items.splice(items.indexOf(it), 1);
      it.li.remove();
      if (it.id) { api("DELETE", endpoint + "/" + it.id).catch(() => {}); if (it.key) localStorage.removeItem(it.key); }
      sync();
    }

    function setStatus(it, text, cls) {
      const st = it.li.querySelector(".st"); st.textContent = text; st.className = "st " + (cls || "");
    }

    async function run() {
      if (running) return; running = true;
      try {
        for (const it of items) {
          if (it.done || it.failed || it.cancelled) continue;
          await uploadOne(it);
        }
      } finally { running = false; sync(); }
    }

    async function uploadOne(it) {
      const f = it.file;
      it.key = "cm-up:" + endpoint + ":" + f.name + ":" + f.size + ":" + f.lastModified;
      const bar = it.li.querySelector(".bar span");
      let offset = 0;
      setStatus(it, "wird vorbereitet …");
      try {
        const saved = localStorage.getItem(it.key);
        if (saved) {
          const r = await api("GET", endpoint + "/" + saved);
          if (r.ok) { const j = await readJson(r); if (!j._notJson && j.received != null) { it.id = saved; offset = j.received; } else localStorage.removeItem(it.key); }
        }
        if (!it.id) {
          const r = await api("POST", endpoint, JSON.stringify({ name: f.name, size: f.size }), { "Content-Type": "application/json" });
          const j = await readJson(r);
          if (!r.ok || j._notJson || !j.id) throw new Error(j.error || httpMessage(r.status));
          it.id = j.id; localStorage.setItem(it.key, it.id);
        }
        let tries = 0, busy = 0; const t0 = Date.now(); const off0 = offset;
        while (offset < f.size || (f.size === 0 && offset === 0 && !it.sentEmpty)) {
          if (it.cancelled) return;
          if (f.size === 0) { it.sentEmpty = true; break; }
          const end = Math.min(offset + CHUNK, f.size);
          let data;
          try { data = await readChunk(f.slice(offset, end), 120000); } catch (e) { throw new Error(UNREADABLE); }
          if (it.cancelled) return;
          if (offset === off0) setStatus(it, "wird hochgeladen …");
          if (end === f.size) setStatus(it, "wird abgeschlossen …");
          let r;
          try {
            r = await api("PUT", endpoint + "/" + it.id + "?offset=" + offset, data, { "Content-Type": "application/octet-stream" }, 600000);
          } catch (e) {
            if (++tries > 30) throw new Error("Verbindung unterbrochen");
            setStatus(it, "Verbindung unterbrochen – neuer Versuch …", "err"); await sleep(Math.min(30000, 1000 * tries)); continue;
          }
          const j = await readJson(r);
          if (r.ok && j._notJson) throw new Error(j.error);
          if (r.status === 409 && j.received != null) { offset = j.received; continue; }
          if (r.status === 409 && j.busy && ++busy <= 900) {  // vorheriger Teil wird noch geschrieben/geprüft
            setStatus(it, "wird geprüft …"); await sleep(2000); continue;
          }
          if (!r.ok) { if (r.status >= 500 && ++tries <= 30) { await sleep(2000 * tries); continue; } throw new Error(j.error || httpMessage(r.status)); }
          tries = 0; offset = j.received;
          const pct = f.size ? Math.round(offset * 100 / f.size) : 100;
          bar.style.width = pct + "%";
          const secs = (Date.now() - t0) / 1000; const rate = secs > 0 ? (offset - off0) / secs : 0;
          const left = rate > 0 ? Math.round((f.size - offset) / rate) : 0;
          setStatus(it, pct + " % · " + fmtSize(rate) + "/s" + (left > 3 ? " · noch ca. " + (left > 90 ? Math.round(left / 60) + " Min." : left + " Sek.") : ""));
          if (j.complete && j.scan_status === "error") setStatus(it, "hochgeladen (Virenprüfung nicht möglich)", "ok");
        }
        bar.style.width = "100%";
        it.done = true; localStorage.removeItem(it.key);
        if (!it.li.querySelector(".st.ok")) setStatus(it, "✓ hochgeladen", "ok");
      } catch (e) {
        // Browser-Meldungen wie „Load failed“ oder „The string did not match the expected pattern“ übersetzen
        const msg = e && e.message && !/^(Load failed|Failed to fetch|NetworkError|The string did not match|Unexpected token|JSON|The operation was aborted|Fetch is aborted|signal is aborted|AbortError)/i.test(e.message)
          ? e.message : "Keine Verbindung zum Server oder unerwartete Antwort. Bitte die Seite neu laden und erneut versuchen (z. B. nach einem Wechsel zwischen WLAN und Mobilfunk).";
        it.failed = true; setStatus(it, "✕ " + msg, "err");
        if (it.key) localStorage.removeItem(it.key);
      }
      sync();
    }

    // fertige Datei, die auf dem Server entstanden ist (z. B. PDF aus dem Dokument-Editor)
    root.addEventListener("ees:add-done", (e) => {
      const d = e.detail;
      if (items.some((i) => i.id === d.id)) return;
      const li = document.createElement("li");
      li.dataset.id = d.id;
      li.innerHTML = '<span class="n"></span><span class="st ok">✓ angehängt</span><button type="button" title="Entfernen">✕</button><div class="bar"><span style="width:100%"></span></div>';
      li.querySelector(".n").textContent = d.name + " (" + fmtSize(d.size) + ")";
      list.appendChild(li);
      const it = { id: d.id, done: true, li };
      li.querySelector("button").onclick = () => removeItem(it);
      items.push(it); sync();
    });
    input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });
    drop.addEventListener("click", () => input.click());
    drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
    ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", (e) => addFiles(e.dataTransfer.files));
    if (form) form.addEventListener("submit", (e) => {
      if (items.some((i) => !i.done && !i.failed)) { e.preventDefault(); alert(T(root, "wait", "Bitte warten, bis alle Uploads abgeschlossen sind.")); }
    });
    window.addEventListener("beforeunload", (e) => { if (items.some((i) => !i.done && !i.failed)) { e.preventDefault(); e.returnValue = ""; } });
  }

  /* ---------------- Passwortgenerator (gut diktierbar) ---------------- */
  const WORDS = ("Ahorn Anker Apfel Bambus Banane Berg Birne Blume Boot Brief Brunnen Buche Burg Dach Delfin Drache Eiche Elch Ente Erde Falke Feder Feld Fisch Flamme Fluss Fuchs Garten Geige Gipfel Gold Hafen Hammer Hase Himmel Honig Insel Jacke Kaffee Kamel Kanu Katze Kerze Kiwi Koala Krone Kugel Lampe Leiter Linde Loewe Mango Meer Mond Moewe Muschel Nebel Nest Olive Orange Palme Panda Papier Pinsel Planet Quelle Rabe Regen Reise Ring Rose Salz Sand Schiff Sonne Stern Strand Tiger Tinte Turm Uhr Vogel Wald Wal Wolke Zebra Zelt Zucker").split(" ");
  function rnd(n) { const a = new Uint32Array(1); crypto.getRandomValues(a); return a[0] % n; }
  function genPassword() {
    const w = []; for (let i = 0; i < 3; i++) w.push(WORDS[rnd(WORDS.length)]);
    return w.join("-") + "-" + (10 + rnd(90));
  }
  document.querySelectorAll("[data-pwgen]").forEach((btn) => btn.addEventListener("click", () => {
    const f = document.getElementById(btn.dataset.pwgen); f.type = "text"; f.value = genPassword(); f.dispatchEvent(new Event("input"));
  }));
  document.querySelectorAll("[data-pwtoggle]").forEach((btn) => btn.addEventListener("click", () => {
    const f = document.getElementById(btn.dataset.pwtoggle); f.type = f.type === "password" ? "text" : "password";
  }));

  /* ---------------- Kopieren ---------------- */
  document.querySelectorAll("[data-copy]").forEach((btn) => btn.addEventListener("click", async () => {
    const src = document.getElementById(btn.dataset.copy);
    const val = src ? (src.value || src.textContent) : btn.dataset.copy;
    try { await navigator.clipboard.writeText(val.trim()); const o = btn.textContent; btn.textContent = "✓ kopiert"; setTimeout(() => (btn.textContent = o), 1500); } catch (e) { if (src && src.select) src.select(); }
  }));

  /* ---------------- Sicherheitsabfragen ---------------- */
  document.querySelectorAll("form[data-confirm]").forEach((f) => f.addEventListener("submit", (e) => {
    if (!confirm(f.dataset.confirm)) e.preventDefault();
  }));
  document.querySelectorAll("button[data-confirm]").forEach((b) => b.addEventListener("click", (e) => {
    if (!confirm(b.dataset.confirm)) e.preventDefault();
  }));

  /* ---------------- Umschalter (Modus, Mailanbieter, TLS) ---------------- */
  document.querySelectorAll("[data-switch]").forEach((group) => {
    const name = group.dataset.switch;
    const update = () => {
      const sel = document.querySelector('[name="' + name + '"]:checked') || document.querySelector('select[name="' + name + '"]');
      const val = sel ? sel.value : "";
      document.querySelectorAll('[data-show-' + name + ']').forEach((el) => {
        el.hidden = !el.getAttribute("data-show-" + name).split(" ").includes(val);
        el.querySelectorAll("input,select,textarea").forEach((i) => { if (i.dataset.req) i.required = !el.hidden; });
      });
      group.querySelectorAll(".mode").forEach((m) => m.classList.toggle("on", m.querySelector("input").checked));
    };
    document.querySelectorAll('[name="' + name + '"]').forEach((i) => i.addEventListener("change", update));
    update();
  });

  /* ---------------- Alle auswählen (Tabellen mit Kontrollkästchen) ---------------- */
  document.querySelectorAll("[data-checkall]").forEach((all) => {
    const boxes = () => Array.from(document.querySelectorAll('input[type=checkbox][name="' + all.dataset.checkall + '"]'));
    all.addEventListener("change", () => boxes().forEach((b) => { b.checked = all.checked; }));
    boxes().forEach((b) => b.addEventListener("change", () => {
      const bs = boxes();
      all.checked = bs.every((x) => x.checked);
      all.indeterminate = !all.checked && bs.some((x) => x.checked);
    }));
  });

  /* ---------------- Gültigkeit in Tagen + Minuten: Vorschau „gültig bis“ ---------------- */
  document.querySelectorAll("[data-validity]").forEach((box) => {
    const d = box.querySelector('[name="expiry_days"]'), m = box.querySelector('[name="expiry_minutes"]');
    const out = box.querySelector("[data-validity-out]");
    const pad = (n) => String(n).padStart(2, "0");
    const update = () => {
      const days = Math.max(0, parseInt(d.value || "0", 10) || 0), mins = Math.max(0, parseInt(m.value || "0", 10) || 0);
      const total = days * 1440 + mins, min = parseInt(box.dataset.min || "5", 10);
      if (total < min) { out.textContent = "Mindestens " + min + " Minuten."; out.classList.add("err"); return; }
      out.classList.remove("err");
      const t = new Date(Date.now() + total * 60000);
      const when = pad(t.getDate()) + "." + pad(t.getMonth() + 1) + "." + t.getFullYear() + " " + pad(t.getHours()) + ":" + pad(t.getMinutes());
      let dur = [];
      if (days) dur.push(days + (days === 1 ? " Tag" : " Tage"));
      if (mins) dur.push(mins + (mins === 1 ? " Minute" : " Minuten"));
      out.textContent = "Link gültig für " + dur.join(" und ") + " – bis " + when + " Uhr";
    };
    [d, m].forEach((i) => i.addEventListener("input", update));
    update();
  });

  /* ---------------- Adressbuch -> Empfaengerfeld ---------------- */
  document.querySelectorAll("[data-addto]").forEach((sel) => sel.addEventListener("change", () => {
    const f = document.getElementById(sel.dataset.addto);
    if (sel.value) {
      const cur = f.value.split(/[,;\s]+/).filter(Boolean);
      if (!cur.includes(sel.value)) cur.push(sel.value);
      f.value = cur.join(", ");
    }
    sel.value = "";
  }));
  document.querySelectorAll("[data-nav]").forEach((sel) => sel.addEventListener("change", () => {
    if (sel.value) location.href = sel.dataset.nav + encodeURIComponent(sel.value);
  }));
  document.querySelectorAll("[data-autosubmit]").forEach((el) => el.addEventListener("change", () => el.form.submit()));

  document.querySelectorAll("[data-uploader]").forEach(initUploader);

  // Dokument aus dem Editor als PDF an die Sendung hängen
  document.querySelectorAll("[data-attach-doc]").forEach((sel) => sel.addEventListener("change", async () => {
    const id = sel.value; if (!id) return;
    const up = sel.closest("form").querySelector("[data-uploader]");
    const label = sel.options[sel.selectedIndex].textContent;
    sel.disabled = true; sel.options[0].textContent = "⏳ PDF wird erstellt …";
    try {
      const r = await fetch("/api/documents/" + encodeURIComponent(id) + "/attach", { method: "POST", credentials: "same-origin", headers: { "X-CSRF-Token": csrf() } });
      const j = await readJson(r);
      if (!r.ok || j._notJson) throw new Error(j.error || httpMessage(r.status));
      up.dispatchEvent(new CustomEvent("ees:add-done", { detail: j }));
    } catch (e) { alert("„" + label + "“ konnte nicht angehängt werden: " + e.message); }
    sel.disabled = false; sel.options[0].textContent = "📄 Dokument als PDF anhängen …"; sel.value = "";
  }));

  // "Zurück" auf Meldungsseiten (javascript:-Links verbietet die Sicherheitsrichtlinie)
  document.querySelectorAll("[data-back]").forEach((a) => a.addEventListener("click", (e) => {
    if (history.length > 1) { e.preventDefault(); history.back(); }
  }));

  // Menü auf Smartphone/Tablet ein- und ausklappen
  document.querySelectorAll("[data-navtoggle]").forEach((btn) => {
    const side = btn.closest(".side");
    const set = (open) => { side.classList.toggle("open", open); btn.setAttribute("aria-expanded", open ? "true" : "false"); };
    btn.addEventListener("click", () => set(!side.classList.contains("open")));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") set(false); });
    side.querySelectorAll("nav a").forEach((a) => a.addEventListener("click", () => set(false)));
  });

  // Tabellen: Spaltenüberschriften als Beschriftung für die Kartenansicht. Passt eine Tabelle nicht
  // auf den Bildschirm (Smartphone, Tablet, schmales Fenster), wird sie als Karten angezeigt.
  const cardTables = [];
  document.querySelectorAll("table.list").forEach((table) => {
    const head = [...table.rows].find((r) => r.querySelector("th"));
    if (!head) return;
    head.classList.add("thead");
    const labels = [];
    [...head.cells].forEach((c) => { for (let i = 0; i < (c.colSpan || 1); i++) labels.push(c.textContent.trim()); });
    [...table.rows].forEach((row) => {
      if (row === head) return;
      let i = 0;
      [...row.cells].forEach((c) => {
        if (c.tagName === "TD" && labels[i] && (c.colSpan || 1) === 1) {
          c.dataset.label = labels[i];
          // Inhalt in einen Container legen, damit er auf schmalen Bildschirmen neben der Beschriftung bleibt
          const cv = document.createElement("div");
          cv.className = "cv";
          while (c.firstChild) cv.appendChild(c.firstChild);
          c.appendChild(cv);
        }
        i += c.colSpan || 1;
      });
    });
    cardTables.push(table);
  });
  const fitTables = () => {
    cardTables.forEach((table) => {
      const wrap = table.parentElement;
      table.classList.remove("cards");
      wrap.classList.remove("has-cards");
      const narrow = window.innerWidth <= 700;
      if (narrow || table.scrollWidth > wrap.clientWidth + 2) {
        table.classList.add("cards");
        wrap.classList.add("has-cards");
      }
    });
  };
  if (cardTables.length) {
    fitTables();
    let t;
    window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(fitTables, 120); });
  }

  // Unterschrift zeichnen oder als Bild hochladen (Profil)
  const sigForm = document.querySelector("[data-sigpad]");
  if (sigForm) {
    const cv = sigForm.querySelector("canvas"), g = cv.getContext("2d"), field = sigForm.querySelector('input[name="image"]');
    let drawing = false, drawn = false, last = null, uploaded = "";
    const reset = () => { g.clearRect(0, 0, cv.width, cv.height); drawn = false; uploaded = ""; field.value = ""; };
    const pos = (e) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
    g.lineCap = "round"; g.lineJoin = "round"; g.strokeStyle = "#1a2b6d"; g.lineWidth = 4;
    cv.addEventListener("pointerdown", (e) => { if (uploaded) reset(); drawing = true; last = pos(e); cv.setPointerCapture(e.pointerId); e.preventDefault(); });
    cv.addEventListener("pointermove", (e) => {
      if (!drawing) return;
      const p = pos(e); g.lineWidth = e.pressure && e.pointerType === "pen" ? 2 + e.pressure * 4 : 4;
      g.beginPath(); g.moveTo(last[0], last[1]); g.lineTo(p[0], p[1]); g.stroke(); last = p; drawn = true; e.preventDefault();
    });
    ["pointerup", "pointercancel", "pointerleave"].forEach((t) => cv.addEventListener(t, () => { drawing = false; }));
    sigForm.querySelector("[data-sig-clear]").addEventListener("click", reset);
    // nur den beschriebenen Bereich übernehmen
    const trimmed = () => {
      const d = g.getImageData(0, 0, cv.width, cv.height).data;
      let x0 = cv.width, y0 = cv.height, x1 = -1, y1 = -1;
      for (let y = 0; y < cv.height; y++) for (let x = 0; x < cv.width; x++) {
        if (d[(y * cv.width + x) * 4 + 3] > 16) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      }
      if (x1 < 0) return "";
      const pad = 8; x0 = Math.max(0, x0 - pad); y0 = Math.max(0, y0 - pad); x1 = Math.min(cv.width - 1, x1 + pad); y1 = Math.min(cv.height - 1, y1 + pad);
      const c = document.createElement("canvas"); c.width = x1 - x0 + 1; c.height = y1 - y0 + 1;
      c.getContext("2d").drawImage(cv, x0, y0, c.width, c.height, 0, 0, c.width, c.height);
      return c.toDataURL("image/png");
    };
    sigForm.querySelector("[data-sig-file]").addEventListener("change", (e) => {
      const f = e.target.files && e.target.files[0]; e.target.value = "";
      if (!f) return;
      if (!/^image\/(png|jpeg)$/.test(f.type)) { alert("Bitte ein Bild im Format PNG oder JPG wählen."); return; }
      const fr = new FileReader();
      fr.onload = () => {
        const im = new Image();
        im.onload = () => {
          const k = Math.min(1, 900 / im.width, 400 / im.height);
          const c = document.createElement("canvas"); c.width = Math.round(im.width * k); c.height = Math.round(im.height * k);
          const cg = c.getContext("2d"); cg.drawImage(im, 0, 0, c.width, c.height);
          // weißen Hintergrund durchsichtig machen, damit die Unterschrift auch auf farbigem Briefpapier passt
          const px = cg.getImageData(0, 0, c.width, c.height);
          for (let i = 0; i < px.data.length; i += 4) {
            const l = (px.data[i] + px.data[i + 1] + px.data[i + 2]) / 3;
            if (l > 225) px.data[i + 3] = 0; else if (l > 170) px.data[i + 3] = Math.round(px.data[i + 3] * (225 - l) / 55);
          }
          cg.putImageData(px, 0, 0);
          reset(); uploaded = c.toDataURL("image/png");
          const k2 = Math.min(cv.width / c.width, cv.height / c.height, 1);
          g.drawImage(c, (cv.width - c.width * k2) / 2, (cv.height - c.height * k2) / 2, c.width * k2, c.height * k2);
        };
        im.onerror = () => alert("Das Bild konnte nicht gelesen werden.");
        im.src = fr.result;
      };
      fr.readAsDataURL(f);
    });
    sigForm.addEventListener("submit", (e) => {
      if (e.submitter && e.submitter.name === "remove") return;
      field.value = uploaded || (drawn ? trimmed() : "");
      if (!field.value) { e.preventDefault(); alert("Bitte zuerst im Feld unterschreiben oder ein Bild hochladen."); }
    });
  }

  // Sprungmarke auf einen aufklappbaren Bereich (z. B. /documents#textbausteine): aufklappen und hinscrollen
  const openHash = () => {
    const el = location.hash.length > 1 ? document.getElementById(decodeURIComponent(location.hash.slice(1))) : null;
    if (el && el.tagName === "DETAILS") { el.open = true; el.scrollIntoView({ block: "start" }); }
  };
  openHash(); window.addEventListener("hashchange", openHash);
})();
