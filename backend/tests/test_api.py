from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from urllib.parse import parse_qs, urlsplit
from sqlalchemy import select

from social_app import auth
from social_app.api import AppDeps, Jobs, create_app
from social_app.db import utcnow
from social_app.drafting import DraftRejected
from social_app.models import AuditEntry, InboxItem, Media, Post, Setting
from social_app.review import auto_approve

OWNER = "owner@example.com"
INSTRUCTOR = "instructor@example.com"
STRANGER = "stranger@example.com"
SECRET_KEY = "k" * 40
IMAGE_SECRET = b"i" * 32
NOW = utcnow()


OWNER_PASSWORD = "owner-password-123"
INSTRUCTOR_PASSWORD = "instructor-password-456"


SESSION_SECRET = "s" * 40
ROLE_OF = {OWNER: "owner", INSTRUCTOR: "instructor"}


def basic(email, password=None):
    """A signed-in session for the account, as the login route would set it. The password is not checked here;
    the login tests check it."""
    token = auth.SessionCodec(SESSION_SECRET).issue(auth.User(email, ROLE_OF.get(email, "user")), NOW)
    return {"Cookie": f"{auth.SESSION_COOKIE}={token}", auth.CLIENT_HEADER: "1"}


class DriveStub:
    def download(self, file_id):
        raise AssertionError("not used in these tests")

    def list_files(self, folder_id):
        return []


def make_client(session_factory, *, draft_result=None, draft_error=None):
    calls = []

    def draft(year, month):
        calls.append((year, month))
        if draft_error is not None:
            raise draft_error
        return draft_result or SimpleNamespace(batch=f"{year:04d}-{month:02d}", created=2, flagged=1,
                                               already_drafted=False)

    deps = AppDeps(
        session_factory=session_factory,
        accounts=auth.Accounts(OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR,
                               auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET),
        drive=DriveStub(),
        image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=draft, publish=lambda: {"published": 0}, comments=lambda: {"new": 0}),
        clock=lambda: NOW,
    )
    client = TestClient(create_app(deps), base_url="https://testserver")
    client.calls = calls
    return client


@pytest.fixture
def owner_client(session_factory):
    client = make_client(session_factory)
    client.headers.update(basic(OWNER, OWNER_PASSWORD))
    return client


@pytest.fixture
def instructor_client(session_factory):
    client = make_client(session_factory)
    client.headers.update(basic(INSTRUCTOR, INSTRUCTOR_PASSWORD))
    return client


def add_post(session, **kwargs):
    defaults = dict(status="draft", platforms=["instagram"], caption="Calm flow this Wednesday.", hashtags=["yoga"],
                    media_ids=[1], source_refs={"batch": "2026-12"}, scheduled_at=NOW + timedelta(days=3))
    defaults.update(kwargs)
    post = Post(**defaults)
    session.add(post)
    session.commit()
    return post


def add_media(session, media_id=1, **kwargs):
    if session.get(Media, media_id) is None:
        defaults = dict(drive_file_id=f"f{media_id}", sha256=f"{media_id:064d}", width=800, height=600,
                        score=8.0, people_present=False, has_release=False)
        defaults.update(kwargs)
        session.add(Media(id=media_id, **defaults))
        session.commit()


# ---- sign-in (login form and session cookie) ----------------------------------------------------------

def login(client, email, password):
    return client.post("/api/login", json={"email": email, "password": password}, headers={auth.CLIENT_HEADER: "1"})


def test_the_owner_signs_in_and_gets_a_secure_http_only_strict_cookie(session_factory):
    client = make_client(session_factory)
    response = login(client, OWNER, OWNER_PASSWORD)
    assert response.status_code == 200 and response.json()["role"] == "owner"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert client.get("/api/me").status_code == 200


def test_the_instructor_signs_in_with_the_instructor_role(session_factory):
    client = make_client(session_factory)
    assert login(client, INSTRUCTOR, INSTRUCTOR_PASSWORD).json()["role"] == "instructor"


