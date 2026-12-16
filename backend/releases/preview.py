"""The platform's brand preview (W-1b): one static bundle per release, unpacked on the panel and served at /preview/.

``release.json`` (signed) names it: ``artifacts.brand_preview = {file, sha256, size}``. The bytes come from GitHub
through the mirror's own download path (``releases.mirror.fetch_release_asset``, the only network code); this module
decides nothing about the network. It checks the size and the sha256 against the signed values, then unpacks under
caps, with every check done BEFORE the first byte is written:

- the archive at most 15 MB, what it unpacks to at most 40 MB, at most 400 files;
- regular files and directories only (no link, device, fifo), relative names with no ``..``, no empty or hidden part,
  a plain character set, each file one of the extensions the preview may serve (``CONTENT_TYPES``);
- an ``index.html`` at the top.

The tree is written into a fresh directory next to its final place and renamed, read-only (0444 / 0555). A refusal
leaves nothing behind. Every outcome is a fixed code on :class:`~releases.models.ReleasePreview`; no text from the
network or the archive is ever stored or shown.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import tarfile
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from core.security import constant_time_equals

from core.security import constant_time_equals

MAX_ARCHIVE = 15 * 1024 * 1024
MAX_UNPACKED = 40 * 1024 * 1024
MAX_FILES = 400
MAX_DEPTH = 8
MAX_NAME = 200
# tar headers and padding come on top of the file bytes: 1 KiB per member plus the end blocks
_TAR_SLACK = MAX_FILES * 1024 + 20 * 1024
INDEX = "index.html"

# The only things the preview may serve (by extension). Anything else in the archive refuses the whole bundle.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".txt": "text/plain; charset=utf-8",
}

_PART = re.compile(r"^[A-Za-z0-9_@+-][A-Za-z0-9._@+-]*$")  # no leading dot: no hidden file, no "." or ".."
_FILE = re.compile(r"^brand-preview-[A-Za-z0-9._-]{1,100}\.tar\.gz$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

# The fixed codes (docs and the UI map each to a sentence; the frontend test checks the list).
OK, NONE = "ok", "none"
CODES = (
    "unsigned_release",  # the stored release.json was not verified with the pinned release key
    "bad_field",  # artifacts.brand_preview is not {file, sha256, size} in the expected form
    "too_big",  # the archive (size in release.json, or what arrived) is over 15 MB
    "size_mismatch",  # what arrived is not the size release.json names
    "sha_mismatch",  # what arrived is not the sha256 release.json names
    "bad_archive",  # not a gzip tar
    "unpacks_too_big",  # more than 40 MB unpacked
    "too_many_files",  # more than 400 entries
    "not_regular",  # a link, device or fifo
    "bad_name",  # absolute, "..", hidden, empty part, odd characters, too long or too deep, or a repeat
    "bad_type",  # a file whose extension the preview does not serve
    "no_index",  # no index.html at the top
    "network",  # transient: asked again later (state "failed")
    "unauthorized",
    "not_found",
    "bad_response",
    "not_configured",
    "no_release_json",
    "redirect",
)


class Refusal(Exception):
    """A bundle the panel refuses; ``code`` is one of :data:`CODES`. Nothing was written."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Field:
    file: str
    sha256: str
    size: int


@dataclass(frozen=True)
class Unpacked:
    directory: Path
    files: int
    bytes: int


def root() -> Path:
    return Path(str(settings.PREVIEW_DATA_DIR))


def directory_for(tag: str, sha256: str) -> Path:
    """Where a verified bundle lives: the tag and the first 16 hex of its sha256 (a changed bundle never overwrites)."""
    return root() / f"{tag}.{sha256[:16]}"


