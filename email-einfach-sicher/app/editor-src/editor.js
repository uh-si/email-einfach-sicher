/* Dokument-Editor (Briefe und Dokumente) – email. einfach. sicher.
 * Gebündelt mit esbuild zu ees/static/js/editor.js (npm run build). Grundlage: TipTap/ProseMirror (MIT-Lizenz). */
import { Editor, Extension, Node, mergeAttributes, getHTMLFromFragment } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import StarterKit from "@tiptap/starter-kit";
import { TextStyle, Color, FontFamily, FontSize, BackgroundColor } from "@tiptap/extension-text-style";
import TextAlign from "@tiptap/extension-text-align";
import Highlight from "@tiptap/extension-highlight";
import Subscript from "@tiptap/extension-subscript";
import Superscript from "@tiptap/extension-superscript";
import Image from "@tiptap/extension-image";
import { TableKit } from "@tiptap/extension-table";
import { Placeholder, CharacterCount } from "@tiptap/extensions";

const MM = 96 / 25.4; // CSS-Pixel je Millimeter
const MAX_IMAGE = 8 * 1024 * 1024;

/* ---------- eigene Erweiterungen ---------- */

// Absatzformat: Zeilenabstand und Einzug (wie in Word: Einzug in Schritten von 1,25 cm)
const ParagraphFormat = Extension.create({
  name: "paragraphFormat",
  addGlobalAttributes() {
    return [{
      types: ["paragraph", "heading"],
      attributes: {
        lineHeight: {
          default: null,
          parseHTML: (el) => el.style.lineHeight || null,
          renderHTML: (a) => (a.lineHeight ? { style: `line-height: ${a.lineHeight}` } : {}),
        },
        indent: {
          default: 0,
          parseHTML: (el) => Math.max(0, Math.min(8, Math.round(parseFloat(el.style.marginLeft || "0") / 1.25) || 0)),
          renderHTML: (a) => (a.indent ? { style: `margin-left: ${(a.indent * 1.25).toFixed(2)}cm` } : {}),
        },
      },
    }];
  },
  addCommands() {
    const change = (delta) => ({ state, tr, dispatch }) => {
      const { from, to } = state.selection;
      let changed = false;
      state.doc.nodesBetween(from, to, (node, pos) => {
        if (node.type.name === "paragraph" || node.type.name === "heading") {
          const v = Math.max(0, Math.min(8, (node.attrs.indent || 0) + delta));
          if (v !== node.attrs.indent) { tr.setNodeMarkup(pos, undefined, { ...node.attrs, indent: v }); changed = true; }
        }
      });
      if (changed && dispatch) dispatch(tr);
      return changed;
    };
    return {
      indentMore: () => change(1),
      indentLess: () => change(-1),
      setLineHeight: (lh) => ({ commands }) =>
        ["paragraph", "heading"].map((t) => commands.updateAttributes(t, { lineHeight: lh || null })).some(Boolean),
    };
  },
});

// Seitenumbruch
const PageBreak = Node.create({
  name: "pageBreak",
  group: "block",
  atom: true,
  selectable: true,
  parseHTML() { return [{ tag: "div.pagebreak" }]; },
  renderHTML({ HTMLAttributes }) { return ["div", mergeAttributes(HTMLAttributes, { class: "pagebreak" })]; },
  addCommands() {
    return { setPageBreak: () => ({ chain }) => chain().insertContent({ type: this.name }).createParagraphNear().run() };
  },
  addKeyboardShortcuts() { return { "Mod-Enter": () => this.editor.commands.setPageBreak() }; },
});

// Bild mit Ausrichtung (links / mittig / rechts)
const DocImage = Image.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      align: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-align"),
        renderHTML: (a) => (a.align ? { "data-align": a.align } : {}),
      },
    };
  },
});