def test_a_wrong_password_is_refused_and_signs_nobody_in(session_factory):
    client = make_client(session_factory)
    assert login(client, OWNER, "guess-guess-guess").status_code == 401
    assert client.get("/api/me").status_code == 401


def test_the_password_for_one_account_does_not_open_the_other(session_factory):
    client = make_client(session_factory)
    assert login(client, INSTRUCTOR, OWNER_PASSWORD).status_code == 401


def test_an_account_that_is_not_one_of_the_two_is_refused(session_factory):
    client = make_client(session_factory)
    assert login(client, STRANGER, OWNER_PASSWORD).status_code == 401


def test_logout_clears_the_cookie_and_the_session_stops_working(session_factory):
    client = make_client(session_factory)
    login(client, OWNER, OWNER_PASSWORD)
    response = client.post("/api/logout", headers={auth.CLIENT_HEADER: "1"})
    assert response.status_code == 200
    assert "session=\"\"" in response.headers["set-cookie"] or "Max-Age=0" in response.headers["set-cookie"]
    client.cookies.clear()
    assert client.get("/api/me").status_code == 401


def test_a_session_expires_after_twelve_hours(monkeypatch):
    codec = auth.SessionCodec(SESSION_SECRET)
    token = codec.issue(auth.User(OWNER, "owner"), NOW)
    assert codec.read(token) is not None
    monkeypatch.setattr(auth, "SESSION_LIFETIME_SECONDS", -1)
    assert codec.read(token) is None


def test_a_tampered_session_is_refused():
    codec = auth.SessionCodec(SESSION_SECRET)
    token = codec.issue(auth.User(OWNER, "owner"), NOW)
    assert codec.read(token[:-2] + "xx") is None


def test_every_api_route_requires_a_session(session_factory):
    client = make_client(session_factory)
    for path in ["/api/me", "/api/posts?month=2026-12", "/api/inbox", "/api/settings", "/api/media"]:
        assert client.get(path).status_code == 401, path


def test_a_state_changing_request_without_the_client_header_is_refused(session_factory, session):
    client = make_client(session_factory)
    client.headers.update(basic(OWNER))
    client.headers.pop(auth.CLIENT_HEADER, None)
    post = add_post(session)
    assert client.post(f"/api/posts/{post.id}/approve").status_code == 403
    assert session.get(Post, post.id).status == "draft"


def test_the_password_hash_checks_and_is_not_the_password(tmp_path):
    stored = auth.hash_password("correct horse battery")
    assert "correct horse" not in stored
    assert auth.verify_password("correct horse battery", stored)
    assert not auth.verify_password("correct horse battery!", stored)
    assert not auth.verify_password("x", "not-a-hash")


# ---- roles -----------------------------------------------------------------------------------------------------

def test_health_and_audit_are_owner_only(instructor_client, owner_client):
    assert instructor_client.get("/api/health").status_code == 403
    assert instructor_client.get("/api/audit.csv").status_code == 403
    assert owner_client.get("/api/health").status_code == 200
    assert owner_client.get("/api/audit.csv").status_code == 200


def test_the_instructor_cannot_change_the_auto_approve_delay(instructor_client):
    response = instructor_client.put("/api/settings", json={"auto_approve_days": 1})
    assert response.status_code == 403


def test_the_instructor_can_pause_posting(instructor_client):
    assert instructor_client.put("/api/settings", json={"posting_paused": True}).status_code == 200
    assert instructor_client.get("/api/me").json()["posting_paused"] is True


def test_only_the_owner_can_trigger_publishing(instructor_client, owner_client):
    assert instructor_client.post("/api/jobs/publish").status_code == 403
    assert owner_client.post("/api/jobs/publish").status_code == 200


# ---- review ----------------------------------------------------------------------------------------------------

