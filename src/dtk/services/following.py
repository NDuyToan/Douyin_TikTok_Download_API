"""One shared Douyin subscription per author, personal read receipts."""

import uuid
from typing import Any

from sqlalchemy import and_, func, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dtk.db.models import ArchivedAuthor, FollowingRead
from dtk.db.models import ArchivedContent as Post
from dtk.db.models import WatchlistEntry as Watch


def watched() -> Any:
    return and_(
        Watch.platform == "douyin",
        Watch.kind == "author",
        Post.platform == Watch.platform,
        Post.author_uid == Watch.target_id,
        Post.kind == "video",
    )


def unread(user_id: uuid.UUID) -> Any:
    # A historical import must not turn years of old videos into notifications.
    return and_(
        Post.platform_created_at >= Watch.created_at,
        ~select(FollowingRead.content_id)
        .where(
            FollowingRead.user_id == user_id,
            FollowingRead.platform == Post.platform,
            FollowingRead.content_id == Post.content_id,
        )
        .correlate(Post)
        .exists(),
    )


def feed(user_id: uuid.UUID, category: str | None = None, only_new: bool = False) -> Any:
    query = select(Watch.id).where(watched()).correlate(Post)
    if category is not None:
        query = query.where(Watch.category == category)
    if only_new:
        query = query.where(unread(user_id))
    return query.exists()


async def summaries(
    session: AsyncSession, entries: list[Watch], user_id: uuid.UUID
) -> dict[str, dict[str, Any]]:
    ids = [e.id for e in entries if e.platform == "douyin" and e.kind == "author"]
    if not ids:
        return {}
    query = (
        select(
            Watch.id,
            func.count(Post.content_id),
            func.count(Post.content_id).filter(unread(user_id)),
            ArchivedAuthor.nickname,
            ArchivedAuthor.avatar_url,
        )
        .select_from(Watch)
        .outerjoin(Post, watched())
        .outerjoin(
            ArchivedAuthor,
            and_(Watch.platform == ArchivedAuthor.platform, Watch.target_id == ArchivedAuthor.uid),
        )
        .where(Watch.id.in_(ids))
        .group_by(Watch.id, ArchivedAuthor.nickname, ArchivedAuthor.avatar_url)
    )
    return {
        str(key): {"videos": count, "unread": new, "nickname": name, "avatar_url": avatar}
        for key, count, new, name, avatar in await session.execute(query)
    }


async def mark_read(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    author_id: str | None,
    category: str | None,
    content_id: str | None,
) -> int:
    rows = select(literal(user_id), Post.platform, Post.content_id).where(
        feed(user_id, category, True)
    )
    if author_id:
        rows = rows.where(Post.author_uid == author_id)
    if content_id:
        rows = rows.where(Post.content_id == content_id)
    statement = (
        insert(FollowingRead)
        .from_select(["user_id", "platform", "content_id"], rows)
        .on_conflict_do_nothing()
        .returning(FollowingRead.content_id)
        .cte()
    )
    return int(await session.scalar(select(func.count()).select_from(statement)) or 0)


async def unread_ids(session: AsyncSession, user_id: uuid.UUID, rows: list[Post]) -> set[str]:
    return set(
        await session.scalars(
            select(Post.content_id).where(
                Post.content_id.in_([r.content_id for r in rows]), feed(user_id, only_new=True)
            )
        )
    )
