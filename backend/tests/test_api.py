"""
End-to-end API tests against a real Postgres database.

These DROP AND RECREATE every table, so they only run when TEST_DATABASE_URL
points at a database you don't mind wiping:

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/pathfinder_test pytest
"""
import asyncio
import uuid
from datetime import datetime, timedelta

import pytest

from tests.conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="set TEST_DATABASE_URL to run API tests (wipes that database)"
)


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from app.database import Base, engine
    from app.main import app

    async def reset():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()  # don't carry connections into the test client's event loop

    asyncio.run(reset())
    with TestClient(app) as c:  # runs startup: create tables + seed demo data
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
