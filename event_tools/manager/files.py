"""Path confinement and upload rules of the Event Manager.

Every path that arrives in a request goes through `confine`, which returns the real
location of the file (symlinks resolved) or raises `PathRefused`. A path is refused
when it is absolute, holds a `..` or a hidden part (`.git`, `.env`), holds a backslash
or a control character, or resolves (through a symlink) outside the event folder.
Unless the caller asks for it explicitly, anything inside `private/` is refused too:
nothing in `private/` is ever served over HTTP as a file.

`EventFiles` gives section route handlers the same confined access, plus atomic
writes that refuse to overwrite a file changed on disk (see sections/README.md).

Folders and files created inside private/ (private/ itself included) are readable by
their owner only (0700 and 0600) where the platform has file modes. A private/ that the
organizer made (by copying form exports in with a file manager, say) is tightened to
0700 too: when the manager starts (`secure_private_dir`) and before every write or delete
under it. Only a real folder owned by the current user is changed, never a symlink or
another user's folder, and nothing is changed on platforms without POSIX modes.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from pathlib import Path, PurePosixPath

from ..event.load import ChangedOnDisk, dump_json

PRIVATE = "private"

# Folders an upload may go into, and the file types each one takes.
UPLOAD_RULES: dict[str, tuple[str, ...]] = {
    "images": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico", ".mp4", ".webm"),
    "maps": (".png", ".pgm", ".jpg", ".jpeg", ".svg", ".yaml", ".yml", ".json", ".csv"),
    "private": (".csv", ".tsv", ".xlsx", ".json", ".txt", ".eml"),
}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

# Folders of the event that /files/ serves for previews.
SERVED_FOLDERS = ("images", "maps")

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_NOT_PORTABLE = re.compile(r'[:*?"<>|]')


class _Absent:
    """The type of ABSENT."""

    def __repr__(self) -> str:
        return "ABSENT"


# expected_mtime=ABSENT: the file must not exist yet (a create, never an overwrite).
ABSENT = _Absent()


class PathRefused(Exception):
    """A path from a request that may not be used. `status` is the HTTP answer."""

    def __init__(self, message: str, status: int = 403):
        self.status = status
        super().__init__(message)


def clean_relative(rel, *, for_writing: bool = False) -> str:
    """Check a relative path from a request and return it with single / separators.

    "" (or "/"-only) means the folder itself. Raises PathRefused.
    """
    if not isinstance(rel, str):
        raise PathRefused("the path must be text", 400)
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise PathRefused(f"{rel!r}: absolute paths are refused")
    if "\\" in rel:
        raise PathRefused(f"{rel!r}: use / in paths")
    if _CONTROL.search(rel):
        raise PathRefused("control characters are refused in paths", 400)
    parts = [p for p in rel.split("/") if p]
    for part in parts:
        if part in (".", ".."):
            raise PathRefused(f"{rel!r}: '..' and '.' are refused in paths")
        if part.startswith("."):
            raise PathRefused(f"{rel!r}: hidden files are refused")
        if for_writing and (_NOT_PORTABLE.search(part) or part.endswith((" ", "."))):
            raise PathRefused(f"{part!r} is not a portable file name "
                              '(avoid : * ? " < > | and a trailing space or dot)', 400)
        if len(part) > 255:
            raise PathRefused("a file name is longer than 255 characters", 400)
    return "/".join(parts)


def _real(path) -> Path:
    return Path(os.path.realpath(path))


def is_inside(path: Path, folder: Path) -> bool:
    """path is folder or lies below it (both already real paths)."""
    return path == folder or folder in path.parents


def confine(event_dir, rel, *, root: str = "", private: bool = False) -> Path:
    """The real path of `rel` inside `event_dir/root`, or PathRefused.

    `root` is a folder of the event (e.g. "docs") that `rel` is relative to and must
    stay inside. `private=True` allows paths inside private/.
    """
    rel = clean_relative(rel)
    event_real = _real(event_dir)
    base = event_real
    if root:
        base = _real(event_real / clean_relative(root))
        if not is_inside(base, event_real):
            raise PathRefused(f"{root}/ leaves the event folder")
    target = _real(base / rel) if rel else base
    if not is_inside(target, base):
        raise PathRefused(f"{rel!r} leaves the {root + '/' if root else 'event'} folder")
    if not private:
        first = (Path(root) / rel).parts[:1] if (root or rel) else ()
        inside = target.relative_to(event_real).parts[:1]
        if any(p.lower() == PRIVATE for p in (*first, *inside)):
            raise PathRefused("private/ is never served")
    return target


def upload_target(event_dir, rel) -> Path:
    """Where an upload to `rel` goes, after checking the folder, file type and path."""
    rel = clean_relative(rel, for_writing=True)
    parts = rel.split("/") if rel else []
    folders = ", ".join(f"{f}/" for f in UPLOAD_RULES)
    if len(parts) < 2 or parts[0] not in UPLOAD_RULES:
        raise PathRefused(f"{rel!r}: uploads go into {folders}")
    folder = parts[0]
    suffix = PurePosixPath(parts[-1]).suffix.lower()
    if suffix not in UPLOAD_RULES[folder]:
        raise PathRefused(f"{folder}/ takes only {', '.join(UPLOAD_RULES[folder])} files, "
                          f"not {suffix or 'files without an extension'}", 415)
    target = confine(event_dir, rel, private=(folder == PRIVATE))
    folder_real = _real(_real(event_dir) / folder)
    if not is_inside(target, folder_real) or target == folder_real:
        raise PathRefused(f"{rel!r} leaves {folder}/")
    if target.is_dir():
        raise PathRefused(f"{rel!r} is a folder", 400)
    return target


def secure_private_dir(event_dir) -> bool:
    """Set event_dir/private to 0700 when it is a real folder (not a symlink) owned by
    the current user and more open than that. Returns True when its mode changed."""
    if os.name != "posix" or not hasattr(os, "geteuid") or not hasattr(os, "O_NOFOLLOW"):
        return False
    folder = Path(event_dir) / PRIVATE
    try:
        # O_NOFOLLOW: a symlink (even one swapped in now) is never followed.
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return False                       # missing, a symlink, or not a folder
    try:
        st = os.fstat(fd)
        if st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) == 0o700:
            return False
        os.fchmod(fd, 0o700)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _event_of_private(path: Path) -> Path | None:
    """The event folder whose private/ holds path (the nearest private/ whose parent is
    an event folder), or None."""
    for parent in path.parents:
        if parent.name == PRIVATE and any((parent.parent / name).is_file()
                                          for name in ("event.json", "bracket.json")):
            return parent.parent
    return None


def ensure_private_dir(event_dir, *, create: bool = True) -> None:
    """private/ exists (when create) and is readable by its owner only, before a write."""
    folder = Path(event_dir) / PRIVATE
    if create and not folder.exists() and not folder.is_symlink():
        make_dirs(folder, private=True)
    secure_private_dir(event_dir)


def make_dirs(folder: Path, *, private: bool = False) -> None:
    """Create folder and its missing parents. With private, every folder created is
    readable by its owner only (the target lies in private/, so they all do)."""
    missing = []
    p = Path(folder)
    while not p.exists():
        missing.append(p)
        if p.parent == p:
            break
        p = p.parent
    for d in reversed(missing):
        try:
            d.mkdir(mode=0o700 if private else 0o777)
        except FileExistsError:
            continue
        if private:
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass


def write_atomic(path: Path, data: bytes, *, private: bool = False,
                 expected_mtime: float | None | _Absent = None) -> float:
    """Write data to path through a temporary file. Returns the new modification time.

    expected_mtime: None writes in any case; a number refuses (ChangedOnDisk) when the
    file's modification time differs; ABSENT refuses when the file exists. A file in
    private/ (private=True) is made readable by its owner only, also when it existed.
    """
    create_only = expected_mtime is ABSENT
    if create_only:
        if path.exists() or path.is_symlink():
            raise ChangedOnDisk(path, f"{path} exists now; it was not overwritten")
    elif expected_mtime is not None:
        try:
            current = path.stat().st_mtime
        except FileNotFoundError:
            raise ChangedOnDisk(path, f"{path} was removed since it was loaded; not written") from None
        if current != expected_mtime:
            raise ChangedOnDisk(path)
    if private:
        event = _event_of_private(path)
        if event is not None:
            ensure_private_dir(event)
    make_dirs(path.parent, private=private)
    if private:
        mode = 0o600
    else:
        try:
            mode = path.stat().st_mode & 0o777
        except FileNotFoundError:
            mode = 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        if create_only:
            try:
                os.link(tmp, path)          # fails, atomically, when path exists
            except FileExistsError:
                raise ChangedOnDisk(path, f"{path} exists now; it was not overwritten") from None
            except OSError:                 # no hard links on this file system
                if path.exists():
                    raise ChangedOnDisk(path, f"{path} exists now; it was not overwritten") from None
                os.replace(tmp, path)
            else:
                os.unlink(tmp)
        else:
            os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return path.stat().st_mtime


def list_folder(event_dir, rel: str = "", *, private: bool = False) -> dict:
    """The files and folders directly inside folder `rel` of the event.

    Hidden entries and entries that resolve outside the event (or into private/,
    unless private=True) are left out. A missing folder lists as empty.
    """
    rel = clean_relative(rel)
    target = confine(event_dir, rel, private=private)
    out = {"dir": rel, "exists": target.is_dir(), "files": []}
    if not target.exists():
        return out
    if not target.is_dir():
        raise PathRefused(f"{rel!r} is not a folder", 400)
    for child in sorted(target.iterdir(), key=lambda p: p.name.lower()):
        if child.name.startswith("."):
            continue
        child_rel = f"{rel}/{child.name}" if rel else child.name
        try:
            real = confine(event_dir, child_rel, private=private)
            st = real.stat()
        except (PathRefused, OSError):
            continue
        out["files"].append({
            "name": child.name,
            "path": child_rel,
            "type": "dir" if real.is_dir() else "file",
            "size": st.st_size,
            "mtime": st.st_mtime,
        })
    return out


class EventFiles:
    """Confined access to one event folder, for section route handlers.

    Every method takes a path relative to the event folder. Paths inside private/
    need `private=True`; everything else is refused as `confine` describes.
    Writes are atomic; pass `expected_mtime` (the time you read) to refuse
    overwriting a file that changed on disk since, or `expected_mtime=ABSENT` (also
    `EventFiles.ABSENT`) to write only when the file does not exist yet. Either refusal
    raises ChangedOnDisk, which the server answers with 409.
    """

    ABSENT = ABSENT

    def __init__(self, event_dir):
        self.dir = Path(event_dir).resolve()

    def path(self, rel: str, *, private: bool = False) -> Path:
        return confine(self.dir, rel, private=private)

    def exists(self, rel: str, *, private: bool = False) -> bool:
        return self.path(rel, private=private).exists()

    def mtime(self, rel: str, *, private: bool = False) -> float | None:
        p = self.path(rel, private=private)
        return p.stat().st_mtime if p.exists() else None

    def read_bytes(self, rel: str, *, private: bool = False) -> bytes:
        return self.path(rel, private=private).read_bytes()

    def read_text(self, rel: str, *, private: bool = False) -> str:
        return self.path(rel, private=private).read_text(encoding="utf-8")

    def read_json(self, rel: str, *, private: bool = False):
        return json.loads(self.read_text(rel, private=private))

    def write_bytes(self, rel: str, data: bytes, *, private: bool = False,
                    expected_mtime: float | None | _Absent = None) -> float:
        clean_relative(rel, for_writing=True)
        target = self.path(rel, private=private)
        if target == self.dir or target.is_dir():
            raise PathRefused(f"{rel!r} is a folder", 400)
        in_private = target.relative_to(self.dir).parts[:1] == (PRIVATE,)
        return write_atomic(target, data, private=in_private, expected_mtime=expected_mtime)

    def write_text(self, rel: str, text: str, *, private: bool = False,
                   expected_mtime: float | None | _Absent = None) -> float:
        return self.write_bytes(rel, text.encode("utf-8"), private=private,
                                expected_mtime=expected_mtime)

    def write_json(self, rel: str, data, *, private: bool = False,
                   expected_mtime: float | None | _Absent = None) -> float:
        """Write JSON the way every event file is written (`load.dump_json`)."""
        return self.write_text(rel, dump_json(data), private=private,
                               expected_mtime=expected_mtime)

    def delete(self, rel: str, *, private: bool = False,
               expected_mtime: float | None = None) -> bool:
        """Remove a file, with the checks of a write (private/ needs private=True; a
        folder is refused). A symlink is removed itself, never what it points to.
        Returns False when there was nothing to remove. With expected_mtime, refuses
        (ChangedOnDisk) when the file changed since or is gone."""
        clean = clean_relative(rel)
        target = self.path(clean, private=private)      # every check of a write
        named = self.dir / clean
        if not named.exists() and not named.is_symlink():
            if expected_mtime is not None:
                raise ChangedOnDisk(named, f"{named} was removed since it was loaded")
            return False
        if target == self.dir or (target.is_dir() and not named.is_symlink()):
            raise PathRefused(f"{rel!r} is a folder", 400)
        if expected_mtime is not None and named.stat().st_mtime != expected_mtime:
            raise ChangedOnDisk(named, f"{named} changed on disk since it was loaded; not removed")
        if clean.split("/")[0] == PRIVATE:
            ensure_private_dir(self.dir, create=False)
        os.unlink(named)
        return True

    def list(self, rel: str = "", *, private: bool = False) -> list[dict]:
        """Entries of a folder: name, path, type ("file"/"dir"), size, mtime."""
        return list_folder(self.dir, rel, private=private)["files"]
