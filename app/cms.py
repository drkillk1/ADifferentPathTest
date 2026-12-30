"""Opt-in, email-restricted visual content editor for A Different Path."""
import json
import os
import re
import threading
import time
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

from flask import (Blueprint, abort, current_app, g, jsonify,
                   redirect, render_template, request, url_for)

from app.cms_backend import ConflictError, FirebaseCMS

CATALOG = json.loads(Path(__file__).with_name("cms_catalog.json").read_text(encoding="utf-8"))
FIELDS = {page: {f["key"]: f for f in entry["fields"]} for page, entry in CATALOG.items()}
DEFAULTS = {key: field["default"] for fields in FIELDS.values() for key, field in fields.items()}
COOKIE = "adp_staff_session"
LOCK = threading.Lock()
MAX_BODY = 300_000
bp = Blueprint("cms", __name__, url_prefix="/admin")


def init_cms(app):
    app.config.update(
        CMS_ENABLED=os.getenv("CMS_ENABLED", "0") == "1",
        FIREBASE_SERVICE_ACCOUNT_JSON=os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", ""),
        FIREBASE_WEB_CONFIG=os.getenv("FIREBASE_WEB_CONFIG", ""),
        ADMIN_EMAILS=os.getenv("ADMIN_EMAILS", ""),
        EDITOR_EMAILS=os.getenv("EDITOR_EMAILS", ""),
    )
    app.register_blueprint(bp)

    @app.context_processor
    def cms_context():
        return {"cms_text": cms_text}


def backend():
    app = current_app._get_current_object()
    # Initialization is lazy: the existing site works without Firebase credentials.
    with LOCK:
        if "adp_cms_backend" not in app.extensions:
            app.extensions["adp_cms_backend"] = FirebaseCMS(app.config)
        return app.extensions["adp_cms_backend"]


def defaults(page):
    return {key: field["default"] for key, field in FIELDS[page].items()}


def validated_values(page, data):
    """Filter stored data to the fixed schema, retaining defaults for new fields."""
    result = defaults(page)
    for key, value in (data or {}).items():
        if key in FIELDS[page] and isinstance(value, str):
            if value.strip() and len(value) <= FIELDS[page][key]["max_length"]:
                result[key] = value
    return result


def cms_text(key):
    original = DEFAULTS.get(key, "")
    if not current_app.config["CMS_ENABLED"]:
        return original
    page = key.split(".", 1)[0]
    if page not in CATALOG:
        return original
    cache = g.setdefault("cms_public_values", {})
    if page not in cache:
        try:
            item = backend().get_page(page)
            cache[page] = validated_values(page, item.get("values"))
        except Exception:
            # Keep the public website available if the CMS is unavailable.
            current_app.logger.warning("CMS content unavailable for %s", page, exc_info=True)
            cache[page] = defaults(page)
    return cache[page].get(key, original)


def emails(name):
    return {x.strip().lower() for x in current_app.config.get(name, "").split(",") if x.strip()}


def role_for(email):
    if email in emails("ADMIN_EMAILS"):
        return "admin"
    if email in emails("EDITOR_EMAILS") or backend().is_editor(email):
        return "editor"
    return None


def confirmed_google_email(claims):
    email = claims.get("email", "")
    if (claims.get("email_verified") is not True
            or claims.get("firebase", {}).get("sign_in_provider") != "google.com"
            or not isinstance(email, str) or not email):
        return None
    return email.lower().strip()


def error(message, status):
    return jsonify(error=message), status


def api_request():
    return request.path.startswith("/admin/api/")


@bp.before_request
def protect_cms():
    if not current_app.config["CMS_ENABLED"]:
        abort(404)
    # Same-origin JSON requests only. Custom header and exact Origin check
    # prevent a cross-origin form or fetch from changing staff or site content.
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        try:
            origin = urlsplit(request.headers.get("Origin", ""))
        except ValueError:
            return error("Request origin could not be verified.", 403)
        # Render terminates TLS upstream. Compare the original Host, not the
        # internal WSGI scheme; require HTTPS except for literal local hosts.
        localhost = origin.hostname in {"localhost", "127.0.0.1", "::1"}
        allowed_scheme = origin.scheme == "https" or (
            origin.scheme == "http" and localhost
        )
        if (not allowed_scheme or origin.netloc.lower() != request.host.lower()
                or request.headers.get("X-ADP-CMS") != "1"
                or not request.is_json):
            return error("Request origin could not be verified.", 403)
        if request.content_length is None or request.content_length > MAX_BODY:
            return error("Request is too large.", 413)


