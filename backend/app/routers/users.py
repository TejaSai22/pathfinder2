import os
import uuid
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete
from sqlalchemy.orm import selectinload
from app.database import get_db
from app.models import User, Profile, Skill, Application, Job, UserRole, advisor_students, user_skills
from app.schemas import (
    UserResponse,
    UserWithStats,
    ProfileUpdate,
    ProfileResponse,
    SkillResponse,
    SkillProficiencyResponse,
    UserSkillsUpdate,
    ProfileCompletionResponse
)
from app.auth import get_current_user, require_advisor
from app.services.match_scores import refresh_match_scores

router = APIRouter(prefix="/users", tags=["Users"])

UPLOAD_DIR = Path(__file__).parent.parent.parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
ALLOWED_EXTENSIONS = {'.pdf', '.doc', '.docx'}


@router.get("/me", response_model=UserResponse)
async def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User)
        .options(selectinload(User.profile), selectinload(User.skills))
        .where(User.id == current_user.id)
    )
    user = result.scalar_one_or_none()
    return user


@router.put("/me/profile", response_model=ProfileResponse)
async def update_my_profile(
    profile_data: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Profile).where(Profile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()
    
    if not profile:
        profile = Profile(user_id=current_user.id)
        db.add(profile)
    
    for field, value in profile_data.model_dump(exclude_unset=True).items():
        setattr(profile, field, value)
    
    await db.commit()
    await db.refresh(profile)
    return profile


@router.post("/me/resume")
async def upload_resume(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    ext = Path(file.filename).suffix.lower() if file.filename else ''
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type. Allowed: {', '.join(ALLOWED_EXTENSIONS)}"
        )
    
    unique_filename = f"{current_user.id}_{uuid.uuid4().hex}{ext}"
    file_path = UPLOAD_DIR / unique_filename
    
    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)
    
    result = await db.execute(
        select(Profile).where(Profile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()
    
    if not profile:
        profile = Profile(user_id=current_user.id)
        db.add(profile)
    
    if profile.resume_url:
        old_file = UPLOAD_DIR / Path(profile.resume_url).name
        if old_file.exists():
            old_file.unlink()
    
    profile.resume_url = f"/api/users/resume/{unique_filename}"
    profile.resume_filename = file.filename
    
    await db.commit()
    
    return {
        "message": "Resume uploaded successfully",
        "filename": file.filename,
        "url": profile.resume_url
    }


async def _can_view_resume(db: AsyncSession, viewer: User, owner_id: int) -> bool:
    """Owner, an advisor assigned to the owner, or an employer the owner applied to."""
    if viewer.id == owner_id:
        return True
    if viewer.role == UserRole.ADVISOR:
        result = await db.execute(
            select(advisor_students).where(
                advisor_students.c.advisor_id == viewer.id,
                advisor_students.c.student_id == owner_id
            )
        )
        return result.first() is not None
    if viewer.role == UserRole.EMPLOYER:
        result = await db.execute(
            select(Application.id)
            .join(Job, Job.id == Application.job_id)
            .where(Application.applicant_id == owner_id, Job.employer_id == viewer.id)
            .limit(1)
        )
        return result.first() is not None
    return False


@router.get("/resume/{filename}")
async def get_resume(
    filename: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    not_found = HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Resume not found"
    )

    # Reject anything that isn't a plain file name inside the upload folder
    if Path(filename).name != filename or filename in {"", ".", ".."}:
        raise not_found

    resume_url = f"/api/users/resume/{filename}"
    owner_result = await db.execute(
        select(Profile.user_id).where(Profile.resume_url == resume_url)
    )
    owner_id = owner_result.scalar_one_or_none()
    if owner_id is None:
        app_result = await db.execute(
            select(Application.applicant_id).where(Application.resume_url == resume_url).limit(1)
        )
        owner_id = app_result.scalar_one_or_none()

    # Same 404 whether the file is missing or the viewer isn't allowed, so
    # file names can't be probed.
    if owner_id is None or not await _can_view_resume(db, current_user, owner_id):
        raise not_found

    file_path = UPLOAD_DIR / filename
    if not file_path.is_file():
        raise not_found
    
    return FileResponse(
        file_path,
        media_type="application/octet-stream",
        filename=filename
    )


@router.delete("/me/resume")
async def delete_resume(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Profile).where(Profile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()
    
    if not profile or not profile.resume_url:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No resume found"
        )
    
    file_path = UPLOAD_DIR / Path(profile.resume_url).name
    if file_path.exists():
        file_path.unlink()
    
    profile.resume_url = None
    profile.resume_filename = None
    await db.commit()
    
    return {"message": "Resume deleted successfully"}


@router.put("/me/skills", response_model=List[SkillResponse])
async def update_my_skills(
    skill_ids: List[int],
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Skill).where(Skill.id.in_(skill_ids)))
    skills = result.scalars().all()
    
    result = await db.execute(
        select(User)
        .options(selectinload(User.skills))
        .where(User.id == current_user.id)
    )
    user = result.scalar_one()
    
    user.skills = list(skills)
    await db.flush()
    await refresh_match_scores(db, user_id=current_user.id)
    await db.commit()
    
    return skills


@router.put("/me/skills-with-proficiency", response_model=List[SkillProficiencyResponse])
async def update_my_skills_with_proficiency(
    update_data: UserSkillsUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    await db.execute(
        delete(user_skills).where(user_skills.c.user_id == current_user.id)
    )
    
    skill_ids = [s.skill_id for s in update_data.skills]
    result = await db.execute(select(Skill).where(Skill.id.in_(skill_ids)))
    skills = {s.id: s for s in result.scalars().all()}
    
    proficiency_map = {s.skill_id: s.proficiency for s in update_data.skills}
    
    for skill_data in update_data.skills:
        if skill_data.skill_id in skills:
            await db.execute(
                user_skills.insert().values(
                    user_id=current_user.id,
                    skill_id=skill_data.skill_id,
                    proficiency=skill_data.proficiency
                )
            )
    
    await refresh_match_scores(db, user_id=current_user.id)
    await db.commit()
    
    result = await db.execute(
        select(Skill, user_skills.c.proficiency)
        .join(user_skills, Skill.id == user_skills.c.skill_id)
        .where(user_skills.c.user_id == current_user.id)
    )
    
    response = []
    for skill, proficiency in result.all():
        response.append(SkillProficiencyResponse(
            id=skill.id,
            name=skill.name,
            is_technical=skill.is_technical,
            category=skill.category,
            proficiency=proficiency or 3
        ))
    
    return response


@router.get("/me/skills-with-proficiency", response_model=List[SkillProficiencyResponse])
async def get_my_skills_with_proficiency(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Skill, user_skills.c.proficiency)
        .join(user_skills, Skill.id == user_skills.c.skill_id)
        .where(user_skills.c.user_id == current_user.id)
    )
    
    response = []
    for skill, proficiency in result.all():
        response.append(SkillProficiencyResponse(
            id=skill.id,
            name=skill.name,
            is_technical=skill.is_technical,
            category=skill.category,
            proficiency=proficiency or 3
        ))
    
    return response


@router.get("/me/profile-completion", response_model=ProfileCompletionResponse)
async def get_profile_completion(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User)
        .options(selectinload(User.profile), selectinload(User.skills))
        .where(User.id == current_user.id)
    )
    user = result.scalar_one()
    
    required_fields = ['first_name', 'last_name', 'headline', 'bio', 'academic_background', 'location']
    missing_fields = []
    completed_fields = 0
    
    if user.profile:
        for field in required_fields:
            value = getattr(user.profile, field, None)
            if value and str(value).strip():
                completed_fields += 1
            else:
                missing_fields.append(field.replace('_', ' ').title())
    else:
        missing_fields = [f.replace('_', ' ').title() for f in required_fields]
    
    has_skills = len(user.skills) > 0
    skill_count = len(user.skills)
    
    if has_skills:
        completed_fields += 1
    else:
        missing_fields.append("Skills")
    
    total_fields = len(required_fields) + 1
    completion_percentage = int((completed_fields / total_fields) * 100)
    
    can_get_recommendations = completion_percentage >= 80
    
    return ProfileCompletionResponse(
        completion_percentage=completion_percentage,
        missing_fields=missing_fields,
        has_skills=has_skills,
        skill_count=skill_count,
        can_get_recommendations=can_get_recommendations
    )