def test_posts_are_listed_for_the_month(session, owner_client):
    add_post(session)
    add_post(session, source_refs={"batch": "2027-01"})
    rows = owner_client.get("/api/posts", params={"month": "2026-12"}).json()
    assert len(rows) == 1 and rows[0]["status"] == "draft"


def test_approving_a_post_moves_it_to_approved(session, owner_client):
    post = add_post(session)
    response = owner_client.post(f"/api/posts/{post.id}/approve")
    assert response.status_code == 200 and response.json()["status"] == "approved"


def test_a_held_post_cannot_be_approved_until_resolved(session, owner_client):
    post = add_post(session, status="needs_human", flag_reason="health language")
    response = owner_client.post(f"/api/posts/{post.id}/approve")
    assert response.status_code == 409


def test_approve_all_for_a_month_leaves_held_posts_alone(session, owner_client):
    add_post(session)
    add_post(session)
    held = add_post(session, status="needs_human", flag_reason="x")
    assert owner_client.post("/api/posts/approve-month", json={"month": "2026-12"}).json()["approved"] == 2
    session.refresh(held)
    assert held.status == "needs_human"


def test_editing_an_approved_caption_returns_it_to_draft(session, owner_client):
    post = add_post(session, status="approved")
    response = owner_client.patch(f"/api/posts/{post.id}", json={"caption": "A new calm caption.", "hashtags": []})
    assert response.json()["status"] == "draft"


def test_an_edit_that_breaks_a_safety_rule_holds_the_post(session, owner_client):
    post = add_post(session, status="approved")
    response = owner_client.patch(f"/api/posts/{post.id}", json={"caption": "This will heal you.", "hashtags": []})
    assert response.json()["status"] == "needs_human"
    assert "health" in response.json()["flag_reason"]


def test_an_edit_that_adds_an_unsupported_time_holds_the_post(session, owner_client):
    from social_app.models import ClassRecord
    session.add(ClassRecord(date="2026-12-02", time="18:00", theme=None, poses=[], source_doc_id="d"))
    session.commit()
    post = add_post(session, source_refs={"batch": "2026-12", "class_date": "2026-12-02"})
    response = owner_client.patch(f"/api/posts/{post.id}", json={"caption": "Join at 8pm.", "hashtags": []})
    assert response.json()["status"] == "needs_human"


def test_a_skipped_post_stays_skipped(session, owner_client):
    post = add_post(session)
    owner_client.post(f"/api/posts/{post.id}/skip")
    assert owner_client.post(f"/api/posts/{post.id}/approve").status_code == 409


def test_a_photo_must_be_scored_before_it_can_be_swapped_in(session, owner_client):
    post = add_post(session)
    add_media(session, 2, score=None)
    assert owner_client.put(f"/api/posts/{post.id}/media", json={"media_ids": [2]}).status_code == 409


def test_swapping_a_photo_returns_an_approved_post_to_draft(session, owner_client):
    post = add_post(session, status="approved")
    add_media(session, 2)
    response = owner_client.put(f"/api/posts/{post.id}/media", json={"media_ids": [2]})
    assert response.json()["status"] == "draft" and response.json()["media_ids"] == [2]


def test_the_instructor_marks_a_photo_released(session, instructor_client):
    add_media(session, 3, people_present=True, has_release=False)
    response = instructor_client.post("/api/media/3/release", json={"released": True})
    assert response.json()["has_release"] is True


def test_the_review_actions_are_audited_with_the_actor(session, owner_client):
    post = add_post(session)
    owner_client.post(f"/api/posts/{post.id}/approve")
    entry = session.scalars(select(AuditEntry).where(AuditEntry.action == "approve")).one()
    assert entry.actor == "owner"


# ---- inbox, settings, health, jobs ------------------------------------------------------------------------

def test_inbox_items_can_be_resolved(session, owner_client):
    session.add(InboxItem(kind="comment", source_ref="comment:1", detail="a question for you"))
    session.commit()
    items = owner_client.get("/api/inbox").json()
    assert len(items) == 1
    owner_client.post(f"/api/inbox/{items[0]['id']}/resolve")
    assert owner_client.get("/api/inbox").json() == []


