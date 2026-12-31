"""
End-to-end API tests against a real Postgres database.

These DROP AND RECREATE every table, so they only run when TEST_DATABASE_URL
points at a database you don't mind wiping:

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/pathfinder_test pytest
"""
import uuid
from datetime import datetime, timedelta

import pytest

from tests.conftest import TEST_DATABASE_URL, run_on_test_db, wipe_test_db

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="set TEST_DATABASE_URL to run API tests (wipes that database)"
)


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    run_on_test_db(wipe_test_db)
    with TestClient(app) as c:  # runs startup: migrations + seed demo data
        yield c


class User:
    """Logged-in user that sends its own token, so many users can share one client."""

    def __init__(self, client, email, password, role, register=False):
        self.c = client
        r = client.post(
            "/api/auth/register" if register else "/api/auth/login",
            json={"email": email, "password": password, "role": role},
        )
        assert r.status_code in (200, 201), r.text
        self.token = r.cookies.get("pathfinder_token") or client.cookies.get("pathfinder_token")
        client.cookies.clear()
        self.id = r.json()["id"]

    def _h(self):
        return {"Authorization": f"Bearer {self.token}"}

    def get(self, url, **kw):
        return self.c.get("/api" + url, headers=self._h(), **kw)

    def post(self, url, **kw):
        return self.c.post("/api" + url, headers=self._h(), **kw)

    def put(self, url, **kw):
        return self.c.put("/api" + url, headers=self._h(), **kw)

    def patch(self, url, **kw):
        return self.c.patch("/api" + url, headers=self._h(), **kw)

    def delete(self, url, **kw):
        return self.c.delete("/api" + url, headers=self._h(), **kw)


def new_user(client, role):
    return User(client, f"{role}-{uuid.uuid4().hex[:8]}@test.com", "secret123", role, register=True)


@pytest.fixture(scope="module")
def student(client):
    return User(client, "student@demo.com", "demo123", "student")


@pytest.fixture(scope="module")
def employer(client):
    return User(client, "employer@demo.com", "demo123", "employer")


@pytest.fixture(scope="module")
def advisor(client):
    return User(client, "advisor@demo.com", "demo123", "advisor")


