"""Stable stdlib bootstrap used by run.bat; recover before importing GUI code."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import re


def update_directory() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "EL Measurement Lab/EL Measurement Equipment Control/updates"


def read_record(path: Path) -> dict:
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("Oversized update record")
    value = json.loads(path.read_text("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Invalid update record")
    return value


def quarantine(path: Path, error: Exception) -> None:
    target = path.with_name(path.name + ".invalid-" + uuid.uuid4().hex)
    try:
        path.replace(target)
    except OSError as exc:
        print(f"Cannot quarantine update record; retained at {path}: {exc}; original error: {error}")
        return
    print(f"Invalid update record preserved at {target}: {error}")


def validated_job(record: dict, root: Path, updates: Path) -> Path:
    job = Path(record["job"])
    if (not job.is_absolute() or job.name != "job.json"
            or not re.fullmatch(r"[a-f0-9]{32}", job.parent.name)
            or job.resolve().parent.parent != updates.resolve()):
        raise ValueError("Update job is outside the application update directory")
    payload = read_record(job)
    if (Path(payload["root"]).resolve() != root.resolve()
            or not isinstance(record.get("token"), str)
            or not record["token"] or payload.get("token") != record["token"]):
        raise ValueError("Update job does not match this installation")
    helper = job.parent / "helper"
    if helper.is_symlink() or helper.resolve().parent != job.parent.resolve():
        raise ValueError("Invalid update helper directory")
    expected = payload.get("helper_files")
    names = {"__init__.py", "software_update.py", "release_info.py", "update_runner.py"}
    if not isinstance(expected, dict) or set(expected) != names or (helper / "core").is_symlink():
        raise ValueError("Missing or invalid helper integrity record")
    for name in names:
        source = helper / "core" / name
        if source.is_symlink() or source.resolve().parent != (helper / "core").resolve():
            raise ValueError("Invalid helper file")
        digest = hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if digest != expected[name]:
            raise ValueError(f"Update helper integrity mismatch: {name}")
    if set(p.name for p in (helper / "core").glob("*.py")) != names:
        raise ValueError("Unexpected update helper code")
    return job.resolve()


def validated_interpreter(value: object, updates: Path) -> str:
    if not isinstance(value, str):
        raise ValueError("Invalid Python interpreter")
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("Python interpreter must be absolute")
    # Preserve the final executable name: Unix venv Python is often a symlink,
    # and resolving it would silently select the base environment instead.
    resolved = path.parent.resolve() / path.name
    current = Path(sys.executable)
    if resolved == current.parent.resolve() / current.name:
        return str(resolved)
    relative = resolved.relative_to((updates / "environments").resolve())
    expected = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    if (len(relative.parts) != 3 or not re.fullmatch(r"[a-f0-9]{32}", relative.parts[0])
            or relative.parts[1:] != expected or not resolved.is_file()):
        raise ValueError("Python interpreter is outside a managed update environment")
    return str(resolved)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    updates = update_directory()
    pending = root / ".luminescence-update-pending.json"
    environment = os.environ.copy()
    if pending.exists():
        try:
            job = validated_job(read_record(pending), root, updates)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # Retain the marker on every launch. Merely disabling automatic
            # connections cannot make a possibly half-applied tree safe.
            print(f"Update recovery cannot be verified; application start blocked. Preserve {pending}: {exc}")
            return 2
        else:
            result = subprocess.run([sys.executable, "-m", "core.update_runner", "--job", str(job), "--recover"],
                                    cwd=job.parent / "helper", check=False)
            if result.returncode:
                print(f"Update recovery failed. Preserve files and see: {job.parent}")
                return result.returncode
            environment["LUMINESCENCE_SKIP_AUTOCONNECT"] = "1"
            environment["LUMINESCENCE_UPDATE_RESULT"] = str(job.parent / "result.json")
    interpreter = sys.executable
    runtime = root / ".luminescence-runtime.json"
    if runtime.exists():
        try:
            interpreter = validated_interpreter(read_record(runtime)["python"], updates)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            quarantine(runtime, exc)
            environment["LUMINESCENCE_SKIP_AUTOCONNECT"] = "1"
    return subprocess.call([interpreter, "-m", "gui.app"], cwd=root, env=environment)


if __name__ == "__main__":
    raise SystemExit(main())
