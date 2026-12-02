"""
Text mixin for AutoCAD adapter.

Reads and edits existing single-line TEXT and MTEXT in model space.
"""

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional

logger = logging.getLogger(__name__)

TEXT_OBJECT_NAMES = {"AcDbText": "TEXT", "AcDbMText": "MTEXT"}


class TextMixin:
    """Mixin for listing and editing text entities."""

    if TYPE_CHECKING:

        def _validate_connection(self) -> None: ...

        def _get_document(self, operation: str = "operation") -> Any: ...

        def refresh_view(self) -> bool: ...

    def list_texts(
        self,
        layer: Optional[str] = None,
        contains: Optional[str] = None,
        text_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List TEXT and MTEXT in model space.

        Args:
            layer: Only this layer (case-insensitive) when given.
            contains: Only texts containing this string (case-insensitive).
            text_type: "TEXT" or "MTEXT" to limit the type.

        Returns:
            List of dicts: handle, type, text, layer, height, x, y.
        """
        self._validate_connection()
        document = self._get_document("list_texts")

        layer_upper = layer.upper() if layer else None
        contains_upper = contains.upper() if contains else None
        type_upper = text_type.upper() if text_type else None

        results: List[Dict[str, Any]] = []
        for entity in document.ModelSpace:
            try:
                kind = TEXT_OBJECT_NAMES.get(str(entity.ObjectName))
                if not kind:
                    continue
                if type_upper and kind != type_upper:
                    continue
                if layer_upper and str(entity.Layer).upper() != layer_upper:
                    continue
                value = str(entity.TextString)
                if contains_upper and contains_upper not in value.upper():
                    continue
                point = entity.InsertionPoint
                results.append(
                    {
                        "handle": str(entity.Handle),
                        "type": kind,
                        "text": value,
                        "layer": str(entity.Layer),
                        "height": round(float(entity.Height), 4),
                        "x": round(float(point[0]), 4),
                        "y": round(float(point[1]), 4),
                    }
                )
            except Exception as e:  # skip unreadable entities, keep going
                logger.debug(f"Skipping entity while listing text: {e}")

        logger.info(f"Listed {len(results)} text entities")
        return results

    def set_text_values(self, changes: Dict[str, str]) -> Dict[str, Any]:
        """Set new values on text entities as one undo step.

        Args:
            changes: Map of handle -> new text value.

        Returns:
            Dict with "changed" count and "failed" list of handle/error.
        """
        self._validate_connection()
        document = self._get_document("set_text_values")

        changed = 0
        failed: List[Dict[str, str]] = []

        document.StartUndoMark()
        try:
            for handle, value in changes.items():
                try:
                    entity = document.HandleToObject(handle)
                    if str(entity.ObjectName) not in TEXT_OBJECT_NAMES:
                        failed.append({"handle": handle, "error": "not TEXT or MTEXT"})
                        continue
                    entity.TextString = value
                    changed += 1
                except Exception as e:
                    failed.append({"handle": handle, "error": str(e)})
        finally:
            document.EndUndoMark()

        self.refresh_view()
        logger.info(f"Changed {changed} texts, {len(failed)} failed")
        return {"changed": changed, "failed": failed}
