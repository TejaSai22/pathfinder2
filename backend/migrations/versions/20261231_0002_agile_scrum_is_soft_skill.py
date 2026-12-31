"""Agile/Scrum is a methodology, not a technical skill

It was seeded as technical, so it counted double in match scores. The seed
list is fixed for new databases; this fixes databases that already have it.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-31 06:10:00

"""
from typing import Sequence, Union

from alembic import op


revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE skills SET is_technical = false WHERE name = 'Agile/Scrum'")


def downgrade() -> None:
    op.execute("UPDATE skills SET is_technical = true WHERE name = 'Agile/Scrum'")
