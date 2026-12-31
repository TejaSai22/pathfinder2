from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.models import ONetOccupation, User
from app.schemas import ONetOccupationResponse

router = APIRouter(prefix="/occupations", tags=["Occupations"])


@router.get("", response_model=List[ONetOccupationResponse])
async def list_occupations(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """IT occupations (SOC 15-) from O*NET, for tagging job postings."""
    result = await db.execute(select(ONetOccupation).order_by(ONetOccupation.title))
    return result.scalars().all()
