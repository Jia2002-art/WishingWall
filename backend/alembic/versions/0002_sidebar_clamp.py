"""clamp cards clear of the left sidebar

Revision ID: 0002_sidebar_clamp
Revises: 0001_initial
Create Date: 2026-12-17

"""
from alembic import op

revision = "0002_sidebar_clamp"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

# Mirrors card_rules.CARD_SAFE_LEFT + CARD_WIDTH / 2 = 72 + 12 + 150.
NEW_MIN_X = 234.0


def upgrade() -> None:
    # One-time normalization for cards placed under the fixed sidebar before the
    # geometry rule was tightened. Existing positions elsewhere are untouched.
    op.execute(f"UPDATE cards SET x = {NEW_MIN_X} WHERE x < {NEW_MIN_X}")


def downgrade() -> None:
    # Data-only normalization: the previous coordinates were outside the safe zone
    # and cannot be reconstructed losslessly.
    pass
