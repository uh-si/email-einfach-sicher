// Scannen mit dem Smartphone: Foto → Ecken setzen → entzerren → Filter → PDF (Bildverarbeitung im Browser)
(function () {
  "use strict";
  const root = document.querySelector("[data-scanner]");
  if (!root) return;
  const $ = (s, r) => (r || root).querySelector(s);
  const $$ = (s, r) => Array.from((r || root).querySelectorAll(s));
  const MAX_PAGES = +root.dataset.max || 50;
  const SRC_MAX = 3200;   // Quelle höchstens so groß (Speicher auf dem Smartphone)
  const OUT_MAX = 2400;   // längste Seite des Ergebnisses (ca. 200 dpi bei A4)
  const csrf = () => (document.querySelector('meta[name="csrf"]') || {}).content || "";

  const pages = [];       // {src: Canvas, quad: [[x,y]×4], filter, blob, thumb}
  let cur = null, curIndex = -1;  // Seite in Bearbeitung

  // ---------------------------------------------------------------- Bild laden
  async function loadImage(file) {
    let bmp;
    try {
      bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    } catch (e) {
      bmp = await new Promise((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => { const im = new Image(); im.onload = () => res(im); im.onerror = rej; im.src = fr.result; };
        fr.onerror = rej; fr.readAsDataURL(file);
      });
    }
    const w = bmp.width, h = bmp.height;
    if (!w || !h) throw new Error("leer");
    const k = Math.min(1, SRC_MAX / Math.max(w, h));
    const c = document.createElement("canvas");
    c.width = Math.round(w * k); c.height = Math.round(h * k);
    const g = c.getContext("2d"); g.imageSmoothingQuality = "high"; g.drawImage(bmp, 0, 0, c.width, c.height);
    if (bmp.close) bmp.close();
    return c;
  }

  // ---------------------------------------------------------------- Ecken automatisch finden
  // helles Blatt auf dunklerem Untergrund: Otsu-Schwelle, größte helle Fläche, deren äußerste Punkte
  function detectQuad(src) {
    const k = Math.min(1, 360 / Math.max(src.width, src.height));
    const w = Math.max(8, Math.round(src.width * k)), h = Math.max(8, Math.round(src.height * k));
    const c = document.createElement("canvas"); c.width = w; c.height = h;
    const g = c.getContext("2d"); g.drawImage(src, 0, 0, w, h);
    const d = g.getImageData(0, 0, w, h).data, n = w * h, gray = new Uint8Array(n), hist = new Array(256).fill(0);
    for (let i = 0; i < n; i++) { const v = (d[i * 4] * 299 + d[i * 4 + 1] * 587 + d[i * 4 + 2] * 114) / 1000 | 0; gray[i] = v; hist[v]++; }
    let sum = 0; for (let i = 0; i < 256; i++) sum += i * hist[i];
    let sB = 0, wB = 0, best = 0, thr = 128;
    for (let t = 0; t < 256; t++) {
      wB += hist[t]; if (!wB) continue; const wF = n - wB; if (!wF) break;
      sB += t * hist[t]; const mB = sB / wB, mF = (sum - sB) / wF, v = wB * wF * (mB - mF) * (mB - mF);
      if (v > best) { best = v; thr = t; }
    }
    const lab = new Int32Array(n).fill(-1); let bestLab = -1, bestSize = 0; const stack = new Int32Array(n);
    for (let s = 0; s < n; s++) {
      if (lab[s] !== -1 || gray[s] <= thr) continue;
      let sp = 0, size = 0; stack[sp++] = s; lab[s] = s;
      while (sp) {
        const p = stack[--sp]; size++; const x = p % w, y = (p / w) | 0;
        const nb = [x > 0 ? p - 1 : -1, x < w - 1 ? p + 1 : -1, y > 0 ? p - w : -1, y < h - 1 ? p + w : -1];
        for (const q of nb) if (q >= 0 && lab[q] === -1 && gray[q] > thr) { lab[q] = s; stack[sp++] = q; }
      }
      if (size > bestSize) { bestSize = size; bestLab = s; }
    }
    const frac = bestSize / n;
    if (bestLab < 0 || frac < 0.12 || frac > 0.97) return fullQuad(src, 0.03);
    let tl = [0, 0, Infinity], tr = [0, 0, -Infinity], br = [0, 0, -Infinity], bl = [0, 0, -Infinity];
    for (let p = 0; p < n; p++) {
      if (lab[p] !== bestLab) continue;
      const x = p % w, y = (p / w) | 0;
      if (x + y < tl[2]) tl = [x, y, x + y];
      if (x - y > tr[2]) tr = [x, y, x - y];
      if (x + y > br[2]) br = [x, y, x + y];
      if (y - x > bl[2]) bl = [x, y, y - x];
    }
    const q = [tl, tr, br, bl].map((p) => [p[0] / k, p[1] / k]);
    // unplausibel (zu schmal) → ganzes Bild
    const a = area(q) / (src.width * src.height);
    return a < 0.1 ? fullQuad(src, 0.03) : q;
  }
  const fullQuad = (src, m) => {
    const x = src.width * (m || 0), y = src.height * (m || 0);
    return [[x, y], [src.width - x, y], [src.width - x, src.height - y], [x, src.height - y]];
  };
  const area = (q) => Math.abs(q.reduce((s, p, i) => { const n = q[(i + 1) % 4]; return s + p[0] * n[1] - n[0] * p[1]; }, 0)) / 2;
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

  // ---------------------------------------------------------------- Entzerren (Homographie) und Filter
  function homography(from, to) { // bildet „from“ (4 Punkte) auf „to“ ab
    const A = [], B = [];
    for (let i = 0; i < 4; i++) {
      const [x, y] = from[i], [u, v] = to[i];
      A.push([x, y, 1, 0, 0, 0, -u * x, -u * y]); B.push(u);
      A.push([0, 0, 0, x, y, 1, -v * x, -v * y]); B.push(v);
    }
    for (let c = 0; c < 8; c++) { // Gauß mit Pivotsuche
      let p = c; for (let r = c + 1; r < 8; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
      [A[c], A[p]] = [A[p], A[c]]; [B[c], B[p]] = [B[p], B[c]];
      if (Math.abs(A[c][c]) < 1e-12) return null;
      for (let r = 0; r < 8; r++) if (r !== c) {
        const f = A[r][c] / A[c][c]; for (let k = c; k < 8; k++) A[r][k] -= f * A[c][k]; B[r] -= f * B[c];
      }
    }
    return B.map((b, i) => b / A[i][i]).concat([1]);
  }

  function warp(src, quad) {
    // Mittel gegenüberliegender Seiten: schätzt das Seitenverhältnis bei schräger Aufnahme besser als das Maximum
    let W = (dist(quad[0], quad[1]) + dist(quad[3], quad[2])) / 2;
    let H = (dist(quad[0], quad[3]) + dist(quad[1], quad[2])) / 2;
    const k = Math.min(1.2, OUT_MAX / Math.max(W, H)); W = Math.max(50, Math.round(W * k)); H = Math.max(50, Math.round(H * k));
    const m = homography([[0, 0], [W, 0], [W, H], [0, H]], quad);
    const out = document.createElement("canvas"); out.width = W; out.height = H;
    if (!m) { out.getContext("2d").drawImage(src, 0, 0, W, H); return out; }
    const sw = src.width, sh = src.height, sd = src.getContext("2d").getImageData(0, 0, sw, sh).data;
    const og = out.getContext("2d"), od = og.createImageData(W, H), o = od.data;
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const z = m[6] * x + m[7] * y + m[8];
        let u = (m[0] * x + m[1] * y + m[2]) / z, v = (m[3] * x + m[4] * y + m[5]) / z;
        u = Math.max(0, Math.min(sw - 1.001, u)); v = Math.max(0, Math.min(sh - 1.001, v));
        const x0 = u | 0, y0 = v | 0, fx = u - x0, fy = v - y0, i0 = (y0 * sw + x0) * 4, i1 = i0 + sw * 4, j = (y * W + x) * 4;
        for (let ch = 0; ch < 3; ch++) {
          const a = sd[i0 + ch] + (sd[i0 + 4 + ch] - sd[i0 + ch]) * fx, b = sd[i1 + ch] + (sd[i1 + 4 + ch] - sd[i1 + ch]) * fx;
          o[j + ch] = a + (b - a) * fy;
        }
        o[j + 3] = 255;
      }
    }
    og.putImageData(od, 0, 0);
    return out;
  }

  function applyFilter(c, filter) {
    const w = c.width, h = c.height, g = c.getContext("2d"), id = g.getImageData(0, 0, w, h), d = id.data;
    if (filter === "color") { // leichte automatische Tonwertkorrektur
      const lo = [255, 255, 255], hi = [0, 0, 0];
      for (let i = 0; i < d.length; i += 4 * 7) for (let ch = 0; ch < 3; ch++) { lo[ch] = Math.min(lo[ch], d[i + ch]); hi[ch] = Math.max(hi[ch], d[i + ch]); }
      const s = [0, 1, 2].map((ch) => (hi[ch] - lo[ch] > 40 ? 255 / (hi[ch] - lo[ch]) : 1));
      for (let i = 0; i < d.length; i += 4) for (let ch = 0; ch < 3; ch++) d[i + ch] = Math.min(255, Math.max(0, (d[i + ch] - lo[ch]) * s[ch]));
      g.putImageData(id, 0, 0); return c;
    }
    const n = w * h, gray = new Uint8ClampedArray(n);
    for (let i = 0; i < n; i++) gray[i] = (d[i * 4] * 299 + d[i * 4 + 1] * 587 + d[i * 4 + 2] * 114) / 1000;
    if (filter === "doc") { // Hintergrund (Papier inkl. Schatten) schätzen und herausrechnen
      const sw = Math.max(4, Math.round(w / 24)), sh = Math.max(4, Math.round(h / 24));
      const small = document.createElement("canvas"); small.width = sw; small.height = sh;
      const gc = document.createElement("canvas"); gc.width = w; gc.height = h;
      const gg = gc.getContext("2d"), gid = gg.createImageData(w, h);
      for (let i = 0; i < n; i++) { const v = gray[i]; gid.data[i * 4] = gid.data[i * 4 + 1] = gid.data[i * 4 + 2] = v; gid.data[i * 4 + 3] = 255; }
      gg.putImageData(gid, 0, 0);
      const sg = small.getContext("2d"); sg.imageSmoothingQuality = "high";
      // Maximum-Filter-Näherung: mehrfach verkleinern hebt helles Papier hervor
      sg.drawImage(gc, 0, 0, sw, sh);
      const sd = sg.getImageData(0, 0, sw, sh), s = sd.data, tmp = new Uint8ClampedArray(sw * sh);
      for (let y = 0; y < sh; y++) for (let x = 0; x < sw; x++) {
        let m = 0; for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          const xx = Math.min(sw - 1, Math.max(0, x + dx)), yy = Math.min(sh - 1, Math.max(0, y + dy)); m = Math.max(m, s[(yy * sw + xx) * 4]);
        }
        tmp[y * sw + x] = m;
      }
      for (let i = 0; i < sw * sh; i++) { s[i * 4] = s[i * 4 + 1] = s[i * 4 + 2] = tmp[i]; }
      sg.putImageData(sd, 0, 0);
      gg.imageSmoothingQuality = "high"; gg.drawImage(small, 0, 0, w, h);
      const bg = gg.getImageData(0, 0, w, h).data;
      for (let i = 0; i < n; i++) {
        const b = Math.max(40, bg[i * 4]);
        let v = gray[i] * 255 / b;                 // Papier → weiß, Schatten verschwinden
        v = 255 - Math.pow(Math.max(0, 255 - v) / 255, 0.8) * 255 * 1.25; // Schrift kräftiger
        gray[i] = v > 236 ? 255 : v;
      }
    } else { // Graustufen: Tonwerte strecken
      const hist = new Array(256).fill(0); for (let i = 0; i < n; i += 3) hist[gray[i]]++;
      const total = Math.ceil(n / 3); let acc = 0, lo = 0, hi = 255;
      for (let v = 0; v < 256; v++) { acc += hist[v]; if (acc > total * 0.01) { lo = v; break; } }
      acc = 0; for (let v = 255; v >= 0; v--) { acc += hist[v]; if (acc > total * 0.01) { hi = v; break; } }
      const s = hi - lo > 30 ? 255 / (hi - lo) : 1;
      for (let i = 0; i < n; i++) gray[i] = (gray[i] - lo) * s;
    }
    for (let i = 0; i < n; i++) { d[i * 4] = d[i * 4 + 1] = d[i * 4 + 2] = gray[i]; }
    g.putImageData(id, 0, 0);
    return c;
  }

  const toBlob = (c, q) => new Promise((res) => c.toBlob(res, "image/jpeg", q));

  function rotateCanvas(src, dir) { // dir: 1 = rechts, -1 = links
    const c = document.createElement("canvas"); c.width = src.height; c.height = src.width;
    const g = c.getContext("2d"); g.translate(c.width / 2, c.height / 2); g.rotate(dir * Math.PI / 2);
    g.drawImage(src, -src.width / 2, -src.height / 2); return c;
  }

  // ---------------------------------------------------------------- Ecken-Editor
  const edit = $("[data-scanedit]"), stage = $("[data-stage]"), ec = $("[data-editcanvas]"), eg = ec.getContext("2d");
  let scale = 1, drag = -1;
  function draw() {
    if (!cur) return;
    const maxW = stage.clientWidth || 600, maxH = Math.max(260, window.innerHeight * 0.62);
    scale = Math.min(maxW / cur.src.width, maxH / cur.src.height);
    ec.width = Math.round(cur.src.width * scale); ec.height = Math.round(cur.src.height * scale);
    eg.drawImage(cur.src, 0, 0, ec.width, ec.height);
    const q = cur.quad.map((p) => [p[0] * scale, p[1] * scale]);
    eg.fillStyle = "rgba(15,23,42,.45)"; eg.beginPath(); eg.rect(0, 0, ec.width, ec.height);
    eg.moveTo(q[0][0], q[0][1]); for (let i = 3; i >= 0; i--) eg.lineTo(q[i][0], q[i][1]); eg.closePath(); eg.fill("evenodd");
    eg.strokeStyle = "#14b8a6"; eg.lineWidth = 2; eg.beginPath(); q.forEach((p, i) => (i ? eg.lineTo(p[0], p[1]) : eg.moveTo(p[0], p[1]))); eg.closePath(); eg.stroke();
    q.forEach((p) => { eg.beginPath(); eg.arc(p[0], p[1], 11, 0, Math.PI * 2); eg.fillStyle = "rgba(20,184,166,.35)"; eg.fill(); eg.lineWidth = 3; eg.strokeStyle = "#fff"; eg.stroke(); });
  }
  const evPos = (e) => { const r = ec.getBoundingClientRect(); return [(e.clientX - r.left) * ec.width / r.width / scale, (e.clientY - r.top) * ec.height / r.height / scale]; };
  ec.addEventListener("pointerdown", (e) => {
    if (!cur) return; const p = evPos(e), hit = 34 / scale;
    let best = -1, bd = Infinity; cur.quad.forEach((q, i) => { const dd = dist(q, p); if (dd < bd) { bd = dd; best = i; } });
    if (bd <= hit * 1.6) { drag = best; ec.setPointerCapture(e.pointerId); e.preventDefault(); }
  });
  ec.addEventListener("pointermove", (e) => {
    if (drag < 0 || !cur) return; const p = evPos(e);
    cur.quad[drag] = [Math.max(0, Math.min(cur.src.width, p[0])), Math.max(0, Math.min(cur.src.height, p[1]))]; draw(); e.preventDefault();
  });
  ["pointerup", "pointercancel"].forEach((t) => ec.addEventListener(t, () => { drag = -1; }));
  window.addEventListener("resize", draw);

  function openEditor(page, index) {
    cur = { src: page.src, quad: page.quad.map((p) => p.slice()), filter: page.filter || "doc" };
    curIndex = index;
    $("[data-filter]").value = cur.filter;
    $("[data-edittitle]").textContent = index >= 0 ? `Seite ${index + 1} bearbeiten` : `Seite ${pages.length + 1} zuschneiden`;
    $("[data-scanstart]").hidden = true; $("[data-scanpages]").hidden = true; edit.hidden = false; draw();
    edit.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function closeEditor() { cur = null; curIndex = -1; edit.hidden = true; refresh(); }

  $$("[data-rot]").forEach((b) => b.addEventListener("click", () => {
    if (!cur) return; const dir = +b.dataset.rot, w = cur.src.width, h = cur.src.height;
    cur.src = rotateCanvas(cur.src, dir);
    cur.quad = cur.quad.map(([x, y]) => (dir > 0 ? [h - y, x] : [y, w - x]));
    // Reihenfolge oben-links, oben-rechts, unten-rechts, unten-links beibehalten
    cur.quad = dir > 0 ? [cur.quad[3], cur.quad[0], cur.quad[1], cur.quad[2]] : [cur.quad[1], cur.quad[2], cur.quad[3], cur.quad[0]];
    draw();
  }));
  $("[data-fullimg]").addEventListener("click", () => { if (cur) { cur.quad = fullQuad(cur.src, 0); draw(); } });
  $("[data-filter]").addEventListener("change", (e) => { if (cur) cur.filter = e.target.value; });
  $("[data-discard]").addEventListener("click", () => { if (curIndex < 0 || confirm("Diese Seite wirklich verwerfen?")) { if (curIndex >= 0) pages.splice(curIndex, 1); closeEditor(); queueNext(); } });
  $("[data-accept]").addEventListener("click", async () => {
    if (!cur) return;
    const btn = $("[data-accept]"); btn.disabled = true; btn.textContent = "Wird bearbeitet …";
    await new Promise((r) => setTimeout(r, 30));
    try {
      const out = applyFilter(warp(cur.src, cur.quad), cur.filter);
      const blob = await toBlob(out, cur.filter === "color" ? 0.85 : 0.8);
      const t = document.createElement("canvas"), k = 180 / Math.max(out.width, out.height);
      t.width = Math.round(out.width * k); t.height = Math.round(out.height * k); t.getContext("2d").drawImage(out, 0, 0, t.width, t.height);
      const page = { src: cur.src, quad: cur.quad, filter: cur.filter, blob, thumb: t.toDataURL("image/jpeg", 0.7) };
      if (curIndex >= 0) pages[curIndex] = page; else pages.push(page);
      closeEditor(); queueNext();
    } catch (e) { alert("Die Seite konnte nicht bearbeitet werden. Bitte versuchen Sie es mit einem kleineren Foto."); }
    btn.disabled = false; btn.textContent = "✓ Seite übernehmen";
  });

  // ---------------------------------------------------------------- Seitenliste
  function refresh() {
    const box = $("[data-thumbs]"); box.textContent = "";
    $("[data-scanpages]").hidden = !pages.length || !!cur;
    $("[data-scanstart]").hidden = !!pages.length || !!cur;
    $("[data-pagecount]").textContent = pages.length ? `(${pages.length})` : "";
    pages.forEach((p, i) => {
      const fig = document.createElement("figure"); fig.className = "scanthumb";
      const img = document.createElement("img"); img.src = p.thumb; img.alt = `Seite ${i + 1}`; img.title = "Antippen zum Bearbeiten";
      img.addEventListener("click", () => openEditor(p, i));
      const cap = document.createElement("figcaption");
      const mk = (txt, title, fn, dis) => { const b = document.createElement("button"); b.type = "button"; b.className = "btn sec small"; b.textContent = txt; b.title = title; b.disabled = !!dis; b.addEventListener("click", fn); cap.appendChild(b); };
      mk("◀", "nach vorne", () => { [pages[i - 1], pages[i]] = [pages[i], pages[i - 1]]; refresh(); }, i === 0);
      const n = document.createElement("span"); n.textContent = ` ${i + 1} `; cap.appendChild(n);
      mk("▶", "nach hinten", () => { [pages[i + 1], pages[i]] = [pages[i], pages[i + 1]]; refresh(); }, i === pages.length - 1);
      mk("🗑", "Seite entfernen", () => { if (confirm(`Seite ${i + 1} entfernen?`)) { pages.splice(i, 1); refresh(); } });
      fig.appendChild(img); fig.appendChild(cap); box.appendChild(fig);
    });
  }

  // mehrere ausgewählte Bilder nacheinander zuschneiden
  const queue = [];
  async function queueNext() {
    if (cur || !queue.length) { refresh(); return; }
    if (pages.length >= MAX_PAGES) { queue.length = 0; alert(`Höchstens ${MAX_PAGES} Seiten je Scan.`); refresh(); return; }
    const file = queue.shift();
    try {
      const src = await loadImage(file);
      openEditor({ src, quad: detectQuad(src), filter: "doc" }, -1);
    } catch (e) {
      alert("Dieses Bild kann der Browser nicht öffnen. Bitte ein Foto im Format JPG oder PNG verwenden.");
      queueNext();
    }
  }
  $$("[data-scancam], [data-scanfiles]").forEach((inp) => inp.addEventListener("change", () => {
    Array.from(inp.files || []).forEach((f) => queue.push(f)); inp.value = ""; queueNext();
  }));

  // ---------------------------------------------------------------- PDF erstellen
  const titleEl = $("[data-scantitle]");
  titleEl.value = "Scan " + new Date().toLocaleDateString("de-DE");
  $("[data-makepdf]").addEventListener("click", async () => {
    if (!pages.length) return;
    const btn = $("[data-makepdf]"), st = $("[data-scanstatus]");
    btn.disabled = true; st.textContent = "PDF wird erstellt …";
    const fd = new FormData(); fd.append("title", titleEl.value.trim());
    pages.forEach((p, i) => fd.append("pages", p.blob, `seite-${i + 1}.jpg`));
    try {
      const r = await fetch("/api/scans", { method: "POST", body: fd, credentials: "same-origin", headers: { "X-CSRF-Token": csrf() } });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.url) throw new Error(j.error || "Fehler " + r.status);
      pages.length = 0; location.href = j.url;
    } catch (e) {
      st.textContent = ""; btn.disabled = false; alert("Das PDF konnte nicht erstellt werden: " + e.message);
    }
  });
  window.addEventListener("beforeunload", (e) => { if (pages.length || cur) { e.preventDefault(); e.returnValue = ""; } });
  refresh();
})();
