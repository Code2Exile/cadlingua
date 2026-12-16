"""Keeping a longer translation inside its box: abbreviations and MTEXT shrink-to-fit."""
import logging

logger = logging.getLogger(__name__)


class OverflowMixin:
    def _apply_overflow_abbreviations(self, text):
        """Apply industrial-German abbreviations when text is over-long (case-insensitive)."""
        if not text:
            return text
        out = text
        for pattern, replacement in self._merged_overflow_abbreviations():
            # Case-insensitive replace preserving the leading/trailing whitespace.
            idx = out.upper().find(pattern.upper())
            while idx >= 0:
                out = out[:idx] + replacement + out[idx + len(pattern):]
                idx = out.upper().find(pattern.upper(), idx + len(replacement))
        return out

    def _build_lwpolyline_bbox_index(self, doc):
        """Index every closed rectangular LWPOLYLINE in modelspace + blocks
        by its bounding box. Used at write-time to detect MTEXT contained
        inside a fixed rectangle (e.g. a label box in a title block).

        Returns: list of (xmin, ymin, xmax, ymax) tuples.
        """
        boxes = []
        try:
            for layout in doc.layouts:
                for e in layout:
                    if e.dxftype() != "LWPOLYLINE":
                        continue
                    try:
                        pts = [(p[0], p[1]) for p in e.get_points("xy")]
                    except Exception:
                        continue
                    if len(pts) < 4:
                        continue
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    boxes.append((min(xs), min(ys), max(xs), max(ys)))
        except Exception as e:
            logger.debug(f"_build_lwpolyline_bbox_index failed: {e}")
        return boxes

    def _bbox_for_mtext(self, entity):
        """Return (width, height) of the smallest LWPOLYLINE rectangle
        containing the MTEXT insertion point, or (None, None)."""
        boxes = getattr(self, "_mtext_bbox_index", None) or []
        if not boxes:
            return (None, None)
        try:
            insert = getattr(entity.dxf, "insert", None)
            if insert is None:
                return (None, None)
            x, y = insert[0], insert[1]
        except Exception:
            return (None, None)
        candidates = [
            (xmax - xmin, ymax - ymin)
            for (xmin, ymin, xmax, ymax) in boxes
            if xmin <= x <= xmax and ymin <= y <= ymax
        ]
        if not candidates:
            return (None, None)
        return min(candidates, key=lambda wh: wh[0] * wh[1])

    def _shrink_for_overflow(self, entity, orig_plain, translated_plain):
        """Reduce MTEXT char_height proportionally to length expansion to keep text
        from overflowing the original bounding box.

        German text is often 1.3-2x longer than the Spanish or English source.
        Strategy: scale char_height by sqrt(orig/translated). Floor at 65% of
        original (no smaller, even for >2x ratios). Skip if ratio <= 1.3.
        """
        try:
            if not orig_plain or not translated_plain:
                return
            ratio = len(translated_plain) / len(orig_plain)
            if ratio <= 1.3:
                return
            current = getattr(entity.dxf, "char_height", 0) or 0
            if current <= 0:
                return
            import math
            scale = max(math.sqrt(1.0 / ratio), 0.65)
            entity.dxf.char_height = current * scale

            # if MTEXT lives inside a LWPOLYLINE rectangle,
            # set MTEXT.width to the rect width so DeepL line-wrap honors the
            # box.
            bbox_w, bbox_h = self._bbox_for_mtext(entity)
            if bbox_w and hasattr(entity.dxf, "width"):
                cur_w = getattr(entity.dxf, "width", 0) or 0
                if cur_w == 0 or cur_w > bbox_w * 1.05:
                    entity.dxf.width = bbox_w * 0.95
        except Exception as e:
            logger.debug(f"_shrink_for_overflow failed (non-fatal): {e}")
