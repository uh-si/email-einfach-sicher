"use strict";
// email. einfach. sicher. – Installationsprogramm – Bedienoberfläche

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

// Zugangsschlüssel aus der Adresse (#token) – wird nicht an Dritte übertragen
let TOKEN = location.hash.slice(1) || sessionStorage.getItem("cm_token") || "";
if (location.hash) { sessionStorage.setItem("cm_token", TOKEN); history.replaceState(null, "", location.pathname); }

let INFO = {};

async function api(method, path, body) {
  const opt = { method, headers: { "X-Token": TOKEN } };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  let res;
  try { res = await fetch(path, opt); }
  catch (e) { throw new Error("Das Installationsprogramm antwortet nicht mehr (Fenster geschlossen?)."); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.error || ("Fehler " + res.status));
    err.status = res.status;
    if (res.status === 409) { showConnect(); }
    throw err;
  }
  return data;
}

function esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function fmtSize(n) { n = +n; if (n > 1e9) return (n / 1e9).toFixed(2) + " GB"; if (n > 1e6) return (n / 1e6).toFixed(1) + " MB"; return Math.ceil(n / 1e3) + " KB"; }
function pill(el, on, txtOn = "eingeschaltet", txtOff = "ausgeschaltet") {
  el.textContent = on ? txtOn : txtOff; el.className = "pill " + (on ? "on" : "off");
}

function toast(msg, kind = "error") {
  let box = $("#toast");
  if (!box) { box = document.createElement("div"); box.id = "toast"; box.style.cssText = "position:fixed;right:20px;bottom:20px;max-width:440px;z-index:9;"; document.body.append(box); }
  const d = document.createElement("div"); d.className = "msg " + kind; d.textContent = msg; d.style.boxShadow = "0 6px 20px rgba(0,0,0,.15)";
  box.append(d); setTimeout(() => d.remove(), kind === "error" ? 9000 : 5000);
}

function confirmDlg(title, text, okText = "OK") {
  return new Promise(resolve => {
    const d = $("#dlgConfirm");
    $("#cfTitle").textContent = title; $("#cfText").textContent = text; $("#cfYes").textContent = okText;
    const done = v => { d.close(); $("#cfYes").onclick = $("#cfNo").onclick = null; resolve(v); };
    $("#cfYes").onclick = () => done(true); $("#cfNo").onclick = () => done(false);
    d.oncancel = () => done(false);
    d.showModal();
  });
}

// ------------------------------------------------------------------ Verbinden

function showConnect() {
  $("#viewMain").hidden = true; $("#viewConnect").hidden = false; $("#connInfo").hidden = true;
}

let keyText = "";
$("#keyFile").addEventListener("change", async e => {
  const f = e.target.files[0]; keyText = f ? await f.text() : "";
});

async function connect(trust = "") {
  const f = $("#formConnect");
  const p = { host: f.host.value.trim(), port: +f.port.value || 22, user: f.user.value.trim(), password: f.password.value, key: keyText, trust };
  const btn = $("#btnConnect"); const err = $("#connectError");
  err.hidden = true; btn.disabled = true; btn.textContent = "Verbinde …";
  try {
    const r = await api("POST", "/api/connect", p);
    if (r.need_trust) {
      $("#trustTitle").textContent = r.changed ? "⚠ Der Server-Schlüssel hat sich geändert" : "Neuer Server";
      $("#trustText").textContent = r.changed
        ? "Der Server meldet sich mit einem anderen Schlüssel als beim letzten Mal. Das ist normal, wenn der Server neu installiert wurde. Andernfalls könnte jemand die Verbindung abfangen – dann bitte abbrechen."
        : "Sie verbinden sich zum ersten Mal mit diesem Server. Er hat folgenden Fingerabdruck. Wenn Sie ganz sichergehen wollen, vergleichen Sie ihn mit der Ausgabe von  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub  auf dem Server.";
      $("#trustFp").textContent = r.fingerprint;
      const d = $("#dlgTrust");
      $("#trustYes").onclick = () => { d.close(); connect(r.fingerprint); };
      $("#trustNo").onclick = () => d.close();
      d.showModal();
      return;
    }
    f.password.value = "";
    INFO = r.info; showMain();
  } catch (e) {
    err.textContent = e.message; err.hidden = false;
  } finally {
    btn.disabled = false; btn.textContent = "Verbinden";
  }
}
$("#formConnect").addEventListener("submit", e => { e.preventDefault(); connect(); });

