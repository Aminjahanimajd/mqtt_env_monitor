"""Staging for files in the local demonstration node's private project volume."""

from contextlib import contextmanager, suppress
from hashlib import sha256
import asyncio
import errno
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from threading import BoundedSemaphore, Lock

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from dashboard.recorder import Recipe


router = APIRouter(prefix="/api/workspace")
MAX_BYTES = 1024 * 1024
MAX_FILES = 128
UPLOAD_SECONDS = 30
FILE_MODES = {"0600", "0640", "0644", "0700", "0750", "0755"}
uploads = BoundedSemaphore(4)
workspace_lock = Lock()
component = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,79}")
reserved = {"CON", "PRN", "AUX", "NUL", *(f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10))}


def target(root, name):
    parts = name.split("/")
    if len(parts) > 8 or len(name) > 240 or any(
        not component.fullmatch(part) or part.endswith((".", " "))
        or part.split(".")[0].upper() in reserved for part in parts
    ):
        raise HTTPException(422, "Choose a relative project path with ordinary file and folder names.")
    entry = root
    for index, part in enumerate(parts):
        entry = entry / part
        info = entry.stat(follow_symlinks=False) if os.path.lexists(entry) else None
        if info and (getattr(info, "st_file_attributes", 0) & 0x400 or
                     not (stat.S_ISREG(info.st_mode) if index == len(parts) - 1 else stat.S_ISDIR(info.st_mode))):
            raise HTTPException(422, "The destination must be a regular file inside the project volume.")
    return entry


@contextmanager
def locked_root():
    root = Path(os.environ.get("EDGE_WORKSPACE", "run-data/workspace"))
    with workspace_lock:
        try:
            root.mkdir(parents=True, exist_ok=True)
            if os.name == "posix":
                import fcntl
                fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                    yield root
                finally:
                    os.close(fd)
            else:
                yield root
        except OSError as exc:
            raise HTTPException(503, "Project storage is unavailable. Check the volume and free space.") from exc


def raise_scan_error(error):
    raise error


def inventory(root):
    entries = []
    for folder, dirs, names in os.walk(root, followlinks=False, onerror=raise_scan_error):
        parent = Path(folder)
        dirs[:] = [d for d in dirs if not d.startswith(".") and not (parent / d).is_symlink()]
        for name in names:
            if name.startswith(".staging-"):
                # This private prefix cannot be used by a staged file. All writers hold the same lock.
                (parent / name).unlink()
                continue
            if name.startswith("."):
                continue
            entry = parent / name
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                entries.append({"path": entry.relative_to(root).as_posix(), **metadata(info)})
    return sorted(entries, key=lambda row: row["path"])


def metadata(info):
    mode = format(stat.S_IMODE(info.st_mode), "04o") if os.name == "posix" else None
    return {"size": info.st_size, "mode": mode}


def contents(entry):
    if not entry.exists():
        raise HTTPException(404, "Project file not found.")
    with entry.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Each project file can contain up to 1 MiB.")
    return data


def sync_directory(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def ensure_folder(folder):
    if not folder.exists():
        ensure_folder(folder.parent)
        folder.mkdir()
        sync_directory(folder.parent)


def atomic_write(entry, data, mode):
    ensure_folder(entry.parent)
    fd, filename = tempfile.mkstemp(dir=entry.parent, prefix=".staging-")
    temporary = Path(filename)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            if os.name == "posix":
                os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, entry)
        sync_directory(entry.parent)
    finally:
        with suppress(FileNotFoundError):
            temporary.unlink()


def plan_token(revision, *intent):
    signature = sha256(json.dumps([revision, *intent]).encode()).hexdigest()
    return f"{revision}:{signature}"


