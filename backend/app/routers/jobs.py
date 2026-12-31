from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func
from sqlalchemy.orm import selectinload
from app.database import get_db
from app.models import User, Job, Skill, Application, UserRole, ONetOccupation, advisor_students
from app.schemas import (
    JobCreate,
    JobUpdate,
    JobResponse,
    JobWithMatch,
    SkillGapAnalysis
)
from app.auth import get_current_user, require_employer
from app.timeutil import campus_now
from app.services.match_scores import refresh_match_scores
from app.services.ml_service import (
    SkillData,
    calculate_weighted_match,
    get_skill_gap_analysis
)

router = APIRouter(prefix="/jobs", tags=["Jobs"])


def skill_to_skill_data(skill: Skill) -> SkillData:
    return SkillData(id=skill.id, name=skill.name, is_technical=skill.is_technical)


async def check_occupation_code(db: AsyncSession, soc_code: Optional[str]) -> None:
    """Jobs may only be tagged with an imported IT (SOC 15-) occupation."""
    if not soc_code:
        return
    found = await db.execute(select(ONetOccupation.id).where(ONetOccupation.soc_code == soc_code))
    if found.first() is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown IT occupation code: {soc_code}"
        )


@router.get("", response_model=List[JobWithMatch])
async def list_jobs(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    active_only: bool = Query(True),
    limit: int = Query(50, le=100),
    offset: int = Query(0),
    search: Optional[str] = Query(None, description="Search in title and description"),
    location: Optional[str] = Query(None, description="Filter by location"),
    min_salary: Optional[int] = Query(None, description="Minimum salary"),
    max_salary: Optional[int] = Query(None, description="Maximum salary"),
    experience_level: Optional[str] = Query(None, description="Experience level: entry, mid, senior"),
    job_type: Optional[str] = Query(None, description="Job type: full-time, part-time, contract, internship"),
    min_match_score: Optional[int] = Query(None, description="Minimum match score (0-100)"),
    sort_by: Optional[str] = Query("match_score", description="Sort by: match_score (default), created_at, salary"),
    sort_order: Optional[str] = Query("desc", description="Sort order: asc, desc"),
    student_id: Optional[int] = Query(None, description="Advisor only: score jobs against this assigned student's skills (Shadow Mode)")
):
    target_user_id = current_user.id
    if student_id is not None:
        if current_user.role != UserRole.ADVISOR:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only advisors can view another student's job feed"
            )
        advisor_check = await db.execute(
            select(advisor_students).where(
                advisor_students.c.advisor_id == current_user.id,
                advisor_students.c.student_id == student_id
            )
        )
        if not advisor_check.first():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This student is not assigned to you"
            )
        target_user_id = student_id

    query = select(Job).options(
        selectinload(Job.required_skills),
        selectinload(Job.employer).selectinload(User.profile)
    )
    
    if active_only:
        # The feed only shows jobs students can still apply to
        query = query.where(
            Job.is_active == True,
            (Job.deadline.is_(None)) | (Job.deadline >= campus_now())
        )
    
    if search:
        search_term = f"%{search.lower()}%"
        query = query.where(
            (Job.title.ilike(search_term)) | (Job.description.ilike(search_term))
        )
    
    if location:
        query = query.where(Job.location.ilike(f"%{location}%"))
    
    if min_salary:
        query = query.where(Job.salary_min >= min_salary)
    
    if max_salary:
        query = query.where(Job.salary_max <= max_salary)
    
    if experience_level:
        query = query.where(Job.experience_level.ilike(f"%{experience_level}%"))
    
    if job_type:
        query = query.where(Job.job_type.ilike(f"%{job_type}%"))
    
    descending = sort_order != "asc"
    if sort_by == "salary":
        order_col = Job.salary_max if descending else Job.salary_min
        order_col = order_col.desc().nullslast() if descending else order_col.asc().nullslast()
    else:
        order_col = Job.created_at.desc() if descending else Job.created_at.asc()
    query = query.order_by(order_col, Job.id.desc())

    # Match scores are computed here, not in SQL, so sorting or filtering by
    # them has to see every matching job before the page is cut. Otherwise
    # page 1 holds the best of the newest 50 jobs, not the best 50 jobs.
    scores_decide_page = sort_by == "match_score" or min_match_score is not None
    if not scores_decide_page:
        query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    jobs = result.scalars().all()
    
    user_result = await db.execute(
        select(User).options(selectinload(User.skills)).where(User.id == target_user_id)
    )
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    candidate_skills = [skill_to_skill_data(s) for s in user.skills]
    
    jobs_with_match = []
    for job in jobs:
        job_skills = [skill_to_skill_data(s) for s in job.required_skills]
        match_result = calculate_weighted_match(candidate_skills, job_skills)
        
        job_data = JobWithMatch(
            id=job.id,
            employer_id=job.employer_id,
            title=job.title,
            description=job.description,
            location=job.location,
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            job_type=job.job_type,
            experience_level=job.experience_level,
            onet_soc_code=job.onet_soc_code,
            deadline=job.deadline,
            is_expired=job.is_expired,
            is_active=job.is_active,
            created_at=job.created_at,
            updated_at=job.updated_at,
            required_skills=job.required_skills,
            match_score=round(match_result.score * 100, 1),
            matched_technical=match_result.matched_technical,
            matched_soft=match_result.matched_soft,
            missing_technical=match_result.missing_technical,
            missing_soft=match_result.missing_soft
        )
        if min_match_score is None or job_data.match_score >= min_match_score:
            jobs_with_match.append(job_data)
    
    if sort_by == "match_score":
        # Stable sort: equal scores keep the newest-first order from SQL
        jobs_with_match.sort(key=lambda x: x.match_score, reverse=descending)
    if scores_decide_page:
        jobs_with_match = jobs_with_match[offset:offset + limit]

    return jobs_with_match