@bp.after_request
def cms_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def require_staff(admin=False):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            cookie = request.cookies.get(COOKIE)
            if not cookie:
                if api_request():
                    return error("Please sign in again.", 401)
                return redirect(url_for("cms.login"))
            try:
                claims = backend().verify_session(cookie)
            except Exception:
                if api_request():
                    return error("Please sign in again.", 401)
                return redirect(url_for("cms.login"))
            email = confirmed_google_email(claims)
            if not email:
                abort(403)
            try:
                role = role_for(email)
            except Exception:
                return error("Staff access could not be verified. Please try again.", 503)
            if not role or (admin and role != "admin"):
                if api_request():
                    return error("Your account does not have permission.", 403)
                return render_template("cms/denied.html"), 403
            g.cms_email, g.cms_role = email, role
            return fn(*args, **kwargs)
        return wrapped
    return decorate


@bp.get("/login")
def login():
    try:
        web = json.loads(current_app.config["FIREBASE_WEB_CONFIG"])
        # Explicitly expose only the public Web SDK configuration, never the
        # private service-account JSON or a client-provided identity.
        config = {key: web[key] for key in ("apiKey", "authDomain", "projectId", "appId")}
    except (ValueError, KeyError, TypeError):
        return render_template("cms/unavailable.html"), 503
    return render_template("cms/login.html", firebase_config=config)


@bp.post("/api/session")
def session_login():
    data = request.get_json(silent=True)
    token = data.get("idToken") if isinstance(data, dict) else None
    if not isinstance(token, str) or not 0 < len(token) <= 16000:
        return error("Invalid sign-in request.", 400)
    try:
        claims = backend().verify_token(token)
    except Exception:
        return error("Google sign-in could not be verified.", 401)
    email = confirmed_google_email(claims)
    # A freshly authenticated Google account is required for session creation.
    auth_time = claims.get("auth_time")
    now = time.time()
    if (not email or not isinstance(auth_time, (int, float))
            or not now - 300 <= auth_time <= now + 60):
        return error("Please sign in again with your Google account.", 401)
    try:
        if not role_for(email):
            return error("This email is not approved. Ask your site administrator for access.", 403)
        cookie = backend().create_session(token)
    except Exception:
        current_app.logger.exception("CMS sign-in unavailable")
        return error("Sign-in is temporarily unavailable.", 503)
    response = jsonify(redirect=url_for("cms.dashboard"))
    response.set_cookie(COOKIE, cookie, max_age=8 * 3600, secure=True, httponly=True,
                        samesite="Lax", path="/admin")
    return response


@bp.post("/api/logout")
def logout():
    response = jsonify(redirect=url_for("cms.login"))
    response.delete_cookie(COOKIE, path="/admin", secure=True, httponly=True, samesite="Lax")
    return response


@bp.get("/")
@require_staff()
def dashboard():
    return render_template("cms/dashboard.html", pages=CATALOG)


@bp.get("/edit/<page>")
@require_staff()
def edit(page):
    if page not in CATALOG:
        abort(404)
    try:
        item = backend().get_page(page)
        state = {"version": item.get("version", 0), "values": validated_values(page, item.get("values"))}
    except Exception:
        current_app.logger.exception("CMS page could not be loaded")
        return render_template("cms/unavailable.html"), 503
    return render_template("cms/editor.html", page=page, entry=CATALOG[page],
                           pages=CATALOG, state=state, preview=url_for("site." + page))


def expected_version(data):
    version = data.get("version")
    return version if type(version) is int and version >= 0 else None


def revisions_result(page):
    rows = []
    for item in backend().history(page):
        timestamp = item.get("published_at")
        rows.append({"version": item["version"], "email": item.get("published_by", ""),
                     "note": item.get("note", ""), "date": timestamp.isoformat() if timestamp else ""})
    rows.append({"version": 0, "email": "", "note": "Original website text", "date": ""})
    return rows


