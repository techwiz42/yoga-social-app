"""hide the reels made from photo posts from the photo library

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-01

"""
from typing import Sequence, Union

from alembic import op


revision: str = '0008'
down_revision: Union[str, Sequence[str], None] = '0007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# One-time: these four videos were reels made from photo posts (posts 20, 27, 28 and 29) and were saved to the library.
# They stay attached to their posts; they are only taken out of the library.
REELS_FROM_PHOTOS = (55, 56, 57, 58)


def upgrade() -> None:
    ids = ", ".join(str(i) for i in REELS_FROM_PHOTOS)
    op.execute(f"UPDATE media SET hidden = 1, notes = 'Reel from photo' WHERE kind = 'video' AND id IN ({ids})")


def downgrade() -> None:
    ids = ", ".join(str(i) for i in REELS_FROM_PHOTOS)
    op.execute(f"UPDATE media SET hidden = 0 WHERE id IN ({ids})")