@router.get("/students", response_model=List[UserWithStats])
async def get_assigned_students(
    current_user: User = Depends(require_advisor),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User)
        .options(selectinload(User.profile), selectinload(User.skills))
        .join(advisor_students, User.id == advisor_students.c.student_id)
        .where(advisor_students.c.advisor_id == current_user.id)
    )
    students = result.scalars().all()
    
    student_stats = []
    for student in students:
        app_result = await db.execute(
            select(func.count(Application.id), func.avg(Application.match_score))
            .where(Application.applicant_id == student.id)
        )
        count, avg_score = app_result.one()
        
        student_data = UserWithStats(
            id=student.id,
            email=student.email,
            role=student.role,
            created_at=student.created_at,
            profile=student.profile,
            skills=student.skills,
            application_count=count or 0,
            avg_match_score=float(avg_score) if avg_score else None
        )
        student_stats.append(student_data)
    
    return student_stats


@router.post("/students/{student_id}/assign")
async def assign_student(
    student_id: int,
    current_user: User = Depends(require_advisor),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User).where(User.id == student_id, User.role == UserRole.STUDENT)
    )
    student = result.scalar_one_or_none()
    
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )
    
    result = await db.execute(
        select(User)
        .options(selectinload(User.assigned_students))
        .where(User.id == current_user.id)
    )
    advisor = result.scalar_one()
    
    if student not in advisor.assigned_students:
        advisor.assigned_students.append(student)
        await db.commit()
    
    return {"message": "Student assigned successfully"}


@router.get("/students/{student_id}", response_model=UserWithStats)
async def get_student_detail(
    student_id: int,
    current_user: User = Depends(require_advisor),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(advisor_students)
        .where(
            advisor_students.c.advisor_id == current_user.id,
            advisor_students.c.student_id == student_id
        )
    )
    if not result.first():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This student is not assigned to you"
        )
    
    result = await db.execute(
        select(User)
        .options(selectinload(User.profile), selectinload(User.skills))
        .where(User.id == student_id)
    )
    student = result.scalar_one_or_none()
    
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )
    
    app_result = await db.execute(
        select(func.count(Application.id), func.avg(Application.match_score))
        .where(Application.applicant_id == student.id)
    )
    count, avg_score = app_result.one()
    
    return UserWithStats(
        id=student.id,
        email=student.email,
        role=student.role,
        created_at=student.created_at,
        profile=student.profile,
        skills=student.skills,
        application_count=count or 0,
        avg_match_score=float(avg_score) if avg_score else None
    )
