"""CMS acceptance tests using a fake Firebase backend and real Flask/Jinja routes."""
import copy
import time
from datetime import datetime, timezone

import pytest

from app import create_app
from app.cms import CATALOG, DEFAULTS, FIELDS, COOKIE, defaults
from app.cms_backend import ConflictError

HOST = "https://adp.example.org"
HEADERS = {"Origin": HOST, "X-ADP-CMS": "1"}


def claims(email, *, verified=True, provider="google.com"):
    return {"email": email, "email_verified": verified, "auth_time": time.time(),
            "firebase": {"sign_in_provider": provider}}


class FakeFirebase:
    def __init__(self):
        self.tokens = {}
        self.cookies = {}
        self.editors = set()
        self.pages = {}
        self.revisions = {}

    def verify_token(self, token):
        return self.tokens[token]

    def create_session(self, token):
        cookie = "verified-" + token
        self.cookies[cookie] = self.tokens[token]
        return cookie

    def verify_session(self, cookie):
        return self.cookies[cookie]

    def is_editor(self, email):
        return email in self.editors

    def list_editors(self):
        return sorted(self.editors)

    def add_editor(self, email, actor):
        self.editors.add(email)

    def remove_editor(self, email):
        self.editors.discard(email)

    def get_page(self, page):
        return copy.deepcopy(self.pages.get(page, {}))

    def publish(self, page, expected_version, values, actor, note):
        previous = self.pages.get(page, {}).get("version", 0)
        if previous != expected_version:
            raise ConflictError("This page was changed by another editor. Reload it first.")
        version = previous + 1
        row = {"version": version, "values": copy.deepcopy(values), "published_by": actor,
               "published_at": datetime.now(timezone.utc), "note": note}
        self.pages[page] = row
        self.revisions.setdefault(page, {})[version] = row
        return version

    def history(self, page):
        return sorted(self.revisions.get(page, {}).values(), key=lambda x: x["version"], reverse=True)

    def revision(self, page, version):
        return self.revisions.get(page, {}).get(version)


@pytest.fixture
def setup():
    app = create_app()
    app.config.update(TESTING=True, CMS_ENABLED=True, ADMIN_EMAILS="owner@example.org",
                      EDITOR_EMAILS="editor@example.org", FIREBASE_WEB_CONFIG='{"apiKey":"test","authDomain":"adp.firebaseapp.com","projectId":"test","appId":"test"}')
    fake = FakeFirebase()
    app.extensions["adp_cms_backend"] = fake
    fake.tokens.update({
        "owner": claims("OWNER@example.org"),
        "editor": claims("editor@example.org"),
        "outsider": claims("outsider@example.org"),
        "unverified": claims("editor@example.org", verified=False),
        "non-google": claims("editor@example.org", provider="password"),
    })
    return app, fake


def post(client, route, data, headers=HEADERS):
    return client.post(route, json=data, base_url=HOST, headers=headers)


def signin(client, token):
    return post(client, "/admin/api/session", {"idToken": token})


def get(client, route):
    return client.get(route, base_url=HOST)


def test_disabled_keeps_public_site_available():
    app = create_app()
    app.config.update(TESTING=True, CMS_ENABLED=False)
    with app.test_client() as client:
        assert get(client, "/admin/").status_code == 404
        assert get(client, "/admin/login").status_code == 404
        assert get(client, "/").status_code == 200
        assert b"A Different Path" in get(client, "/").data


def test_public_pages_have_registered_fields(setup):
    app, fake = setup
    with app.test_client() as client:
        for page, entry in CATALOG.items():
            path = "/" if page == "home" else "/" + page.replace("_", "-")
            response = get(client, path)
            assert response.status_code == 200, path
            for field in entry["fields"]:
                assert ('data-cms-key="' + field["key"] + '"').encode() in response.data


def test_authentication_and_secure_cookie(setup):
    app, fake = setup
    with app.test_client() as client:
        assert get(client, "/admin/").status_code == 302
        assert get(client, "/admin/login").status_code == 200
        assert signin(client, "made-up-token").status_code == 401
        assert signin(client, "outsider").status_code == 403
        assert signin(client, "unverified").status_code == 401
        assert signin(client, "non-google").status_code == 401
        response = signin(client, "owner")
        assert response.status_code == 200
        cookie = response.headers["Set-Cookie"]
        assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
        assert "Path=/admin" in cookie
        assert get(client, "/admin/").status_code == 200
        assert get(client, "/admin/staff").status_code == 200
        assert get(client, "/admin/edit/home").status_code == 200
        assert post(client, "/admin/api/logout", {}).status_code == 200
        assert get(client, "/admin/").status_code == 302