def test_settings_round_trip(owner_client):
    owner_client.put("/api/settings", json={"voice_guide": "Warm and calm.", "auto_approve_days": 3})
    body = owner_client.get("/api/settings").json()
    assert body["voice_guide"] == "Warm and calm." and body["auto_approve_days"] == 3


def test_publishing_is_refused_while_paused(owner_client):
    owner_client.put("/api/settings", json={"posting_paused": True})
    response = owner_client.post("/api/jobs/publish")
    assert response.status_code == 409


def test_a_manual_draft_runs_for_the_requested_month(session_factory):
    client = make_client(session_factory)
    client.headers.update(basic(OWNER, OWNER_PASSWORD))
    response = client.post("/api/jobs/draft", json={"year": 2027, "month": 1})
    assert response.json()["batch"] == "2027-01"
    assert client.calls == [(2027, 1)]


def test_a_refused_draft_is_reported_not_hidden(session_factory):
    client = make_client(session_factory, draft_error=DraftRejected("post 1: scheduled outside 2026-12"))
    client.headers.update(basic(OWNER, OWNER_PASSWORD))
    response = client.post("/api/jobs/draft", json={"year": 2026, "month": 12})
    assert response.status_code == 409 and "outside" in response.json()["detail"]


def test_health_reports_pause_inbox_and_errors(session, owner_client):
    owner_client.put("/api/settings", json={"posting_paused": True})
    session.add(InboxItem(kind="owner_alert", source_ref="meta_token", detail="expiring"))
    session.add(AuditEntry(actor="system", action="publish_failed", target="post:1", detail_json={}))
    session.commit()
    body = owner_client.get("/api/health").json()
    assert body["posting_paused"] is True
    assert body["open_inbox_items"] == 1
    assert body["errors_last_24h"] == 1


def test_the_audit_export_is_csv_with_a_header(session, owner_client):
    response = owner_client.get("/api/audit.csv")
    assert response.headers["content-type"].startswith("text/csv")
    assert response.text.splitlines()[0] == "id,created_at,actor,action,target,detail"


# ---- auto-approval ---------------------------------------------------------------------------------------------

def test_an_unacted_draft_is_auto_approved_after_seven_days(session):
    old = add_post(session)
    old.updated_at = NOW - timedelta(days=8)
    session.commit()
    recent = add_post(session)
    recent.updated_at = NOW - timedelta(days=2)
    session.commit()
    assert auto_approve(session, NOW) == 1
    session.refresh(old), session.refresh(recent)
    assert (old.status, recent.status) == ("approved", "draft")


def test_a_held_post_is_never_auto_approved(session):
    held = add_post(session, status="needs_human", flag_reason="x")
    held.updated_at = NOW - timedelta(days=30)
    session.commit()
    auto_approve(session, NOW)
    session.refresh(held)
    assert held.status == "needs_human"


def test_the_auto_approve_delay_is_configurable(session):
    session.add(Setting(key="auto_approve_days", value_json=2))
    post = add_post(session)
    post.updated_at = NOW - timedelta(days=3)
    session.commit()
    assert auto_approve(session, NOW) == 1


def test_the_built_frontend_is_served_and_the_api_is_not_shadowed(session_factory, tmp_path):
    from social_app.api import create_app

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>app</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    deps = AppDeps(session_factory=session_factory,
                   accounts=auth.Accounts(OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR,
                                          auth.hash_password(INSTRUCTOR_PASSWORD)),
                   codec=auth.SessionCodec(SESSION_SECRET),
                   drive=DriveStub(),
                   image_url_secret=IMAGE_SECRET, jobs=Jobs(draft=None, publish=None, comments=None),
                   clock=lambda: NOW, frontend_dir=dist)
    served = TestClient(create_app(deps), base_url="https://testserver")
    assert served.get("/").status_code == 200
    served.headers.update(basic(OWNER))
    assert "<title>app</title>" in served.get("/").text
    assert "<title>app</title>" in served.get("/review/some-page").text
    assert served.get("/assets/app.js").text == "console.log(1)"
    anonymous = TestClient(create_app(deps), base_url="https://testserver")
    assert anonymous.get("/api/me").status_code == 401
    assert served.get("/api/unknown").status_code == 404
    media = served.get("/media/1/9x16")
    assert media.status_code != 200 and "<title>app</title>" not in media.text


