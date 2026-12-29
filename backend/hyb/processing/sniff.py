"""Decide what an upload really is from its content. The extension must agree with it."""
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ..config import get_settings
from ..errors import AppError

FORMATS: dict[str, tuple[str, str]] = {
    "pdf": ("document", "application/pdf"),
    "docx": ("document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "pptx": ("document", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "xlsx": ("data", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": ("data", "text/csv"),
    "json": ("data", "application/json"),
    "txt": ("document", "text/plain"),
    "md": ("document", "text/markdown"),
    "png": ("image", "image/png"),
    "jpg": ("image", "image/jpeg"),
    "webp": ("image", "image/webp"),
    "gif": ("image", "image/gif"),
    "mp3": ("audio", "audio/mpeg"),
    "wav": ("audio", "audio/wav"),
    "m4a": ("audio", "audio/mp4"),
    "ogg": ("audio", "audio/ogg"),
    "flac": ("audio", "audio/flac"),
    "mp4": ("video", "video/mp4"),
    "mov": ("video", "video/quicktime"),
    "webm": ("video", "video/webm"),
    "mkv": ("video", "video/x-matroska"),
    "zip": ("archive", "application/zip"),
}
ALIASES = {"jpeg": "jpg", "markdown": "md", "tsv": "csv", "log": "txt"}
CODE_EXT = {"py", "js", "ts", "tsx", "jsx", "java", "go", "rs", "c", "h", "cpp", "hpp", "cs", "rb", "php", "sh", "sql",
            "html", "css", "yaml", "yml", "toml", "ini", "xml", "kt", "swift", "scala", "r", "lua", "vue", "svelte"}


@dataclass
class Sniffed:
    kind: str
    format: str
    mime: str


def _bad(msg: str) -> AppError:
    return AppError(msg, code="unsupported_file", status=415)


def _magic(head: bytes) -> str | None:
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF":
        return {b"WEBP": "webp", b"WAVE": "wav"}.get(head[8:12])
    if head.startswith(b"fLaC"):
        return "flac"
    if head.startswith(b"OggS"):
        return "ogg"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE6 == 0xE2):
        return "mp3"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        return "m4a" if brand.startswith((b"M4A", b"M4B")) else "mov" if brand == b"qt  " else "mp4"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "webm" if b"webm" in head[:64] else "mkv"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    return None


def check_archive(path: Path) -> list[zipfile.ZipInfo]:
    """Reject bombs and unsafe names from the directory listing, before anything is decompressed."""
    s = get_settings()
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError):
        raise _bad("The file is a damaged archive.") from None
    if len(infos) > s.max_archive_files:
        raise _bad(f"The archive holds more than {s.max_archive_files} files.")
    total = sum(i.file_size for i in infos)
    if total > s.max_archive_uncompressed_mb * 1024 * 1024:
        raise _bad(f"The archive is larger than {s.max_archive_uncompressed_mb} MB when unpacked.")
    for i in infos:
        if i.file_size > 10_000_000 and i.file_size > 200 * max(1, i.compress_size):
            raise _bad("The archive is compressed far more than normal files are, so it was refused.")
        parts = i.filename.replace("\\", "/").split("/")
        if i.filename.startswith(("/", "\\")) or ".." in parts or ":" in parts[0]:
            raise _bad("The archive contains unsafe file paths.")
        if i.flag_bits & 1:
            raise _bad("Password-protected files are not supported.")
    return infos


def sniff(path: Path, name: str) -> Sniffed:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    ext = ALIASES.get(ext, ext)
    with path.open("rb") as f:
        head = f.read(4096)
    if not head:
        raise _bad("The file is empty.")
    fmt = _magic(head)
    if fmt == "zip":
        names = {i.filename for i in check_archive(path)}
        for office, marker in (("docx", "word/document.xml"), ("xlsx", "xl/workbook.xml"), ("pptx", "ppt/presentation.xml")):
            if marker in names:
                if any(n.endswith("vbaProject.bin") for n in names):
                    raise _bad("Office files with macros are not accepted.")
                fmt = office
    if fmt is None:
        if b"\x00" in head:
            raise _bad("This file type is not supported.")
        if ext in CODE_EXT or ext == "":
            return Sniffed("document", ext or "txt", "text/plain")
        if ext not in ("csv", "json", "txt", "md"):
            raise _bad("This file type is not supported.")
        if ext == "json":
            try:
                json.loads(path.read_bytes())
            except (ValueError, RecursionError):
                raise _bad("The file is not valid JSON.") from None
        fmt = ext
    elif ext != fmt and not ({ext, fmt} <= {"mp4", "mov", "m4a"} or {ext, fmt} <= {"webm", "mkv"}):
        raise _bad(f"The file name ends in .{ext or '?'} but the content is {fmt}.")
    kind, mime = FORMATS[fmt]
    return Sniffed(kind, fmt, mime)