def test_mutations_require_authenticated_staff_and_same_origin(setup):
    app, fake = setup
    with app.test_client() as client:
        payload = {"version": 0, "values": defaults("home")}
        assert post(client, "/admin/api/pages/home/publish", payload).status_code == 401
        assert signin(client, "owner").status_code == 200
        assert post(client, "/admin/api/pages/home/publish", payload, {}).status_code == 403
        assert post(client, "/admin/api/pages/home/publish", payload, {"Origin":"https://attacker.example", "X-ADP-CMS":"1"}).status_code == 403
        assert post(client, "/admin/api/pages/home/publish", payload, {"Origin": HOST}).status_code == 403
        assert fake.pages == {}


def test_editors_cannot_manage_staff(setup):
    app, fake = setup
    with app.test_client() as client:
        assert signin(client, "editor").status_code == 200
        assert get(client, "/admin/staff").status_code == 403
        assert post(client, "/admin/api/staff/add", {"email":"new@example.org"}).status_code == 403


def test_admin_can_add_and_revoke_editors_immediately(setup):
    app, fake = setup
    admin = app.test_client()
    other = app.test_client()
    assert signin(admin, "owner").status_code == 200
    assert post(admin, "/admin/api/staff/add", {"email":" New@example.org "}).status_code == 200
    assert get(admin, "/admin/staff").status_code == 200
    fake.tokens["new"] = claims("new@example.org")
    assert signin(other, "new").status_code == 200
    assert get(other, "/admin/").status_code == 200
    assert post(admin, "/admin/api/staff/remove", {"email":"new@example.org"}).status_code == 200
    assert get(other, "/admin/").status_code == 403
    assert post(other, "/admin/api/pages/home/publish", {"version":0,"values":defaults("home")}).status_code == 403
    assert post(admin, "/admin/api/staff/remove", {"email":"owner@example.org"}).status_code == 409


def test_publish_validate_escape_history_restore_and_conflict(setup):
    app, fake = setup
    key = CATALOG["home"]["fields"][0]["key"]
    with app.test_client() as client:
        assert signin(client, "editor").status_code == 200
        values = defaults("home")
        values[key] = '<script>alert("test")</script>'
        invalid = dict(values, arbitrary_key="not in schema")
        assert post(client, "/admin/api/pages/home/publish", {"version":0,"values":invalid}).status_code == 400
        too_long = dict(values)
        too_long[key] = "x" * 5000
        assert post(client, "/admin/api/pages/home/publish", {"version":0,"values":too_long}).status_code == 400
        empty = dict(values)
        empty[key] = " "
        assert post(client, "/admin/api/pages/home/publish", {"version":0,"values":empty}).status_code == 400
        success = post(client, "/admin/api/pages/home/publish", {"version":0,"values":values})
        assert success.status_code == 200 and success.json["version"] == 1
        page = get(client, "/").data.decode()
        assert "&lt;script&gt;" in page
        assert '<script>alert("test")</script>' not in page
        assert post(client, "/admin/api/pages/home/publish", {"version":0,"values":values}).status_code == 409
        history = get(client, "/admin/api/pages/home/history")
        assert [row["version"] for row in history.json["revisions"]] == [1, 0]
        restored = post(client, "/admin/api/pages/home/restore", {"version":1,"restore_version":0})
        assert restored.json["version"] == 2
        assert restored.json["values"][key] == DEFAULTS[key]
        assert "&lt;script&gt;" not in get(client, "/").data.decode()


def test_editor_authorization_fails_closed_when_database_is_unavailable(setup):
    app, fake = setup
    fake.tokens["managed"] = claims("managed@example.org")
    fake.editors.add("managed@example.org")
    with app.test_client() as client:
        assert signin(client, "managed").status_code == 200
        def unavailable(email):
            raise RuntimeError("offline")
        fake.is_editor = unavailable
        assert post(client, "/admin/api/pages/home/publish", {"version":0,"values":defaults("home")}).status_code == 503
        assert fake.pages == {}


def test_public_defaults_when_database_unavailable(setup):
    app, fake = setup
    def offline(page):
        raise RuntimeError("offline")
    fake.get_page = offline
    with app.test_client() as client:
        response = get(client, "/who-we-are")
        assert response.status_code == 200 and b"community-based nonprofit" in response.data