def test_the_install_files_are_served_as_files_and_nothing_else_leaks(session_factory, tmp_path):
    from social_app.api import create_app

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "icons").mkdir()
    (dist / "index.html").write_text("<!doctype html><title>app</title>")
    (dist / "manifest.webmanifest").write_text('{"name": "Studio posts"}')
    (dist / "sw.js").write_text("self.addEventListener('fetch', () => {})")
    (dist / "icons" / "icon-192.png").write_bytes(b"\x89PNG-test")
    (dist / "secret.txt").write_text("not for the public")
    deps = AppDeps(session_factory=session_factory,
                   accounts=auth.Accounts(OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR,
                                          auth.hash_password(INSTRUCTOR_PASSWORD)),
                   codec=auth.SessionCodec(SESSION_SECRET),
                   drive=DriveStub(),
                   image_url_secret=IMAGE_SECRET, jobs=Jobs(draft=None, publish=None, comments=None),
                   clock=lambda: NOW, frontend_dir=dist)
    client = TestClient(create_app(deps), base_url="https://testserver")

    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert manifest.json()["name"] == "Studio posts"

    worker = client.get("/sw.js")
    assert worker.status_code == 200
    assert worker.headers["cache-control"] == "no-cache"
    assert "fetch" in worker.text

    icon = client.get("/icons/icon-192.png")
    assert icon.status_code == 200 and icon.content == b"\x89PNG-test"

    # Anything else, including a traversal attempt, still gets the app shell, never the file.
    assert "not for the public" not in client.get("/secret.txt").text
    assert "<title>app</title>" in client.get("/secret.txt").text
    assert "not for the public" not in client.get("/icons/../secret.txt").text


def test_the_class_set_search_returns_ranked_sets_with_reasons_to_both_roles(session_factory):
    from social_app.class_sets import SearchHit

    calls = []

    def fake_search(session, intention, n):
        calls.append((intention, n))
        return [SearchHit(class_set_id=3, drive_file_id="abc", title="Evening unwind", reason="quieting")]

    client = make_client(session_factory)
    client.app.state  # the app is built by make_client; search is set through deps below
    from social_app.api import AppDeps as _AppDeps  # noqa: F401
    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)), codec=auth.SessionCodec(SESSION_SECRET),
        drive=DriveStub(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None), search=fake_search, clock=lambda: NOW)
    from social_app.api import create_app
    searching = TestClient(create_app(deps), base_url="https://testserver")
    searching.headers.update(basic(INSTRUCTOR, INSTRUCTOR_PASSWORD))
    response = searching.post("/api/class-sets/search", json={"intention": "quieting, not sleepy", "n": 3})
    assert response.status_code == 200
    assert response.json()[0]["title"] == "Evening unwind"
    assert response.json()[0]["link"] == "/api/class-sets/3/file"
    assert calls == [("quieting, not sleepy", 3)]


