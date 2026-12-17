"""ISB Domestic Staff admin panel (served at /admin/ behind nginx).

Run locally:
  ISB_ADMIN_CONFIG=/path/config.json flask --app admin/app.py run
On the server it runs under gunicorn as a systemd service (see deploy/admin-setup.sh).
"""
import json
import os
import secrets
import time
from functools import wraps
from pathlib import Path

from flask import (Blueprint, Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

try:
    from .content import STATUSES, ContentError, Site, word_count
    from .gitsync import GitError, Repo
except ImportError:  # run as a plain script
    from content import STATUSES, ContentError, Site, word_count
    from gitsync import GitError, Repo

HERE = Path(__file__).resolve().parent
CONFIG_PATH = os.environ.get("ISB_ADMIN_CONFIG", "/var/lib/isb-admin/config.json")

bp = Blueprint("admin", __name__, url_prefix="/admin",
               template_folder="templates", static_folder="static", static_url_path="/static")


# ---------------------------------------------------------------- config

def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)


def site():
    return Site(g.cfg["site_root"])


def repo():
    gc = g.cfg.get("git", {})
    return Repo(g.cfg["site_root"], remote_url=gc.get("remote"), branch=gc.get("branch", "main"),
                ssh_key=gc.get("ssh_key"), enabled=gc.get("enabled", False))


def change(message, apply):
    """Apply a content change, rebuild the site and back it up to GitHub."""
    s = site()

    def run():
        apply(s)
        s.build()

    try:
        warnings = repo().transaction(message, run)
    except ContentError as e:
        flash(str(e), "error")
        return False
    except GitError as e:
        flash("Saving failed: " + str(e), "error")
        return False
    for w in warnings:
        flash(w, "warning")
    return True


# ---------------------------------------------------------------- security

FAILED = {}


def too_many_attempts(ip):
    now = time.time()
    hits = [t for t in FAILED.get(ip, []) if now - t < 900]
    FAILED[ip] = hits
    return len(hits) >= 5


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not session.get("user"):
            return redirect(url_for("admin.login", next=request.path))
        return view(*a, **kw)
    return wrapped


@bp.before_request
def before():
    g.cfg = load_config()
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    if request.method == "POST":
        token = request.form.get("csrf") or request.headers.get("X-CSRF-Token")
        if not token or not secrets.compare_digest(token, session["csrf"]):
            abort(400, "This form expired. Please go back, refresh the page and try again.")


@bp.after_request
def headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


@bp.app_context_processor
def inject():
    return {"csrf": session.get("csrf", ""), "STATUSES": STATUSES, "site_url": g.cfg.get("site_url", "/")
            if "cfg" in g else "/", "user": session.get("user")}


# ---------------------------------------------------------------- auth

