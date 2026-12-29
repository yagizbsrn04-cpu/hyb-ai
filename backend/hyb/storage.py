"""File storage. Paths are built only from UUIDs, never from user-supplied names."""
import asyncio
import hashlib
import os
import shutil
import tempfile
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import get_settings
from .errors import AppError


def file_dir(owner_id: uuid.UUID, file_id: uuid.UUID) -> Path:
    return get_settings().files_dir / str(owner_id) / str(file_id)


def original(owner_id: uuid.UUID, file_id: uuid.UUID) -> Path:
    return file_dir(owner_id, file_id) / "original"


def preview(owner_id: uuid.UUID, file_id: uuid.UUID) -> Path:
    return file_dir(owner_id, file_id) / "preview.jpg"


async def save_stream(chunks: AsyncIterator[bytes], dest: Path, max_bytes: int) -> tuple[int, str]:
    await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    f = await asyncio.to_thread(dest.open, "wb")
    try:
        async for chunk in chunks:
            size += len(chunk)
            if size > max_bytes:
                raise AppError(f"The file is larger than the limit of {max_bytes // (1024 * 1024)} MB.",
                               code="file_too_large", status=413)
            digest.update(chunk)
            await asyncio.to_thread(f.write, chunk)
    finally:
        await asyncio.to_thread(f.close)
    return size, digest.hexdigest()


async def delete_file(owner_id: uuid.UUID, file_id: uuid.UUID) -> None:
    await asyncio.to_thread(shutil.rmtree, file_dir(owner_id, file_id), True)


async def delete_owner(owner_id: uuid.UUID) -> None:
    await asyncio.to_thread(shutil.rmtree, get_settings().files_dir / str(owner_id), True)


@contextmanager
def workspace() -> Iterator[Path]:
    """A private temporary directory. The outer level stays closed to other users; the inner one is shared
    with the sandbox user through a bind mount, or by path when the sandbox is unavailable."""
    root = Path(tempfile.mkdtemp(prefix="hyb-"))
    inner = root / "w"
    inner.mkdir()
    # The code sandbox starts as another user when the server runs as root, so it must be able to reach this path.
    os.chmod(root, 0o711)  # noqa: S103
    try:
        yield inner.resolve()
    finally:
        shutil.rmtree(root, ignore_errors=True)