def test_an_empty_search_is_refused_and_an_unconfigured_one_says_so(session_factory):
    from social_app.api import create_app
    from social_app.class_sets import search as real_search
    from tests.fakes import make_claude

    claude, _ = make_claude(session_factory, [])
    configured = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)), codec=auth.SessionCodec(SESSION_SECRET),
        drive=DriveStub(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None),
        search=lambda session, intention, n: real_search(session, claude, intention, n), clock=lambda: NOW)
    client = TestClient(create_app(configured), base_url="https://testserver")
    client.headers.update(basic(OWNER, OWNER_PASSWORD))
    assert client.post("/api/class-sets/search", json={"intention": "   "}).status_code == 400
    assert client.post("/api/class-sets/search", json={"intention": "steady", "n": 500}).status_code == 422

    unconfigured = make_client(session_factory)
    unconfigured.headers.update(basic(OWNER, OWNER_PASSWORD))
    assert unconfigured.post("/api/class-sets/search", json={"intention": "steady"}).status_code == 503


def test_a_class_set_is_served_to_a_signed_in_user_and_only_then(session, session_factory):
    from social_app.models import ClassSet

    class FileDrive(DriveStub):
        def describe(self, file_id):
            return {"name": "Flow.pdf", "mimeType": "application/pdf"}

        def download(self, file_id):
            return b"%PDF-1.4 scan bytes"

    session.add(ClassSet(drive_file_id="abc", title="Flow", content_hash="h", summary="s", themes=[], poses=[],
                         intentions=[]))
    session.commit()
    set_id = session.query(ClassSet).one().id
    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)), codec=auth.SessionCodec(SESSION_SECRET),
        drive=FileDrive(), image_url_secret=IMAGE_SECRET, jobs=Jobs(draft=None, publish=None, comments=None),
        clock=lambda: NOW)
    from social_app.api import create_app
    client = TestClient(create_app(deps), base_url="https://testserver")
    assert client.get(f"/api/class-sets/{set_id}/file").status_code == 401
    client.headers.update(basic(INSTRUCTOR, INSTRUCTOR_PASSWORD))
    response = client.get(f"/api/class-sets/{set_id}/file")
    assert response.status_code == 200 and response.content == b"%PDF-1.4 scan bytes"
    assert response.headers["content-type"] == "application/pdf"
    assert client.get("/api/class-sets/999/file").status_code == 404
    assert session.query(AuditEntry).filter(AuditEntry.action == "view_class_set").count() == 1


def test_instagram_status_is_readable_by_both_roles(session, instructor_client, owner_client):
    assert instructor_client.get("/api/instagram/status").json()["connected"] is False
    session.add(Setting(key="ig_user_id", value_json="17841"))
    session.commit()
    assert owner_client.get("/api/instagram/status").json()["connected"] is True


def test_a_photo_thumbnail_is_the_instagram_crop_and_needs_a_session(session, session_factory):
    import io as _io

    from PIL import Image as _Image

    class PhotoDrive(DriveStub):
        def download(self, file_id):
            buffer = _io.BytesIO()
            _Image.new("RGB", (1200, 900), (200, 120, 90)).save(buffer, format="JPEG")
            return buffer.getvalue()

    add_media(session, 5)
    from social_app.api import create_app
    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET), drive=PhotoDrive(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None), clock=lambda: NOW)
    client = TestClient(create_app(deps), base_url="https://testserver")
    assert client.get("/api/media/5/thumbnail").status_code == 401
    client.headers.update(basic(INSTRUCTOR))
    response = client.get("/api/media/5/thumbnail")
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    image = _Image.open(_io.BytesIO(response.content))
    assert round(image.width / image.height, 2) == 0.8
    assert client.get("/api/media/999/thumbnail").status_code == 404