@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.remote_addr or "?"
        if too_many_attempts(ip):
            flash("Too many wrong tries. Please wait 15 minutes.", "error")
            return render_template("login.html"), 429
        user = request.form.get("username", "").strip()
        pw = request.form.get("password", "")
        if user == g.cfg.get("username") and g.cfg.get("password_hash") and check_password_hash(g.cfg["password_hash"], pw):
            session.clear()
            session["user"] = user
            session["csrf"] = secrets.token_urlsafe(24)
            session.permanent = True
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/admin/") else url_for("admin.dashboard"))
        FAILED.setdefault(ip, []).append(time.time())
        flash("Wrong username or password.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("admin.login"))


# ---------------------------------------------------------------- dashboard

@bp.route("/")
@login_required
def dashboard():
    s = site()
    posts = s.posts()
    counts = {k: sum(1 for p in posts if p["status"] == k) for k in STATUSES}
    recent = sorted((p for p in posts if p["status"] == "published"), key=lambda p: p.get("published", ""), reverse=True)[:6]
    return render_template("dashboard.html", counts=counts, recent=recent, pages=s.pages(),
                           media=len(s.media()), git=repo().status())


@bp.route("/rebuild", methods=["POST"])
@login_required
def rebuild():
    if change("Admin: rebuild site", lambda s: None):
        flash("Website rebuilt.", "success")
    return redirect(url_for("admin.dashboard"))


# ---------------------------------------------------------------- blog posts

@bp.route("/posts")
@login_required
def posts():
    status = request.args.get("status", "")
    q = request.args.get("q", "").strip().lower()
    items = site().posts()
    if status:
        items = [p for p in items if p["status"] == status]
    if q:
        items = [p for p in items if q in p["title"].lower() or q in p.get("category", "").lower()]
    published = sorted([p for p in items if p["status"] == "published"], key=lambda p: p.get("published", ""), reverse=True)
    others = [p for p in items if p["status"] != "published"]
    drafts = [p for p in others if p["status"] == "draft"]
    queued = [p for p in others if p["status"] == "pending"]
    return render_template("posts.html", rows=drafts + published + queued, status=status, q=request.args.get("q", ""),
                           total=len(site().posts()))


def _post_form():
    f = request.form
    return {k: f.get(k, "") for k in ("title", "slug", "category", "status", "description", "image", "published", "body")}


@bp.route("/posts/new", methods=["GET", "POST"])
@login_required
def post_new():
    s = site()
    if request.method == "POST":
        data = _post_form()
        out = {}
        if change(f"Admin: add blog post \"{data['title'][:60]}\"", lambda s: out.update(slug=s.save_post(None, data))):
            flash("Post saved.", "success")
            return redirect(url_for("admin.post_edit", slug=out["slug"]))
        return render_template("post_edit.html", post=data, is_new=True, categories=s.categories(), words=word_count(data["body"]))
    return render_template("post_edit.html", post={"status": "draft", "category": "Domestic Staff", "body": ""},
                           is_new=True, categories=s.categories(), words=0)


@bp.route("/posts/<slug>", methods=["GET", "POST"])
@login_required
def post_edit(slug):
    s = site()
    post = s.post(slug)
    if post is None:
        abort(404)
    if request.method == "POST":
        data = _post_form()
        out = {}
        if change(f"Admin: edit blog post \"{data['title'][:60]}\"", lambda s: out.update(slug=s.save_post(slug, data))):
            flash("Post saved." + (" It is live on the website." if data["status"] == "published" else ""), "success")
            return redirect(url_for("admin.post_edit", slug=out["slug"]))
        data["published_iso"] = post.get("published", "")
        return render_template("post_edit.html", post=data, is_new=False, slug=slug, categories=s.categories(),
                               words=word_count(data["body"]))
    return render_template("post_edit.html", post=post, is_new=False, slug=slug, categories=s.categories(),
                           words=word_count(post["body"]))


@bp.route("/posts/<slug>/delete", methods=["POST"])
@login_required
def post_delete(slug):
    post = site().post(slug)
    if post and change(f"Admin: delete blog post \"{post['title'][:60]}\"", lambda s: s.delete_post(slug)):
        flash("Post deleted.", "success")
    return redirect(url_for("admin.posts"))


# ---------------------------------------------------------------- pages

@bp.route("/pages")
@login_required
def pages():
    return render_template("pages.html", pages=site().pages())


@bp.route("/pages/home", methods=["GET", "POST"])
@login_required
def home():
    s = site()
    if request.method == "POST":
        out = {}
        if change("Admin: edit home page", lambda s: out.update(n=s.save_home(request.form))):
            flash("Home page saved." if out.get("n") else "Nothing was changed.", "success")
            return redirect(url_for("admin.home", open=request.form.get("open_section", "")))
    return render_template("home.html", groups=s.home_fields(), seo=s.home_seo(), open=request.args.get("open", ""))


@bp.route("/pages/new", methods=["GET", "POST"])
@login_required
def page_new():
    if request.method == "POST":
        data = {k: request.form.get(k, "") for k in ("title", "slug", "description", "status", "menu_label", "body", "in_footer")}
        out = {}
        if change(f"Admin: add page \"{data['title'][:60]}\"", lambda s: out.update(slug=s.save_page(None, data))):
            flash("Page saved.", "success")
            return redirect(url_for("admin.page_edit", slug=out["slug"]))
        return render_template("page_edit.html", page=data, is_new=True)
    return render_template("page_edit.html", page={"status": "published", "in_footer": True, "body": ""}, is_new=True)


@bp.route("/pages/<slug>", methods=["GET", "POST"])
@login_required
def page_edit(slug):
    page = site().page(slug)
    if page is None:
        abort(404)
    if request.method == "POST":
        data = {k: request.form.get(k, "") for k in ("title", "slug", "description", "status", "menu_label", "body", "in_footer")}
        out = {}
        if change(f"Admin: edit page \"{data['title'][:60]}\"", lambda s: out.update(slug=s.save_page(slug, data))):
            flash("Page saved.", "success")
            return redirect(url_for("admin.page_edit", slug=out["slug"]))
        return render_template("page_edit.html", page=data, is_new=False, slug=slug)
    return render_template("page_edit.html", page=page, is_new=False, slug=slug)


@bp.route("/pages/<slug>/delete", methods=["POST"])
@login_required
def page_delete(slug):
    page = site().page(slug)
    if page and change(f"Admin: delete page \"{page['title'][:60]}\"", lambda s: s.delete_page(slug)):
        flash("Page deleted.", "success")
    return redirect(url_for("admin.pages"))


# ---------------------------------------------------------------- media

@bp.route("/media", methods=["GET", "POST"])
@login_required
def media():
    if request.method == "POST":
        files = [f for f in request.files.getlist("files") if f and f.filename]
        if not files:
            flash("Please choose an image first.", "error")
        else:
            blobs = [(f.filename, f.read()) for f in files]
            urls = []
            if change(f"Admin: upload {len(blobs)} image(s)", lambda s: urls.extend(s.save_upload(n, d) for n, d in blobs)):
                flash(f"Uploaded {len(urls)} image(s).", "success")
        return redirect(url_for("admin.media"))
    return render_template("media.html", files=site().media())


@bp.route("/media.json")
@login_required
def media_json():
    return jsonify(site().media())


@bp.route("/media/upload.json", methods=["POST"])
@login_required
def media_upload_json():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="No file"), 400
    data = f.read()
    out = []
    if change("Admin: upload image", lambda s: out.append(s.save_upload(f.filename, data))):
        return jsonify(url=out[0])
    msgs = [m for _, m in session.pop("_flashes", [])]
    return jsonify(error=" ".join(msgs) or "Upload failed"), 400


