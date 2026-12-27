"""DXF translation engine.

Walks every layout and block definition of a DXF and translates TEXT, MTEXT, block
attributes and the default text of their definitions (ATTDEF), multileaders and dimension text
overrides with DeepL. The prompt of an ATTDEF (the question AutoCAD asks when the block is
inserted) is not on the drawing and is not translated.
Geometry is never touched. Dimensions, codes and tolerances are preserved, MTEXT formatting
is kept, and German labels that would overflow their box are abbreviated or shrunk.

DWG input is converted through the ODA File Converter when it is installed locally.
"""
from pathlib import Path
from typing import NamedTuple

import ezdxf
import deepl

from ..deepl_client import make_client  # honours REQUESTS_CA_BUNDLE / SSL_CERT_FILE
from .. import __version__ as ENGINE_VERSION
from ..dxf_raw import raw_fingerprints
from ..inventory import (ANON_DIMENSION, ANON_OTHER, ANON_TABLE, ANON_U, DIMENSION_TYPES,
                         MULTILEADER_TYPES, Inventory)
from ..manifest import (FAILED, NEEDS_REVIEW, PRESERVED, REVIEW_WHEN_KEPT, TRANSLATED,
                        UNSUPPORTED, UNSUPPORTED_WHEN_KEPT, LabelRecord, build_manifest,
                        sha256_of)
from ..mtext import count_stacks, format_displaced
from ..postconditions import DeliveryRejected, label_problem, rejection_message, validate
from ..telemetry import is_safety_text
from .classify import ClassifyMixin
from .context import ContextMixin
from .dwg import DwgMixin
from .mtext_format import MTextFormatMixin
from .overflow import OverflowMixin
from .rules import RulesMixin
from .translate_call import TranslateCallMixin
import logging
import os

logger = logging.getLogger(__name__)


class LabelPlan(NamedTuple):
    """What was decided about a label before anything is sent or written."""
    record: LabelRecord
    send: str | None = None         # the text for the translator; None: the record is already final
    context: str | None = None
    plain: str = ""
    symbol_prefix: str = ""
    approved: dict | None = None    # the approval of an earlier run that already answers it


def _same_file(first: Path, second: Path) -> bool:
    """True if the two paths name one file, however they are spelled (the second may not exist)."""
    try:
        if first.exists() and second.exists():
            return os.path.samefile(first, second)
    except OSError:
        pass
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))

