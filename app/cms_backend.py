"""Server-only Firebase storage and identity adapter for the site editor."""
import hashlib
import json
from datetime import timedelta


class ConflictError(Exception):
    """Another editor has published since this page was opened."""


class FirebaseCMS:
    def __init__(self, config):
        import firebase_admin
        from firebase_admin import auth, credentials, firestore

        secret = json.loads(config["FIREBASE_SERVICE_ACCOUNT_JSON"])
        web = json.loads(config["FIREBASE_WEB_CONFIG"])
        project = secret.get("project_id")
        if not project or project != web.get("projectId"):
            raise ValueError("Firebase web and service account projects must match.")
        self.app = firebase_admin.initialize_app(
            credentials.Certificate(secret), {"projectId": project},
            name="adp-cms-" + project,
        )
        self.auth = auth
        self.firestore = firestore
        self.db = firestore.client(app=self.app)

    def verify_token(self, token):
        return self.auth.verify_id_token(token, app=self.app, check_revoked=True)

    def create_session(self, token):
        return self.auth.create_session_cookie(
            token, expires_in=timedelta(hours=8), app=self.app
        )

    def verify_session(self, cookie):
        return self.auth.verify_session_cookie(cookie, app=self.app, check_revoked=True)

    def _staff_ref(self, email):
        return self.db.collection("adp_cms_staff").document(
            hashlib.sha256(email.encode("utf-8")).hexdigest()
        )

    def is_editor(self, email):
        data = self._staff_ref(email).get(timeout=5).to_dict() or {}
        return data.get("active") is True and data.get("email") == email

    def list_editors(self):
        return sorted(
            x.to_dict()["email"]
            for x in self.db.collection("adp_cms_staff").stream(timeout=10)
            if x.to_dict().get("active") is True and isinstance(x.to_dict().get("email"), str)
        )

    def add_editor(self, email, actor):
        self._staff_ref(email).set({
            "email": email, "active": True, "added_by": actor,
            "updated_at": self.firestore.SERVER_TIMESTAMP,
        })

    def remove_editor(self, email):
        self._staff_ref(email).delete()

    def _page_ref(self, page):
        return self.db.collection("adp_cms_pages").document(page)

    def get_page(self, page):
        return self._page_ref(page).get(timeout=5, retry=None).to_dict() or {}

    def publish(self, page, expected_version, values, actor, note):
        ref = self._page_ref(page)
        firestore = self.firestore

        @firestore.transactional
        def save(transaction):
            old = ref.get(transaction=transaction, timeout=5).to_dict() or {}
            previous = old.get("version", 0)
            if previous != expected_version:
                raise ConflictError("This page was changed by another editor. Reload it first.")
            version = previous + 1
            data = {
                "version": version, "values": values,
                "published_by": actor, "note": note,
                "published_at": firestore.SERVER_TIMESTAMP,
            }
            transaction.set(ref, data)
            transaction.set(ref.collection("revisions").document(str(version)), data)
            return version

        return save(self.db.transaction())

    def history(self, page):
        query = (self._page_ref(page).collection("revisions")
                 .order_by("version", direction=self.firestore.Query.DESCENDING).limit(25))
        return [snapshot.to_dict() for snapshot in query.stream(timeout=10)]

    def revision(self, page, version):
        return (self._page_ref(page).collection("revisions").document(str(version))
                .get(timeout=5).to_dict())