@router.get("/my-jobs", response_model=List[JobResponse])
async def get_my_jobs(
    current_user: User = Depends(require_employer),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.required_skills))
        .where(Job.employer_id == current_user.id)
        .order_by(Job.created_at.desc())
    )
    jobs = result.scalars().all()

    count_result = await db.execute(
        select(Application.job_id, func.count(Application.id))
        .where(Application.job_id.in_([j.id for j in jobs]))
        .group_by(Application.job_id)
    )
    counts = dict(count_result.all())
    return [
        JobResponse.model_validate(job).model_copy(update={"application_count": counts.get(job.id, 0)})
        for job in jobs
    ]


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
async def create_job(
    job_data: JobCreate,
    current_user: User = Depends(require_employer),
    db: AsyncSession = Depends(get_db)
):
    await check_occupation_code(db, job_data.onet_soc_code)
    skill_result = await db.execute(
        select(Skill).where(Skill.id.in_(job_data.required_skill_ids))
    )
    skills = skill_result.scalars().all()
    
    job = Job(
        employer_id=current_user.id,
        title=job_data.title,
        description=job_data.description,
        location=job_data.location,
        salary_min=job_data.salary_min,
        salary_max=job_data.salary_max,
        job_type=job_data.job_type,
        experience_level=job_data.experience_level,
        onet_soc_code=job_data.onet_soc_code,
        deadline=job_data.deadline,
        required_skills=list(skills)
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    
    result = await db.execute(
        select(Job).options(selectinload(Job.required_skills)).where(Job.id == job.id)
    )
    return result.scalar_one()


@router.get("/{job_id}", response_model=JobWithMatch)
async def get_job(
    job_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.required_skills))
        .where(Job.id == job_id)
    )
    job = result.scalar_one_or_none()
    
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found"
        )
    
    user_result = await db.execute(
        select(User).options(selectinload(User.skills)).where(User.id == current_user.id)
    )
    user = user_result.scalar_one()
    candidate_skills = [skill_to_skill_data(s) for s in user.skills]
    job_skills = [skill_to_skill_data(s) for s in job.required_skills]
    match_result = calculate_weighted_match(candidate_skills, job_skills)
    
    return JobWithMatch(
        id=job.id,
        employer_id=job.employer_id,
        title=job.title,
        description=job.description,
        location=job.location,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        job_type=job.job_type,
        experience_level=job.experience_level,
        onet_soc_code=job.onet_soc_code,
        deadline=job.deadline,
        is_expired=job.is_expired,
        is_active=job.is_active,
        created_at=job.created_at,
        updated_at=job.updated_at,
        required_skills=job.required_skills,
        match_score=round(match_result.score * 100, 1),
        matched_technical=match_result.matched_technical,
        matched_soft=match_result.matched_soft,
        missing_technical=match_result.missing_technical,
        missing_soft=match_result.missing_soft
    )


