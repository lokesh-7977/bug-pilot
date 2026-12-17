"""Pack the source files of a folder, so that BugPilot can find pages and endpoints in them."""
import io
import os
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from bugpilot_cli.client import Problem

# Only these are read. Settings, keys, data and pictures never leave the computer.
SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".java", ".kt",
            ".go", ".rb", ".php", ".cs", ".rs"}
MANIFESTS = {"package.json", "pyproject.toml", "requirements.txt"}
SKIPPED = {"node_modules", ".git", ".venv", "venv", "dist", "build", ".next", ".output", "vendor",
           "__pycache__", "coverage", "target", ".turbo", "site-packages", ".svelte-kit"}
MAX_FILE, MAX_ARCHIVE = 1_000_000, 50_000_000


def git(folder: Path, *arguments: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True,
                              timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace")


def names(folder: Path) -> list[str]:
    """Files that Git knows or would add. Every file when the folder is not a repository."""
    listed = git(folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if listed is not None:
        found = [name for name in listed.split("\0") if name]
    else:
        found = []
        for place, folders, files in os.walk(folder):
            folders[:] = [name for name in folders if name not in SKIPPED]
            found += [(Path(place) / name).relative_to(folder).as_posix() for name in files]
    return sorted(
        name for name in found
        if (PurePosixPath(name).suffix.lower() in SUFFIXES or PurePosixPath(name).name in MANIFESTS)
        and not SKIPPED & set(PurePosixPath(name).parts))


def pack(folder: Path) -> tuple[bytes, int]:
    if not folder.is_dir():
        raise Problem(f"{folder} is not a folder")
    out, count = io.BytesIO(), 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in names(folder):
            path = folder / name
            # A link could point outside the folder.
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
                continue
            archive.write(path, name)
            count += 1
    if not count:
        raise Problem(f"There is no source code in {folder}")
    if out.tell() > MAX_ARCHIVE:
        raise Problem("The source code is larger than 50 MB. Choose a smaller folder")
    return out.getvalue(), count


def revision(folder: Path) -> str:
    return (git(folder, "rev-parse", "HEAD") or "").strip()