def stage(name, data, executable, existing, requested_mode, expected=None, digest=None):
    if (executable or requested_mode is not None) and os.name != "posix":
        raise HTTPException(422, "Start the Linux demo to set executable permissions.")
    if requested_mode is not None and requested_mode not in FILE_MODES:
        raise HTTPException(422, "Choose one of the six supported Linux permission presets.")
    mode = int(requested_mode, 8) if requested_mode else (0o750 if executable else 0o640)
    if requested_mode and executable is not None and executable != bool(mode & 0o111):
        raise HTTPException(422, "The selected permission preset and execution option must agree.")
    if existing and data:
        raise HTTPException(422, "A permission change uses the stored file without an upload.")
    with locked_root() as root:
        entry = target(root, name)
        previous = metadata(entry.stat()) if entry.exists() else None
        old_data = contents(entry) if previous is not None or existing else None
        old_hash = sha256(old_data).hexdigest() if previous is not None else None
        revision = f"{old_hash}.{previous['mode']}" if previous is not None else "absent"
        body = old_data if existing else data
        new_hash = sha256(body).hexdigest()
        effective_mode = format(mode, "04o") if os.name == "posix" else None
        if previous is None:
            operation = "create"
        elif new_hash != old_hash:
            operation = "replace"
        elif effective_mode != previous["mode"]:
            operation = "permissions"
        else:
            operation = "unchanged"
        if operation == "create" and len(inventory(root)) >= MAX_FILES:
            raise HTTPException(409, f"The project volume already contains {MAX_FILES} files.")
        intent = (name, existing, effective_mode, new_hash)
        if expected is not None:
            baseline = expected.partition(":")[0]
            if (new_hash != digest or expected != plan_token(baseline, *intent)
                    or (baseline != revision and operation != "unchanged")):
                raise HTTPException(409, "The file changed after preview. Preview it again before applying.")
            if operation != "unchanged":
                atomic_write(entry, body, mode)
        return {"path": name, "operation": operation, "expected": plan_token(revision, *intent), "digest": new_hash,
                "size": len(body), "mode": effective_mode, "previous": previous}


async def upload(request, path, executable, existing, mode, expected=None, digest=None):
    if not uploads.acquire(blocking=False):
        raise HTTPException(429, "File staging is busy. Try again shortly.", headers={"Retry-After": "1"})
    try:
        data = bytearray()
        try:
            async with asyncio.timeout(UPLOAD_SECONDS):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > MAX_BYTES:
                        raise HTTPException(413, "Each project file can contain up to 1 MiB.")
                    data.extend(chunk)
        except TimeoutError as exc:
            raise HTTPException(408, "The upload timed out. Select the file and try again.") from exc
        return await run_in_threadpool(stage, path, data, executable, existing, mode, expected, digest)
    finally:
        uploads.release()


@router.post("/preview")
async def preview(request: Request, path: str, executable: bool | None = None, existing: bool = False,
                  mode: str | None = None):
    return await upload(request, path, executable, existing, mode)


@router.put("/apply")
async def apply(request: Request, path: str, expected: str, digest: str, executable: bool | None = None,
                existing: bool = False, mode: str | None = None):
    return await upload(request, path, executable, existing, mode, expected, digest)


@router.get("/files")
def files(response: Response):
    response.headers["Cache-Control"] = "no-store"
    with locked_root() as root:
        return {"files": inventory(root)}


@router.get("/download")
def download(path: str):
    with locked_root() as root:
        entry = target(root, path)
        return Response(contents(entry), media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{entry.name}"', "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})


def removal_plan(entry, path):
    digest = sha256(contents(entry)).hexdigest()
    info = metadata(entry.stat())
    return {"path": path, **info, "expected": plan_token(digest, path, info["mode"], "remove")}


@router.post("/preview-removal")
def preview_removal(path: str):
    with locked_root() as root:
        return removal_plan(target(root, path), path)


@router.delete("/file")
def remove(path: str, expected: str):
    with locked_root() as root:
        entry = target(root, path)
        if removal_plan(entry, path)["expected"] != expected:
            raise HTTPException(409, "The stored file changed. Review it again before removal.")
        entry.unlink()
        folder = entry.parent
        sync_directory(folder)
        while folder != root:
            try:
                folder.rmdir()
            except OSError as exc:
                if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                    raise
                break
            folder = folder.parent
            sync_directory(folder)
        return {"removed": True}


@router.get("/recipe", response_model=Recipe)
def read_recipe(path: str, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with locked_root() as root:
        data = contents(target(root, path))
    try:
        value = json.loads(data)
        recipe = value.get("recipe", value) if isinstance(value, dict) else None
        if not isinstance(recipe, dict) or not recipe:
            raise ValueError("Missing recipe")
        return Recipe.model_validate(recipe)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "Choose a valid experiment recipe or a JSON run export.") from exc