def test_connecting_redirects_to_instagram_for_both_roles(session_factory):
    import httpx

    from social_app.api import create_app
    from social_app.instagram_connect import InstagramConnector

    connector = InstagramConnector(httpx.Client(), "app-id", "app-secret", "config-123", "v27.0",
                                   "https://x/api/instagram/callback", b"k" * 32)
    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET), drive=DriveStub(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None), instagram=connector, clock=lambda: NOW)
    client = TestClient(create_app(deps), base_url="https://testserver")
    for who in (INSTRUCTOR, OWNER):
        client.headers.update(basic(who))
        response = client.get("/api/instagram/connect", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"].startswith("https://www.facebook.com/dialog/oauth?")


def test_the_privacy_and_terms_pages_are_public_and_name_the_app(session_factory):
    client = make_client(session_factory)
    for path, words in [("/privacy", ["Privacy policy", "Deleting your data", "Instagram"]),
                        ("/terms", ["Terms of service", "Posting"])]:
        response = client.get(path)
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
        for word in words:
            assert word in response.text, (path, word)


def test_the_instagram_callback_needs_the_connection_state_not_a_session(session, session_factory):
    import httpx

    from social_app.api import create_app
    from social_app.instagram_connect import InstagramConnector

    def handler(request):
        if request.url.path.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "SUAT"})
        return httpx.Response(200, json={"data": [{"id": "17841", "username": "YogaYoga.yo"}]})

    connector = InstagramConnector(httpx.Client(transport=httpx.MockTransport(handler)), "app-id", "app-secret",
                                   "config-123", "v27.0", "https://x/api/instagram/callback", b"k" * 32)
    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET), drive=DriveStub(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None), instagram=connector, clock=lambda: NOW)
    client = TestClient(create_app(deps), base_url="https://testserver")
    client.headers.update(basic(OWNER))
    start = client.get("/api/instagram/connect", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    response = client.get("/api/instagram/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert response.status_code == 302
    with session_factory() as check:
        assert check.get(Setting, "ig_user_id").value_json == "17841"
    refused = client.get("/api/instagram/callback", params={"code": "c", "state": "forged"}, follow_redirects=False)
    assert refused.status_code == 400


def test_the_instructor_can_learn_from_her_own_posts(session_factory):
    from social_app.api import create_app

    calls = []
    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET), drive=DriveStub(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None, learn=lambda: calls.append(1) or {"posts_read": 0}),
        clock=lambda: NOW)
    client = TestClient(create_app(deps), base_url="https://testserver")
    client.headers.update(basic(INSTRUCTOR))
    assert client.post("/api/jobs/learn-style").status_code == 200
    assert calls == [1]


def test_a_rendered_post_image_is_reused_instead_of_fetched_again(session, session_factory):
    from social_app.api import _post_images
    from tests.test_post_image import FONT, photo as jpeg_bytes
    from social_app.models import Media, Post

    session.add(Media(id=90, drive_file_id="drive-90", sha256="a" * 64, width=800, height=600,
                      people_present=False, has_release=False))
    session.add(Post(id=90, status="draft", platforms=["instagram"], caption="Warm light.", hashtags=[],
                     media_ids=[90]))
    session.commit()
    calls = []

    class CountingDrive(DriveStub):
        def download(self, file_id):
            calls.append(file_id)
            return jpeg_bytes()

    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET), drive=CountingDrive(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None), font_path=FONT, clock=lambda: NOW)
    client = TestClient(create_app(deps))
    client.headers.update(basic(OWNER))
    _post_images.__init__()
    assert client.get("/api/posts/90/image").status_code == 200
    assert client.get("/api/posts/90/image").status_code == 200
    assert calls == ["drive-90"]


def test_a_thumbnail_is_made_once_and_then_read_from_storage(session, session_factory):
    from social_app.models import Media
    from tests.test_post_image import photo as jpeg

    session.add(Media(id=91, drive_file_id="drive-91", sha256="c" * 64, width=800, height=600))
    session.commit()
    calls = []

    class CountingDrive(DriveStub):
        def download(self, file_id):
            calls.append(file_id)
            return jpeg()

    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET), drive=CountingDrive(), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None), clock=lambda: NOW)
    client = TestClient(create_app(deps))
    client.headers.update(basic(OWNER))
    assert client.get("/api/media/91/thumbnail").status_code == 200
    assert client.get("/api/media/91/thumbnail").status_code == 200
    assert calls == ["drive-91"]
    with session_factory() as check:
        assert check.get(Media, 91).thumbnail is not None
