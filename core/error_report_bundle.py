"""Local, bounded error-report archives and portable email drafts. Never sends mail."""
from __future__ import annotations

from collections import deque
from contextlib import ExitStack
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
import json
import logging
import os
from pathlib import Path
import re
from tempfile import mkdtemp, mkstemp
from urllib.parse import quote, urlencode
import zipfile

from .error_context import REDACTED, SENSITIVE_FRAGMENTS, sanitize_text

MAX_LOG_FILE = 2 * 1024 * 1024
MAX_LOG_TOTAL = 8 * 1024 * 1024
MAX_LOG_FILES = 32


def _redact(value):
    if isinstance(value, dict):
        return {str(key): REDACTED if any(part in str(key).casefold() for part in SENSITIVE_FRAGMENTS)
                else _redact(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    return sanitize_text(value) if isinstance(value, str) else value


class RecentLogBuffer(logging.Handler):
    """Keep only a bounded, redacted tail; snapshot before presentation changes UI."""

    def __init__(self, limit: int = 256 * 1024) -> None:
        super().__init__()
        self.limit = limit
        self.lines: deque[str] = deque()
        self.length = 0
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = sanitize_text(self.format(record))[-self.limit:] + "\n"
            self.lines.append(line)
            self.length += len(line)
            while self.length > self.limit and len(self.lines) > 1:
                self.length -= len(self.lines.popleft())
        except Exception:
            self.handleError(record)

    def snapshot(self) -> str:
        self.acquire()
        try:
            return "".join(self.lines)
        finally:
            self.release()


def collect_logs(directory: Path) -> tuple[dict[str, str], list[dict]]:
    """Copy bounded text tails with the same rotation locks as the log exporter.

    Report metadata explicitly describes truncation and missing files. Originals
    and earlier exports are never changed; only files beneath logs are eligible.
    """
    files: dict[str, str] = {}
    inventory: list[dict] = []
    source = directory.resolve()
    if not source.is_dir():
        return files, [{"status": "log_directory_unavailable"}]
    remaining = MAX_LOG_TOTAL
    with ExitStack() as locks:
        for handler in logging.getLogger().handlers:
            if isinstance(handler, logging.FileHandler) and Path(handler.baseFilename).resolve().is_relative_to(source):
                handler.acquire()
                locks.callback(handler.release)
                handler.flush()
        for path in sorted(source.rglob("*")):
            if (path.is_symlink() or not path.is_file()
                    or not path.resolve().is_relative_to(source)
                    or not (re.search(r"\.log(?:\.\d+)?$", path.name, re.I)
                            or path.suffix.lower() in {".txt", ".csv", ".json"})):
                continue
            name = "logs/" + path.relative_to(source).as_posix()
            if len(files) >= MAX_LOG_FILES or remaining <= 0:
                inventory.append({"file": name, "status": "omitted_size_limit"})
                continue
            try:
                with path.open("rb") as stream:
                    size = os.fstat(stream.fileno()).st_size
                    count = min(size, MAX_LOG_FILE, remaining)
                    stream.seek(max(0, size - count))
                    data = stream.read(count)
                remaining -= len(data)
                truncated = size > len(data)
                text = data.decode("utf-8-sig", errors="replace")
                if truncated:
                    # Drop the first, possibly incomplete secret-bearing line.
                    text = "[Earlier log content omitted: size limit]\n" + text.partition("\n")[2]
                files[name] = sanitize_text(text)
                inventory.append({"file": name, "source_bytes": size,
                                  "copied_bytes": len(data), "truncated": truncated})
            except OSError as exc:
                inventory.append({"file": name, "status": "unavailable",
                                  "reason": sanitize_text(exc)})
    return files, inventory


def create_error_bundle(root: Path, payload: dict, diagnostics: str,
                        recent_log: str, screenshot: bytes | None,
                        log_directory: Path) -> Path:
    """Each event gets a unique folder containing exactly ERROR-CODE.zip."""
    code = payload["error_code"]
    if not re.fullmatch(r"[A-Z][A-Z0-9]*-\d{3}", code):
        raise ValueError("Invalid error code")
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix=f"{code}_{datetime.now():%Y%m%d_%H%M%S}_", dir=root))
    target = folder / f"{code}.zip"
    temporary = folder / ".report.tmp"
    try:
        logs, inventory = collect_logs(log_directory)
        metadata = dict(payload, logs=inventory, logs_collected_at=datetime.now().astimezone().isoformat())
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("report.json", json.dumps(_redact(metadata), ensure_ascii=False, indent=2))
            archive.writestr("diagnostics.txt", sanitize_text(diagnostics))
            archive.writestr("logs/at_error.log", sanitize_text(recent_log))
            for name, text in logs.items():
                archive.writestr(name, text)
            if screenshot:
                archive.writestr("screenshot.png", screenshot)
        os.replace(temporary, target)
        return target
    finally:
        temporary.unlink(missing_ok=True)


def mailto_url(recipient: str, subject: str, body: str) -> str:
    """Standard mailto has no interoperable attachment parameter."""
    recipient = recipient.strip()
    if "\r" in recipient or "\n" in recipient or "\r" in subject or "\n" in subject:
        raise ValueError("Email address and subject must be single lines")
    return "mailto:" + quote(recipient, safe="@,.") + "?" + urlencode(
        {"subject": subject, "body": body}, quote_via=quote,
    )


def save_email_text(folder: Path, recipient: str, subject: str, body: str) -> Path:
    # Validate headers before writing files or constructing a MIME message.
    mailto_url(recipient, subject, body)
    target = folder / "email.txt"
    descriptor, name = mkstemp(prefix=".email-", suffix=".tmp", dir=folder)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(f"To: {recipient}\nSubject: {subject}\n\n{body}\n")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def save_email_draft(attachment: Path, recipient: str, subject: str, body: str) -> Path:
    """Save an RFC MIME message with the ZIP embedded, not a local path link.

    X-Unsent is a client hint only. Some clients open .eml as read-only messages;
    the GUI always retains independent text/file clipboard fallbacks.
    """
    # GUI saves the editable text before dispatch. Do not let an older worker
    # snapshot race with, or overwrite, edits saved while the dialog closes.
    mailto_url(recipient, subject, body)
    message = EmailMessage(policy=SMTP)
    if recipient.strip():
        message["To"] = recipient.strip()
    message["Subject"] = subject
    message["X-Unsent"] = "1"
    message.set_content(body)
    message.add_attachment(attachment.read_bytes(), maintype="application", subtype="zip", filename=attachment.name)
    target = attachment.parent / "email.eml"
    temporary = attachment.parent / ".email-eml.tmp"
    try:
        temporary.write_bytes(message.as_bytes())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
