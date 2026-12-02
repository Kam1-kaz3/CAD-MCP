"""
Pure text-editing logic for the manage_text tool.

Nothing here touches COM, so it can be unit-tested on any platform.
Each planner takes a list of {"handle": str, "text": str} dicts and returns
the changes it would make; the adapter applies them in one undo group.
"""

import re
from typing import Any, Dict, List

# action -> number of positional fields after the action
TEXT_ACTIONS = {"list": 0, "set": 2, "replace": 2, "renumber": 2}
TRUE_WORDS = {"1", "true", "yes", "y", "on"}


def parse_text_ops(operations: str) -> List[Dict[str, Any]]:
    """Parse manage_text shorthand, one operation per line.

    Format: action|positional...|key=value...|apply
      list|layer=X|contains=Y|type=TEXT
      set|handle|value|apply
      replace|find|with|layer=X|case=1|whole=1|apply
      renumber|layer|start|by=1|marker=NEW|prefix=P|suffix=|apply

    Positional fields are taken literally (so a value may contain "=").
    Write actions only preview unless the bare word "apply" is present.

    Returns:
        List of dicts with "action", positional keys, options, and "apply".
    """
    positional_names = {
        "set": ["handle", "value"],
        "replace": ["find", "with"],
        "renumber": ["layer", "start"],
    }
    ops: List[Dict[str, Any]] = []
    for line_no, raw in enumerate(operations.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        action = parts[0].strip().lower()
        if action not in TEXT_ACTIONS:
            raise ValueError(
                f"Line {line_no}: unknown action '{action}'. "
                f"Supported: {', '.join(TEXT_ACTIONS)}"
            )
        n_pos = TEXT_ACTIONS[action]
        if len(parts) - 1 < n_pos:
            names = ", ".join(positional_names[action])
            raise ValueError(f"Line {line_no}: '{action}' needs {names}")

        op: Dict[str, Any] = {"action": action, "apply": False}
        for name, value in zip(positional_names.get(action, []), parts[1 : 1 + n_pos]):
            op[name] = value if name in ("value", "with") else value.strip()

        for token in parts[1 + n_pos :]:
            token = token.strip()
            if not token:
                continue
            if token.lower() == "apply":
                op["apply"] = True
            elif "=" in token:
                key, value = token.split("=", 1)
                op[key.strip().lower()] = value
            else:
                raise ValueError(
                    f"Line {line_no}: unexpected '{token}' (use key=value or apply)"
                )
        ops.append(op)

    if not ops:
        raise ValueError("No operations given")
    return ops


def as_bool(value: Any) -> bool:
    """Read a shorthand option as a boolean."""
    return str(value).strip().lower() in TRUE_WORDS


def plan_find_replace(
    texts: List[Dict[str, Any]],
    find: str,
    replace: str,
    case_sensitive: bool = False,
    whole: bool = False,
) -> Dict[str, Any]:
    """Plan a find-and-replace across text values.

    Args:
        texts: Items with "handle" and "text".
        find: Text to look for (literal, not a regex).
        replace: Replacement text.
        case_sensitive: Match case exactly when True.
        whole: When True, only texts whose whole value equals `find` change.

    Returns:
        Dict with "changes" (list of handle/old/new) and "warnings".
    """
    if not find:
        raise ValueError("'find' must not be empty")

    flags = 0 if case_sensitive else re.IGNORECASE
    pattern = (
        re.compile(rf"^\s*{re.escape(find)}\s*$", flags)
        if whole
        else re.compile(re.escape(find), flags)
    )

    changes = []
    for item in texts:
        old = item["text"]
        if whole:
            new = replace if pattern.match(old) else old
        else:
            new = pattern.sub(lambda _m: replace, old)
        if new != old:
            changes.append({"handle": item["handle"], "old": old, "new": new})

    warnings = [] if changes else [f"No text contains '{find}'"]
    return {"changes": changes, "warnings": warnings}


def plan_renumber(
    texts: List[Dict[str, Any]],
    start: int,
    increment: int = 1,
    marker: str = "",
    prefix: str = "",
    suffix: str = "",
) -> Dict[str, Any]:
    """Plan a renumbering, e.g. inserting a parking bay into a numbered run.

    Every text that is exactly prefix + number + suffix with number >= start
    gets `increment` added. A text equal to `marker` (e.g. "NEW") becomes
    prefix + start + suffix. Each text is read once, so nothing shifts twice.
    Zero padding is kept ("007" -> "008").

    Removing a bay works too: start = first number after the gap, increment = -1.

    Args:
        texts: Items with "handle" and "text".
        start: First number that moves (and the number the marker takes).
        increment: Amount to add; may be negative.
        marker: Placeholder text for the new item, or "" for none.
        prefix: Text before the number, e.g. "P" for "P48".
        suffix: Text after the number.

    Returns:
        Dict with "changes", "warnings", and "summary".
    """
    if increment == 0:
        raise ValueError("'increment' must not be 0")

    number_re = re.compile(rf"^\s*{re.escape(prefix)}(\d+){re.escape(suffix)}\s*$")
    marker_norm = marker.strip().upper()

    changes = []
    marker_handles = []
    final_numbers: Dict[int, List[str]] = {}

    for item in texts:
        old = item["text"]
        handle = item["handle"]

        if marker_norm and old.strip().upper() == marker_norm:
            marker_handles.append(handle)
            new = f"{prefix}{start}{suffix}"
            changes.append({"handle": handle, "old": old, "new": new})
            final_numbers.setdefault(start, []).append(handle)
            continue

        match = number_re.match(old)
        if not match:
            continue

        digits = match.group(1)
        number = int(digits)
        if number >= start:
            new_number = number + increment
            if new_number < 0:
                raise ValueError(f"Renumbering would make {old!r} negative")
            new_digits = str(new_number).zfill(len(digits))
            new = f"{prefix}{new_digits}{suffix}"
            changes.append({"handle": handle, "old": old, "new": new})
            final_numbers.setdefault(new_number, []).append(handle)
        else:
            final_numbers.setdefault(number, []).append(handle)

    warnings = []
    if marker_norm and not marker_handles:
        warnings.append(f"No text equals the marker '{marker}'")
    if len(marker_handles) > 1:
        warnings.append(
            f"{len(marker_handles)} texts equal the marker '{marker}'; "
            "they would all get the same number"
        )
    duplicates = sorted(n for n, hs in final_numbers.items() if len(hs) > 1)
    if duplicates:
        shown = ", ".join(str(n) for n in duplicates[:10])
        warnings.append(f"Duplicate numbers after renumbering: {shown}")

    numbers = sorted(final_numbers)
    summary = {
        "texts_changed": len(changes),
        "lowest": numbers[0] if numbers else None,
        "highest": numbers[-1] if numbers else None,
    }
    return {"changes": changes, "warnings": warnings, "summary": summary}
