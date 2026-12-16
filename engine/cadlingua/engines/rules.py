"""What the engine keeps verbatim and what it treats as language: preserve patterns, stopwords,
short words and overflow abbreviations, each merged with the domain pack and the config."""
import re

from ..domain_pack import check_domain_pack


class RulesMixin:
    UNIT_RX = (
        r"(mm|cm|m|degC|deg|kg/h|kg/s|kg|MPa|Pa|bar|kW/h|kW|V|A|Hz|rpm|"
        r"m3/h|m3/min|m3|m2|Nm3/h|Nm3|l/min|l/h|l|ml|t/h|t/min|t|h|min|s|%)"
    )

    # Short uppercase words that DO need translation bypass the conservative <=4-char preservation
    # guard. The core carries none: which cajetin words they are depends on the language pair, so
    # they come from a domain pack ("short_translatable_words": ["PESO", ...]) or from the config
    # (cfg["short_translatable_words"]). See public_corpus/domains/titleblock_es_de.json.
    SHORT_TRANSLATABLE_WORDS = frozenset()

    # Fixed answers for words DeepL will not translate alone, keyed (SOURCE_WORD, TARGET_LANG):
    # domain pack or config, as {"DE|DE": "VON"}.
    SHORT_DIRECT_TRANSLATIONS = {}

    def _merged_short_translatable_words(self):
        """Class default (empty) + domain pack + per-project config extension."""
        cfg = getattr(self, "config", {}) or {}
        extra = list(self._domain().get("short_translatable_words") or ()) + list(
            cfg.get("short_translatable_words") or ())
        return self.SHORT_TRANSLATABLE_WORDS | {str(w).upper() for w in extra}

    def _merged_short_direct_translations(self):
        """Class default + domain pack + config map. Keys may be tuples, 2-element lists or, from
        JSON, strings "SOURCE_WORD|TARGET_LANG"; the config wins over the pack."""
        cfg = getattr(self, "config", {}) or {}
        merged = dict(self.SHORT_DIRECT_TRANSLATIONS)
        for source in (self._domain().get("short_direct_translations") or {},
                       cfg.get("short_direct_translations") or {}):
            for k, v in source.items():
                if isinstance(k, str) and "|" in k:      # JSON form: "WORD|LANG"
                    k = k.split("|", 1)
                if isinstance(k, (tuple, list)) and len(k) == 2:
                    merged[(str(k[0]).upper(), str(k[1]).upper())] = str(v)
        return merged

    # ---- Domain-pack loader ----
    # Company-specific tuning (drawing-code formats, brand names, extra stopwords,
    # German overflow abbreviations) lives OUTSIDE this code in a domain pack
    # (cfg["domain"] dict or cfg["domain_pack"] JSON path), merged onto generic defaults.
    def _domain(self):
        cache = getattr(self, "_domain_cache", None)
        if cache is not None:
            return cache
        cfg = getattr(self, "config", {}) or {}
        dom = dict(cfg.get("domain") or {})
        path = cfg.get("domain_pack")
        if not dom and path:
            dom = check_domain_pack(path)      # a pack that cannot be read raises, naming path and cause
        self._domain_cache = dom
        return dom

    def _merged_preserve_patterns(self):
        cache = getattr(self, "_preserve_cache", None)
        if cache is not None:
            return cache
        dom = self._domain()
        pats = []
        for rx in dom.get("preserve_patterns", []):
            try:
                pats.append(re.compile(rx, re.IGNORECASE))
            except re.error:
                pass
        nouns = [str(n) for n in dom.get("preserve_proper_nouns", []) if str(n).strip()]
        if nouns:
            pats.append(re.compile(r"\b(" + "|".join(re.escape(n) for n in nouns) + r")\b", re.IGNORECASE))
        pats.extend(self.PRESERVE_PATTERNS)
        self._preserve_cache = tuple(pats)
        return self._preserve_cache

    def _merged_preserve_rules(self):
        """The same patterns as `_merged_preserve_patterns`, each with the reason the manifest reports."""
        cache = getattr(self, "_preserve_rules_cache", None)
        if cache is not None:
            return cache
        patterns = self._merged_preserve_patterns()
        generic = len(self.PRESERVE_PATTERNS)
        dom = self._domain()
        has_nouns = any(str(n).strip() for n in dom.get("preserve_proper_nouns", []))
        extra = len(patterns) - generic
        reasons = ["domain_code"] * extra
        if has_nouns and extra:
            reasons[-1] = "proper_noun"
        reasons.extend(self.PRESERVE_REASONS)
        self._preserve_rules_cache = tuple(zip(patterns, reasons))
        return self._preserve_rules_cache

    def _merged_en_stopwords(self):
        cache = getattr(self, "_en_sw_cache", None)
        if cache is None:
            cache = self.EN_STOPWORDS | {str(w).lower() for w in self._domain().get("en_stopwords", [])}
            self._en_sw_cache = cache
        return cache

    def _merged_es_stopwords(self):
        cache = getattr(self, "_es_sw_cache", None)
        if cache is None:
            cache = self.ES_STOPWORDS | {str(w).lower() for w in self._domain().get("es_stopwords", [])}
            self._es_sw_cache = cache
        return cache

    def _merged_overflow_abbreviations(self):
        cache = getattr(self, "_overflow_cache", None)
        if cache is None:
            cache = tuple(self.OVERFLOW_ABBREVIATIONS) + tuple(
                (str(a), str(b)) for a, b in self._domain().get("overflow_abbreviations", [])
            )
            self._overflow_cache = cache
        return cache

    # GENERIC preserve patterns only (CAD-universal). A client drawing-code format +
    # client proper nouns moved to the domain pack (see _merged_preserve_patterns).
    PRESERVE_PATTERNS = (
        # Hard-preserve AutoCAD escapes for diameter/degree/plus-minus.
        # Placeholder substitution would allow mixed prose translation, but preserving
        # the whole text is safer for dimension overrides.
        re.compile(r"%%[CcDdPpUu]\d*"),
        re.compile(
            rf"""^\s*(
                [Ø⌀⌽]\s*\d+([.,]\d+)? |
                R\s*\d+([.,]\d+)? |
                M\s*\d+([.,]\d+)? |
                DN\s*\d+([.,]\d+)? |
                \d+([.,]\d+)?\s*[xX×]\s*\d+([.,]\d+)? |
                \d+([.,]\d+)?\s*[-‐]\s*\d+([.,]\d+)?\s*{UNIT_RX}\b |
                \d+([.,]\d+)?\s*{UNIT_RX}\b |
                \d+([.,]\d+)? |
                1\s*:\s*\d+ |
                \d+\s*/\s*\d+
            )\s*$""",
            re.IGNORECASE | re.VERBOSE,
        ),
        re.compile(
            r"""^\s*(
                [A-Z]\d?\s*[-‐]\s*[A-Z]\d? |
                (DETALLE|VISTA|CORTE|SECC[IÓO]N|SECTION|VIEW|DETAIL)\s+[A-Z]\d?(\s*[-‐]\s*[A-Z]\d?)? |
                ESC\.?\s*1\s*:\s*\d+ |
                ESCALA\s*1\s*:\s*\d+
            )\s*$""",
            re.IGNORECASE | re.VERBOSE,
        ),
        re.compile(r"^\s*[A-Z0-9+\-*/Ø⌀⌽#@&]{1,2}\s*$", re.IGNORECASE),
        re.compile(r"^\s*[\d\s.,+\-/x×]+\s*$"),
        # Short uppercase abbreviations ending in dot (REV., ELEV., FIG., etc.)
        # Optional trailing digit/letter (REV.0, ELEV.1). DeepL turns REV. into PFARRER and
        # ELEV. into SCHÜLER; preserve them entirely.
        re.compile(r"^\s*[A-Z]{2,5}\.(\s*[\dA-Z]{0,3})?\s*$"),
    )

    # Why each generic pattern keeps a label, in the same order (shown in the manifest).
    PRESERVE_REASONS = (
        "cad_escape",            # %%C, %%D, %%P, %%U
        "dimension_or_number",   # Ø12, R5, M8, 10x20, 5 mm, 1:50
        "view_label_or_scale",   # A-A, DETALLE A, ESC. 1:50
        "short_code",            # one or two characters
        "number",                # digits and separators only
        "abbreviation",          # REV., ELEV.1
    )

    EN_STOPWORDS = {
        "the", "of", "and", "with", "for", "from", "into", "this", "that",
        "these", "those", "gas", "oil", "hot", "cold", "unit", "room",
        "train", "area", "line", "limit", "system", "point", "flow", "pressure",
        "temperature", "modified", "added",
        "tubes", "power",
        "valve", "duct", "fan", "tank", "pump", "control", "cooling",
        "heating", "exhaust", "intake", "feed",
        "level", "height", "width", "length", "view", "detail", "section",
        "scale", "drawing", "sheet", "rev", "revision", "supplier", "client",
        "project",
        # Single-word source-detection fixes.
        # NOTE: 'elev' lives only in ES_STOPWORDS (Spanish drawings use "ELEV."
        # as an abbreviation, not English elevation). Avoid both-list
        # ambiguity that would force src=None and skip glossary.
        "pneumatic", "hydraulic", "column", "columns",
        "elevation", "door", "main", "diagram", "schematic",
    }

    ES_STOPWORDS = {
        "de", "del", "la", "el", "los", "las", "con", "para", "por", "sin",
        "hasta", "una", "uno", "que", "o", "y", "tambien", "fecha",
        # Company-specific terms belong in a domain pack (es_stopwords), merged at runtime.
        "valvula", "deposito", "conducto", "circuito",
        "metalico", "acero", "altura", "ancho",
        "largo", "numero", "codigo", "nombre", "fabricante", "cliente", "obra",
        "soporte", "regulador", "caudal", "placa", "base", "descarga",
        "filtro", "conector", "silenciador",
        # Single-word source-detection fixes
        "hoja", "elev", "puerta", "neumatico", "neumático", "columna",
        "columnas", "diagrama", "esquema", "valvula", "ventilador",
        "instalacion", "instalación", "denominacion", "denominación",
        "comprobado", "supervisado", "dibujado", "firmas", "escala",
    }

    # industrial German abbreviations applied post-DeepL when
    # translation expansion would overflow the original MTEXT bounding box.
    # Company-specific German overflow rules live in the domain pack
    # (overflow_abbreviations). Generic default = none.
    OVERFLOW_ABBREVIATIONS = ()
