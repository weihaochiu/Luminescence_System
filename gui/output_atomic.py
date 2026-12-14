"""Durable same-directory replacement for measurement records."""
from contextlib import contextmanager
import csv
import json
import logging
import os
from pathlib import Path
from uuid import uuid4


def sync_directory(path: Path) -> bool:
    """Persist rename entries where directory fsync is supported."""
    if os.name == "nt":
        return False
    descriptor = None
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        os.fsync(descriptor)
        return True
    except OSError:
        logging.getLogger(__name__).warning("Directory durability unconfirmed: %s", path, exc_info=True)
        return False
    finally:
        if descriptor is not None:
            os.close(descriptor)


@contextmanager
def atomic_output_path(path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        yield temporary
        with temporary.open("rb+") as stream:
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path, payload):
    with atomic_output_path(Path(path)) as temporary:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def atomic_csv(path, fieldnames, rows):
    with atomic_output_path(Path(path)) as temporary:
        with temporary.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)


def append_point_csv(path, row):
    """Flush each acquired I-V point before reporting progress or continuing."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    populated = path.exists() and path.stat().st_size > 0
    fieldnames = list(row)
    if populated:
        with path.open("r", newline="", encoding="utf-8-sig") as source:
            header = next(csv.reader(source), None)
        if header is None or len(header) != len(set(header)) or set(header) != set(row):
            raise ValueError(f"CSV columns changed or invalid header: {path}")
        fieldnames = header
    with path.open("a", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        if not populated:
            writer.writeheader()
        writer.writerow(row)
        stream.flush()
        os.fsync(stream.fileno())