// Platzhalter wie {Anrede} oder {Datum} farbig hervorheben (werden beim Erstellen/Übernehmen ausgefüllt)
const PH_RE = /\{(Anrede|Name|Vorname|Nachname|Firma|Mein Name|Ort|Telefon|E-Mail|Datum|Datum lang)\}/g;
const PlaceholderMarks = Extension.create({
  name: "placeholderMarks",
  addProseMirrorPlugins() {
    return [new Plugin({
      key: new PluginKey("placeholderMarks"),
      props: {
        decorations(state) {
          const decos = [];
          state.doc.descendants((node, pos) => {
            if (!node.isText) return;
            PH_RE.lastIndex = 0; let m;
            while ((m = PH_RE.exec(node.text))) decos.push(Decoration.inline(pos + m.index, pos + m.index + m[0].length, { class: "ph" }));
          });
          return DecorationSet.create(state.doc, decos);
        },
      },
    })];
  },
});

/* ---------- Hilfsfunktionen ---------- */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const csrf = () => ($('meta[name="csrf"]') || {}).content || "";

function readImage(file) {
  return new Promise((resolve, reject) => {
    if (!/^image\/(png|jpe?g|gif|webp)$/.test(file.type)) { reject(new Error("Nur PNG, JPG, GIF oder WEBP")); return; }
    const fr = new FileReader();
    fr.onerror = () => reject(new Error("Bild konnte nicht gelesen werden"));
    fr.onload = () => {
      const url = fr.result;
      if (file.size <= 1.5 * 1024 * 1024 && file.type !== "image/webp") { resolve(url); return; }
      // große Fotos verkleinern (A4-Breite in Druckqualität reicht völlig)
      const img = new window.Image();
      img.onload = () => {
        const max = 1800; const f = Math.min(1, max / Math.max(img.width, img.height));
        const c = document.createElement("canvas");
        c.width = Math.round(img.width * f); c.height = Math.round(img.height * f);
        const g = c.getContext("2d");
        const png = file.type === "image/png" || file.type === "image/gif";
        if (!png) { g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); }
        g.drawImage(img, 0, 0, c.width, c.height);
        const out = png ? c.toDataURL("image/png") : c.toDataURL("image/jpeg", 0.88);
        if (out.length > MAX_IMAGE) reject(new Error("Bild ist zu groß")); else resolve(out);
      };
      img.onerror = () => reject(new Error("Bild konnte nicht gelesen werden"));
      img.src = url;
    };
    fr.readAsDataURL(file);
  });
}

/* ---------- Editor ---------- */