$("#btnDisconnect").onclick = async () => { await api("POST", "/api/disconnect").catch(() => {}); showConnect(); };
$("#btnQuit").onclick = async () => {
  if (!await confirmDlg("Beenden?", "Das Installationsprogramm wird beendet. Laufende Vorgänge auf dem Server laufen weiter.", "Beenden")) return;
  await api("POST", "/api/quit").catch(() => {});
  document.body.innerHTML = '<main class="center"><section class="card"><h1>Beendet</h1><p>Sie können dieses Fenster jetzt schließen.</p></section></main>';
};

// ------------------------------------------------------------------ Hauptansicht

function showTab(name) {
  $$("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach(t => t.hidden = t.id !== "tab-" + name);
  if (name === "backup") loadBackups();
}
$$("#tabs button").forEach(b => b.onclick = () => showTab(b.dataset.tab));
document.addEventListener("click", e => {
  const g = e.target.closest("[data-goto]"); if (g) showTab(g.dataset.goto);
  const c = e.target.closest("[data-copy]");
  if (c) { navigator.clipboard.writeText($("#" + c.dataset.copy).textContent); c.textContent = "Kopiert ✓"; setTimeout(() => c.textContent = "Kopieren", 1500); }
});

function webUrls() {
  const urls = [];
  if (INFO.base_url) urls.push(INFO.base_url);
  const hp = INFO.http_port && INFO.http_port !== "80" ? ":" + INFO.http_port : "";
  if (INFO.setup_done !== "1") {
    const ips = new Set([INFO.host, ...(INFO.ips || "").split(" ")].filter(Boolean));
    ips.forEach(ip => urls.push(`http://${ip.includes(":") ? "[" + ip + "]" : ip}${hp}/setup`));
  }
  return urls;
}

function showMain() {
  $("#viewConnect").hidden = true; $("#viewMain").hidden = false;
  $("#connInfo").hidden = false; $("#connText").textContent = `${INFO.user}@${INFO.host}`;
  render();
}

function render() {
  const I = INFO; const installed = I.installed === "1";
  $$("#tabs [data-need=installed]").forEach(b => b.disabled = !installed);
  if (I.error) toast(I.error);
  // Server
  $("#iOs").textContent = I.os || "–"; $("#iHost").textContent = I.hostname || "–";
  $("#iIps").textContent = I.ips || "–";
  $("#iRam").textContent = I.ram_mb ? (I.ram_mb / 1024).toFixed(1) + " GB" : "–";
  $("#iDisk").textContent = I.disk_free_gb ? `${I.disk_free_gb} GB frei von ${I.disk_total_gb} GB` : "–";
  const warn = [];
  if (I.os_id && I.os_id !== "ubuntu") warn.push("Dieses Programm ist für Ubuntu Server gedacht.");
  if (+I.ram_mb && +I.ram_mb < 1800) warn.push("Weniger als 2 GB Arbeitsspeicher – das kann knapp werden.");
  if (+I.disk_free_gb && +I.disk_free_gb < 10) warn.push("Weniger als 10 GB freier Speicher.");
  $("#sysWarn").innerHTML = warn.map(w => `<div class="msg error">${esc(w)}</div>`).join("");
  // Laufender Vorgang
  $("#jobBanner").hidden = I.job_running !== "1"; $("#jobBannerTitle").textContent = I.job_title || "";
  // Anwendung
  $("#notInstalled").hidden = installed; $("#installedBox").hidden = !installed;
  if (installed) {
    $("#iRunning").innerHTML = I.running === "1" ? '<span class="ok">● läuft</span>' : '<span class="bad">● gestoppt</span>';
    $("#iVersion").textContent = I.version;
    const urls = webUrls();
    $("#iUrl").innerHTML = I.base_url ? `<a href="${esc(I.base_url)}" target="_blank" rel="noopener">${esc(I.base_url)}</a>` : '<span class="warn">Einrichtung noch nicht abgeschlossen</span>';
    $("#iPorts").textContent = `HTTP ${I.http_port}, HTTPS ${I.https_port}`;
    $("#iClam").textContent = I.clamav === "1" ? "eingeschaltet" : "ausgeschaltet";
    $("#iAutoBackup").textContent = I.autobackup === "1"
      ? `täglich ${I.autobackup_time} Uhr (${I.autobackup_mode === "full" ? "Vollsicherung" : "Konfiguration"})` : "aus";
    $("#iData").textContent = (I.data_gb || "0") + " GB · " + (I.backups_count || 0) + " Sicherung(en)";
    $("#btnOpenWeb").href = urls[0] || "#";
    const cmp = cmpVer(I.bundled_version, I.version);
    $("#updateHint").innerHTML = cmp > 0 ? `<div class="msg info">Neue Version ${esc(I.bundled_version)} verfügbar. <a href="#" data-goto="install">Jetzt aktualisieren</a></div>` : "";
  }
  // Einrichtung
  $("#setupBox").hidden = !(installed && I.setup_done !== "1");
  $("#setupCode").textContent = I.setup_code || "";
  $("#setupLinks").innerHTML = webUrls().map(u => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)} ↗</a>`).join("");
  // Installieren / Update
  $("#installCard").hidden = installed; $("#updateCard").hidden = !installed;
  if (!installed) {
    const checks = [];
    checks.push([I.os_id === "ubuntu" ? "" : "warn", "Betriebssystem: " + (I.os || "unbekannt")]);
    checks.push([+I.ram_mb >= 3000 ? "" : (+I.ram_mb >= 1800 ? "warn" : "bad"),
      `Arbeitsspeicher ${(I.ram_mb / 1024).toFixed(1)} GB` + (+I.ram_mb < 3000 ? " – Virenscanner wird nicht installiert (braucht ≥ 3 GB)" : "")]);
    checks.push([+I.disk_free_gb >= 10 ? "" : "warn", `${I.disk_free_gb} GB freier Speicher`]);
    checks.push(["", I.docker === "1" ? "Docker ist vorhanden" : "Docker wird automatisch installiert"]);
    const p80 = I.port_80 || "free", p443 = I.port_443 || "free";
    checks.push([p80 === "free" && p443 === "free" ? "" : "bad",
      p80 === "free" && p443 === "free" ? "Ports 80 und 443 sind frei" : `Standardports belegt: ${portText(80, p80)} ${portText(443, p443)} – bitte unten andere Ports wählen`]);
    $("#reqChecks").innerHTML = checks.map(([c, t]) => `<li class="${c}">${esc(t)}</li>`).join("");
    if (p80 !== "free" || p443 !== "free") { $("#instHttp").value = 8080; $("#instHttps").value = 8443; }
    portHint();
  } else {
    $("#uInstalled").textContent = I.version; $("#uBundled").textContent = I.bundled_version;
    $$(".v-bundled").forEach(e => e.textContent = I.bundled_version);
    const cmp = cmpVer(I.bundled_version, I.version);
    $("#updateState").innerHTML = cmp > 0 ? '<div class="msg info">Eine neuere Version ist verfügbar.</div>'
      : cmp === 0 ? '<div class="msg ok">Sie verwenden die aktuelle Version. Ein erneutes Einspielen ist trotzdem möglich (z. B. zur Reparatur).</div>'
        : '<div class="msg ok">Auf dem Server ist eine neuere Version installiert als in diesem Programm.</div>';
    $("#btnUpdateBundled").disabled = cmp < 0;
    $("#btnUpdateBundled").innerHTML = cmp === 0 ? `Version ${esc(I.bundled_version)} erneut einspielen` : `Auf Version ${esc(I.bundled_version)} aktualisieren`;
  }
  // Ports
  $("#pCurHttp").textContent = I.http_port; $("#pCurHttps").textContent = I.https_port;
  if (!$("#pHttp").value) { $("#pHttp").value = I.http_port; $("#pHttps").value = I.https_port; }
  // Erweiterungen / Sicherung
  pill($("#xClam"), I.clamav === "1"); pill($("#xUpd"), I.autoupdates === "1"); pill($("#xFw"), I.firewall === "1");
  pill($("#abState"), I.autobackup === "1", "eingeschaltet " + (I.autobackup_time || ""), "ausgeschaltet");
  if (I.autobackup_time) $("#abTime").value = I.autobackup_time;
  if (I.autobackup_mode) $("#abMode").value = I.autobackup_mode;
  if (!$("#ipAccess").value) $("#ipAccess").value = (I.ips || "").split(" ")[0] || I.host || "";
}

function portText(p, st) { return st === "free" ? "" : `${p} (${st.replace("used:", "von ")})`; }
function portHint() {
  const h = $("#instHttp").value, s = $("#instHttps").value;
  $("#instPortHint").hidden = h === "80" && s === "443";
  $$(".ph-http").forEach(e => e.textContent = h); $$(".ph-https").forEach(e => e.textContent = s);
}
$("#instHttp").oninput = $("#instHttps").oninput = portHint;

function cmpVer(a, b) {
  const pa = String(a || "0").split(".").map(Number), pb = String(b || "0").split(".").map(Number);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) { const x = pa[i] || 0, y = pb[i] || 0; if (x !== y) return x > y ? 1 : -1; }
  return 0;
}

async function refresh() {
  try { INFO = await api("GET", "/api/info"); render(); } catch (e) { if (e.status !== 409) toast(e.message); }
}

// ------------------------------------------------------------------ Vorgänge

async function runJob(op, args = [], opts = {}) {
  let id;
  try { id = (await api("POST", "/api/job", { op, args })).id; }
  catch (e) { toast(e.message); return null; }
  return watchJob(id, opts);
}

function watchJob(id, opts = {}) {
  const d = $("#dlgJob"), log = $("#jobLog");
  log.textContent = ""; $("#jobResult").innerHTML = ""; $("#jobClose").disabled = true;
  $("#jobState").innerHTML = '<span class="spinner"></span> Läuft … bitte warten, dieses Fenster nicht schließen.';
  $("#jobTitle").textContent = "";
  d.oncancel = e => { if ($("#jobClose").disabled) e.preventDefault(); };
  if (!d.open) d.showModal();
  return new Promise(resolve => {
    let next = 0;
    const tick = async () => {
      let r;
      try { r = await api("GET", `/api/job/${id}?from=${next}`); }
      catch (e) { $("#jobState").innerHTML = `<span class="bad">${esc(e.message)}</span>`; $("#jobClose").disabled = false; return resolve(null); }
      $("#jobTitle").textContent = r.title;
      if (r.lines.length) {
        const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
        log.textContent += r.lines.join("\n") + "\n";
        if (atBottom) log.scrollTop = log.scrollHeight;
      }
      next = r.next;
      if (!r.done) return setTimeout(tick, 700);
      $("#jobState").innerHTML = r.ok ? '<span class="ok">✔ Erfolgreich abgeschlossen</span>' : `<span class="bad">✖ ${esc(r.error)}</span>`;
      $("#jobClose").disabled = false;
      $("#jobClose").onclick = () => { d.close(); };
      if (opts.onDone) opts.onDone(r);
      await refresh();
      resolve(r);
    };
    tick();
  });
}

document.addEventListener("click", async e => {
  const b = e.target.closest("[data-job]");
  if (!b) return;
  const op = b.dataset.job; const args = JSON.parse(b.dataset.args || "[]");
  if (op === "firewall" && args[0] === "on" && !await confirmDlg("Firewall einschalten?",
    "Danach sind nur noch SSH und die Weboberfläche von außen erreichbar. Andere Dienste auf diesem Server werden blockiert.", "Einschalten")) return;
  if (op === "restart" && !await confirmDlg("Neu starten?", "Die Weboberfläche ist für einige Sekunden nicht erreichbar.", "Neu starten")) return;
  await runJob(op, args, {
    onDone: r => {
      if (op === "backup" && r.ok && r.result && r.result.backup_file) offerDownload(r.result.backup_file.split("/").pop());
      if (op === "backup") loadBackups();
    }
  });
});

$("#btnAttach").onclick = () => runJob("attach");

// Installation
$("#btnCheckInstPorts").onclick = () => checkPorts($("#instHttp").value, $("#instHttps").value, $("#instPortResult"));
$("#btnInstall").onclick = async () => {
  const h = $("#instHttp").value, s = $("#instHttps").value;
  const ok = await checkPorts(h, s, $("#instPortResult"));
  if (!ok) return;
  await runJob("install", [h, s], {
    onDone: r => {
      if (r.ok) $("#jobResult").innerHTML = `<div class="msg ok">Installation abgeschlossen! Einrichtungscode: <b>${esc(r.result?.setup_code || "")}</b><br>
        Schließen Sie dieses Fenster – auf der Übersicht finden Sie den Link zum Einrichtungsassistenten.</div>`;
    }
  });
  showTab("overview");
};

async function checkPorts(h, s, box) {
  box.innerHTML = "";
  try {
    const r = await api("POST", "/api/query", { cmd: "portcheck", args: [String(h), String(s)] });
    const bad = Object.entries(r.kv).filter(([, v]) => v.startsWith("used"));
    box.innerHTML = bad.length
      ? `<div class="msg error">${bad.map(([k, v]) => `Port ${esc(k.replace("port_", ""))} ist belegt (${esc(v.replace("used:", ""))}).`).join("<br>")} Bitte andere Ports wählen.</div>`
      : `<div class="msg ok">Ports ${esc(h)} und ${esc(s)} sind verfügbar.</div>`;
    return bad.length === 0;
  } catch (e) { box.innerHTML = `<div class="msg error">${esc(e.message)}</div>`; return false; }
}

// Update
$("#btnUpdateBundled").onclick = async () => {
  if (!await confirmDlg("Update starten?", `Die Anwendung wird auf Version ${INFO.bundled_version} aktualisiert. Vorher wird automatisch gesichert. Die Weboberfläche ist dabei einige Minuten nicht erreichbar.`, "Update starten")) return;
  runJob("update", ["bundled"]);
};
$("#pkgFile").onchange = async e => {
  const f = e.target.files[0]; $("#btnUpdateUploaded").disabled = true; $("#pkgInfo").innerHTML = "";
  if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  $("#pkgInfo").innerHTML = '<p class="muted">Prüfe Datei …</p>';
  try {
    const r = await api("POST", "/api/package", fd);
    const cmp = cmpVer(r.version, INFO.version);
    $("#pkgInfo").innerHTML = `<div class="msg ${cmp >= 0 ? "ok" : "error"}">Datei enthält Version ${esc(r.version)}${cmp < 0 ? " – älter als die installierte Version!" : ""}</div>`;
    $("#btnUpdateUploaded").disabled = false;
  } catch (err) { $("#pkgInfo").innerHTML = `<div class="msg error">${esc(err.message)}</div>`; }
};
$("#btnUpdateUploaded").onclick = async () => {
  if (!await confirmDlg("Update starten?", "Die ausgewählte Version wird eingespielt. Vorher wird automatisch gesichert.", "Update starten")) return;
  runJob("update", ["uploaded"]);
};

// Ports
$("#btnCheckPorts").onclick = () => checkPorts($("#pHttp").value, $("#pHttps").value, $("#portResult"));
$("#btnApplyPorts").onclick = async () => {
  const h = $("#pHttp").value, s = $("#pHttps").value;
  if (!await checkPorts(h, s, $("#portResult"))) return;
  if (!await confirmDlg("Ports ändern?", `Die Anwendung wird auf HTTP ${h} / HTTPS ${s} umgestellt und kurz neu gestartet.`, "Übernehmen")) return;
  await runJob("ports", [h, s]);
  $("#pHttp").value = ""; render();
};

// ------------------------------------------------------------------ Sicherung

function offerDownload(name) {
  $("#jobResult").innerHTML = `<div class="msg ok">Sicherung erstellt: <b>${esc(name)}</b>
    <a class="btn primary small" href="/api/download?t=${encodeURIComponent(TOKEN)}&file=${encodeURIComponent(name)}">Auf diesen PC herunterladen</a></div>`;
}

async function loadBackups() {
  const tb = $("#backupList");
  try {
    const r = await api("POST", "/api/query", { cmd: "list-backups" });
    const rows = r.output.trim().split("\n").filter(Boolean).map(l => l.split("\t"));
    tb.innerHTML = rows.length ? rows.map(([name, size, date]) => {
      const kind = name.startsWith("upload-") ? "hochgeladen" : name.includes("-config") ? "Konfiguration" : "Vollsicherung";
      return `<tr><td>${esc(name)}</td><td>${kind}</td><td>${esc(date)}</td><td>${fmtSize(size)}</td><td>
        <a class="btn small" href="/api/download?t=${encodeURIComponent(TOKEN)}&file=${encodeURIComponent(name)}">Herunterladen</a>
        <button class="btn small danger" data-restore="${esc(name)}">Wiederherstellen</button>
        <button class="btn small ghost" data-delete="${esc(name)}" title="Löschen">✕</button></td></tr>`;
    }).join("") : '<tr><td colspan="5" class="muted">Noch keine Sicherungen vorhanden.</td></tr>';
  } catch (e) { tb.innerHTML = `<tr><td colspan="5" class="bad">${esc(e.message)}</td></tr>`; }
}
$("#btnReloadBackups").onclick = loadBackups;

async function restore(name) {
  if (!await confirmDlg("Wiederherstellen?",
    `Der aktuelle Stand wird durch die Sicherung „${name}“ ersetzt (Benutzer, Einstellungen, Sendungen). Der bisherige Stand wird vorher beiseitegelegt.`, "Wiederherstellen")) return;
  await runJob("restore", [name]);
  loadBackups();
}

document.addEventListener("click", async e => {
  const r = e.target.closest("[data-restore]"); if (r) return restore(r.dataset.restore);
  const d = e.target.closest("[data-delete]");
  if (d) {
    if (!await confirmDlg("Sicherung löschen?", d.dataset.delete, "Löschen")) return;
    await runJob("delete-backup", [d.dataset.delete]); loadBackups();
  }
});

$("#btnAbOn").onclick = () => runJob("autobackup", ["on", $("#abTime").value || "02:30", $("#abMode").value]);
$("#btnAbOff").onclick = () => runJob("autobackup", ["off"]);

$("#restoreFile").onchange = e => { $("#btnRestoreUpload").disabled = !e.target.files[0]; };
$("#btnRestoreUpload").onclick = async () => {
  const f = $("#restoreFile").files[0]; if (!f) return;
  if (!await confirmDlg("Sicherung einspielen?",
    `„${f.name}“ wird auf den Server übertragen und der aktuelle Stand dadurch ersetzt. Der bisherige Stand wird vorher beiseitegelegt.`, "Hochladen & wiederherstellen")) return;
  const box = $("#restoreProgress");
  box.innerHTML = '<div class="progress"><div></div></div><p class="muted small">Übertrage …</p>';
  const name = await new Promise(resolve => {
    const x = new XMLHttpRequest();
    x.open("POST", "/api/backup-upload"); x.setRequestHeader("X-Token", TOKEN);
    x.upload.onprogress = ev => { if (ev.lengthComputable) $(".progress div", box).style.width = (ev.loaded / ev.total * 100) + "%"; };
    x.onload = () => {
      let d = {}; try { d = JSON.parse(x.responseText); } catch (_) { }
      if (x.status === 200) resolve(d.name); else { box.innerHTML = `<div class="msg error">${esc(d.error || "Übertragung fehlgeschlagen")}</div>`; resolve(null); }
    };
    x.onerror = () => { box.innerHTML = '<div class="msg error">Übertragung fehlgeschlagen</div>'; resolve(null); };
    const fd = new FormData(); fd.append("file", f); x.send(fd);
  });
  if (!name) return;
  box.innerHTML = "";
  await runJob("restore", [name]);
  loadBackups();
};

// ------------------------------------------------------------------ Wartung

document.addEventListener("click", async e => {
  const b = e.target.closest("[data-query]"); if (!b) return;
  const cmd = b.dataset.query; const out = $("#mOut");
  const args = cmd === "users" ? [] : [$("#mEmail").value.trim()];
  out.hidden = false; out.textContent = "…";
  try { out.textContent = (await api("POST", "/api/query", { cmd, args })).output || "OK"; }
  catch (err) { out.textContent = err.message; }
});
$("#btnIpAccess").onclick = async () => {
  const ip = $("#ipAccess").value.trim(), out = $("#ipAccessOut");
  try {
    await api("POST", "/api/query", { cmd: "ip-access", args: [ip] });
    const hp = INFO.http_port && INFO.http_port !== "80" ? ":" + INFO.http_port : "";
    const url = `http://${ip.includes(":") ? "[" + ip + "]" : ip}${hp}/login`;
    out.innerHTML = `<div class="msg ok">Freigeschaltet: <a href="${esc(url)}" target="_blank" rel="noopener">${esc(url)}</a></div>`;
  } catch (e) { out.innerHTML = `<div class="msg error">${esc(e.message)}</div>`; }
};
$("#btnLogs").onclick = async () => {
  const o = $("#logsOut"); o.textContent = "Lade …";
  try { o.textContent = (await api("POST", "/api/query", { cmd: "logs" })).output; o.scrollTop = o.scrollHeight; }
  catch (e) { o.textContent = e.message; }
};

// ------------------------------------------------------------------ Start

(async () => {
  try {
    const s = await api("GET", "/api/state");
    $("#bundledVersion").textContent = s.bundled_version;
    const f = $("#formConnect");
    if (s.profile) { f.host.value = s.profile.host || ""; f.port.value = s.profile.port || 22; f.user.value = s.profile.user || ""; }
    if (s.connected) {
      await refresh(); showMain();
      if (s.job) watchJob(s.job);
    } else (f.host.value ? f.password : f.host).focus();
  } catch (e) {
    $("#connectError").textContent = e.message; $("#connectError").hidden = false;
  }
})();
