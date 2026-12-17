"""Read and change the website's content files.

Everything the admin panel edits lives in the repository:
  content/topics.json + content/blog/<slug>.html     blog posts
  content/pages.json  + content/pages/<slug>.html    extra pages
  index.html (elements marked data-edit*)            home page text, photos, numbers
  content/site.json                                  phone, WhatsApp, address, ...
  assets/uploads/                                    uploaded images
After a change, `build()` regenerates the static pages with scripts/build_blog.py.
"""
import html
import json
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote_plus

STATUSES = {
    "published": "Published",
    "draft": "Draft",
    "pending": "Queued for auto-writing",
}
RESERVED_SLUGS = {"blog", "assets", "content", "scripts", "deploy", "admin", "index.html",
                  "sitemap.xml", "robots.txt", "readme.md", "uploads", "static"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


class ContentError(Exception):
    """A problem the person can fix (shown as a message, not a crash)."""


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80]


def word_count(fragment):
    return len(re.sub(r"<[^>]+>", " ", fragment).split())


class Site:
    def __init__(self, root):
        self.root = Path(root)

    # ---------- helpers ----------
    def path(self, *parts):
        return self.root.joinpath(*parts)

    def _read_json(self, rel, default):
        p = self.path(rel)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

    def _write_json(self, rel, data):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    def _read(self, rel):
        return self.path(rel).read_text(encoding="utf-8")

    def _write(self, rel, text):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def build(self):
        """Regenerate blog, extra pages, sitemap. Raises ContentError on failure."""
        r = subprocess.run([sys.executable, "scripts/build_blog.py"], cwd=self.root,
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise ContentError("Building the site failed: " + (r.stderr or r.stdout).strip()[-600:])
        return r.stdout.strip()

    # ---------- blog posts ----------
    def posts(self):
        return self._read_json("content/topics.json", [])

    def post(self, slug):
        for t in self.posts():
            if t["slug"] == slug:
                body_path = self.path("content/blog", f"{slug}.html")
                t = dict(t)
                t["body"] = body_path.read_text(encoding="utf-8") if body_path.exists() else ""
                return t
        return None

    def categories(self):
        seen = []
        for t in self.posts():
            if t.get("category") and t["category"] not in seen:
                seen.append(t["category"])
        return seen

    def save_post(self, old_slug, data):
        """Create (old_slug=None) or update a post. Returns the final slug."""
        topics = self.posts()
        title = data["title"].strip()
        if not title:
            raise ContentError("Title is required.")
        slug = slugify(data.get("slug") or title)
        if not slug:
            raise ContentError("The web address (slug) needs letters or numbers.")
        status = data.get("status", "draft")
        if status not in STATUSES:
            raise ContentError("Unknown status.")
        body = clean_body(data.get("body", ""))
        if status == "published" and not body.strip():
            raise ContentError("A published post needs some content.")
        if any(t["slug"] == slug for t in topics if t["slug"] != old_slug):
            raise ContentError(f"Another post already uses the address /blog/{slug}/.")

        if old_slug:
            entry = next((t for t in topics if t["slug"] == old_slug), None)
            if entry is None:
                raise ContentError("That post no longer exists.")
        else:
            entry = {}
            topics.append(entry)
        was_published = entry.get("status") == "published"
        entry.update({
            "title": title,
            "slug": slug,
            "category": (data.get("category") or "Domestic Staff").strip(),
            "status": status,
            "description": data.get("description", "").strip(),
        })
        image = (data.get("image") or "").strip()
        if image:
            entry["image"] = image
        else:
            entry.pop("image", None)
        if status == "published":
            date = (data.get("published") or "").strip()
            if date:
                entry["published"] = parse_date(date, entry.get("published"))
            elif not entry.get("published") or not was_published:
                entry["published"] = now_iso()
            if was_published:
                entry["updated"] = now_iso()
        else:
            entry.pop("updated", None)

        body_dir = self.path("content/blog")
        if old_slug and old_slug != slug and (body_dir / f"{old_slug}.html").exists():
            (body_dir / f"{old_slug}.html").rename(body_dir / f"{slug}.html")
        if body.strip() or (body_dir / f"{slug}.html").exists():
            self._write(f"content/blog/{slug}.html", body)
        self._write_json("content/topics.json", topics)
        return slug

    def delete_post(self, slug):
        topics = [t for t in self.posts() if t["slug"] != slug]
        self._write_json("content/topics.json", topics)
        p = self.path("content/blog", f"{slug}.html")
        if p.exists():
            p.unlink()

    # ---------- extra pages ----------
    def pages(self):
        return self._read_json("content/pages.json", [])

    def page(self, slug):
        for p in self.pages():
            if p["slug"] == slug:
                p = dict(p)
                f = self.path("content/pages", f"{slug}.html")
                p["body"] = f.read_text(encoding="utf-8") if f.exists() else ""
                return p
        return None

    def save_page(self, old_slug, data):
        pages = self.pages()
        title = data["title"].strip()
        if not title:
            raise ContentError("Title is required.")
        slug = slugify(data.get("slug") or title)
        if not slug or slug in RESERVED_SLUGS or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
            raise ContentError(f"The address /{slug}/ can't be used. Please choose another.")
        if any(p["slug"] == slug for p in pages if p["slug"] != old_slug):
            raise ContentError(f"Another page already uses /{slug}/.")
        if self.path(slug).exists() and slug != old_slug and not self._generated(slug):
            raise ContentError(f"/{slug}/ is already used by the website.")
        status = data.get("status", "draft")
        if status not in ("published", "draft"):
            raise ContentError("Unknown status.")
        if old_slug:
            entry = next((p for p in pages if p["slug"] == old_slug), None)
            if entry is None:
                raise ContentError("That page no longer exists.")
        else:
            entry = {}
            pages.append(entry)
        entry.update({
            "title": title,
            "slug": slug,
            "description": data.get("description", "").strip(),
            "status": status,
            "in_footer": bool(data.get("in_footer")),
            "menu_label": data.get("menu_label", "").strip(),
            "updated": now_iso(),
        })
        d = self.path("content/pages")
        if old_slug and old_slug != slug and (d / f"{old_slug}.html").exists():
            (d / f"{old_slug}.html").rename(d / f"{slug}.html")
        self._write(f"content/pages/{slug}.html", clean_body(data.get("body", "")))
        self._write_json("content/pages.json", pages)
        return slug

    def _generated(self, slug):
        f = self.path(slug, "index.html")
        return f.is_file() and "isb-site-builder" in f.read_text(encoding="utf-8", errors="ignore")[:3000]

    def delete_page(self, slug):
        self._write_json("content/pages.json", [p for p in self.pages() if p["slug"] != slug])
        f = self.path("content/pages", f"{slug}.html")
        if f.exists():
            f.unlink()

    # ---------- home page ----------
    def home_fields(self):
        """All editable spots on the home page, grouped by section, in page order."""
        src = self._read("index.html")
        groups = {}
        for m in re.finditer(r'\sdata-edit(-head|-tail|-img|-count)?="([^"]+)"', src):
            kind, key = (m.group(1) or "-html")[1:], m.group(2)
            section, _, name = key.partition(".")
            field = {"key": key, "kind": kind, "label": humanize(name or key)}
            if kind == "img":
                tag = _start_tag_at(src, m.start())
                field["src"] = html.unescape(_attr(tag, "src"))
                field["alt"] = html.unescape(_attr(tag, "alt"))
            elif kind == "count":
                field["value"] = _attr(_start_tag_at(src, m.start()), "data-to")
            else:
                field["value"] = html.unescape(_region(src, key, kind)[2]).strip()
            groups.setdefault(section, {"name": humanize(section), "fields": []})["fields"].append(field)
        return list(groups.values())

    def home_seo(self):
        src = self._read("index.html")
        title = re.search(r"<title>(.*?)</title>", src, re.S).group(1)
        desc = re.search(r'<meta name="description" content="([^"]*)"', src).group(1)
        return {"title": html.unescape(title), "description": html.unescape(desc)}

    def save_home(self, form):
        src = self._read("index.html")
        changed = 0
        for group in self.home_fields():
            for f in group["fields"]:
                key = f["key"]
                if f["kind"] == "img":
                    new_src = form.get(f"{key}.src", f["src"]).strip()
                    new_alt = form.get(f"{key}.alt", f["alt"]).strip()
                    if (new_src, new_alt) != (f["src"], f["alt"]):
                        src = _set_img(src, key, new_src or f["src"], new_alt)
                        changed += 1
                elif f["kind"] == "count":
                    val = re.sub(r"\D", "", form.get(key, f["value"])) or "0"
                    if val != f["value"]:
                        src = _set_count(src, key, val)
                        changed += 1
                elif key in form and _norm(form[key]) != _norm(f["value"]):
                    src = _set_region(src, key, f["kind"], sanitize_inline(form[key]))
                    changed += 1
        seo = self.home_seo()
        if form.get("seo.title", seo["title"]).strip() != seo["title"]:
            t = html.escape(form["seo.title"].strip(), quote=False)
            src = re.sub(r"<title>.*?</title>", lambda m: f"<title>{t}</title>", src, count=1, flags=re.S)
            src = _set_meta(src, 'property="og:title"', form["seo.title"].strip())
            changed += 1
        if form.get("seo.description", seo["description"]).strip() != seo["description"]:
            src = _set_meta(src, 'name="description"', form["seo.description"].strip())
            src = _set_meta(src, 'property="og:description"', form["seo.description"].strip())
            changed += 1
        self._write("index.html", src)
        return changed

    # ---------- settings ----------
    def settings(self):
        defaults = {
            "phone": "0310 521 4309", "whatsapp": "923105214309", "hours": "Mon - Sat 9AM - 8PM",
            "address": "Chandni Chowk, Rawalpindi", "facebook": "", "instagram": "", "linkedin": "",
            "youtube": "", "hero_words": [], "asset_version": 7,
        }
        return {**defaults, **self._read_json("content/site.json", {})}

    def save_settings(self, form):
        old = self.settings()
        new = dict(old)
        phone = form.get("phone", "").strip()
        if len(re.sub(r"\D", "", phone)) < 10:
            raise ContentError("Please enter a full phone number, e.g. 0310 521 4309.")
        wa = re.sub(r"\D", "", form.get("whatsapp", ""))
        if wa.startswith("0"):
            wa = "92" + wa[1:]
        if len(wa) < 11:
            raise ContentError("Please enter the WhatsApp number with country code, e.g. 923105214309.")
        new.update({
            "phone": phone, "whatsapp": wa,
            "hours": form.get("hours", "").strip() or old["hours"],
            "address": form.get("address", "").strip() or old["address"],
        })
        for k in ("facebook", "instagram", "linkedin", "youtube"):
            url = form.get(k, "").strip()
            if url and not re.match(r"https?://", url):
                url = "https://" + url
            new[k] = url
        words = [w.strip() for w in form.get("hero_words", "").replace("\n", ",").split(",") if w.strip()]
        if words:
            new["hero_words"] = words

        # swap old contact details for new ones wherever they appear
        pairs = []
        if new["phone"] != old["phone"]:
            pairs += [(_schema_tel(old["phone"]), _schema_tel(new["phone"])),
                      (_tel(old["phone"]), _tel(new["phone"])),
                      (old["phone"], new["phone"])]
        if new["whatsapp"] != old["whatsapp"]:
            pairs.append(("wa.me/" + old["whatsapp"], "wa.me/" + new["whatsapp"]))
            pairs.append(('WHATSAPP = "%s"' % old["whatsapp"], 'WHATSAPP = "%s"' % new["whatsapp"]))
        if new["address"] != old["address"]:
            pairs += [(quote_plus(old["address"]), quote_plus(new["address"])),
                      (old["address"].replace(" ", "+").replace(",", ""), quote_plus(new["address"])),
                      (html.escape(old["address"]), html.escape(new["address"]))]
        if new["hours"] != old["hours"]:
            pairs.append((html.escape(old["hours"]), html.escape(new["hours"])))
        files = [self.path("index.html"), self.path("assets/js/main.js")]
        files += sorted(self.path("content/blog").glob("*.html")) + sorted(self.path("content/pages").glob("*.html"))
        js_changed = False
        for f in files:
            text = f.read_text(encoding="utf-8")
            orig = text
            text = _swap(text, pairs)
            if f.name == "index.html":
                for k, label in (("facebook", "s-fb"), ("instagram", "s-ig"), ("linkedin", "s-in"), ("youtube", "s-yt")):
                    href = html.escape(new[k] or "#")
                    text = re.sub(r'<a href="[^"]*"( aria-label="[^"]*" class="%s")' % label,
                                  lambda m, h=href: f'<a href="{h}"{m.group(1)}', text)
            if f.name == "main.js":
                text = re.sub(r"var words = \[.*?\];", lambda m: "var words = " + json.dumps(new["hero_words"], ensure_ascii=False) + ";", text, count=1)
            if text != orig:
                f.write_text(text, encoding="utf-8")
                if f.name == "main.js":
                    js_changed = True
        if js_changed:
            new["asset_version"] = int(old.get("asset_version", 7)) + 1
            idx = self.path("index.html")
            idx.write_text(re.sub(r"main\.js\?v=\d+", f"main.js?v={new['asset_version']}", idx.read_text(encoding="utf-8")),
                           encoding="utf-8")
        self._write_json("content/site.json", new)

    # ---------- media ----------
    def media(self):
        d = self.path("assets/uploads")
        if not d.exists():
            return []
        files = [f for f in d.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXT]
        files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        return [{"name": f.name, "url": "/assets/uploads/" + f.name, "kb": max(1, f.stat().st_size // 1024)} for f in files]

    def save_upload(self, filename, data):
        stem, ext = Path(filename).stem, Path(filename).suffix.lower()
        if ext == ".jpeg":
            ext = ".jpg"
        if ext not in IMAGE_EXT:
            raise ContentError("Only JPG, PNG, WebP or GIF images can be uploaded.")
        if not _looks_like_image(data, ext):
            raise ContentError("That file does not look like a valid image.")
        name = (slugify(stem) or "image") + ext
        d = self.path("assets/uploads")
        d.mkdir(parents=True, exist_ok=True)
        n = 2
        while (d / name).exists():
            name = f"{slugify(stem) or 'image'}-{n}{ext}"
            n += 1
        (d / name).write_bytes(data)
        return "/assets/uploads/" + name

    def delete_upload(self, name):
        if "/" in name or "\\" in name or name.startswith("."):
            raise ContentError("Invalid file name.")
        f = self.path("assets/uploads", name)
        if f.exists():
            f.unlink()


# ---------- home page region editing ----------

def humanize(key):
    s = key.replace("-", " ").replace("_", " ").strip()
    return s[:1].upper() + s[1:]


def _start_tag_at(src, attr_pos):
    start = src.rfind("<", 0, attr_pos)
    end = src.index(">", attr_pos)
    return src[start:end + 1]


def _attr(tag, name):
    m = re.search(r'\s%s="([^"]*)"' % re.escape(name), tag)
    return m.group(1) if m else ""


def _set_attr(tag, name, value):
    value = html.escape(value, quote=True)
    if re.search(r'\s%s="[^"]*"' % re.escape(name), tag):
        return re.sub(r'(\s%s=")[^"]*(")' % re.escape(name), lambda m: m.group(1) + value + m.group(2), tag, count=1)
    return tag[:-1].rstrip("/").rstrip() + f' {name}="{value}">'


def _match_end(src, pos, tag):
    """Index of the '<' of the closing tag that matches an element whose content starts at pos."""
    depth = 1
    for m in re.finditer(r"<(/?)%s\b[^>]*?(/?)>" % re.escape(tag), src[pos:], re.I):
        if m.group(1):
            depth -= 1
            if depth == 0:
                return pos + m.start()
        elif not m.group(2):
            depth += 1
    raise ContentError(f"Could not find the end of <{tag}> on the home page.")


def _first_child(src, start, end, skip=()):
    """(child_start, child_end) of the first element between start and end whose tag is
    not in skip, or None."""
    pat = re.compile(r"<([a-zA-Z][a-zA-Z0-9]*)\b[^>]*?(/?)>")
    pos = start
    while True:
        m = pat.search(src, pos, end)
        if not m:
            return None
        tag = m.group(1).lower()
        void = m.group(2) or tag in ("br", "img", "input", "hr")
        child_end = m.end() if void else src.index(">", _match_end(src, m.end(), m.group(1))) + 1
        if tag not in skip:
            return m.start(), child_end
        pos = child_end


def _region(src, key, kind):
    """(start, end, inner_html) of the editable part of the element marked with key."""
    attr = "data-edit" if kind == "html" else "data-edit-" + kind
    m = re.search(r'<([a-zA-Z][a-zA-Z0-9]*)\b[^>]*\s%s="%s"[^>]*>' % (attr, re.escape(key)), src)
    if not m:
        raise ContentError(f"Home page spot '{key}' was not found.")
    inner_start = m.end()
    inner_end = _match_end(src, inner_start, m.group(1))
    if kind == "tail":
        child = _first_child(src, inner_start, inner_end)
        if child:
            inner_start = child[1]
    elif kind == "head":
        child = _first_child(src, inner_start, inner_end, skip=("br", "strong", "em", "b", "i", "small", "a"))
        if child:
            inner_end = child[0]
    return inner_start, inner_end, src[inner_start:inner_end]


def _set_region(src, key, kind, new_inner):
    start, end, old = _region(src, key, kind)
    lead = old[:len(old) - len(old.lstrip())]
    trail = old[len(old.rstrip()):]
    if kind == "head" and not trail:
        trail = " "
    return src[:start] + lead + new_inner.strip() + trail + src[end:]


def _set_img(src, key, url, alt):
    m = re.search(r'<img\b[^>]*\sdata-edit-img="%s"[^>]*>' % re.escape(key), src)
    if not m:
        raise ContentError(f"Home page photo '{key}' was not found.")
    tag = m.group(0)
    if url:
        tag = _set_attr(tag, "src", url)
    tag = _set_attr(tag, "alt", alt)
    return src[:m.start()] + tag + src[m.end():]


def _set_count(src, key, value):
    m = re.search(r'<[a-z]+\b[^>]*\sdata-edit-count="%s"[^>]*>' % re.escape(key), src)
    tag = _set_attr(m.group(0), "data-to", value)
    return src[:m.start()] + tag + src[m.end():]


def _set_meta(src, selector, value):
    value = html.escape(value, quote=True)
    return re.sub(r'(<meta %s content=")[^"]*(")' % re.escape(selector), lambda m: m.group(1) + value + m.group(2), src, count=1)


def _norm(text):
    return re.sub(r"\s+", " ", text.replace("\r", "")).strip()


def _tel(phone):
    d = re.sub(r"\D", "", phone)
    return "+" + ("92" + d[1:] if d.startswith("0") else d)


def _schema_tel(phone):
    d = _tel(phone)[1:]
    return f"+{d[:2]}-{d[2:5]}-{d[5:]}" if d.startswith("92") else "+" + d


def _swap(text, pairs):
    """Replace each old string with its new one, without one replacement feeding the next."""
    tokens = []
    for i, (old, new) in enumerate(pairs):
        if old and old != new and old in text:
            tok = f"\x00{i}\x00"
            text = text.replace(old, tok)
            tokens.append((tok, new))
    for tok, new in tokens:
        text = text.replace(tok, new)
    return text


def _looks_like_image(data, ext):
    sig = {
        ".jpg": [b"\xff\xd8\xff"], ".png": [b"\x89PNG"], ".gif": [b"GIF8"], ".webp": [b"RIFF"],
    }
    return any(data.startswith(s) for s in sig[ext])


def parse_date(value, fallback):
    """'2026-12-17' or '2026-12-17T10:30' -> ISO with timezone."""
    try:
        if len(value) == 10:
            dt = datetime.strptime(value, "%Y-%m-%d").replace(hour=9, tzinfo=timezone.utc)
        else:
            dt = datetime.fromisoformat(value)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return dt.replace(microsecond=0).isoformat()
    except ValueError:
        if fallback:
            return fallback
        raise ContentError("Please give the date as YYYY-MM-DD.")


# ---------- HTML cleaning ----------

INLINE_TAGS = {"br", "span", "strong", "em", "b", "i", "a", "small"}


class _InlineCleaner(HTMLParser):
    """Keep simple inline formatting; escape everything else as text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in INLINE_TAGS:
            return
        if tag == "br":
            self.out.append("<br>")
            return
        keep = []
        for k, v in attrs:
            if (k == "class" and tag == "span") or (k == "href" and tag == "a" and v and not v.lower().startswith("javascript")):
                keep.append(f' {k}="{html.escape(v or "", quote=True)}"')
        self.out.append(f"<{tag}{''.join(keep)}>")
        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag == "br":
            self.out.append("<br>")

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break

    def handle_data(self, data):
        self.out.append(html.escape(data, quote=False))

    def result(self):
        self.close()
        return "".join(self.out) + "".join(f"</{t}>" for t in reversed(self.stack))


def sanitize_inline(text):
    c = _InlineCleaner()
    c.feed(text.replace("\r\n", "\n"))
    return re.sub(r"[ \t]*\n[ \t]*", " ", c.result()).strip()


def clean_body(body):
    """Tidy HTML from the rich-text editor so it matches the site's article format."""
    b = body.replace("\r\n", "\n")
    b = re.sub(r"<(/?)b(\s[^>]*)?>", r"<\1strong>", b)
    b = re.sub(r"<(/?)i(\s[^>]*)?>", r"<\1em>", b)
    b = re.sub(r'\s(style|data-[a-z-]+|contenteditable|spellcheck)="[^"]*"', "", b)
    b = re.sub(r"<span>(.*?)</span>", r"\1", b, flags=re.S)
    b = re.sub(r"<(script|iframe|object|embed|style)\b.*?</\1>", "", b, flags=re.S | re.I)
    b = re.sub(r"\son[a-z]+=\"[^\"]*\"", "", b, flags=re.I)
    b = re.sub(r"<div>(.*?)</div>", r"<p>\1</p>", b, flags=re.S)
    b = re.sub(r"<p>(\s|&nbsp;|<br>)*</p>", "", b)
    b = b.replace("&nbsp;", " ")
    return b.strip() + "\n"
