"""Plan downloads from local media. Only database records can supply paths."""

import re
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast
from zipfile import ZipFile

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from dtk.db.models import MediaDownload
from dtk.ops import capacity
from dtk.services import downloads


class Sink:
    """Non-seekable ZIP output. Drain after each block so no temporary archive is needed."""

    def __init__(self) -> None:
        self.buffer = bytearray()

    def write(self, chunk: bytes) -> int:
        self.buffer.extend(chunk)
        return len(chunk)

    def flush(self) -> None:
        pass

    def drain(self) -> bytes:
        data = bytes(self.buffer)
        self.buffer.clear()
        return data


def stream_zip(files: Sequence[tuple[str, Path]]) -> Iterator[bytes]:
    sink = Sink()
    with ZipFile(cast(IO[bytes], sink), "w") as output:
        for name, path in files:
            with path.open("rb") as source, output.open(name, "w", force_zip64=True) as dest:
                while block := source.read(256 * 1024):
                    dest.write(block)
                    yield sink.drain()
            yield sink.drain()
    yield sink.drain()


@dataclass(frozen=True)
class Asset:
    path: Path
    size: int


def asset(root: Path, directory: str, item: dict[str, Any]) -> Asset | None:
    name = item.get("name")
    if not name or not directory or Path(name).name != name or item.get("state") != "done":
        return None
    try:
        path = (root / directory / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return None
        size = path.stat().st_size
    except (ValueError, RuntimeError, OSError):
        return None
    if not size or (item.get("bytes") and int(item["bytes"]) != size):
        return None
    return Asset(path, size)


def safe(text: str) -> str:
    # Keep UTF-8 names short enough for Finder and remove path separators,
    # control characters and bidi overrides.
    cleaned = re.sub(r"[^\w .()-]+", "_", text)
    return cleaned.encode()[:100].decode(errors="ignore").strip(" ._")


@dataclass(frozen=True)
class Video:
    id: uuid.UUID
    key: tuple[str, str]
    video: Asset
    cover: Asset | None
    label: str

    def files(self, covers: bool) -> list[tuple[str, Path]]:
        result = [(self.label + ".mp4", self.video.path)]
        if covers and self.cover:
            result.append((self.label + self.cover.path.suffix.lower(), self.cover.path))
        return result

    def describe(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "key": ":".join(self.key),
            "name": self.label,
            "bytes": self.video.size,
            "cover_bytes": self.cover.size if self.cover else 0,
            "cover_ext": self.cover.path.suffix.lower() if self.cover else None,
        }


async def plan(
    session: AsyncSession, ids: Sequence[uuid.UUID], keys: Sequence[tuple[str, str]], naming: str
) -> list[Video]:
    """Preserve selection order. Prefer the latest intact copy for a Library key."""
    query = (
        select(MediaDownload)
        .where(
            MediaDownload.files_removed_at.is_(None),
            MediaDownload.state.in_(("done", "partial")),
            MediaDownload.id.in_(ids)
            if ids
            else tuple_(MediaDownload.platform, MediaDownload.content_id).in_(keys),
        )
        .order_by(MediaDownload.created_at.desc(), MediaDownload.id.desc())
    )
    rows = list(await session.scalars(query))
    if ids:
        by_id = {r.id: r for r in rows}
        rows = [by_id[i] for i in ids if i in by_id]
    titles = (
        await downloads.titles_for(session, [(r.platform, r.content_id) for r in rows])
        if naming != "id"
        else {}
    )
    root = Path(capacity.MEDIA_PATH).resolve()
    found: dict[tuple[str, str], Video] = {}
    for row in rows:
        key = (row.platform, row.content_id)
        if key in found:
            continue
        video = cover = None
        for item in row.files or []:
            if not isinstance(item, dict):
                continue
            suffix = Path(str(item.get("name"))).suffix.lower()
            if item.get("kind") == "video" and suffix == ".mp4":
                video = asset(root, row.directory, item)
            elif item.get("kind") == "cover" and suffix in (
                ".jpg",
                ".jpeg",
                ".png",
                ".webp",
                ".avif",
            ):
                cover = asset(root, row.directory, item)
        if video:
            prefix = safe(titles.get(key, {}).get(naming) or "")
            label = "-".join(
                filter(None, [prefix, safe(row.platform), safe(row.content_id) or row.id.hex])
            )
            found[key] = Video(row.id, key, video, cover, label)
    return list(found.values()) if ids else [found[k] for k in dict.fromkeys(keys) if k in found]