@bp.post("/api/pages/<page>/publish")
@require_staff()
def publish(page):
    if page not in CATALOG:
        abort(404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or expected_version(data) is None:
        return error("Invalid page version.", 400)
    values = data.get("values")
    if not isinstance(values, dict) or set(values) != set(FIELDS[page]):
        return error("Only approved text fields may be edited.", 400)
    for key, value in values.items():
        if (not isinstance(value, str) or not value.strip() or len(value) > FIELDS[page][key]["max_length"]):
            return error("A text field is empty or too long.", 400)
    values = {key: value.strip() for key, value in values.items()}
    if len(json.dumps(values, ensure_ascii=False).encode("utf-8")) > 250_000:
        return error("Page text is too large.", 413)
    try:
        version = backend().publish(page, data["version"], values, g.cms_email, "Published text changes")
    except ConflictError as exc:
        return error(str(exc), 409)
    except Exception:
        current_app.logger.exception("CMS publication failed")
        return error("Changes were not published. Please try again.", 503)
    return jsonify(version=version, values=values)


@bp.get("/api/pages/<page>/history")
@require_staff()
def history(page):
    if page not in CATALOG:
        abort(404)
    try:
        return jsonify(revisions=revisions_result(page))
    except Exception:
        return error("Revision history is temporarily unavailable.", 503)


@bp.post("/api/pages/<page>/restore")
@require_staff()
def restore(page):
    if page not in CATALOG:
        abort(404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or expected_version(data) is None:
        return error("Invalid page version.", 400)
    target = data.get("restore_version")
    if type(target) is not int or target < 0 or target > data["version"]:
        return error("Invalid revision.", 400)
    try:
        item = backend().revision(page, target) if target else {"values": defaults(page)}
        if item is None:
            return error("Revision not found.", 404)
        values = validated_values(page, item["values"])
        version = backend().publish(page, data["version"], values, g.cms_email, f"Restored version {target}")
    except ConflictError as exc:
        return error(str(exc), 409)
    except Exception:
        current_app.logger.exception("CMS restore failed")
        return error("Revision was not restored. Please try again.", 503)
    return jsonify(version=version, values=values)


def normalized_email(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if len(value) > 254 or not re.fullmatch(r"[^\s@/]+@[^\s@/]+\.[^\s@/]+", value):
        return None
    return value


@bp.get("/staff")
@require_staff(admin=True)
def staff():
    try:
        entries = {email: {"email": email, "role": "editor", "source": "dashboard"}
                   for email in backend().list_editors()}
        for email in emails("EDITOR_EMAILS"):
            entries[email] = {"email": email, "role": "editor", "source": "Render"}
        for email in emails("ADMIN_EMAILS"):
            entries[email] = {"email": email, "role": "admin", "source": "Render"}
    except Exception:
        return render_template("cms/unavailable.html"), 503
    return render_template("cms/staff.html", entries=sorted(entries.values(), key=lambda x: (x["role"], x["email"])))


@bp.post("/api/staff/add")
@require_staff(admin=True)
def add_staff():
    data = request.get_json(silent=True)
    email = normalized_email(data.get("email")) if isinstance(data, dict) else None
    if not email:
        return error("Enter a valid Google account email.", 400)
    if email in emails("ADMIN_EMAILS") or email in emails("EDITOR_EMAILS"):
        return error("This email is already approved in Render.", 409)
    try:
        backend().add_editor(email, g.cms_email)
    except Exception:
        return error("Staff account could not be added. Please try again.", 503)
    return jsonify(ok=True)


@bp.post("/api/staff/remove")
@require_staff(admin=True)
def remove_staff():
    data = request.get_json(silent=True)
    email = normalized_email(data.get("email")) if isinstance(data, dict) else None
    if not email:
        return error("Invalid email.", 400)
    if email in emails("ADMIN_EMAILS") or email in emails("EDITOR_EMAILS"):
        return error("Remove this configured account in Render instead.", 409)
    try:
        backend().remove_editor(email)
    except Exception:
        return error("Staff account could not be removed. Please try again.", 503)
    return jsonify(ok=True)
