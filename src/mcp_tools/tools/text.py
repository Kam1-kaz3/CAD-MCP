"""
Unified text tool: list, edit, find-and-replace and renumber TEXT/MTEXT.

Write actions are preview-only unless the line ends with "apply", so the
assistant can show a plan first and the user approves the change.

SHORTHAND FORMAT (one per line):
    list|layer=X|contains=Y|type=TEXT          → list|layer=P-PARK-NUMB
    set|handle|value|apply                      → set|2A4F|LIVING|apply
    replace|find|with|layer=X|case=1|whole=1|apply
                                                → replace|REV B|REV C|apply
    renumber|layer|start|by=1|marker=NEW|prefix=|suffix=|apply
                                                → renumber|P-PARK-NUMB|48|marker=NEW
"""

import json
import logging
from typing import Any, Dict

from mcp_tools.decorators import cad_tool, get_current_adapter
from mcp_tools.text_logic import (
    as_bool,
    parse_text_ops,
    plan_find_replace,
    plan_renumber,
)

logger = logging.getLogger(__name__)

PREVIEW_LIMIT = 50


def _list(op: Dict[str, Any]) -> Dict[str, Any]:
    texts = get_current_adapter().list_texts(
        layer=op.get("layer") or None,
        contains=op.get("contains") or None,
        text_type=op.get("type") or None,
    )
    limit = int(op.get("limit", 500))
    return {
        "success": True,
        "count": len(texts),
        "texts": texts[:limit],
        "truncated": len(texts) > limit,
    }


def _finish(plan: Dict[str, Any], op: Dict[str, Any]) -> Dict[str, Any]:
    """Preview a plan, or apply it when the op says apply."""
    changes = plan["changes"]
    result: Dict[str, Any] = {
        "success": True,
        "applied": False,
        "would_change": len(changes),
        "preview": changes[:PREVIEW_LIMIT],
        "warnings": plan.get("warnings", []),
    }
    if "summary" in plan:
        result["summary"] = plan["summary"]
    if len(changes) > PREVIEW_LIMIT:
        result["preview_note"] = f"Showing {PREVIEW_LIMIT} of {len(changes)} changes"

    if not op["apply"]:
        result["next_step"] = (
            "Preview only. Repeat the same line with |apply to make the change."
        )
        return result
    if not changes:
        return result

    outcome = get_current_adapter().set_text_values(
        {c["handle"]: c["new"] for c in changes}
    )
    result.update(
        applied=True,
        changed=outcome["changed"],
        failed=outcome["failed"],
        success=not outcome["failed"],
        undo="One U (or UNDO 1) reverts this whole change.",
    )
    return result


def _set(op: Dict[str, Any]) -> Dict[str, Any]:
    matches = [
        t
        for t in get_current_adapter().list_texts()
        if t["handle"].upper() == op["handle"].upper()
    ]
    if not matches:
        return {"success": False, "error": f"No TEXT/MTEXT with handle {op['handle']}"}
    current = matches[0]
    plan = {
        "changes": [
            {"handle": current["handle"], "old": current["text"], "new": op["value"]}
        ]
    }
    return _finish(plan, op)


def _replace(op: Dict[str, Any]) -> Dict[str, Any]:
    texts = get_current_adapter().list_texts(layer=op.get("layer") or None)
    plan = plan_find_replace(
        texts,
        find=op["find"],
        replace=op["with"],
        case_sensitive=as_bool(op.get("case", "0")),
        whole=as_bool(op.get("whole", "0")),
    )
    return _finish(plan, op)


def _renumber(op: Dict[str, Any]) -> Dict[str, Any]:
    texts = get_current_adapter().list_texts(layer=op["layer"])
    if not texts:
        return {"success": False, "error": f"No TEXT/MTEXT on layer {op['layer']}"}
    plan = plan_renumber(
        texts,
        start=int(op["start"]),
        increment=int(op.get("by", 1)),
        marker=op.get("marker", ""),
        prefix=op.get("prefix", ""),
        suffix=op.get("suffix", ""),
    )
    return _finish(plan, op)


TEXT_DISPATCH = {"list": _list, "set": _set, "replace": _replace, "renumber": _renumber}


def register_text_tools(mcp) -> None:
    """Register the manage_text tool with FastMCP."""

    @cad_tool(mcp, "manage_text")
    def manage_text(operations: str) -> str:
        """
        Read and edit existing TEXT and MTEXT in model space.

        Changes are PREVIEW ONLY unless the line ends with |apply.
        Always preview first, show the user the plan, and apply only after
        they approve. Each applied line is one undo step.

        Args:
            operations: Operations in SHORTHAND format (one per line):

                list|layer=X|contains=Y|type=TEXT|limit=500
                    → list|layer=P-PARK-NUMB
                set|handle|new value|apply
                    → set|2A4F|LIVING ROOM|apply
                replace|find|with|layer=X|case=1|whole=1|apply
                    → replace|REV B|REV C|layer=A-ANNO
                renumber|layer|start|by=1|marker=NEW|prefix=P|suffix=|apply
                    → renumber|P-PARK-NUMB|48|marker=NEW

                renumber: texts that are exactly prefix+number+suffix with
                number >= start get "by" added (zero padding kept); the
                marker text becomes start. Each text is read once, so
                nothing moves twice. To close a gap after deleting bay 48:
                renumber|P-PARK-NUMB|49|by=-1

        Returns:
            JSON with per-operation results, previews and warnings
        """
        try:
            ops = parse_text_ops(operations)
        except ValueError as e:
            return json.dumps({"success": False, "error": str(e)}, indent=2)

        results = []
        for i, op in enumerate(ops):
            try:
                result = TEXT_DISPATCH[op["action"]](op)
            except Exception as e:
                logger.error(f"Error in text op {i} ({op['action']}): {e}")
                result = {"success": False, "error": str(e)}
            results.append({"index": i, "action": op["action"], **result})

        return json.dumps(
            {
                "total": len(ops),
                "succeeded": sum(1 for r in results if r.get("success")),
                "results": results,
            },
            indent=2,
        )
