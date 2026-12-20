/* Einrichtungsassistent: Sicherung hochladen und wiederherstellen (fertiges Docker-Image) */
(function () {
  "use strict";
  const root = document.getElementById("restore-upload");
  if (!root) return;
  const btn = root.querySelector("[data-restore-start]");
  const status = root.querySelector("[data-restore-status]");
  const csrf = (document.querySelector('meta[name="csrf"]') || {}).content || "";
  btn.addEventListener("click", function () {
    const f = root.querySelector("input[type=file]").files[0];
    const code = root.querySelector("#code2").value.trim();
    if (!f) { status.textContent = "Bitte zuerst eine Sicherungsdatei auswählen."; return; }
    if (!code) { status.textContent = "Bitte den Einrichtungscode eingeben."; return; }
    btn.disabled = true;
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", root.dataset.endpoint);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-CSRF-Token", csrf);
    xhr.setRequestHeader("X-Setup-Code", code);
    xhr.upload.onprogress = function (e) {
      if (e.lengthComputable) status.textContent = "Hochladen … " + Math.round(e.loaded * 100 / e.total) + " %";
    };
    xhr.upload.onload = function () { status.textContent = "Sicherung wird geprüft und entpackt …"; };
    xhr.onload = function () {
      let r = {};
      try { r = JSON.parse(xhr.responseText); } catch (e) { r = { error: "Unerwartete Antwort (" + xhr.status + ")." }; }
      if (xhr.status === 200 && r.ok) { window.location.href = "/setup/restore-done?v=" + encodeURIComponent(r.version || ""); return; }
      status.textContent = r.error || "Wiederherstellung fehlgeschlagen."; btn.disabled = false;
    };
    xhr.onerror = function () { status.textContent = "Verbindung unterbrochen."; btn.disabled = false; };
    xhr.send(f);
  });
})();
