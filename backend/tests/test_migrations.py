"""
Migration tests against a real Postgres database (TEST_DATABASE_URL, which
gets wiped). The first test is the one that matters day to day: it fails when
a model changes without a matching Alembic migration.
"""
import pytest
from sqlalchemy import inspect, text

from tests.conftest import TEST_DATABASE_URL, run_on_test_db, wipe_test_db

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="set TEST_DATABASE_URL to run migration tests (wipes that database)"
)


def version(conn):
    return conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def head_revision():
    from alembic.script import ScriptDirectory
    from app.migrate import alembic_config
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def test_migrations_build_exactly_the_models_schema():
    from app.migrate import _migrate, schema_differences

    run_on_test_db(wipe_test_db)
    run_on_test_db(_migrate)
    diffs = run_on_test_db(schema_differences)
    assert diffs == [], (
        "Models and migrations are out of sync. After changing a model, run "
        "`alembic revision --autogenerate -m \"...\"` in backend/ and commit the file. "
        f"Differences: {diffs}"
    )
    assert run_on_test_db(version) == head_revision()


def test_database_made_by_create_all_is_stamped_and_keeps_its_data():
    from app.database import Base
    from app.migrate import BASELINE_REVISION, _migrate

    run_on_test_db(wipe_test_db)
    run_on_test_db(Base.metadata.create_all)  # what the app used to do on startup
    run_on_test_db(lambda c: c.execute(text(
        "INSERT INTO skills (name, is_technical, created_at) VALUES "
        "('Python', true, now()), ('Agile/Scrum', true, now())"
    )))

    run_on_test_db(_migrate)

    tables = run_on_test_db(lambda c: inspect(c).get_table_names())
    assert "alembic_version" in tables
    assert run_on_test_db(version) == head_revision()
    assert BASELINE_REVISION  # baseline exists
    skills = run_on_test_db(lambda c: dict(c.execute(text("SELECT name, is_technical FROM skills")).all()))
    # Data kept, and later migrations ran on it (0002 makes Agile/Scrum a soft skill)
    assert skills == {"Python": True, "Agile/Scrum": False}


def test_mismatched_old_database_is_refused():
    from app.database import Base
    from app.migrate import SchemaMismatchError, _migrate

    run_on_test_db(wipe_test_db)
    run_on_test_db(Base.metadata.create_all)
    run_on_test_db(lambda c: c.execute(text("ALTER TABLE jobs DROP COLUMN deadline")))

    with pytest.raises(SchemaMismatchError, match="deadline"):
        run_on_test_db(_migrate)
    tables = run_on_test_db(lambda c: inspect(c).get_table_names())
    assert "alembic_version" not in tables  # nothing was stamped


def test_downgrade_to_nothing_and_back_up():
    from alembic import command
    from app.migrate import _migrate, alembic_config

    run_on_test_db(wipe_test_db)
    run_on_test_db(_migrate)
    run_on_test_db(lambda c: command.downgrade(alembic_config(c), "base"))
    tables = run_on_test_db(lambda c: inspect(c).get_table_names())
    assert set(tables) <= {"alembic_version"}
    run_on_test_db(_migrate)
    assert run_on_test_db(version) == head_revision()


def test_migration_0003_recalculates_stale_match_scores():
    from alembic import command
    from app.migrate import alembic_config

    def upgrade(target):
        def go(conn):
            command.upgrade(alembic_config(conn), target)
        return go

    run_on_test_db(wipe_test_db)
    run_on_test_db(upgrade("0002"))
    setup = """
        INSERT INTO users (id, email, password_hash, role, created_at, updated_at) VALUES
            (1, 'e@x.com', 'x', 'EMPLOYER', now(), now()),
            (2, 's@x.com', 'x', 'STUDENT', now(), now());
        INSERT INTO skills (id, name, is_technical, created_at) VALUES
            (1, 'Python', true, now()), (2, 'Communication', false, now());
        INSERT INTO jobs (id, employer_id, title, description, is_active, created_at, updated_at)
            VALUES (1, 1, 'Dev', 'd', true, now(), now());
        INSERT INTO job_skills (job_id, skill_id) VALUES (1, 1), (1, 2);
        INSERT INTO user_skills (user_id, skill_id) VALUES (2, 1);
        INSERT INTO applications (id, job_id, applicant_id, status, match_score, created_at, updated_at)
            VALUES (1, 1, 2, 'PENDING', 0, now(), now())
    """
    run_on_test_db(lambda c: [c.execute(text(stmt)) for stmt in setup.split(";")])
    run_on_test_db(upgrade("head"))
    score = run_on_test_db(lambda c: c.execute(text("SELECT match_score FROM applications WHERE id = 1")).scalar_one())
    assert score == 66.7  # Python (tech, x2) matched; Communication (soft) missing: 2 / 3