class DWGDXFTranslator(RulesMixin, DwgMixin, OverflowMixin, MTextFormatMixin,
                       ClassifyMixin, ContextMixin, TranslateCallMixin):
    """The engine: walk the drawing once, decide and act on every label, check, deliver.

    The rules it applies and the helpers it uses live in the mixins, one concern each:
    rules.py, classify.py, translate_call.py, mtext_format.py, overflow.py, dwg.py.
    """

    def __init__(self, config=None):
        self.config = config or {}
        self.translator = make_client(self.config.get('deepl_api_key'))
        self.translated_count = 0
        self.skipped_count = 0
        # H1: expose DeepL/translation exceptions instead of silent log-only.
        # Per-entity catch-and-log still happens (drawing-resilience), but the count is
        # surfaced in _translate_dxf and an outage (failed>0 and translated==0) raises.
        self.failed_count = 0
        # Filled by _translate_dxf: one record per label, the manifest and the legacy gap counters.
        self.records = []
        self.manifest = None
        self.gap_counters = {}

        # Find ODA converter
        self.oda_path = self._find_oda_converter()
        if not self.oda_path:
            logger.debug("ODA File Converter not found - DXF only")

    def translate_document(self, input_path, output_path):
        """Translate DWG or DXF document"""
        input_file = Path(input_path)
        output_file = Path(output_path)
        if _same_file(input_file, output_file):
            # The original is never overwritten: a translation that goes wrong must not cost it.
            raise ValueError(
                f"The output path is the input drawing itself ({input_file}). Choose another "
                f"output name: CADlingua does not overwrite the original."
            )

        # Load the domain pack before any label: an error raised later, inside the per-label
        # handlers, would be logged and swallowed.
        self._domain()

        # Check if it's a DWG file
        if input_file.suffix.lower() == '.dwg':
            if not self.oda_path:
                raise Exception(
                    "Cannot process a .dwg: the ODA File Converter is not installed. Install it from "
                    "https://www.opendesign.com/guestfiles/oda_file_converter (its licence is "
                    "non-commercial unless you are an ODA member), set CADLINGUA_ODA_PATH if it is "
                    "in an unusual place, or export the drawing to DXF first."
                )
            return self._translate_dwg(input_file, output_file)
        else:
            # Process as DXF
            return self._translate_dxf(input_file, output_file)

    def _translate_dxf(self, input_file, output_file):
        """Translate DXF file (core translation logic)"""
        # Load DXF document. Its hash is taken now, before anything is written.
        input_sha256 = sha256_of(input_file)
        doc = ezdxf.readfile(str(input_file))
        self.translated_count = 0
        self.skipped_count = 0
        self.failed_count = 0
        self.records = []
        self.manifest = None
        # The baseline: the drawing saved as it is, before any change. The translated file is
        # compared with it object by object (same writer on both sides, so what differs is what
        # the engine changed). Saved first, so a bad output folder fails before any translation.
        output_file = Path(output_file)
        baseline = output_file.with_name(output_file.name + ".base.tmp")
        doc.saveas(str(baseline))
        try:
            return self._translate_loaded(doc, input_file, output_file, input_sha256, baseline)
        finally:
            try:
                os.remove(baseline)
            except OSError:
                pass

    def _translate_loaded(self, doc, input_file, output_file, input_sha256, baseline):
        """Translate the loaded document, check it and deliver it (or not)."""
        # pre-index rectangle bboxes from LWPOLYLINE so MTEXT
        # entities sitting inside them can shrink/wrap to fit the box.
        self._mtext_bbox_index = self._build_lwpolyline_bbox_index(doc) if not (
            getattr(self, "config", {}) or {}
        ).get("disable_bbox_fit") else {}

        # ONE walk over the document (layouts, named and anonymous blocks, attributes of nested
        # inserts, dimensions, multileaders, tables, proxies). The engine translates from these
        # slots and the report counts these same slots, so they cannot disagree.
        inventory = Inventory(doc, signatures=True)
        self.inventory = inventory
        before_texts = inventory.texts()       # captured now: the slots read the live entities
        self._neighbours = self._labels_by_container(inventory)
        # Decide about every label, translate each different text once, then write.
        plans = [self._plan_slot(slot) for slot in inventory]
        answers = self._translate_all((plan.send, plan.context) for plan in plans if plan.send is not None)
        records = [self._write_slot(slot, plan, plan.approved["text"]) if plan.approved
                   else plan.record if plan.send is None
                   else self._write_slot(slot, plan, answers[plan.send, plan.context])
                   for slot, plan in zip(inventory, plans)]
        self.records = records
        self.translated_count = sum(1 for r in records if r.action == "translated")
        self.skipped_count = sum(1 for r in records if r.action == "kept")
        self.failed_count = sum(1 for r in records if r.action == "failed")
        legacy = inventory.legacy_counters()
        self.gap_counters = {key: int(legacy[key]) for key in
                             ("proxy_entity_count", "anonymous_block_text_count", "gdt_lossy_count")}

        # H1: full DeepL outage = abort, BEFORE anything is written. Every label the engine sent
        # came back as an error, so there is no translation to deliver: no output file, and a
        # manifest that says so. (If at least one label was translated the partial result ships.)
        cfg = getattr(self, "config", {}) or {}
        outage = sum(1 for r in records if r.reason == "translator_error")
        if outage > 0 and self.translated_count == 0 and not cfg.get("ignore_translation_failures"):
            self.manifest = build_manifest(
                records=records, inventory=inventory, input_path=input_file, output_path=output_file,
                target_lang=cfg.get("target_lang"), demo=bool(cfg.get("demo")),
                engine_version=ENGINE_VERSION, validation=None, delivered=False, delivery="aborted",
                input_sha256=input_sha256,
            )
            raise RuntimeError(
                f"Translation failed for all {outage} translatable entities "
                f"(0 succeeded). Likely DeepL outage or invalid API key. Nothing was written. "
                f"Override with config['ignore_translation_failures']=True to ship partial output."
            )

        # Postconditions BEFORE delivering. A second walk of the document measures what really
        # changed; the drawing is saved under a temporary name and read back from disk, and only
        # if every check passes does it get the requested name.
        output_file = Path(output_file)
        pending = output_file.with_name(output_file.name + ".tmp")
        # Walk again BEFORE saving: ezdxf normalises some entities while it exports them, and
        # the two fingerprints must be taken in the same condition.
        after = Inventory(doc, signatures=True)
        after_texts = after.texts()
        self._save_document(doc, pending)
        try:
            raw = {"baseline_objects": raw_fingerprints(baseline), "saved_objects": raw_fingerprints(pending)}
        except (OSError, ValueError) as exc:
            raw = {"raw_error": str(exc)}       # reported as unverified, never as a plain pass
        validation = validate(inventory, before_texts, after, after_texts, records,
                              saved=Inventory(ezdxf.readfile(str(pending))), **raw)
        delivered = validation["status"] != "failed"     # passed, or passed_unverified
        rejected_copy = None
        if delivered:
            os.replace(pending, output_file)
        else:
            rejected_copy = output_file.with_name(f"{output_file.stem}.rejected{output_file.suffix}")
            os.replace(pending, rejected_copy)
        self.manifest = build_manifest(
            records=records, inventory=inventory, input_path=input_file, output_path=output_file,
            target_lang=cfg.get("target_lang"), demo=bool(cfg.get("demo")),
            engine_version=ENGINE_VERSION, validation=validation, delivered=delivered,
            input_sha256=input_sha256,
        )
        if cfg.get("deepl_context"):
            self.manifest["deepl_context"] = True
        if cfg.get("approved_translations"):
            self.manifest["reused_approvals"] = sum(1 for r in records if r.approved)
        if not delivered:
            self.manifest["rejected_output"] = str(rejected_copy)
            message = rejection_message(validation)
            logger.error(message)
            raise DeliveryRejected(message, self.manifest)
        logger.info(
            f"Translated {self.translated_count} text entities; "
            f"skipped {self.skipped_count}; failed {self.failed_count}"
        )
        if self.failed_count > 0 and self.translated_count > 0:
            logger.warning(
                f"Partial translation: {self.failed_count} entities failed "
                f"(out of {self.failed_count + self.translated_count} attempted). "
                f"Output DXF saved but incomplete."
            )
        return output_file

    def _save_document(self, doc, path):
        """Write the translated document (one place, so a test can stand in for a bad save)."""
        doc.saveas(str(path))

    # Not writable: why, by container kind (the slot's own note wins when it has one).
    _UNSUPPORTED_REASONS = {
        ANON_TABLE: "table_render_cache",
        ANON_DIMENSION: "dimension_render_cache",
        ANON_OTHER: "anonymous_block",
    }

    def _plan_slot(self, slot):
        """Decide about one label slot. Nothing is sent or written."""
        original = slot.read()
        record = LabelRecord(
            handle=slot.handle, container=slot.container, container_kind=slot.container_kind,
            entity_type=slot.entity_type, field=slot.field, owner_handle=slot.owner_handle,
            original=original, final=original,
        )
        if slot.kind == "opaque":
            # Text that cannot be read at all (proxy entity, table without its render block).
            record.state, record.reason = UNSUPPORTED, slot.note or "unreadable"
            return LabelPlan(record)

        plain = slot.visible(original)
        record.safety = is_safety_text(plain)
        # generalization: if MTEXT uses an AMGDT-class symbol font, the plain-text leading
        # char may be a glyph (e.g. `q` → ℄ centerline). Stash it so DeepL doesn't merge
        # `qCONVEYOR` into one technical token.
        symbol_prefix = ""
        if (slot.kind == "mtext" and self._has_symbol_font(original)
                and self._SYMBOL_PREFIX_RX.match(plain)):
            symbol_prefix = plain[0]
            plain = plain[1:]

        translate, why = self._classify_text(plain)

        if slot.note == "gdt_frame":
            record.state, record.reason = PRESERVED, "gdt_frame"
            return LabelPlan(record)
        if not slot.writable:
            if translate or why in REVIEW_WHEN_KEPT or why in UNSUPPORTED_WHEN_KEPT:
                record.state = UNSUPPORTED
                record.reason = slot.note or self._UNSUPPORTED_REASONS.get(slot.container_kind, "not_writable")
            else:
                record.state, record.reason = PRESERVED, why
            return LabelPlan(record)
        # What a person approved for this text wins over the translator and over the rules that keep
        # a short word because nobody has looked at it.
        approved = (getattr(self, "config", {}) or {}).get("approved_translations", {}).get(slot.visible(original).strip())
        if approved and (translate or why in REVIEW_WHEN_KEPT):
            return LabelPlan(record, plain=plain, approved=approved)
        if not translate:
            record.action = "kept"
            if why in UNSUPPORTED_WHEN_KEPT:
                record.state = UNSUPPORTED
            elif why in REVIEW_WHEN_KEPT:
                record.state = NEEDS_REVIEW
            else:
                record.state = PRESERVED
            record.reason = why
            return LabelPlan(record)

        return LabelPlan(record, plain if slot.kind == "mtext" else original,
                         self._context_for(slot, plain), plain, symbol_prefix)

    def _write_slot(self, slot, plan, answer):
        """Check the answer for one label and write it; return its record (exactly one state)."""
        record, plain = plan.record, plan.plain
        original = record.original
        try:
            if isinstance(answer, Exception):
                raise answer
            if slot.kind == "mtext":
                result_text = plan.symbol_prefix + answer
                # apply industrial-German abbreviations if translation length expansion is
                # likely to overflow the box. Apply BEFORE _preserve_mtext_format so format
                # codes still wrap correctly.
                cfg = getattr(self, "config", {}) or {}
                if (not cfg.get("disable_overflow_abbreviations") and not plan.approved
                        and len(result_text) > len(plain) * 1.3):
                    result_text = self._apply_overflow_abbreviations(result_text)
                # Replace text while preserving formatting codes
                final = self._preserve_mtext_format(original, plain, result_text)
            else:
                result_text = None
                # An approval has no outer blanks: the label keeps its own.
                final = original.replace(original.strip(), answer, 1) if plan.approved else answer
        except Exception as e:
            logger.error(f"Translation error for {slot.entity_type}: {e}")
            record.action = "failed"
            record.state, record.reason, record.detail = FAILED, "translator_error", str(e)[:300]
            return record

        # Guard for this one label: an answer that is empty, keeps a protection tag or changes a
        # number, code, unit or tolerance is not written. The label stays as it was (`failed`),
        # so one bad answer costs one label and not the drawing.
        problem = label_problem(slot.visible(original), slot.visible(final), original, final)
        if problem:
            record.action = "failed"
            record.state, record.reason = FAILED, problem[0]
            record.detail = f"{problem[1]}; answer not written: {final!r}"[:400]
            logger.warning(f"Translation of {slot.entity_type} {slot.handle} not written: {problem[1]}")
            return record

        if final == original and plan.approved:
            record.action = "kept"
            record.state, record.reason, record.approved = PRESERVED, "approved", plan.approved
            return record

        if final == original:
            # The translator answered with the same text (it may already be in the target
            # language, or be a name). Nothing changed, so it is not "translated": a person looks.
            record.action = "kept"
            record.state, record.reason = NEEDS_REVIEW, "unchanged_by_translator"
            return record

        slot.write(final)
        record.final = final
        record.action = "translated"
        if slot.entity_type == "MTEXT":
            # shrink char_height if the translation is still significantly longer
            # (after abbreviations) to prevent overflow; the manifest declares the change.
            cfg = getattr(self, "config", {}) or {}
            if not cfg.get("disable_overflow_shrink"):
                entity = slot.entity
                before = (entity.dxf.get("char_height", None), entity.dxf.get("width", None))
                self._shrink_for_overflow(entity, plain, result_text)
                after = (entity.dxf.get("char_height", None), entity.dxf.get("width", None))
                changed = {name: [old, new] for name, old, new
                           in zip(("char_height", "width"), before, after) if old != new}
                if changed:
                    record.adjustments = changed

        # Written, but does a person have to look? First match is the reason, the rest are notes.
        review = []
        if slot.kind == "mtext" and count_stacks(original):
            review.append("stacked_tolerance_flattened")
        if slot.kind == "mtext" and format_displaced(original, final):
            review.append("inline_format_moved")
        if slot.entity_type in DIMENSION_TYPES and slot.has_render_cache:
            review.append("dimension_block_not_regenerated")
        if slot.container_kind == ANON_U:
            review.append("anonymous_u_block")
        if slot.entity_type in MULTILEADER_TYPES:
            review.append("multileader_unverified")
        if record.safety and not plan.approved:
            review.append("safety_text")
        if review:
            record.state, record.reason, record.notes = NEEDS_REVIEW, review[0], review[1:]
        else:
            record.state, record.reason = TRANSLATED, "approved" if plan.approved else "translated"
            record.approved = plan.approved
        return record

# Alias for compatibility with GUI
DXFTranslator = DWGDXFTranslator
