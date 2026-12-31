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


# --- Match scores stay current -------------------------------------------------

def my_scores(student):
    return {a["job_id"]: a["match_score"] for a in student.get("/applications/my-applications").json()}


def test_stored_match_scores_follow_skill_changes(client, employer):
    student = new_user(client, "student")
    assert student.put("/users/me/skills", json=[1]).status_code == 200
    job = make_job(employer)  # requires skills 1 and 2, both technical
    assert student.post("/applications", json={"job_id": job["id"]}).status_code == 201
    assert my_scores(student)[job["id"]] == 50.0

    # The student learns skill 2
    assert student.put("/users/me/skills", json=[1, 2]).status_code == 200
    assert my_scores(student)[job["id"]] == 100.0

    # The proficiency editor is the other way skills change
    r = student.put("/users/me/skills-with-proficiency", json={"skills": [{"skill_id": 2, "proficiency": 4}]})
    assert r.status_code == 200
    assert my_scores(student)[job["id"]] == 50.0

    # The employer changes what the job needs
    assert employer.put(f"/jobs/{job['id']}", json={"required_skill_ids": [2]}).status_code == 200
    assert my_scores(student)[job["id"]] == 100.0
    inbox = employer.get(f"/applications/job/{job['id']}").json()
    assert [a["match_score"] for a in inbox] == [100.0]


# --- Feed ordering and paging --------------------------------------------------

def test_match_score_sort_and_filter_happen_before_paging(client):
    employer = new_user(client, "employer")
    student = new_user(client, "student")
    rare_skill = max(s["id"] for s in client.get("/api/skills").json())
    student.put("/users/me/skills", json=[rare_skill])

    best = make_job(employer, required_skill_ids=[rare_skill])  # 100% for this student
    newer = [make_job(employer, required_skill_ids=[1]) for _ in range(3)]  # 0%, and newer

    # Default order is best match first, across all jobs, not just the newest page
    assert [j["id"] for j in student.get("/jobs", params={"limit": 1}).json()] == [best["id"]]
    second = student.get("/jobs", params={"limit": 1, "offset": 1}).json()
    assert second and second[0]["id"] != best["id"]

    top = student.get("/jobs", params={"min_match_score": 100, "limit": 5}).json()
    assert [j["id"] for j in top] == [best["id"]]

    newest = student.get("/jobs", params={"sort_by": "created_at", "limit": 1}).json()
    assert newest[0]["id"] == newer[-1]["id"]


# --- Deadlines use campus time -------------------------------------------------

def test_deadline_is_compared_in_campus_time(monkeypatch):
    from app.models import Job

    # 5 hours from now in UTC, as a wall-clock time with no zone (how deadlines are stored)
    deadline = datetime.utcnow() + timedelta(hours=5)
    job = Job(deadline=deadline)

    monkeypatch.setenv("APP_TIMEZONE", "Pacific/Kiritimati")  # UTC+14: that time has passed there
    assert job.is_expired is True
    monkeypatch.setenv("APP_TIMEZONE", "Pacific/Pago_Pago")  # UTC-11: still hours away
    assert job.is_expired is False
    monkeypatch.setenv("APP_TIMEZONE", "Not/AZone")  # bad setting falls back to UTC
    assert job.is_expired is False


def test_job_due_today_stays_open_all_day_on_campus(client, student, employer):
    from app.timeutil import campus_now

    end_of_today = campus_now().strftime("%Y-%m-%dT23:59:59")  # what the job form sends
    job = make_job(employer, deadline=end_of_today)
    assert job["is_expired"] is False
    assert job["id"] in {j["id"] for j in student.get("/jobs", params={"limit": 100}).json()}
    assert student.post("/applications", json={"job_id": job["id"]}).status_code == 201


# --- O*NET occupations ---------------------------------------------------------

def test_occupations_list_and_job_occupation_check(client, employer):
    occupations = employer.get("/occupations").json()
    codes = {o["soc_code"] for o in occupations}
    assert "15-1252" in codes and all(c.startswith("15-") for c in codes)
    assert client.get("/api/occupations").status_code == 401

    assert make_job(employer, onet_soc_code="15-1252")["onet_soc_code"] == "15-1252"
    r = employer.post("/jobs", json={"title": "Chef", "description": "x", "onet_soc_code": "35-1011"})
    assert r.status_code == 400
    job = make_job(employer)
    assert employer.put(f"/jobs/{job['id']}", json={"onet_soc_code": "11-1011"}).status_code == 400


def test_onet_import_adds_and_updates_without_duplicates(client):
    from app.services.onet_ingest import import_occupations
    from tests.conftest import run_on_test_db
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession

    async def run(occupations):
        from sqlalchemy.ext.asyncio import create_async_engine
        from sqlalchemy.pool import NullPool
        from app.database import get_async_database_url
        engine = create_async_engine(get_async_database_url(), poolclass=NullPool)
        async with AsyncSession(engine) as db:
            result = await import_occupations(db, occupations)
            await db.commit()
        await engine.dispose()
        return result

    import asyncio
    data = [
        {"soc_code": "15-1252", "title": "Software Developers", "description": "Updated text"},
        {"soc_code": "15-1299.08", "title": "Computer Systems Engineers/Architects", "description": "New"},
        {"soc_code": "11-1011", "title": "Chief Executives", "description": "Not IT"},
    ]
    assert asyncio.run(run(data)) == (1, 1)
    assert asyncio.run(run(data)) == (0, 0)
    rows = run_on_test_db(lambda c: dict(c.execute(text(
        "SELECT soc_code, description FROM onet_occupations WHERE soc_code IN ('15-1252','15-1299.08','11-1011')"
    )).all()))
    assert rows == {"15-1252": "Updated text", "15-1299.08": "New"}


def test_skill_gap_loads_for_every_job_in_the_feed(student, advisor):
    jobs = student.get("/jobs", params={"limit": 100}).json()
    assert jobs
    for job in jobs:
        assert student.get(f"/jobs/{job['id']}/skill-gap").status_code == 200, job["title"]
        r = advisor.get(f"/jobs/{job['id']}/skill-gap", params={"user_id": student.id})
        assert r.status_code == 200, job["title"]