@router.put("/{job_id}", response_model=JobResponse)
async def update_job(
    job_id: int,
    job_data: JobUpdate,
    current_user: User = Depends(require_employer),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.required_skills))
        .where(Job.id == job_id, Job.employer_id == current_user.id)
    )
    job = result.scalar_one_or_none()
    
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found or you don't have permission"
        )
    
    update_data = job_data.model_dump(exclude_unset=True)
    if "onet_soc_code" in update_data:
        await check_occupation_code(db, update_data["onet_soc_code"])
    
    skills_changed = "required_skill_ids" in update_data
    if skills_changed:
        skill_ids = update_data.pop("required_skill_ids")
        skill_result = await db.execute(select(Skill).where(Skill.id.in_(skill_ids)))
        job.required_skills = list(skill_result.scalars().all())
    
    for field, value in update_data.items():
        setattr(job, field, value)
    
    if skills_changed:
        await db.flush()
        await refresh_match_scores(db, job_id=job.id)
    await db.commit()
    await db.refresh(job)
    return job


@router.delete("/{job_id}")
async def delete_job(
    job_id: int,
    current_user: User = Depends(require_employer),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Job).where(Job.id == job_id, Job.employer_id == current_user.id)
    )
    job = result.scalar_one_or_none()
    
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found or you don't have permission"
        )
    
    await db.delete(job)
    await db.commit()
    return {"message": "Job deleted successfully"}


@router.get("/{job_id}/skill-gap", response_model=SkillGapAnalysis)
async def get_job_skill_gap(
    job_id: int,
    user_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Job).options(selectinload(Job.required_skills)).where(Job.id == job_id)
    )
    job = result.scalar_one_or_none()
    
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found"
        )
    
    target_user_id = user_id if user_id and current_user.role in [UserRole.EMPLOYER, UserRole.ADVISOR] else current_user.id
    
    if user_id and current_user.role == UserRole.ADVISOR:
        advisor_check = await db.execute(
            select(advisor_students).where(
                advisor_students.c.advisor_id == current_user.id,
                advisor_students.c.student_id == user_id
            )
        )
        if not advisor_check.first():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This student is not assigned to you"
            )
    
    user_result = await db.execute(
        select(User).options(selectinload(User.skills)).where(User.id == target_user_id)
    )
    user = user_result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    candidate_skills = [skill_to_skill_data(s) for s in user.skills]
    job_skills = [skill_to_skill_data(s) for s in job.required_skills]
    
    analysis = get_skill_gap_analysis(candidate_skills, job_skills)
    
    job_skill_map = {s.name.lower(): s for s in job.required_skills}
    missing_technical_skills = []
    missing_soft_skills = []
    
    for skill_name in analysis.get("missing_technical", []):
        skill = job_skill_map.get(skill_name.lower())
        if skill:
            missing_technical_skills.append({"id": skill.id, "name": skill.name})
    
    for skill_name in analysis.get("missing_soft", []):
        skill = job_skill_map.get(skill_name.lower())
        if skill:
            missing_soft_skills.append({"id": skill.id, "name": skill.name})
    
    analysis["missing_technical_skills"] = missing_technical_skills
    analysis["missing_soft_skills"] = missing_soft_skills
    
    return SkillGapAnalysis(**analysis)
