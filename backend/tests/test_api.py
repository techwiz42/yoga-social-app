from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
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


class FakeOAuth:
    def __init__(self, emails):
        self.emails = emails

    def authorization_url(self, state):
        return f"https://accounts.google.com/o/oauth2/v2/auth?state={state}"

    def email_from_code(self, code):
        return self.emails[code]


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
        codec=auth.SessionCodec(SECRET_KEY),
        oauth=FakeOAuth({"good-owner": OWNER, "good-instructor": INSTRUCTOR, "stranger": STRANGER}),
        owner_email=OWNER,
        instructor_email=INSTRUCTOR,
        drive=DriveStub(),
        image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=draft, publish=lambda: {"published": 0}, comments=lambda: {"new": 0}),
        clock=lambda: NOW,
    )
    client = TestClient(create_app(deps), base_url="https://testserver")
    client.calls = calls
    return client


def sign_in(client, code):
    start = client.get("/auth/google/login", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    return client.get("/auth/google/callback", params={"code": code, "state": state}, follow_redirects=False)


@pytest.fixture
def owner_client(session_factory):
    client = make_client(session_factory)
    sign_in(client, "good-owner")
    return client


@pytest.fixture
def instructor_client(session_factory):
    client = make_client(session_factory)
    sign_in(client, "good-instructor")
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


# ---- sign-in ----------------------------------------------------------------------------------------------------

def test_an_allowlisted_owner_signs_in_and_gets_a_secure_http_only_cookie(session_factory):
    client = make_client(session_factory)
    response = sign_in(client, "good-owner")
    assert response.status_code == 302
    cookie = response.headers["set-cookie"].lower()
    assert "session=" in cookie and "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert client.get("/api/me").json()["role"] == "owner"


def test_an_instructor_is_recognised_with_the_instructor_role(instructor_client):
    assert instructor_client.get("/api/me").json()["role"] == "instructor"


def test_a_google_account_not_on_the_allowlist_is_refused(session_factory):
    client = make_client(session_factory)
    response = sign_in(client, "stranger")
    assert response.status_code == 403
    assert client.get("/api/me").status_code == 401


def test_a_sign_in_with_a_mismatched_state_is_refused(session_factory):
    client = make_client(session_factory)
    client.get("/auth/google/login", follow_redirects=False)
    response = client.get("/auth/google/callback", params={"code": "good-owner", "state": "forged"},
                          follow_redirects=False)
    assert response.status_code == 400


def test_every_api_route_requires_a_session(session_factory):
    client = make_client(session_factory)
    for path in ["/api/me", "/api/posts?month=2026-12", "/api/inbox", "/api/settings", "/api/media"]:
        assert client.get(path).status_code == 401, path


def test_logout_ends_the_session(owner_client):
    owner_client.post("/auth/logout")
    owner_client.cookies.clear()
    assert owner_client.get("/api/me").status_code == 401


def test_an_idle_session_expires(session_factory):
    codec = auth.SessionCodec(SECRET_KEY)
    token = codec.issue(auth.User(OWNER, "owner"), NOW - timedelta(minutes=61))
    assert codec.read(token, NOW) is None


def test_a_tampered_session_cookie_is_refused():
    codec = auth.SessionCodec(SECRET_KEY)
    token = codec.issue(auth.User(OWNER, "owner"), NOW)
    assert codec.read(token[:-2] + "xx", NOW) is None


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
    sign_in(client, "good-owner")
    response = client.post("/api/jobs/draft", json={"year": 2027, "month": 1})
    assert response.json()["batch"] == "2027-01"
    assert client.calls == [(2027, 1)]


def test_a_refused_draft_is_reported_not_hidden(session_factory):
    client = make_client(session_factory, draft_error=DraftRejected("post 1: scheduled outside 2026-12"))
    sign_in(client, "good-owner")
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
    deps = AppDeps(session_factory=session_factory, codec=auth.SessionCodec(SECRET_KEY), oauth=None,
                   owner_email=OWNER, instructor_email=INSTRUCTOR, drive=DriveStub(),
                   image_url_secret=IMAGE_SECRET, jobs=Jobs(draft=None, publish=None, comments=None),
                   clock=lambda: NOW, frontend_dir=dist)
    served = TestClient(create_app(deps), base_url="https://testserver")
    assert "<title>app</title>" in served.get("/").text
    assert "<title>app</title>" in served.get("/review/some-page").text
    assert served.get("/assets/app.js").text == "console.log(1)"
    assert served.get("/api/me").status_code == 401
    assert served.get("/api/unknown").status_code == 404
    media = served.get("/media/1/9x16")
    assert media.status_code != 200 and "<title>app</title>" not in media.text
