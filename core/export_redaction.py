"""Best-effort privacy filtering at the export boundary, preserving local evidence."""
import re

from .error_context import REDACTED, sanitize_text


IDENTIFIER_KEYS = {"sampleid", "serial", "serialnumber", "serialno", "deviceserial",
                   "instrumentserial", "cameraidentifier", "cameraid", "resource"}
_IDENTIFIER = re.compile(
    r'''(?i)((?:["']?)(?:sample[_ -]?id|serial(?:[_ -]?(?:number|no))?|device[_ -]?serial|instrument[_ -]?serial|camera[_ -]?(?:identifier|id))(?:["']?)\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;}\]]+)''')
_WINDOWS_PATH = re.compile(r'''(?i)\b[A-Z]:[\\/][^\r\n"'<>|,;]*''')
_UNC_PATH = re.compile(r'''(?<!\\)\\\\[A-Za-z0-9_.-]+\\[^\r\n"'<>|,;]*''')
_POSIX_PATH = re.compile(r'''(?<![A-Za-z0-9_:/])/(?:[^\s"'<>:,;\[\]{}]+/)*[^\s"'<>:,;\[\]{}]+''')
_VISA = re.compile(r"(?i)\b(?:USB\d*|TCPIP\d*)::[^\s\"',;]+")


def identifier_key(key: object) -> bool:
    return re.sub(r"[^a-z0-9]", "", str(key).casefold()) in IDENTIFIER_KEYS


def sanitize_export_text(value: object) -> str:
    text = sanitize_text(value)
    text = _IDENTIFIER.sub(lambda match: match.group(1) + REDACTED, text)
    for pattern in (_WINDOWS_PATH, _UNC_PATH, _POSIX_PATH, _VISA):
        text = pattern.sub(REDACTED, text)
    return text
