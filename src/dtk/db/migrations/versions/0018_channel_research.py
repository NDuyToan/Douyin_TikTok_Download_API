"""Durable channel checkpoints and latest observed engagement."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

METRICS = ("digg_count", "comment_count", "share_count", "collect_count", "play_count")


def upgrade() -> None:
    op.create_table(
        "channel_scans",
        sa.Column("author_id", sa.Text(), primary_key=True),
        sa.Column("progress", JSONB(), nullable=False),
    )
    for name in METRICS:
        op.add_column("archived_contents", sa.Column(name, sa.BigInteger(), nullable=True))
    op.execute("""
        UPDATE archived_contents a SET
          digg_count=s.digg_count, comment_count=s.comment_count, share_count=s.share_count,
          collect_count=s.collect_count,
          play_count=CASE WHEN a.platform='douyin' THEN nullif(s.play_count,0) ELSE s.play_count END
        FROM (
          SELECT DISTINCT ON (platform,content_id) platform,content_id,
              digg_count,comment_count,share_count,collect_count,play_count
          FROM content_snapshots WHERE content_type='video'
          ORDER BY platform,content_id,ts DESC
        ) s WHERE a.platform=s.platform AND a.content_id=s.content_id
    """)
    op.create_index(
        "ix_archive_likes",
        "archived_contents",
        [sa.text("digg_count DESC NULLS LAST"), "platform", "content_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_archive_likes", table_name="archived_contents")
    for name in METRICS:
        op.drop_column("archived_contents", name)
    op.drop_table("channel_scans")
