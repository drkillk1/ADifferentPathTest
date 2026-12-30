# A Different Path — staff website editor

The existing Flask website now has an optional visual text editor at **/admin/**. It is off by default. The public site works with its original text until a dedicated Firebase project is configured and the CMS is enabled. AWS contact-message and SES code is unchanged.

## What staff can do

- Sign in using an approved Google account (no GitHub, Render, or Firebase console access needed).
- Pick a page and click highlighted text in a live preview, or select a text field from the list.
- Review unpublished text, publish when ready, and restore a previous published version.
- Edit only approved headings, descriptions, FAQ questions/answers, staff names/roles/biographies, and other selected content. Navigation, links, images, CSS, forms, and HTML are not editable.
- Editors can publish directly; administrators can also manage staff. There is no separate approval queue. The preview is an unsaved local draft, not a persisted draft; leave the editor open until you publish.

The original text is kept in a checked-in catalog, with the current published content and revision snapshots stored in Firestore. A password/Google identity alone is not authorization: the Flask backend verifies Google identity, verified email, and the current email allowlist on every protected request. Removing a dashboard-managed email revokes its access on the next protected request.

## 1. Create a dedicated Firebase project

1. Go to [Firebase Console](https://console.firebase.google.com/), create a new project, and leave it on the free Spark plan if the available quotas meet your needs. Use a dedicated project for public-site content, not a database with client/health/contact messages.
2. Open **Build → Authentication → Get started → Sign-in method**, and enable **Google**. Select the project support email and save.
3. Open **Authentication → Settings → Authorized domains**. Add your exact Render hostname (for example, `adifferentpathtest.onrender.com`, without `https://` or a path). Add the staging hostname and any custom domain people will actually use to sign in. Do not add unrestricted or unrelated domains.
4. Open **Build → Firestore Database**, create the default database in a suitable region, and select production/locked mode. In **Rules**, publish the rules from [firestore.rules](firestore.rules). They deny all direct browser reads and writes: this editor uses the Firebase Admin SDK from Flask. Only use these rules in the dedicated CMS database.
5. Open **Project settings → General → Your apps**, register a Web app, and copy its Firebase web config. It should contain `apiKey`, `authDomain`, `projectId`, `appId` (additional public Firebase config keys may be present).
6. Open **Project settings → Service accounts**, generate a new private key for the Firebase Admin SDK. Keep the JSON file private and do not commit it to GitHub, send it by email, or paste it into chat. Configure it directly in Render as a secret environment variable.

Official references: [Google sign-in](https://firebase.google.com/docs/auth/web/google-signin), [Firebase Admin setup](https://firebase.google.com/docs/admin/setup), [Firestore security rules](https://firebase.google.com/docs/firestore/security/get-started).

## 2. Configure Render

In the Render dashboard, select your Flask web service and open **Environment**. Add these values, replacing examples with your own. Do not change/remove the existing contact form environment variables.

| Key | Value |
| --- | --- |
| `CMS_ENABLED` | `1` (only when the following settings are ready) |
| `ADMIN_EMAILS` | Your exact Google account email. For multiple administrators, separate addresses with commas. |
| `EDITOR_EMAILS` | Optional comma-separated initial approved editor emails. Prefer leaving blank and adding editors in the dashboard, so access can be revoked there without redeploying. |
| `FIREBASE_WEB_CONFIG` | The Firebase web configuration as valid JSON, with quoted keys and string values. |
| `FIREBASE_SERVICE_ACCOUNT_JSON` | The full contents of the private service-account JSON file from the same Firebase project. This is a secret. |

For example, the **public** web config value would have this shape (use your own real values):

```json
{"apiKey":"YOUR_PUBLIC_WEB_API_KEY","authDomain":"YOUR_PROJECT.firebaseapp.com","projectId":"YOUR_PROJECT","appId":"YOUR_WEB_APP_ID"}
```

The service account `project_id` must match the web config `projectId`. Never include the service account JSON in the public web config. Keep your existing `SECRET_KEY` secure. Review the committed historical `.env` file separately: it is still tracked in the source repository, and any previously exposed credentials must be rotated.

Use Render **Save, rebuild, and deploy** so the new dependency in `requirements.txt` is installed. Python 3.10+ is recommended; local testing used Python 3.12. The standard Flask/Gunicorn start configuration is unchanged. [Render environment variable instructions](https://render.com/docs/configure-environment-variables).

## 3. Test before going live

Deploy this branch to a separate Render test service or preview before merging it into the production-connected branch. Use a separate Firebase project or only test content if production already uses a CMS database.

1. Open the public homepage and verify the current text is intact.
2. Open `https://YOUR_RENDER_HOST/admin/`.
3. Sign in with an administrator's approved Google account.
4. Open **Manage staff**, enter a staff member's exact Google email, and choose **Add editor**.
5. In another browser or private window, verify an unapproved email cannot access or edit the site.
6. Sign in with an approved editor, open Home, select a heading, change it, and check the live preview. Confirm the public page has not changed yet.
7. Publish; refresh the public page. Open **History**, restore the original version, and verify it is restored on the public page.
8. Remove the editor and check that the existing session can no longer access or publish changes. Accounts configured in Render must instead be removed from that environment variable and redeployed.
9. Verify the existing contact form and all external links still behave as before, without sending a real client's information.

## How publishing works

A field has a stable key in `app/cms_catalog.json` and the corresponding Jinja template. Keep keys stable when modifying templates. Public routes read a single CMS page document and safely escape plain text. When enabled, a failed database read falls back to the original built-in page text, and a failed permission check blocks editing. Published changes are persisted in Firestore; no changes are stored on Render's ephemeral disk. An atomic transaction increments the page version and saves a revision, and rejects a stale version from a concurrent editor.

Collections: `adp_cms_pages` (page documents with revision subcollections) and `adp_cms_staff` (dashboard-approved editors). Firestore may incur usage limits or require a paid plan for higher usage; monitor quotas and keep independent exports of important content. The regular website reads the CMS for page loads when enabled, so visitor traffic uses the free read quota. The CMS does not store or migrate confidential contact messages.

To disable the editor and return to the built-in text, set `CMS_ENABLED=0` and redeploy. Existing Firebase data is retained, not deleted.

## Local checks

```sh
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

The tests use a fake Firebase backend to exercise real Flask/Jinja request handlers and verify authorization, revocation, same-origin checks, publication, escaping, conflicts, restore, and fallback behavior. Production Google authentication and actual Firestore connectivity must be checked with your configured Firebase project. The test suite never contacts AWS or Firebase. Desktop browser smoke tests with the fake backend also exercised the visual preview, publish/restore, staff management, and checked the mobile layout for horizontal overflow.