@bp.route("/media/delete", methods=["POST"])
@login_required
def media_delete():
    name = request.form.get("name", "")
    if change(f"Admin: delete image {name}", lambda s: s.delete_upload(name)):
        flash("Image deleted. If a page still uses it, that spot will show the backup picture.", "success")
    return redirect(url_for("admin.media"))


# ---------------------------------------------------------------- settings & account

@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        if change("Admin: update contact settings", lambda s: s.save_settings(request.form)):
            flash("Settings saved and applied across the whole website.", "success")
            return redirect(url_for("admin.settings"))
    return render_template("settings.html", s=site().settings())


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        cfg = load_config()
        cur, new, again = (request.form.get(k, "") for k in ("current", "new", "again"))
        if not check_password_hash(cfg["password_hash"], cur):
            flash("Current password is wrong.", "error")
        elif len(new) < 8:
            flash("New password must be at least 8 characters.", "error")
        elif new != again:
            flash("The two new passwords do not match.", "error")
        else:
            cfg["password_hash"] = generate_password_hash(new, method="pbkdf2:sha256:600000")
            username = request.form.get("username", "").strip()
            if username:
                cfg["username"] = username
                session["user"] = username
            save_config(cfg)
            flash("Login details changed.", "success")
            return redirect(url_for("admin.account"))
    return render_template("account.html", username=g.cfg.get("username", ""))


# ---------------------------------------------------------------- app

def create_app():
    cfg = load_config()
    app = Flask(__name__, static_folder=None)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.secret_key = cfg["secret_key"]
    app.config.update(
        SESSION_COOKIE_NAME="isb_admin",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=cfg.get("secure_cookies", True),
        SESSION_COOKIE_PATH="/admin",
        PERMANENT_SESSION_LIFETIME=12 * 3600,
        MAX_CONTENT_LENGTH=25 * 1024 * 1024,
    )
    app.register_blueprint(bp)

    @app.errorhandler(413)
    def too_big(_):
        return "That file is too large (max 25 MB in one go).", 413

    @app.route("/")
    def root():
        return redirect("/admin/")

    return app


app = create_app() if os.path.exists(CONFIG_PATH) else None