def read_field(release_json: bytes) -> Field | None:
    """``artifacts.brand_preview`` of a (verified) release.json; None when the release has none. ``bad_field`` when it
    is there and not ``{file, sha256, size}`` with a plain file name, 64 hex and an integer size."""
    try:
        body = json.loads(release_json.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refusal("bad_field") from None
    artifacts = body.get("artifacts") if isinstance(body, dict) else None
    if artifacts is None or (isinstance(artifacts, dict) and "brand_preview" not in artifacts):
        return None
    if not isinstance(artifacts, dict):
        raise Refusal("bad_field")
    value = artifacts["brand_preview"]
    if (
        not isinstance(value, dict)
        or set(value) != {"file", "sha256", "size"}
        or not isinstance(value["file"], str)
        or not _FILE.fullmatch(value["file"])
        or not isinstance(value["sha256"], str)
        or not _SHA256.fullmatch(value["sha256"])
        or type(value["size"]) is not int
        or value["size"] <= 0
    ):
        raise Refusal("bad_field")
    if value["size"] > MAX_ARCHIVE:
        raise Refusal("too_big")
    return Field(value["file"], value["sha256"], value["size"])


def _inflate(data: bytes) -> bytes:
    """The gunzipped bytes, never more than the caps allow (a gzip bomb stops at the limit)."""
    limit = MAX_UNPACKED + _TAR_SLACK
    decoder = zlib.decompressobj(wbits=31)  # gzip framing only
    try:
        out = decoder.decompress(data, limit + 1)
        if decoder.unconsumed_tail or len(out) > limit:
            raise Refusal("unpacks_too_big")
        if not decoder.eof:
            raise Refusal("bad_archive")
    except zlib.error:
        raise Refusal("bad_archive") from None
    return out


def _clean(name: str) -> tuple[str, ...]:
    if not name or len(name) > MAX_NAME or "\x00" in name or "\\" in name or name.startswith("/"):
        raise Refusal("bad_name")
    parts = name.split("/")
    if parts and parts[0] == ".":
        parts = parts[1:]
    if parts and parts[-1] == "":  # a directory written "a/b/"
        parts = parts[:-1]
    if not parts or len(parts) > MAX_DEPTH or not all(_PART.fullmatch(part) for part in parts):
        raise Refusal("bad_name")
    return tuple(parts)


def _plan(archive: tarfile.TarFile) -> tuple[list[tuple[tuple[str, ...], tarfile.TarInfo]], list[tuple[str, ...]]]:
    files: list[tuple[tuple[str, ...], tarfile.TarInfo]] = []
    directories: list[tuple[str, ...]] = []
    seen: set[tuple[str, ...]] = set()
    total = 0
    count = 0
    for member in archive:
        count += 1
        if count > MAX_FILES:
            raise Refusal("too_many_files")
        if not (member.isreg() or member.isdir()):
            raise Refusal("not_regular")
        if member.name in (".", "./"):  # the archive's own root entry
            if not member.isdir():
                raise Refusal("bad_name")
            continue
        parts = _clean(member.name)
        if parts in seen:
            raise Refusal("bad_name")
        seen.add(parts)
        if member.isdir():
            directories.append(parts)
            continue
        if Path(parts[-1]).suffix.lower() not in CONTENT_TYPES:
            raise Refusal("bad_type")
        total += member.size
        if total > MAX_UNPACKED:
            raise Refusal("unpacks_too_big")
        files.append((parts, member))
    # a name used both as a file and as a directory (a/b file, a/b/c file)
    names = {parts for parts, _ in files}
    for parts in names:
        if any(parts[:depth] in names for depth in range(1, len(parts))):
            raise Refusal("bad_name")
    if (INDEX,) not in names:
        raise Refusal("no_index")
    return files, directories


def unpack(data: bytes, tag: str, sha256: str) -> Unpacked:
    """Unpacks the verified ``data`` (its size and sha256 already checked) to :func:`directory_for`. Refuses with a
    :class:`Refusal` before writing anything; the tree is made in a fresh directory beside the final one and renamed."""
    raw = _inflate(data)
    try:
        archive = tarfile.open(fileobj=io.BytesIO(raw), mode="r:")  # noqa: SIM115 (closed below)
    except (tarfile.TarError, EOFError):
        raise Refusal("bad_archive") from None
    try:
        files, directories = _plan(archive)  # every check, before any write
        final = directory_for(tag, sha256)
        total = sum(member.size for _, member in files)
        if final.exists():  # the same bytes were unpacked before
            return Unpacked(final, len(files), total)
        parent = root()
        parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".incoming-", dir=parent))
        try:
            for parts in directories:
                (stage.joinpath(*parts)).mkdir(parents=True, exist_ok=True)
            for parts, member in files:
                target = stage.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is None:
                    raise Refusal("not_regular")
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
                with os.fdopen(fd, "wb") as handle:
                    shutil.copyfileobj(source, handle)
            for path in sorted(stage.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if path.is_dir():
                    path.chmod(0o555)
            stage.chmod(0o555)
            try:
                os.rename(stage, final)  # atomic; a concurrent unpack of the same bytes wins and ours is dropped
            except OSError:
                if not final.exists():
                    raise
                _remove(stage)
        except BaseException:
            _remove(stage)
            raise
    finally:
        archive.close()
    return Unpacked(final, len(files), total)


def _remove(path: Path) -> None:
    for current, names, _files in os.walk(path):
        os.chmod(current, 0o700)
        for name in names:
            os.chmod(os.path.join(current, name), 0o700)
    shutil.rmtree(path, ignore_errors=True)


def verify(data: bytes, field: Field) -> None:
    """The size and the sha256 the signed release.json names, before anything is unpacked."""
    if len(data) > MAX_ARCHIVE:
        raise Refusal("too_big")
    if len(data) != field.size:
        raise Refusal("size_mismatch")
    if not constant_time_equals(hashlib.sha256(data).hexdigest(), field.sha256):
        raise Refusal("sha_mismatch")


# --- serving -------------------------------------------------------------------------------------------------------


def resolve(tag: str, sha256: str, rest: str) -> tuple[Path, str] | None:
    """The file ``rest`` of a stored bundle and its content type, or None. Path-traversal safe: each part must pass
    the unpack's own name rule, the real path must stay inside the bundle, and the file must be a regular file that
    is not a link."""
    base = directory_for(tag, sha256)
    parts = rest.split("/") if rest else [INDEX]
    if parts[-1] == "":
        parts[-1] = INDEX
    if len(parts) > MAX_DEPTH or not all(_PART.fullmatch(part) for part in parts):
        return None
    content_type = CONTENT_TYPES.get(Path(parts[-1]).suffix.lower())
    if content_type is None:
        return None
    path = base.joinpath(*parts)
    try:
        info = path.lstat()
        real = path.resolve(strict=True)
        inside = real.is_relative_to(base.resolve(strict=True))
    except (OSError, RuntimeError):
        return None
    if not inside or not stat.S_ISREG(info.st_mode):
        return None
    return path, content_type
