"""Group watched channels and keep read state per console user."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("watchlist", sa.Column("category", sa.Text()))
    op.add_column("watchlist", sa.Column("feed_checkpoint", JSONB()))
    op.create_table(
        "following_reads",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("platform", sa.Text(), primary_key=True),
        sa.Column("content_id", sa.Text(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["platform", "content_id"],
            ["archived_contents.platform", "archived_contents.content_id"],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("following_reads")
    op.drop_column("watchlist", "feed_checkpoint")
    op.drop_column("watchlist", "category")
