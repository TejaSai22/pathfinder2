"""Keep stored application match scores in step with current skills.

An application's match_score is saved when the student applies. Advisor
averages, analytics and the employer's ranked inbox all read that stored
value, so it is recalculated whenever the student's skills or the job's
required skills change.
"""
from typing import Dict, List, Optional, Set

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, Skill, job_skills, user_skills
from app.services.ml_service import SkillData, calculate_weighted_match


async def _skills_by_owner(db: AsyncSession, table, owner_col, owner_ids: Set[int]) -> Dict[int, List[SkillData]]:
    # Read the link tables directly, so changes made earlier in this
    # transaction are seen even if a relationship was loaded before them.
    rows = await db.execute(
        select(owner_col, Skill.id, Skill.name, Skill.is_technical)
        .join(Skill, Skill.id == table.c.skill_id)
        .where(owner_col.in_(owner_ids))
    )
    skills: Dict[int, List[SkillData]] = {owner_id: [] for owner_id in owner_ids}
    for owner_id, skill_id, name, is_technical in rows.all():
        skills[owner_id].append(SkillData(id=skill_id, name=name, is_technical=is_technical))
    return skills


async def refresh_match_scores(
    db: AsyncSession, *, user_id: Optional[int] = None, job_id: Optional[int] = None
) -> int:
    """Recalculate stored scores for one student's or one job's applications.

    Runs inside the caller's transaction; the caller commits. Returns how
    many applications changed.
    """
    if user_id is None and job_id is None:
        raise ValueError("Pass user_id or job_id")

    query = select(Application.id, Application.applicant_id, Application.job_id, Application.match_score)
    if user_id is not None:
        query = query.where(Application.applicant_id == user_id)
    if job_id is not None:
        query = query.where(Application.job_id == job_id)
    applications = (await db.execute(query)).all()
    if not applications:
        return 0

    candidate = await _skills_by_owner(db, user_skills, user_skills.c.user_id, {a.applicant_id for a in applications})
    required = await _skills_by_owner(db, job_skills, job_skills.c.job_id, {a.job_id for a in applications})

    changed = 0
    for app in applications:
        score = round(calculate_weighted_match(candidate[app.applicant_id], required[app.job_id]).score * 100, 1)
        if app.match_score != score:
            await db.execute(update(Application).where(Application.id == app.id).values(match_score=score))
            changed += 1
    return changed
