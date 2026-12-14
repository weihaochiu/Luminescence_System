"""Strict JSON/model type boundaries before arithmetic or hardware planning."""
from __future__ import annotations

from dataclasses import fields, is_dataclass
import math
from typing import Any, get_args, get_origin, get_type_hints

from core.i18n import tr


def model_errors(model: Any, *, raw: bool = False, model_type: type | None = None,
                 path: str = "settings") -> list[str]:
    """Validate supplied fields without coercing booleans, strings or infinities."""
    cls = model_type or type(model)
    if raw and not isinstance(model, dict):
        return [tr("settings.validation.field", field=path)]
    hints = get_type_hints(cls)
    errors: list[str] = []
    for item in fields(cls):
        if raw and item.name not in model:
            continue
        value = model[item.name] if raw else getattr(model, item.name)
        errors.extend(_value_errors(value, hints[item.name], f"{path}.{item.name}", raw))
    return errors


def _value_errors(value: Any, expected: Any, path: str, raw: bool) -> list[str]:
    invalid = [tr("settings.validation.field", field=path)]
    if expected is Any:
        return []
    if is_dataclass(expected):
        if raw:
            return model_errors(value, raw=True, model_type=expected, path=path)
        return model_errors(value, path=path) if isinstance(value, expected) else invalid
    if get_origin(expected) is list:
        if not isinstance(value, list):
            return invalid
        return [error for index, entry in enumerate(value)
                for error in _value_errors(entry, get_args(expected)[0], f"{path}[{index}]", raw)]
    if get_origin(expected) is dict:
        if not isinstance(value, dict):
            return invalid
        key_type, value_type = get_args(expected)
        return [error for key, entry in value.items()
                for error in (_value_errors(key, key_type, path, raw)
                              + _value_errors(entry, value_type, f"{path}.{key}", raw))]
    if expected is float:
        try:
            valid = type(value) in (int, float) and math.isfinite(value)
        except OverflowError:
            valid = False
    elif expected in (int, bool, str):
        valid = type(value) is expected
    else:
        valid = isinstance(value, expected)
    return [] if valid else invalid
