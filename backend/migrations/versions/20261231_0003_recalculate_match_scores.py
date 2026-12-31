"""Recalculate stored application match scores

Scores were saved once, when a student applied, and never updated after
skills changed. The app now keeps them current; this brings existing
applications up to date (and applies 0002's Agile/Scrum change to them).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-31 15:00:00

"""
from collections import defaultdict
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.services.ml_service import SkillData, calculate_weighted_match


revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _skills(bind, table, owner_col):
    rows = bind.execute(sa.text(
        f"SELECT t.{owner_col}, s.id, s.name, s.is_technical "
        f"FROM {table} t JOIN skills s ON s.id = t.skill_id"
    ))
    skills = defaultdict(list)
    for owner_id, skill_id, name, is_technical in rows:
        skills[owner_id].append(SkillData(id=skill_id, name=name, is_technical=is_technical))
    return skills


def upgrade() -> None:
    bind = op.get_bind()
    candidate = _skills(bind, "user_skills", "user_id")
    required = _skills(bind, "job_skills", "job_id")
    applications = bind.execute(sa.text("SELECT id, applicant_id, job_id, match_score FROM applications")).all()
    for app_id, applicant_id, job_id, old_score in applications:
        score = round(calculate_weighted_match(candidate[applicant_id], required[job_id]).score * 100, 1)
        if old_score != score:
            bind.execute(
                sa.text("UPDATE applications SET match_score = :score WHERE id = :id"),
                {"score": score, "id": app_id},
            )


def downgrade() -> None:
    # The old scores were out of date; there is nothing useful to restore.
    pass
