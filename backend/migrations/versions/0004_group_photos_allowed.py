"""group photos allowed unless someone objects

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29

"""
from typing import Sequence, Union

from alembic import op


revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # The studio's decision: photos of Victoria's students and friends may be used unless someone asks not to appear.
    op.execute("UPDATE media SET has_release = 1 WHERE people_present = 1")


def downgrade() -> None:
    op.execute("UPDATE media SET has_release = 0 WHERE people_present = 1")
