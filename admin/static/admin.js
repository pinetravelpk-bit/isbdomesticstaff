(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var csrfMeta = $('meta[name="csrf"]');
  var CSRF = csrfMeta ? csrfMeta.content : "";

  function slugify(s) {
    return (s || "").toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
      .replace(/&/g, " and ").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80);
  }
  function srcUrl(v) {
    if (!v) return "";
    if (/^(https?:)?\/\//.test(v) || v.charAt(0) === "/" || v.indexOf("data:") === 0) return v;
    return "/" + v;
  }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }

  /* ---------- sidebar & flashes ---------- */
  var side = $("#side"), scrim = $("#scrim"), burger = $("#burger");
  function toggleSide(open) { if (!side) return; side.classList.toggle("is-open", open); scrim.classList.toggle("is-open", open); }
  if (burger) burger.addEventListener("click", function () { toggleSide(!side.classList.contains("is-open")); });
  if (scrim) scrim.addEventListener("click", function () { toggleSide(false); });
  $$(".flash__x").forEach(function (b) { b.addEventListener("click", function () { b.parentNode.remove(); }); });
  $$(".flash--success").forEach(function (f) { setTimeout(function () { if (f.parentNode) f.remove(); }, 8000); });

  /* ---------- confirms, busy buttons, unsaved changes ---------- */
  var dirty = false;
  $$("form").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      var msg = form.getAttribute("data-confirm");
      if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
      dirty = false;
      var btn = e.submitter || $('button[type="submit"], button:not([type])', form);
      if (btn && btn.tagName === "BUTTON") {
        setTimeout(function () { btn.disabled = true; btn.dataset.label = btn.innerHTML; btn.textContent = "Saving…"; }, 0);
      }
    });
  });
  $$("#postForm, #pageForm, #homeForm, #settingsForm").forEach(function (f) {
    f.addEventListener("input", function () { dirty = true; });
  });
  window.addEventListener("beforeunload", function (e) { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

  /* ---------- character counters ---------- */
  $$("[data-counter]").forEach(function (el) {
    var parts = el.getAttribute("data-counter").split("-");
    var lo = +parts[0], hi = +parts[1];
    var out = el.id ? $('[data-count-for="' + el.id + '"]') : null;
    if (!out) return;
    function upd() {
      var n = el.value.trim().length;
      out.textContent = n + " characters (best " + lo + "–" + hi + ")";
      out.classList.toggle("is-good", n >= lo && n <= hi);
      out.classList.toggle("is-bad", n > 0 && (n < lo || n > hi));
    }
    el.addEventListener("input", upd); upd();
  });

  /* ---------- slug from title (new items only) ---------- */
  $$("[data-slug-source]").forEach(function (form) {
    var title = $("[data-title]", form), slug = $("[data-slug]", form);
    if (!title || !slug) return;
    var auto = form.getAttribute("data-slug-source") === "new" && !slug.value;
    slug.addEventListener("input", function () { auto = false; });
    slug.addEventListener("blur", function () { if (slug.value) slug.value = slugify(slug.value); });
    title.addEventListener("input", function () { if (auto) slug.value = slugify(title.value); });
  });

  /* ---------- image fields ---------- */
  function imageField(input) {
    var wrap = input.closest(".img-pick") || input.parentNode;
    var prev = $("[data-preview]", wrap);
    function upd() {
      if (!prev) return;
      var v = input.value.trim();
      prev.classList.toggle("is-empty", !v);
      if (v) prev.src = srcUrl(v); else prev.removeAttribute("src");
    }
    input.addEventListener("input", upd);
    input.addEventListener("change", upd);
  }
  $$("[data-image-input]").forEach(imageField);
  $$("[data-clear-for]").forEach(function (b) {
    b.addEventListener("click", function () {
      var inp = document.getElementsByName(b.getAttribute("data-clear-for"))[0];
      if (inp) { inp.value = ""; inp.dispatchEvent(new Event("change")); dirty = true; }
    });
  });

  /* ---------- media picker ---------- */
  var picker = $("#mediaPicker"), pickCb = null, picked = "";
  function loadGrid() {
    var grid = $("[data-picker-grid]", picker);
    grid.innerHTML = '<p class="muted">Loading…</p>';
    return fetch("/admin/media.json", { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (items) {
        if (!items.length) { grid.innerHTML = '<p class="muted">No photos uploaded yet. Use “Upload new photo” above.</p>'; return; }
        grid.innerHTML = items.map(function (it) {
          return '<button type="button" data-url="' + esc(it.url) + '" title="' + esc(it.name) + '"><img src="' + esc(it.url) + '" alt="" loading="lazy"></button>';
        }).join("");
      })
      .catch(function () { grid.innerHTML = '<p class="muted">Could not load photos.</p>'; });
  }
  function selectPick(url) {
    picked = url;
    $$("[data-picker-grid] button", picker).forEach(function (b) { b.classList.toggle("is-picked", b.getAttribute("data-url") === url); });
  }
  function openPicker(cb) {
    if (!picker) return;
    pickCb = cb; picked = "";
    $("[data-picker-url]", picker).value = "";
    $("[data-picker-status]", picker).textContent = "";
    loadGrid();
    picker.showModal();
  }
  if (picker) {
    $("[data-picker-grid]", picker).addEventListener("click", function (e) {
      var b = e.target.closest("button[data-url]");
      if (b) { selectPick(b.getAttribute("data-url")); $("[data-picker-url]", picker).value = ""; }
    });
    $("[data-picker-grid]", picker).addEventListener("dblclick", function (e) {
      var b = e.target.closest("button[data-url]");
      if (b) { selectPick(b.getAttribute("data-url")); $("[data-picker-ok]", picker).click(); }
    });
    $("[data-picker-url]", picker).addEventListener("input", function (e) { selectPick(""); picked = e.target.value.trim(); });
    $("[data-picker-upload]", picker).addEventListener("change", function (e) {
      var file = e.target.files[0], status = $("[data-picker-status]", picker);
      if (!file) return;
      var fd = new FormData(); fd.append("file", file);
      status.textContent = "Uploading…";
      fetch("/admin/media/upload.json", { method: "POST", body: fd, credentials: "same-origin", headers: { "X-CSRF-Token": CSRF } })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) { status.textContent = res.j.error || "Upload failed"; return; }
          status.textContent = "Uploaded.";
          return loadGrid().then(function () { selectPick(res.j.url); });
        })
        .catch(function () { status.textContent = "Upload failed. Check your internet and try again."; })
        .then(function () { e.target.value = ""; });
    });
    picker.addEventListener("close", function () {
      if (picker.returnValue === "ok" && picked && pickCb) pickCb(picked);
      pickCb = null;
    });
  }
  $$("[data-pick-for]").forEach(function (b) {
    b.addEventListener("click", function () {
      var inp = document.getElementsByName(b.getAttribute("data-pick-for"))[0];
      if (!inp) return;
      openPicker(function (url) { inp.value = url; inp.dispatchEvent(new Event("change")); dirty = true; });
    });
  });

  /* ---------- copy link ---------- */
  $$("[data-copy]").forEach(function (b) {
    b.addEventListener("click", function () {
      var text = location.origin + b.getAttribute("data-copy");
      var done = function () { var t = b.innerHTML; b.textContent = "Copied!"; setTimeout(function () { b.innerHTML = t; }, 1500); };
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () { window.prompt("Copy this link:", text); });
      else window.prompt("Copy this link:", text);
    });
  });

  /* ---------- upload dropzone ---------- */
  $$("[data-autosubmit]").forEach(function (inp) {
    inp.addEventListener("change", function () { if (inp.files.length) inp.form.submit(); });
  });
  $$("[data-dropzone]").forEach(function (zone) {
    var inp = $('input[type="file"]', zone);
    ["dragenter", "dragover"].forEach(function (ev) { zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.add("is-over"); }); });
    ["dragleave", "drop"].forEach(function (ev) { zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.remove("is-over"); }); });
    zone.addEventListener("drop", function (e) {
      if (!inp || !e.dataTransfer.files.length) return;
      inp.files = e.dataTransfer.files;
      zone.submit();
    });
  });

  /* ---------- home accordion memory ---------- */
  var openField = $("[data-open-section]");
  if (openField) {
    $$("details[data-section]").forEach(function (d) {
      d.addEventListener("toggle", function () { if (d.open) openField.value = d.getAttribute("data-section"); });
    });
  }

  /* ---------- rich text editor ---------- */
  $$("[data-rte]").forEach(function (rte) {
    var area = $(".rte__area", rte), src = $(".rte__src", rte), words = $("[data-words]", rte);
    var htmlBtn = $('[data-act="html"]', rte), block = $("[data-block]", rte);
    var htmlMode = false, savedRange = null;
    area.innerHTML = src.value;
    ensurePara();
    try { document.execCommand("defaultParagraphSeparator", false, "p"); } catch (e) {}

    function clean(html) {
      return html.replace(/<p>(\s|&nbsp;|<br\s*\/?>)*<\/p>/g, "").replace(/\u200b/g, "").replace(/(\n\s*){3,}/g, "\n\n").trim();
    }
    function pretty(html) {
      var blocks = "h2|h3|p|ul|ol|div|table|thead|tbody|blockquote|figure";
      return html
        .replace(new RegExp("\\s*(<(" + blocks + ")\\b[^>]*>)", "g"), "\n$1")
        .replace(new RegExp("(</(" + blocks + ")>)\\s*", "g"), "$1\n")
        .replace(/\s*(<(li|tr)\b[^>]*>)/g, "\n  $1")
        .replace(/\s*(<\/(ul|ol|table|tbody|thead)>)/g, "\n$1")
        .replace(/\n{2,}/g, "\n").trim();
    }
    function ensurePara() {
      if (!area.innerHTML.replace(/<br\s*\/?>/g, "").trim()) area.innerHTML = "<p><br></p>";
      Array.prototype.slice.call(area.childNodes).forEach(function (n) {
        if (n.nodeType === 3 && n.textContent.trim()) {
          var pEl = document.createElement("p"); n.replaceWith(pEl); pEl.appendChild(n);
        }
      });
    }
    function sync() { if (!htmlMode) { ensureTextWrapped(); src.value = clean(area.innerHTML); } count(); }
    function ensureTextWrapped() {
      var bare = Array.prototype.some.call(area.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim(); });
      if (!bare) return;
      var sel = window.getSelection(), r = sel.rangeCount ? sel.getRangeAt(0) : null;
      var node = r && r.startContainer, off = r && r.startOffset;
      ensurePara();
      if (node && area.contains(node)) { var nr = document.createRange(); nr.setStart(node, off); nr.collapse(true); sel.removeAllRanges(); sel.addRange(nr); }
    }
    function count() {
      var tmp = document.createElement("div");
      tmp.innerHTML = htmlMode ? src.value : area.innerHTML;
      var t = (tmp.textContent || "").trim();
      words.textContent = t ? t.split(/\s+/).length.toLocaleString() : "0";
    }
    function saveSel() {
      var s = window.getSelection();
      if (s.rangeCount && area.contains(s.anchorNode)) savedRange = s.getRangeAt(0).cloneRange();
    }
    function restoreSel() {
      area.focus();
      if (savedRange) { var s = window.getSelection(); s.removeAllRanges(); s.addRange(savedRange); }
    }
    function insertHTML(html) { restoreSel(); document.execCommand("insertHTML", false, html); sync(); dirty = true; }
    function currentBlock() {
      var s = window.getSelection();
      if (!s.rangeCount) return null;
      var n = s.anchorNode;
      while (n && n !== area) { if (n.nodeType === 1 && /^(P|H2|H3|DIV|LI)$/.test(n.tagName)) return n; n = n.parentNode; }
      return null;
    }

    area.addEventListener("input", function () { sync(); dirty = true; });
    ["keyup", "mouseup", "focus"].forEach(function (ev) {
      area.addEventListener(ev, function () {
        saveSel();
        var b = currentBlock();
        if (b && /^(P|H2|H3)$/.test(b.tagName)) block.value = b.tagName.toLowerCase();
      });
    });
    area.addEventListener("blur", saveSel);
    area.addEventListener("paste", function (e) {
      var html = e.clipboardData && e.clipboardData.getData("text/html");
      var text = e.clipboardData && e.clipboardData.getData("text/plain");
      if (!html && !text) return;
      e.preventDefault();
      if (html) {
        var tmp = document.createElement("div");
        tmp.innerHTML = html;
        $$("script,style,meta,link,title,o\\:p", tmp).forEach(function (n) { n.remove(); });
        $$("*", tmp).forEach(function (n) {
          Array.prototype.slice.call(n.attributes).forEach(function (a) {
            if (!/^(href|src|alt)$/.test(a.name)) n.removeAttribute(a.name);
          });
        });
        $$("span,font", tmp).forEach(function (n) { n.replaceWith.apply(n, Array.prototype.slice.call(n.childNodes)); });
        $$("h1", tmp).forEach(function (n) { var h = document.createElement("h2"); h.innerHTML = n.innerHTML; n.replaceWith(h); });
        $$("h4,h5,h6", tmp).forEach(function (n) { var h = document.createElement("h3"); h.innerHTML = n.innerHTML; n.replaceWith(h); });
        document.execCommand("insertHTML", false, tmp.innerHTML);
      } else {
        var paras = text.split(/\n{2,}/).map(function (p) { return "<p>" + esc(p).replace(/\n/g, "<br>") + "</p>"; });
        document.execCommand("insertHTML", false, paras.join(""));
      }
      sync(); dirty = true;
    });

    block.addEventListener("change", function () {
      restoreSel();
      document.execCommand("formatBlock", false, "<" + block.value + ">");
      sync(); dirty = true;
    });
    $$("[data-cmd]", rte).forEach(function (b) {
      b.addEventListener("mousedown", function (e) { e.preventDefault(); });
      b.addEventListener("click", function () {
        if (htmlMode) return;
        area.focus();
        document.execCommand(b.getAttribute("data-cmd"), false, null);
        sync(); dirty = true;
      });
    });
    $$("[data-act]", rte).forEach(function (b) {
      b.addEventListener("mousedown", function (e) { e.preventDefault(); });
      b.addEventListener("click", function () {
        var act = b.getAttribute("data-act");
        if (act === "html") {
          if (!htmlMode) { src.value = pretty(clean(area.innerHTML)); }
          else { area.innerHTML = src.value; ensurePara(); }
          htmlMode = !htmlMode;
          rte.classList.toggle("is-html", htmlMode);
          b.classList.toggle("is-on", htmlMode);
          $$("[data-cmd],[data-act]:not([data-act=html]),[data-block]", rte).forEach(function (x) { x.disabled = htmlMode; });
          (htmlMode ? src : area).focus();
          count();
          return;
        }
        if (htmlMode) return;
        saveSel();
        if (act === "link") {
          var sel = window.getSelection().toString();
          var url = window.prompt("Link address (for a page on this site you can use e.g. /blog/some-post/ or #contact):", "https://");
          if (!url || url === "https://") return;
          restoreSel();
          if (sel) document.execCommand("createLink", false, url);
          else insertHTML('<a href="' + esc(url) + '">' + esc(url) + "</a>");
          sync(); dirty = true;
        } else if (act === "image") {
          var range = savedRange;
          openPicker(function (url) {
            savedRange = range;
            var alt = window.prompt("Short description of the photo (helps Google and blind visitors):", "") || "";
            insertHTML('<figure><img src="' + esc(url) + '" alt="' + esc(alt) + '" loading="lazy"></figure><p><br></p>');
          });
        } else if (act === "callout") {
          var t = window.getSelection().toString() || "Write your tip here.";
          insertHTML('<div class="callout"><p>' + esc(t) + "</p></div><p><br></p>");
        } else if (act === "faq") {
          var q = window.prompt("Question:", "");
          if (!q) return;
          var a = window.prompt("Answer:", "") || "Write the answer here.";
          var hasFaq = area.querySelector(".faq");
          if (hasFaq) {
            hasFaq.insertAdjacentHTML("beforeend", "<h3>" + esc(q) + "</h3><p>" + esc(a) + "</p>");
            sync(); dirty = true;
          } else {
            insertHTML('<div class="faq"><h2>Frequently Asked Questions</h2><h3>' + esc(q) + "</h3><p>" + esc(a) + "</p></div><p><br></p>");
          }
        }
      });
    });
    src.addEventListener("input", function () { count(); dirty = true; });
    var form = rte.closest("form");
    if (form) form.addEventListener("submit", function () { if (!htmlMode) src.value = clean(area.innerHTML); }, true);
    count();
  });
})();