function init(root) {
  const data = JSON.parse($("#doc-data").textContent);
  const readonly = !!data.readonly;
  const sheet = $(".sheet", root);
  const status = $("[data-savestatus]", root);
  const titleIn = $("#doc-title", root);
  const metaIns = $$("[data-meta]", root);
  const optIns = $$("[data-opt]", root);
  let dirty = false, saving = null, timer = null, lastSaved = "";

  const editor = new Editor({
    element: $(".doc-body", sheet),
    editable: !readonly,
    content: data.html || "",
    extensions: [
      StarterKit.configure({ heading: { levels: [1, 2, 3] }, link: { openOnClick: false, autolink: true,
        protocols: ["mailto", "tel"], HTMLAttributes: { rel: "noopener noreferrer", target: null } } }),
      TextStyle, Color, FontFamily, FontSize, BackgroundColor,
      TextAlign.configure({ types: ["heading", "paragraph"], alignments: ["left", "center", "right", "justify"] }),
      Highlight.configure({ multicolor: true }),
      Subscript, Superscript,
      DocImage.configure({ allowBase64: true, inline: false,
        resize: { enabled: true, directions: ["bottom-right", "bottom-left"], minWidth: 30, minHeight: 20, alwaysPreserveAspectRatio: true } }),
      TableKit.configure({ table: { resizable: true, cellMinWidth: 40, lastColumnResizable: false } }),
      ParagraphFormat, PageBreak, PlaceholderMarks,
      Placeholder.configure({ placeholder: "Hier schreiben …" }),
      CharacterCount,
    ],
    editorProps: {
      attributes: { spellcheck: "true", lang: "de", "aria-label": "Dokumenttext" },
      handlePaste: (view, event) => insertImageFiles(event.clipboardData && event.clipboardData.files),
      handleDrop: (view, event) => insertImageFiles(event.dataTransfer && event.dataTransfer.files),
    },
    onUpdate: () => { changed(); refresh(); },
    onSelectionUpdate: () => refresh(),
    onTransaction: () => refresh(),
  });
  window.eesEditor = editor; // für Tests

  function insertImageFiles(files) {
    const imgs = [...(files || [])].filter((f) => f.type.startsWith("image/"));
    if (!imgs.length || readonly) return false;
    imgs.forEach((f) => readImage(f).then((src) => editor.chain().focus().setImage({ src }).run())
      .catch((e) => alert(f.name + ": " + e.message)));
    return true;
  }

  /* ----- Symbolleiste ----- */
  const tb = $(".doc-toolbar", root);
  const run = (fn) => { fn(editor.chain().focus()).run(); };
  const actions = {
    undo: () => run((c) => c.undo()), redo: () => run((c) => c.redo()),
    bold: () => run((c) => c.toggleBold()), italic: () => run((c) => c.toggleItalic()),
    underline: () => run((c) => c.toggleUnderline()), strike: () => run((c) => c.toggleStrike()),
    sup: () => run((c) => c.toggleSuperscript()), sub: () => run((c) => c.toggleSubscript()),
    left: () => run((c) => c.setTextAlign("left")), center: () => run((c) => c.setTextAlign("center")),
    right: () => run((c) => c.setTextAlign("right")), justify: () => run((c) => c.setTextAlign("justify")),
    bullet: () => run((c) => c.toggleBulletList()), ordered: () => run((c) => c.toggleOrderedList()),
    indent: () => { if (editor.isActive("listItem")) run((c) => c.sinkListItem("listItem")); else run((c) => c.indentMore()); },
    outdent: () => { if (editor.isActive("listItem")) run((c) => c.liftListItem("listItem")); else run((c) => c.indentLess()); },
    quote: () => run((c) => c.toggleBlockquote()), hr: () => run((c) => c.setHorizontalRule()),
    pagebreak: () => run((c) => c.setPageBreak()),
    clear: () => run((c) => c.unsetAllMarks().clearNodes().setTextAlign("left")),
    link: () => {
      const prev = editor.getAttributes("link").href || "https://";
      const url = prompt("Link-Adresse (https://…, mailto:…)", prev);
      if (url === null) return;
      if (!url.trim() || url.trim() === "https://") { run((c) => c.extendMarkRange("link").unsetLink()); return; }
      if (!/^(https?:\/\/|mailto:|tel:)/i.test(url.trim())) { alert("Bitte eine Adresse mit https://, mailto: oder tel: angeben."); return; }
      if (editor.state.selection.empty && !editor.isActive("link")) {
        run((c) => c.insertContent({ type: "text", text: url.trim(), marks: [{ type: "link", attrs: { href: url.trim() } }] }));
      } else run((c) => c.extendMarkRange("link").setLink({ href: url.trim() }));
    },
    image: () => $("#doc-imgfile", root).click(),
    imgleft: () => run((c) => c.updateAttributes("image", { align: null })),
    imgcenter: () => run((c) => c.updateAttributes("image", { align: "center" })),
    imgright: () => run((c) => c.updateAttributes("image", { align: "right" })),
    table: () => run((c) => c.insertTable({ rows: 3, cols: 3, withHeaderRow: true })),
    rowafter: () => run((c) => c.addRowAfter()), rowbefore: () => run((c) => c.addRowBefore()),
    colafter: () => run((c) => c.addColumnAfter()), colbefore: () => run((c) => c.addColumnBefore()),
    delrow: () => run((c) => c.deleteRow()), delcol: () => run((c) => c.deleteColumn()),
    deltable: () => run((c) => c.deleteTable()), merge: () => run((c) => c.mergeOrSplit()),
    headerrow: () => run((c) => c.toggleHeaderRow()),
    signature: () => {
      if (!data.signature) {
        if (confirm("Sie haben noch keine Unterschrift hinterlegt. Jetzt im Profil einrichten (zeichnen oder Bild hochladen)?")) {
          save().then(() => { location.href = "/profile#unterschrift"; });
        }
        return;
      }
      run((c) => c.setImage({ src: data.signature, width: 180 }));
    },
  };
  const side = $(".edside", root);
  if (tb) {
    [tb, side].filter(Boolean).forEach((bar) => {
      // Auswahl im Text behalten, wenn eine Schaltfläche geklickt wird
      bar.addEventListener("mousedown", (e) => { if (e.target.closest("button, summary")) e.preventDefault(); });
      bar.addEventListener("click", (e) => {
        const b = e.target.closest("button[data-cmd]");
        if (b && actions[b.dataset.cmd]) actions[b.dataset.cmd]();
      });
    });
    const sel = (name, fn) => { const el = $(`[data-sel="${name}"]`, root); if (el) el.addEventListener("change", () => { fn(el.value); editor.commands.focus(); }); return el; };
    sel("block", (v) => run((c) => (v === "p" ? c.setParagraph() : c.toggleHeading({ level: +v }))));
    sel("font", (v) => run((c) => (v ? c.setFontFamily(v) : c.unsetFontFamily())));
    sel("size", (v) => run((c) => (v ? c.setFontSize(v + "pt") : c.unsetFontSize())));
    sel("lineheight", (v) => run((c) => c.setLineHeight(v)));
    // Seitenleiste: aufklappbare Menüs schließen sich gegenseitig und nach der Auswahl
    const menus = $$("details.sidemenu", root);
    menus.forEach((d) => d.addEventListener("toggle", () => { if (d.open) menus.forEach((o) => { if (o !== d) o.open = false; }); }));
    const closeMenu = (el) => { const d = el.closest("details"); if (d) d.open = false; };
    $$("[data-ph]", root).forEach((b) => b.addEventListener("click", () => { run((c) => c.insertContent(b.dataset.ph)); closeMenu(b); }));
    const snBox = $("[data-snippets]", root);
    const fillSnippets = () => {
      snBox.textContent = "";
      const add = (v, t, cls) => {
        const b = document.createElement("button"); b.type = "button"; b.dataset.snippet = v; b.textContent = t;
        if (cls) b.className = cls;
        snBox.appendChild(b);
      };
      (data.snippets || []).forEach((sn) => add(String(sn.id), sn.title));
      if (!(data.snippets || []).length) {
        const p = document.createElement("p"); p.className = "hint"; p.textContent = "Noch keine Textbausteine."; snBox.appendChild(p);
      }
      add("__save", "＋ Markierten Text speichern …", "more");
      add("__manage", "Textbausteine verwalten …", "more");
    };
    if (snBox) {
      fillSnippets();
      snBox.addEventListener("click", async (e) => {
        const b = e.target.closest("button[data-snippet]");
        if (!b) return;
        const v = b.dataset.snippet;
        if (v === "__manage") { await save(); location.href = "/documents#textbausteine"; return; }
        if (v === "__save") {
          const { state } = editor; const sel = state.selection;
          if (sel.empty) { alert("Bitte zuerst den Text markieren, der als Textbaustein gespeichert werden soll."); return; }
          const html = getHTMLFromFragment(sel.content().content, editor.schema);
          const title = prompt("Name des Textbausteins (z. B. „Grußformel“ oder „Bankverbindung“)", state.doc.textBetween(sel.from, sel.to, " ").slice(0, 40));
          if (title === null) return;
          const r = await fetch("/api/snippets", { method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf() }, body: JSON.stringify({ title, html }) });
          const j = await r.json().catch(() => ({}));
          if (!r.ok) { alert(j.error || "Fehler " + r.status); return; }
          data.snippets = j.snippets; fillSnippets(); editor.commands.focus();
          return;
        }
        const sn = (data.snippets || []).find((x) => String(x.id) === v);
        if (sn) { run((c) => c.insertContent(sn.html)); closeMenu(b); }
      });
    }
    const color = $('[data-color="text"]', tb), mark = $('[data-color="mark"]', tb);
    const showColor = (inp) => { const i = inp.closest("label").querySelector(".bar"); if (i) i.style.background = inp.value; };
    if (color) color.addEventListener("input", () => { showColor(color); run((c) => c.setColor(color.value)); });
    if (mark) mark.addEventListener("input", () => { showColor(mark); run((c) => c.setHighlight({ color: mark.value })); });
    $$("[data-colorreset]", tb).forEach((b) => b.addEventListener("click", () => {
      if (b.dataset.colorreset === "text") run((c) => c.unsetColor()); else run((c) => c.unsetHighlight());
    }));
    $("#doc-imgfile", root).addEventListener("change", (e) => { insertImageFiles(e.target.files); e.target.value = ""; });
  }

  function refresh() {
    if (!tb) return;
    const on = (cmd, active) => { const b = $(`[data-cmd="${cmd}"]`, tb); if (b) b.classList.toggle("on", !!active); };
    ["bold", "italic", "underline", "strike"].forEach((m) => on(m, editor.isActive(m)));
    on("sup", editor.isActive("superscript")); on("sub", editor.isActive("subscript"));
    ["left", "center", "right", "justify"].forEach((a) => on(a, editor.isActive({ textAlign: a })));
    on("bullet", editor.isActive("bulletList")); on("ordered", editor.isActive("orderedList"));
    on("quote", editor.isActive("blockquote")); on("link", editor.isActive("link"));
    on("undo", false);
    $('[data-cmd="undo"]', tb).disabled = !editor.can().undo();
    $('[data-cmd="redo"]', tb).disabled = !editor.can().redo();
    const blk = $('[data-sel="block"]', tb);
    blk.value = [1, 2, 3].find((l) => editor.isActive("heading", { level: l })) ? String([1, 2, 3].find((l) => editor.isActive("heading", { level: l }))) : "p";
    const ts = editor.getAttributes("textStyle");
    $('[data-sel="font"]', tb).value = ts.fontFamily && [...$('[data-sel="font"]', tb).options].some((o) => o.value === ts.fontFamily) ? ts.fontFamily : "";
    const sz = ts.fontSize ? String(parseFloat(ts.fontSize)) : "";
    const szSel = $('[data-sel="size"]', tb);
    szSel.value = [...szSel.options].some((o) => o.value === sz) ? sz : "";
    const para = editor.getAttributes("paragraph").lineHeight || editor.getAttributes("heading").lineHeight || "";
    $('[data-sel="lineheight"]', tb).value = para;
    const inTable = editor.isActive("table"), onImage = editor.isActive("image");
    $$(".tablegroup", tb).forEach((g) => (g.hidden = !inTable));
    $$(".imagegroup", tb).forEach((g) => (g.hidden = !onImage));
    pageGuides();
  }

  /* ----- Seitenumbruch-Hilfslinien (ungefähr; genau zeigt es die PDF-Vorschau) ----- */
  const guides = $(".guides", sheet);
  let guideTimer = null;
  function pageGuides() {
    clearTimeout(guideTimer);
    guideTimer = setTimeout(() => {
      if (!guides) return;
      guides.innerHTML = "";
      const footer = sheet.dataset.footer === "1";
      const bottom = (footer ? 28 : 20) * MM, top = 25 * MM, pageH = 297 * MM;
      const body = $(".doc-body", sheet);
      const startY = body.offsetTop, endY = body.offsetTop + body.offsetHeight; // ungezoomte Blattkoordinaten
      let y = pageH - bottom, n = 1; // Ende der ersten Seite (bezogen auf die Blattoberkante)
      const marks = [];
      while (y < endY - 4 && n < 60) { marks.push(y); y += pageH - top - bottom; n++; }
      marks.forEach((my, i) => {
        if (my < startY) return;
        const d = document.createElement("div"); d.className = "guide"; d.style.top = my + "px";
        d.textContent = "Seite " + (i + 2) + " (ungefähr)"; guides.appendChild(d);
      });
    }, 250);
  }
  // Auf schmalen Bildschirmen das ganze Blatt einpassen (wie die Seitenansicht in Word)
  const wrap = sheet.parentElement;
  function fit() {
    const avail = wrap.clientWidth - 8, w = 210 * MM;
    sheet.style.zoom = avail < w ? String(Math.max(0.4, avail / w)) : "";
  }
  fit();
  window.addEventListener("resize", () => { fit(); pageGuides(); });

  /* ----- Briefangaben, Optionen ----- */
  function collect() {
    const meta = {};
    metaIns.forEach((el) => { meta[el.dataset.meta] = el.type === "checkbox" ? el.checked : el.value; });
    const opts = {};
    optIns.forEach((el) => {
      if (el.type === "radio") { if (el.checked) opts[el.dataset.opt] = el.value; }
      else opts[el.dataset.opt] = el.type === "checkbox" ? el.checked : el.value;
    });
    return { title: titleIn.value, html: editor.getHTML(), meta, layout: opts.layout, is_template: !!opts.is_template, shared: !!opts.shared };
  }
  const lhIn = metaIns.find((m) => m.dataset.meta === "letterhead_id");
  const showIn = metaIns.find((m) => m.dataset.meta === "show_letterhead");
  const curLetterhead = () => (data.letterheads || []).find((l) => String(l.id) === String(lhIn ? lhIn.value : "")) || (data.letterheads || [])[0];
  const lhSel = $("[data-lhsel]", root);
  if (lhSel) lhSel.addEventListener("change", () => {
    const before = curLetterhead();
    if (lhSel.value === "none") showIn.checked = false;
    else {
      showIn.checked = true; lhIn.value = lhSel.value;
      const after = curLetterhead(), info = metaIns.find((m) => m.dataset.meta === "info");
      // Infoblock übernehmen, solange er nicht von Hand geändert wurde
      if (info && after && (!info.value.trim() || (before && info.value === before.info))) info.value = after.info;
    }
    applyLook(); changed();
  });

  /* ----- Empfänger aus dem Adressbuch ----- */
  const dlg = $("[data-contact-dialog]", root);
  let contacts = null;
  function replacePlaceholders(values) {
    const { state } = editor; const tr = state.tr; const hits = [];
    state.doc.descendants((node, pos) => {
      if (!node.isText) return;
      PH_RE.lastIndex = 0; let m;
      while ((m = PH_RE.exec(node.text))) if (m[0] in values) hits.push([pos + m.index, pos + m.index + m[0].length, values[m[0]]]);
    });
    hits.reverse().forEach(([a, b, v]) => { if (v) tr.insertText(v, a, b); else tr.delete(a, b); });
    if (hits.length) editor.view.dispatch(tr);
    return hits.length;
  }
  function useContact(c) {
    const addr = metaIns.find((m) => m.dataset.meta === "address");
    if (addr && c.address) addr.value = c.address;
    const subj = metaIns.find((m) => m.dataset.meta === "subject");
    if (subj) Object.entries(c.values).forEach(([k, v]) => { subj.value = subj.value.split(k).join(v); });
    const n = replacePlaceholders(c.values);
    if (!n && editor.isEmpty) editor.commands.setContent({ type: "doc", content: [
      { type: "paragraph", content: [{ type: "text", text: c.values["{Anrede}"] }] }, { type: "paragraph" }] });
    applyLook(); changed(); dlg.close();
    if (!c.address) alert("Für diesen Kontakt ist keine Postanschrift hinterlegt. Bitte die Anschrift im Adressbuch ergänzen oder hier eintragen.");
  }
  function listContacts() {
    const ul = $("[data-contact-list]", dlg), q = $("[data-contact-search]", dlg).value.trim().toLowerCase();
    ul.textContent = "";
    const rows = (contacts || []).filter((c) => !q || (c.label + " " + c.sub + " " + c.address).toLowerCase().includes(q)).slice(0, 200);
    if (!rows.length) { const li = document.createElement("li"); li.className = "muted"; li.textContent = contacts && contacts.length ? "Kein Treffer." : "Das Adressbuch ist leer."; ul.appendChild(li); }
    rows.forEach((c) => {
      const li = document.createElement("li"), b = document.createElement("button");
      b.type = "button"; const t = document.createElement("strong"); t.textContent = c.label; b.appendChild(t);
      const sub = document.createElement("span"); sub.className = "small muted"; sub.textContent = c.sub || (c.address ? "" : "ohne Postanschrift"); b.appendChild(sub);
      b.addEventListener("click", () => useContact(c)); li.appendChild(b); ul.appendChild(li);
    });
  }
  const pick = $("[data-pick-contact]", root);
  if (pick && dlg) {
    pick.addEventListener("click", async () => {
      dlg.showModal(); $("[data-contact-search]", dlg).value = "";
      if (!contacts) {
        try { const r = await fetch("/api/letter-contacts", { credentials: "same-origin" }); contacts = r.ok ? await r.json() : []; }
        catch (e) { contacts = []; }
      }
      listContacts(); $("[data-contact-search]", dlg).focus();
    });
    $("[data-contact-search]", dlg).addEventListener("input", listContacts);
  }

  function applyLook() {
    const g = (k) => { const el = metaIns.find((m) => m.dataset.meta === k); return el ? (el.type === "checkbox" ? el.checked : el.value) : null; };
    const layout = collect().layout || "letter";
    sheet.classList.toggle("letter", layout === "letter");
    sheet.classList.toggle("plain", layout !== "letter");
    sheet.classList.toggle("nohead", !g("show_letterhead"));
    sheet.style.setProperty("--doc-font", data.fonts[g("font")] || data.fonts.Arial);
    const lh = curLetterhead(), show = !!g("show_letterhead");
    const lid = show && lh ? lh.id : -1;
    sheet.style.backgroundImage = `url("/documents/letterheads/${lid}/sheet.png?layout=${layout}&v=${show && lh ? lh.v : "0"}")`;
    sheet.dataset.footer = show && lh && lh.footer ? "1" : "0";
    const sl = metaIns.find((m) => m.dataset.meta === "sender_line");
    if (sl) sl.placeholder = (show && lh && lh.sender_line) || "Rücksendeangabe (Name · Straße · Ort)";
    $$(".letteronly", root).forEach((el) => (el.hidden = layout !== "letter"));
    sheet.style.setProperty("--doc-size", (g("font_size") || 11) + "pt");
    pageGuides();
  }
  [...metaIns, ...optIns, titleIn].forEach((el) => el.addEventListener(el.type === "checkbox" || el.type === "radio" || el.tagName === "SELECT" ? "change" : "input", () => { applyLook(); changed(); }));
  applyLook();
  lastSaved = JSON.stringify(collect());

  /* ----- Speichern ----- */
  function setStatus(t, cls) { if (status) { status.textContent = t; status.className = "savestatus " + (cls || ""); } }
  function changed() {
    if (readonly) return;
    dirty = JSON.stringify(collect()) !== lastSaved;
    if (dirty) { setStatus("Nicht gespeichert …", "dirty"); clearTimeout(timer); timer = setTimeout(save, 1500); }
  }
  async function save() {
    if (readonly) return true;
    clearTimeout(timer);
    if (saving) { await saving; }
    const body = JSON.stringify(collect());
    if (body === lastSaved) { dirty = false; return true; }
    setStatus("Wird gespeichert …", "busy");
    saving = (async () => {
      try {
        const r = await fetch("/api/documents/" + data.id, { method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf() }, body });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.error || "Fehler " + r.status);
        lastSaved = body; dirty = JSON.stringify(collect()) !== lastSaved;
        const t = new Date();
        setStatus("✓ Gespeichert " + t.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" }), "ok");
        return true;
      } catch (e) {
        setStatus("⚠ Nicht gespeichert: " + e.message, "err");
        return false;
      } finally { saving = null; }
    })();
    return saving;
  }
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
  });
  window.addEventListener("beforeunload", (e) => { if (!readonly && (dirty || saving)) { e.preventDefault(); e.returnValue = ""; } });

  // Aktionen, die den aktuellen Stand brauchen (PDF, Senden): erst speichern
  $$("[data-after-save]", root).forEach((el) => el.addEventListener("click", async (e) => {
    if (readonly) return;
    e.preventDefault();
    const ok = await save();
    if (!ok) { alert("Das Dokument konnte nicht gespeichert werden."); return; }
    if (el.tagName === "A") {
      if (el.target === "_blank") window.open(el.href, "_blank", "noopener"); else location.href = el.href;
    } else if (el.form) {
      if (el.name) { const h = document.createElement("input"); h.type = "hidden"; h.name = el.name; h.value = el.value; el.form.appendChild(h); }
      dirty = false; el.form.submit();
    }
  }));
  // Formulare (Löschen usw.) sollen nicht vor ungespeicherten Änderungen warnen, wenn bewusst abgeschickt
  $$("form[data-leave]", root).forEach((f) => f.addEventListener("submit", () => { dirty = false; }));

  refresh();
  if (!readonly && !data.html) editor.commands.focus("end");
}

document.addEventListener("DOMContentLoaded", () => {
  const root = document.querySelector("[data-doc-editor]");
  if (root) init(root);
});
