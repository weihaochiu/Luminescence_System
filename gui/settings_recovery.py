"""Preserve damaged settings before committing a reviewed replacement."""
import logging
import os
from pathlib import Path
from uuid import uuid4


def preserve_damaged_settings(path: Path, load_error: str) -> Path | None:
    if not load_error or not path.exists():
        return None
    backup = path.with_name(path.name + ".damaged-" + uuid4().hex)
    # Copy instead of rename: a failed replacement still leaves the original
    # usable for another recovery attempt. Failure to preserve aborts the save.
    with path.open("rb") as source, backup.open("xb") as target:
        import shutil
        shutil.copyfileobj(source, target)
        target.flush()
        os.fsync(target.fileno())
    logging.getLogger(__name__).warning("Damaged settings preserved: %s", backup)
    return backup
