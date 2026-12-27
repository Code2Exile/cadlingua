"""One walk over a DXF document, shared by the engine, the telemetry and the validator.

`Inventory(doc)` visits every block definition once. In ezdxf the layouts (model space and
paper spaces) are blocks too, so one loop over `doc.blocks` reaches every entity exactly once:
layouts, named blocks, anonymous blocks, and through them nested inserts and their attributes.

Every place that holds label text becomes a `Slot`: where it is (handle, container), what it is
(entity type, field), whether the engine may write it, and how to read and write it. The engine
translates from these slots and the telemetry counts from them, so the two cannot disagree about
what a drawing contains.

With `signatures=True` the same walk also fingerprints every entity (all its DXF tags except the
label text), which is what the post-translation validator compares before and after.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import blake2b
from typing import Any, Iterator

from ezdxf import DXFError
from ezdxf.lldxf.tagwriter import TagCollector

from .mtext import count_stacks, mtext_plain

# Container kinds.
LAYOUT = "layout"
BLOCK = "block"
ANON_U = "anonymous_u"            # *U: anonymous content block, the engine translates it
ANON_TABLE = "anonymous_table"    # *T: render cache of an ACAD_TABLE
ANON_DIMENSION = "anonymous_dimension"  # *D: render cache of a DIMENSION
ANON_OTHER = "anonymous_other"    # any other '*' block (*X hatch, *E, ...)

WRITABLE_CONTAINERS = frozenset({LAYOUT, BLOCK, ANON_U})

PROXY_TYPES = frozenset({"ACAD_PROXY_ENTITY", "ACAD_PROXY_OBJECT"})
DIMENSION_TYPES = frozenset({"DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION"})
MULTILEADER_TYPES = frozenset({"MULTILEADER", "MLEADER"})
TEXT_TYPES = frozenset({"TEXT", "ATTDEF"})

# Entity types known to carry no label text (group code 1 there, if any, is not a label:
# ACIS data, a plot style name, a light name). Anything outside this set and outside the handled
# text types is probed for a code-1 string, so an unknown text entity cannot pass in silence.
NO_LABEL_TYPES = frozenset({
    "LINE", "POINT", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE", "VERTEX",
    "SEQEND", "SOLID", "TRACE", "3DFACE", "HATCH", "MPOLYGON", "INSERT", "LEADER", "MLINE", "RAY",
    "XLINE", "VIEWPORT", "IMAGE", "WIPEOUT", "HELIX", "MESH", "3DSOLID", "BODY", "REGION",
    "SURFACE", "EXTRUDEDSURFACE", "LOFTEDSURFACE", "REVOLVEDSURFACE", "SWEPTSURFACE",
    "PLANESURFACE", "NURBSSURFACE", "SHAPE", "OLE2FRAME", "PDFUNDERLAY", "DWFUNDERLAY",
    "DGNUNDERLAY", "LIGHT", "SUN", "ACAD_TABLE",
})

# Group codes that hold the label text of an entity (left out of its fingerprint).
_TEXT_CODES = {
    "TEXT": frozenset({1}), "ATTRIB": frozenset({1}), "ATTDEF": frozenset({1}),
    "MTEXT": frozenset({1, 3}),
    "DIMENSION": frozenset({1}), "ARC_DIMENSION": frozenset({1}),
    "LARGE_RADIAL_DIMENSION": frozenset({1}),
}


def is_layout_block(name: str | None) -> bool:
    low = (name or "").lower()
    return low.startswith("*model_space") or low.startswith("*paper_space")


def is_translated_anonymous_block(name: str | None) -> bool:
    """Anonymous `*U` content blocks: the engine translates their text.

    Every other anonymous block stays untouched. `*T` (AutoCAD table) and `*D` (dimension) blocks
    are only a render cache: AutoCAD rebuilds them from the ACAD_TABLE cells and the DIMENSION
    override, which ezdxf cannot edit reliably, so translating the cache alone would be lost on
    the next edit.
    """
    return (name or "").lower().startswith("*u")


def container_kind(name: str | None) -> str:
    name = name or ""
    if is_layout_block(name):
        return LAYOUT
    if not name.startswith("*"):
        return BLOCK
    low = name.lower()
    if low.startswith("*u"):
        return ANON_U
    if low.startswith("*t"):
        return ANON_TABLE
    if low.startswith("*d"):
        return ANON_DIMENSION
    return ANON_OTHER


@dataclass
class Slot:
    """One place in the drawing that holds label text."""

    handle: str
    entity_type: str
    field: str               # "text" | "content" | "block_attrib[n]"
    kind: str                # "text" (plain string) | "mtext" (inline codes) | "opaque" (unreadable)
    container: str           # "layout:<name>" | "block:<name>"
    container_kind: str
    writable: bool           # the engine may write here
    entity: Any = field(repr=False, compare=False, default=None)
    owner_handle: str | None = None      # the INSERT of an ATTRIB
    note: str | None = None              # why it is not writable, or what to watch
    has_render_cache: bool = False       # DIMENSION drawn from a *D block that is not rebuilt
    index: int = -1                      # MULTILEADER block attribute index
    fixed_text: str | None = None        # text read from the raw tags of an unknown entity type

    @property
    def key(self) -> tuple[str, str]:
        return (self.handle, self.field)

    def read(self) -> str | None:
        e = self.entity
        if self.kind == "opaque":
            return None
        if self.fixed_text is not None:
            return self.fixed_text
        if self.entity_type == "MTEXT":
            return e.text
        if self.entity_type in MULTILEADER_TYPES:
            if self.field == "content":
                return e.context.mtext.default_content
            return e.block_attribs[self.index].text
        if self.entity_type == "TOLERANCE":
            return e.dxf.get("content", "")
        return e.dxf.get("text", "")

    def write(self, value: str) -> None:
        if not self.writable:
            raise ValueError(f"slot {self.key} in {self.container} is not writable ({self.note})")
        e = self.entity
        if self.entity_type == "MTEXT":
            e.text = value
        elif self.entity_type in MULTILEADER_TYPES and self.field == "content":
            e.context.mtext.default_content = value
        else:
            e.dxf.text = value

    def visible(self, raw: str | None) -> str:
        """What a person reads: inline MTEXT codes removed."""
        if raw is None:
            return ""
        return mtext_plain(raw) if self.kind == "mtext" else raw.strip()


class Inventory:
    """Everything one walk over the document finds."""

    def __init__(self, doc, signatures: bool = False) -> None:
        self.slots: list[Slot] = []
        self.signatures: dict[str, tuple[str, bytes | None, tuple]] | None = {} if signatures else None
        self.entity_count = 0
        self.unsigned_count = 0            # entities that could not be fingerprinted
        self.empty_text_count = 0          # text entities with nothing to read
        self.dimension_without_override_count = 0   # the dimension shows its measurement
        self.block_names: list[str] = []
        # Legacy gap counters (kept for the old summary keys and headers).
        self.proxy_entity_count = 0
        self.unreadable_objects: list[dict] = []    # proxies outside the blocks (OBJECTS section)
        self.proxy_layers: set[str] = set()
        self.anonymous_block_text_count = 0
        self.gdt_lossy_count = 0
        self._walk(doc)

    # -- walk ------------------------------------------------------------------------------
    def _walk(self, doc) -> None:
        layout_names: dict[str, str] = {}
        try:
            for layout in doc.layouts:
                layout_names[layout.block_record.dxf.name] = layout.name
        except Exception:
            layout_names = {}
        self._blocks_with_text = {
            b.name for b in doc.blocks
            if any(e.dxftype() in ("TEXT", "MTEXT", "ATTDEF") for e in b)
        }
        for block in doc.blocks:
            name = block.name or ""
            self.block_names.append(name)
            kind = container_kind(name)
            if kind == LAYOUT:
                container = f"layout:{layout_names.get(name, name)}"
            else:
                container = f"block:{name}"
            legacy_gap = kind in (ANON_TABLE, ANON_DIMENSION, ANON_OTHER)
            for entity in block:
                self._visit(entity, container, kind, legacy_gap)
        # Proxy objects live outside the blocks (OBJECTS section): count them from the database.
        # The ones drawn in a block already have a slot; the rest are listed by handle, so the
        # counter never names something the manifest does not show.
        drawn = {slot.handle for slot in self.slots if slot.entity_type in PROXY_TYPES}
        try:
            for entity in doc.entitydb.values():
                if entity.dxftype() in PROXY_TYPES:
                    self.proxy_entity_count += 1
                    handle = str(entity.dxf.get("handle", "") or "")
                    if handle not in drawn:
                        self.unreadable_objects.append({"handle": handle, "type": entity.dxftype()})
                    layer = entity.dxf.get("layer", None) if hasattr(entity, "dxf") else None
                    if layer:
                        self.proxy_layers.add(str(layer))
        except Exception:
            pass

    def _slot(self, entity, entity_type, fld, kind, container, ckind, *, writable=True, note=None,
              owner=None, cache=False, index=-1, fixed_text=None) -> Slot:
        slot = Slot(
            handle=str(entity.dxf.handle), entity_type=entity_type, field=fld, kind=kind,
            container=container, container_kind=ckind,
            writable=writable and ckind in WRITABLE_CONTAINERS,
            entity=entity, owner_handle=owner, note=note, has_render_cache=cache, index=index,
            fixed_text=fixed_text,
        )
        self.slots.append(slot)
        return slot

    def _visit(self, entity, container: str, ckind: str, legacy_gap: bool) -> None:
        etype = entity.dxftype()
        self.entity_count += 1
        self._sign(entity)

        if etype in TEXT_TYPES:
            if legacy_gap:
                self.anonymous_block_text_count += 1
            if (entity.dxf.get("text", "") or "").strip():
                self._slot(entity, etype, "text", "text", container, ckind)
            else:
                self.empty_text_count += 1
        elif etype == "MTEXT":
            if legacy_gap:
                self.anonymous_block_text_count += 1
            raw = entity.text or ""
            self.gdt_lossy_count += count_stacks(raw)
            if mtext_plain(raw):
                self._slot(entity, etype, "text", "mtext", container, ckind)
            else:
                self.empty_text_count += 1
        elif etype == "INSERT":
            for attrib in getattr(entity, "attribs", ()):
                self.entity_count += 1
                self._sign(attrib)
                if not (attrib.dxf.get("text", "") or "").strip():
                    self.empty_text_count += 1
                    continue
                embedded = bool(getattr(attrib, "has_embedded_mtext_entity", False))
                self._slot(attrib, "ATTRIB", "text", "text", container, ckind,
                           writable=not embedded, owner=str(entity.dxf.handle),
                           note="multiline_attribute" if embedded else None)
        elif etype in DIMENSION_TYPES:
            text = entity.dxf.get("text", "") or ""
            if text.strip() and text != "<>":
                geometry = entity.dxf.get("geometry", None)
                self._slot(entity, etype, "text", "text", container, ckind,
                           cache=bool(geometry and geometry in self._blocks_with_text))
            else:
                self.dimension_without_override_count += 1
        elif etype in MULTILEADER_TYPES:
            context = getattr(entity, "context", None)
            mtext = getattr(context, "mtext", None)
            if mtext is not None and mtext_plain(getattr(mtext, "default_content", "") or ""):
                self._slot(entity, etype, "content", "mtext", container, ckind)
            for index, attrib in enumerate(getattr(entity, "block_attribs", ()) or ()):
                if (getattr(attrib, "text", "") or "").strip():
                    self._slot(entity, etype, f"block_attrib[{index}]", "text", container, ckind,
                               writable=False, note="multileader_block_attribute", index=index)
        elif etype == "TOLERANCE":
            if (entity.dxf.get("content", "") or "").strip():
                self._slot(entity, etype, "content", "text", container, ckind,
                           writable=False, note="gdt_frame")
        elif etype == "ACAD_TABLE":
            geometry = entity.dxf.get("geometry", None)
            if not (geometry and geometry in self._blocks_with_text):
                # No render block to read the cells from: the table text is out of reach.
                self._slot(entity, etype, "cells", "opaque", container, ckind,
                           writable=False, note="table_without_render_block")
        elif etype in PROXY_TYPES:
            self._slot(entity, etype, "proxy", "opaque", container, ckind,
                       writable=False, note="proxy_entity")
        elif etype == "POLYLINE":
            for vertex in getattr(entity, "vertices", ()):
                self._sign(vertex)
        elif etype not in NO_LABEL_TYPES:
            # Unknown entity type: if it exports a primary text value (group code 1), it may be
            # a label. It is listed with that text and never written.
            texts = [str(tag.value) for tag in _tags(entity) or ()
                     if tag.code == 1 and str(tag.value).strip()]
            if texts:
                self._slot(entity, etype, "text", "text", container, ckind, writable=False,
                           note="unhandled_entity_type", fixed_text=" ".join(texts))

    # -- fingerprints ----------------------------------------------------------------------
    def _sign(self, entity) -> None:
        if self.signatures is None:
            return
        etype = entity.dxftype()
        handle = str(entity.dxf.handle)
        tags = _tags(entity)
        if tags is None:
            self.unsigned_count += 1
            self.signatures[handle] = (etype, None, ())
            return
        text_codes = _TEXT_CODES.get(etype, frozenset())
        is_mtext = etype == "MTEXT"
        is_mleader = etype in MULTILEADER_TYPES
        skip_height = skip_width = is_mtext     # first 40/41 only: char height and width
        digest = blake2b(digest_size=8)
        for position, tag in enumerate(tags):
            code = tag.code
            if code == 0 and position:
                break       # sub-entities (ATTRIB, VERTEX, SEQEND) follow: each has its own fingerprint
            if code in text_codes:
                continue
            if is_mtext and code == 40 and skip_height:
                skip_height = False
                continue
            if is_mtext and code == 41 and skip_width:
                skip_width = False
                continue
            if is_mleader and code == 304 and not str(tag.value).endswith("{"):
                continue    # the MTEXT content; "LEADER_LINE{" is structure and stays in
            digest.update(repr((code, tag.value)).encode("utf-8", "backslashreplace"))
        extra = (entity.dxf.get("char_height", None), entity.dxf.get("width", None)) if is_mtext else ()
        self.signatures[handle] = (etype, digest.digest(), extra)

    # -- views -----------------------------------------------------------------------------
    def texts(self) -> dict[tuple[str, str], str | None]:
        """Label text of every slot as it is in the document right now."""
        return {slot.key: slot.read() for slot in self.slots}

    def __iter__(self) -> Iterator[Slot]:
        return iter(self.slots)

    def legacy_counters(self) -> dict:
        return {
            "proxy_entity_count": self.proxy_entity_count,
            "proxy_layers": sorted(self.proxy_layers),
            "anonymous_block_text_count": self.anonymous_block_text_count,
            "gdt_lossy_count": self.gdt_lossy_count,
        }


def _tags(entity):
    try:
        return TagCollector.dxftags(entity)
    except Exception:
        return None


def attribute(entity, name: str) -> Any:
    """A DXF attribute, or None: ezdxf raises for the ones the entity type does not have."""
    try:
        return entity.dxf.get(name, None)
    except (DXFError, AttributeError):
        return None


def text_position(entity) -> list[float] | None:
    """Where the text is, in the coordinates of its container."""
    point = None
    if entity.dxftype() in ("TEXT", "ATTRIB", "ATTDEF") and (attribute(entity, "halign") or attribute(entity, "valign")):
        point = attribute(entity, "align_point")        # aligned text: `insert` is only a cache
    if point is None:
        point = attribute(entity, "text_midpoint" if entity.dxftype() in DIMENSION_TYPES else "insert")
    if point is None:
        mtext = getattr(getattr(entity, "context", None), "mtext", None)
        point = getattr(mtext, "insert", None)
    return [round(float(value), 4) for value in tuple(point)[:2]] if point is not None else None