def make_job(employer, **extra):
    body = {"title": f"Job {uuid.uuid4().hex[:6]}", "description": "Test job", "required_skill_ids": [1, 2], **extra}
    r = employer.post("/jobs", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# --- Shadow Mode -------------------------------------------------------------

def test_shadow_mode_shows_the_students_own_scores(student, advisor):
    own = {j["id"]: j["match_score"] for j in student.get("/jobs").json()}
    shadow = advisor.get("/jobs", params={"student_id": student.id})
    assert shadow.status_code == 200
    assert {j["id"]: j["match_score"] for j in shadow.json()} == own
    assert any(score > 0 for score in own.values())


def test_shadow_mode_is_advisor_and_assignment_only(client, student, employer, advisor):
    assert student.get("/jobs", params={"student_id": student.id}).status_code == 403
    assert employer.get("/jobs", params={"student_id": student.id}).status_code == 403
    stranger = new_user(client, "student")
    assert advisor.get("/jobs", params={"student_id": stranger.id}).status_code == 403


def test_advisor_can_list_student_applications(student, advisor):
    r = advisor.get(f"/applications/student/{student.id}")
    assert r.status_code == 200, r.text


# --- Applications ------------------------------------------------------------

def test_bulk_mark_reviewed(student, employer):
    job = make_job(employer)
    app_id = student.post("/applications", json={"job_id": job["id"], "cover_letter": "hi"}).json()["id"]
    r = employer.put("/applications/bulk-update", json={"application_ids": [app_id], "status": "reviewed"})
    assert r.status_code == 200, r.text
    statuses = {a["id"]: a["status"] for a in student.get("/applications/my-applications").json()}
    assert statuses[app_id] == "reviewed"


def test_employer_inbox_and_single_status_update(student, employer):
    job = make_job(employer)
    app_id = student.post("/applications", json={"job_id": job["id"], "cover_letter": "hi"}).json()["id"]

    counts = {j["id"]: j["application_count"] for j in employer.get("/jobs/my-jobs").json()}
    assert counts[job["id"]] == 1

    inbox = employer.get(f"/applications/job/{job['id']}")
    assert inbox.status_code == 200, inbox.text
    assert [a["id"] for a in inbox.json()] == [app_id]
    assert inbox.json()[0]["applicant"]["skills"]  # the Mirror chart needs these

    r = employer.put(f"/applications/{app_id}/status", json={"status": "rejected", "feedback_notes": "Not this time"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"
    assert "Application Update: Rejected" in unread_titles(student)


# --- Jobs: deadlines, edit, delete -------------------------------------------

def test_deadline_is_saved_and_expired_jobs_leave_the_feed(student, employer):
    future = make_job(employer, deadline=(datetime.utcnow() + timedelta(days=30)).isoformat())
    past = make_job(employer, deadline="2020-01-01T23:59:59")
    assert future["deadline"] and future["is_expired"] is False
    assert past["is_expired"] is True

    feed_ids = {j["id"] for j in student.get("/jobs").json()}
    assert future["id"] in feed_ids and past["id"] not in feed_ids

    r = student.post("/applications", json={"job_id": past["id"], "cover_letter": "late"})
    assert r.status_code == 400


def test_edit_job_updates_fields_and_can_clear_deadline(employer):
    job = make_job(employer, deadline="2030-01-01T23:59:59")
    r = employer.put(f"/jobs/{job['id']}", json={"title": "Renamed", "deadline": None, "required_skill_ids": [3], "is_active": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "Renamed" and body["deadline"] is None and body["is_active"] is False
    assert [s["id"] for s in body["required_skills"]] == [3]


def test_delete_job_with_applications_and_interviews(student, employer):
    job = make_job(employer)
    app_id = student.post("/applications", json={"job_id": job["id"], "cover_letter": "hi"}).json()["id"]
    r = employer.post("/interviews", json={
        "application_id": app_id,
        "scheduled_at": (datetime.utcnow() + timedelta(days=3)).isoformat(),
        "duration_minutes": 30, "interview_type": "video",
    })
    assert r.status_code == 201, r.text
    assert employer.delete(f"/jobs/{job['id']}").status_code == 200
    assert employer.get(f"/jobs/{job['id']}").status_code == 404


# --- Notifications & interview permissions -----------------------------------

def unread_titles(user):
    return [n["title"] for n in user.get("/notifications").json() if not n["is_read"]]


def test_interview_notifications_and_cancel_permissions(client, student, employer):
    job = make_job(employer)
    app_id = student.post("/applications", json={"job_id": job["id"], "cover_letter": "hi"}).json()["id"]
    interview = employer.post("/interviews", json={
        "application_id": app_id,
        "scheduled_at": (datetime.utcnow() + timedelta(days=5)).isoformat(),
        "duration_minutes": 60, "interview_type": "video",
    }).json()
    assert "Interview Scheduled" in unread_titles(student)

    new_time = (datetime.utcnow() + timedelta(days=6)).isoformat()
    assert employer.patch(f"/interviews/{interview['id']}", json={"scheduled_at": new_time}).status_code == 200
    assert "Interview Rescheduled" in unread_titles(student)

    other_student = new_user(client, "student")
    assert other_student.delete(f"/interviews/{interview['id']}").status_code == 403
    assert other_student.patch(f"/interviews/{interview['id']}", json={"notes": "x"}).status_code == 403

    assert student.delete(f"/interviews/{interview['id']}").status_code == 200
    assert "Interview Cancelled" in unread_titles(employer)


def test_advisor_note_notifies_student(student, advisor):
    r = advisor.post("/notes", json={"student_id": student.id, "content": "Consider AWS certs", "note_type": "certification"})
    assert r.status_code == 201, r.text
    assert "New Advisor Note" in unread_titles(student)
    assert any(n["content"] == "Consider AWS certs" for n in student.get("/notes/my-notes").json())


# --- Resume & file access ----------------------------------------------------

def test_resume_access_rules(client, student, employer, advisor):
    r = student.post("/users/me/resume", files={"file": ("cv.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code == 200, r.text
    url = r.json()["url"].removeprefix("/api")
    try:
        # employer@demo has applications from student@demo by now (earlier tests)
        assert student.get(url).status_code == 200
        assert advisor.get(url).status_code == 200
        assert employer.get(url).status_code == 200
        assert new_user(client, "student").get(url).status_code == 404
        assert new_user(client, "employer").get(url).status_code == 404
    finally:
        student.delete("/users/me/resume")


def test_spa_fallback_does_not_serve_files_outside_dist(client):
    for path in ("/..%2F..%2Fbackend%2Fapp%2Fauth.py", "/..%2F..%2F..%2F..%2Fetc%2Fpasswd"):
        r = client.get(path)
        assert "import bcrypt" not in r.text and "root:" not in r.text


# --- Security settings ---------------------------------------------------------

def test_session_secret_rules(monkeypatch):
    from app.auth import _OLD_PUBLIC_DEFAULT, _load_secret_key

    monkeypatch.delenv("REPLIT_DEPLOYMENT", raising=False)
    monkeypatch.setenv("SESSION_SECRET", "a-real-secret-value")
    assert _load_secret_key() == "a-real-secret-value"

    for unsafe in ("", _OLD_PUBLIC_DEFAULT):
        monkeypatch.setenv("SESSION_SECRET", unsafe)
        first, second = _load_secret_key(), _load_secret_key()
        assert first != _OLD_PUBLIC_DEFAULT and first != second  # random each time

    monkeypatch.setenv("REPLIT_DEPLOYMENT", "1")
    monkeypatch.delenv("SESSION_SECRET")
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        _load_secret_key()


def test_token_signed_with_old_public_secret_is_rejected(client):
    from jose import jwt
    from app.auth import _OLD_PUBLIC_DEFAULT

    forged = jwt.encode({"sub": "1", "role": "advisor"}, _OLD_PUBLIC_DEFAULT, algorithm="HS256")
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def _login_cookie_header(client, monkeypatch, cookie_secure=None, **headers):
    if cookie_secure is None:
        monkeypatch.delenv("COOKIE_SECURE", raising=False)
    else:
        monkeypatch.setenv("COOKIE_SECURE", cookie_secure)
    r = client.post("/api/auth/login", headers=headers,
                    json={"email": "student@demo.com", "password": "demo123", "role": "student"})
    client.cookies.clear()
    assert r.status_code == 200
    return r.headers["set-cookie"].lower()


def test_cookie_is_secure_over_https_only(client, monkeypatch):
    assert "secure" not in _login_cookie_header(client, monkeypatch)
    assert "secure" in _login_cookie_header(client, monkeypatch, **{"X-Forwarded-Proto": "https"})
    assert "secure" in _login_cookie_header(client, monkeypatch, cookie_secure="true")
    assert "secure" not in _login_cookie_header(client, monkeypatch, cookie_secure="false", **{"X-Forwarded-Proto": "https"})
    assert "httponly" in _login_cookie_header(client, monkeypatch)


def test_other_sites_get_no_cors_access(client):
    r = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    r = client.options("/api/auth/me", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers


def test_invite_codes_gate_employer_and_advisor_signup(client, monkeypatch):
    def register(role, code=None):
        body = {"email": f"{role}-{uuid.uuid4().hex[:8]}@test.com", "password": "secret123", "role": role}
        if code is not None:
            body["invite_code"] = code
        r = client.post("/api/auth/register", json=body)
        client.cookies.clear()
        return r.status_code

    monkeypatch.delenv("EMPLOYER_INVITE_CODE", raising=False)
    monkeypatch.delenv("ADVISOR_INVITE_CODE", raising=False)
    assert client.get("/api/auth/registration-options").json() == {
        "employer_invite_required": False, "advisor_invite_required": False}
    assert register("employer") == 201  # open by default, so the demo works

    monkeypatch.setenv("EMPLOYER_INVITE_CODE", "hire-unt-2027")
    monkeypatch.setenv("ADVISOR_INVITE_CODE", "advise-unt-2027")
    assert client.get("/api/auth/registration-options").json() == {
        "employer_invite_required": True, "advisor_invite_required": True}
    assert register("employer") == 403
    assert register("employer", "wrong") == 403
    assert register("employer", "hire-unt-2027") == 201
    assert register("advisor", "hire-unt-2027") == 403
    assert register("advisor", "advise-unt-2027") == 201
    assert register("student") == 201  # students never need a code
