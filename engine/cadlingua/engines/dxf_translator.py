"""DXF translation engine.

Walks every layout and block definition of a DXF and translates TEXT, MTEXT, block
attributes, ATTDEF prompts, leaders/multileaders and dimension text overrides with DeepL.
Geometry is never touched. Dimensions, codes and tolerances are preserved, MTEXT formatting
is kept, and German labels that would overflow their box are abbreviated or shrunk.

DWG input is converted through the ODA File Converter when it is installed locally.
"""
from pathlib import Path
import ezdxf
import deepl

from ..deepl_client import make_client  # honours REQUESTS_CA_BUNDLE / SSL_CERT_FILE
from ..domain_pack import check_domain_pack
from ..oda import find_oda_converter
from .. import __version__ as ENGINE_VERSION
from ..inventory import (ANON_DIMENSION, ANON_OTHER, ANON_TABLE, ANON_U, DIMENSION_TYPES,
                         MULTILEADER_TYPES, Inventory)
from ..manifest import (FAILED, NEEDS_REVIEW, PRESERVED, REVIEW_WHEN_KEPT, TRANSLATED,
                        UNSUPPORTED, LabelRecord, build_manifest, sha256_of)
from ..mtext import count_stacks, tokenize_mtext
from ..postconditions import (UNIT_TOKEN_RX, DeliveryRejected, label_problem, rejection_message,
                              validate)
from ..telemetry import is_safety_text
import logging
import subprocess
import tempfile
import shutil
import os
import sys
import re

logger = logging.getLogger(__name__)

class DWGDXFTranslator:
    UNIT_RX = (
        r"(mm|cm|m|degC|deg|kg/h|kg/s|kg|MPa|Pa|bar|kW/h|kW|V|A|Hz|rpm|"
        r"m3/h|m3/min|m3|m2|Nm3/h|Nm3|l/min|l/h|l|ml|t/h|t/min|t|h|min|s|%)"
    )
    # generalization: short uppercase words that DO need
    # translation, bypassing the conservative ≤4-char preservation guard.
    # Add only after observing a real cajetín/title-block leak — keep tight
    # to avoid breaking legitimate abbreviations like REV/MAX/MIN/PNG.
    #
    # Class-level defaults are generic title-block words. Projects with
    # different cajetín templates may extend via config:
    #   cfg["short_translatable_words"] = ["HOJA", "ESC", ...]
    #   cfg["short_direct_translations"] = {("HOJA","DE"): "BLATT", ...}
    #   (in a JSON config file: {"HOJA|DE": "BLATT"})
    SHORT_TRANSLATABLE_WORDS = frozenset({
        "PESO",  # ES → GEWICHT (cajetín weight label)
        "DE",    # ES → VON (Sheet X DE Y / Hoja X DE Y page indicator)
    })
    SHORT_DIRECT_TRANSLATIONS = {
        ("DE", "DE"): "VON",  # "Sheet 1 DE 2" → "Blatt 1 VON 2"
    }

    def _merged_short_translatable_words(self):
        """Class default ∪ per-project config extension."""
        cfg = getattr(self, "config", {}) or {}
        extra = cfg.get("short_translatable_words") or ()
        return self.SHORT_TRANSLATABLE_WORDS | {str(w).upper() for w in extra}

    def _merged_short_direct_translations(self):
        """Class default merged with per-project config map. Config keys may be
        tuples, 2-element lists or, from JSON, strings "SOURCE_WORD|TARGET_LANG"."""
        cfg = getattr(self, "config", {}) or {}
        extra = cfg.get("short_direct_translations") or {}
        merged = dict(self.SHORT_DIRECT_TRANSLATIONS)
        for k, v in extra.items():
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
    # Number-with-unit tokens shielded from the translator. Defined next to the validator
    # (postconditions.py) so what is protected and what is checked afterwards is one regex.
    PROTECTED_TOKEN_RX = UNIT_TOKEN_RX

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

    def _find_oda_converter(self):
        """Find the ODA File Converter the user installed (see cadlingua/oda.py)."""
        return find_oda_converter(Path(__file__).parent.parent)

    def _get_subprocess_args(self):
        """Get appropriate subprocess arguments based on environment"""
        args = {}

        # If running from PyInstaller executable
        if getattr(sys, 'frozen', False):
            if os.name == 'nt':  # Windows
                # Create STARTUPINFO for Windows
                si = subprocess.STARTUPINFO()
                # Use CREATE_NEW_CONSOLE to show ODA window
                si.dwFlags = subprocess.CREATE_NEW_CONSOLE
                args['startupinfo'] = si

                # Also set environment to reset PyInstaller paths
                env = os.environ.copy()
                # Reset LD_LIBRARY_PATH to avoid conflicts
                if 'LD_LIBRARY_PATH' in env:
                    del env['LD_LIBRARY_PATH']
                # Set flag to reset PyInstaller environment
                env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
                args['env'] = env
        else:
            # Running from Python - use CREATE_NEW_CONSOLE directly
            if os.name == 'nt':
                args['creationflags'] = subprocess.CREATE_NEW_CONSOLE

        # Always redirect pipes to avoid blocking
        args['stdout'] = subprocess.PIPE
        args['stderr'] = subprocess.PIPE
        args['stdin'] = subprocess.PIPE

        return args

    def translate_document(self, input_path, output_path):
        """Translate DWG or DXF document"""
        input_file = Path(input_path)
        output_file = Path(output_path)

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

    def _translate_dwg(self, input_file, output_file):
        """Handle DWG translation with conversion"""
        logger.info(f"Processing DWG file: {input_file}")

        # Create temp directory for conversions
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)

            # Step 1: Convert DWG to DXF
            logger.info("Converting DWG to DXF...")
            temp_dxf = temp_path / f"{input_file.stem}.dxf"

            if not self._convert_dwg_to_dxf(input_file, temp_dxf):
                raise Exception("Failed to convert DWG to DXF")

            # Step 2: Translate DXF
            logger.info("Translating DXF...")
            translated_dxf = temp_path / f"{input_file.stem}_translated.dxf"
            try:
                self._translate_dxf(temp_dxf, translated_dxf)
            except DeliveryRejected:
                self._manifest_for_dwg(input_file, None)
                raise

            # Step 3: Convert back to DWG
            logger.info("Converting translated DXF back to DWG...")
            if not self._convert_dxf_to_dwg(translated_dxf, output_file):
                # If conversion back fails, at least save as DXF
                logger.warning("Could not convert back to DWG, saving as DXF")
                shutil.copy2(translated_dxf, output_file.with_suffix('.dxf'))
                self._manifest_for_dwg(input_file, output_file.with_suffix('.dxf'))
                return output_file.with_suffix('.dxf')

            logger.info(f"Successfully translated DWG: {output_file}")
            self._manifest_for_dwg(input_file, output_file)
            return output_file

    def _manifest_for_dwg(self, dwg_file, delivered_file):
        """Point the manifest at the user's files: the checks ran on the DXF in between."""
        manifest = getattr(self, "manifest", None)
        if not manifest:
            return
        manifest["input"] = {"path": str(dwg_file), "sha256": sha256_of(dwg_file)}
        manifest["validated_as"] = "DXF converted from the DWG by the ODA File Converter"
        if delivered_file is None:
            manifest["rejected_output"] = None      # it was a temporary DXF, already gone
        else:
            manifest["output"] = {"path": str(delivered_file), "sha256": sha256_of(delivered_file)}

    def _run_oda_converter(self, cmd, operation_name):
        """Run ODA converter with robust error handling"""
        try:
            logger.info(f"Running ODA Converter for {operation_name}")

            # Get appropriate subprocess arguments
            subprocess_args = self._get_subprocess_args()

            # Try different methods based on environment
            if getattr(sys, 'frozen', False):
                # Method 1: Try with STARTUPINFO
                try:
                    result = subprocess.run(cmd, timeout=120, **subprocess_args)
                    if result.returncode == 0:
                        return True
                except Exception as e:
                    logger.warning(f"Method 1 failed: {e}")

                # Method 2: Try with shell=True
                try:
                    logger.info("Trying shell=True method...")
                    result = subprocess.run(
                        ' '.join([f'"{str(c)}"' if ' ' in str(c) else str(c) for c in cmd]),
                        shell=True,
                        timeout=120,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE
                    )
                    if result.returncode == 0:
                        return True
                except Exception as e:
                    logger.warning(f"Method 2 failed: {e}")

                # Method 3: Try without any special flags
                try:
                    logger.info("Trying simple subprocess...")
                    result = subprocess.run(cmd, timeout=120)
                    return result.returncode == 0
                except Exception as e:
                    logger.warning(f"Method 3 failed: {e}")

            else:
                # Running from Python - use standard method
                result = subprocess.run(cmd, **subprocess_args, timeout=120)
                return result.returncode == 0

        except subprocess.TimeoutExpired:
            logger.error(f"ODA Converter timeout for {operation_name}")
            return False
        except Exception as e:
            logger.error(f"Error running ODA Converter: {e}")
            return False

        return False

    def _convert_dwg_to_dxf(self, dwg_file, dxf_file):
        """Convert DWG to DXF using ODA Converter"""
        try:
            # First verify ODA exists
            if not self.oda_path or not self.oda_path.exists():
                logger.error(f"ODA Converter not found at: {self.oda_path}")
                raise Exception(f"ODA Converter not found at: {self.oda_path}")

            # Create temp directory and copy file
            temp_input = Path(tempfile.mkdtemp(prefix="oda_input_"))
            temp_output = Path(tempfile.mkdtemp(prefix="oda_output_"))

            try:
                # Copy DWG file to temp input directory
                temp_dwg = temp_input / dwg_file.name
                shutil.copy2(dwg_file, temp_dwg)

                # ODA Converter command
                cmd = [
                    str(self.oda_path),
                    str(temp_input),          # Input folder
                    str(temp_output),         # Output folder
                    "ACAD2018",              # Output version
                    "DXF",                   # Output type
                    "0",                     # Not recursive
                    "1"                      # Audit files
                ]

                logger.info("Running ODA File Converter: %s -> DXF (input %s, output %s)", dwg_file.name, temp_input, temp_output)

                # Run the converter with robust method
                success = self._run_oda_converter(cmd, f"DWG to DXF conversion of {dwg_file.name}")

                if success:
                    # Check for output file
                    expected_dxf = temp_output / dwg_file.stem / f"{dwg_file.stem}.dxf"
                    if not expected_dxf.exists():
                        # Try direct location
                        expected_dxf = temp_output / f"{dwg_file.stem}.dxf"

                    if expected_dxf.exists():
                        # Copy result to final location
                        dxf_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(expected_dxf, dxf_file)
                        logger.info(f"Successfully converted to DXF: {dxf_file}")
                        return True

                logger.error(f"DXF file not created")
                return False

            finally:
                # Clean up temp directories
                shutil.rmtree(temp_input, ignore_errors=True)
                shutil.rmtree(temp_output, ignore_errors=True)

        except Exception as e:
            logger.error(f"Error converting DWG to DXF: {e}")
            return False

    def _convert_dxf_to_dwg(self, dxf_file, dwg_file):
        """Convert DXF back to DWG using ODA Converter"""
        try:
            # Create temp directories
            temp_input = Path(tempfile.mkdtemp(prefix="oda_dxf_"))
            temp_output = Path(tempfile.mkdtemp(prefix="oda_dwg_"))

            try:
                # Copy DXF file to temp input directory
                temp_dxf = temp_input / dxf_file.name
                shutil.copy2(dxf_file, temp_dxf)

                cmd = [
                    str(self.oda_path),
                    str(temp_input),          # Input folder
                    str(temp_output),         # Output folder
                    "ACAD2018",              # Output version
                    "DWG",                   # Output type
                    "0",                     # Not recursive
                    "1"                      # Audit files
                ]

                logger.info("Running ODA File Converter: %s -> %s", dxf_file.name, dwg_file.name)

                # Run the converter with robust method
                success = self._run_oda_converter(cmd, f"DXF to DWG conversion of {dxf_file.name}")

                if success:
                    # Check for output file
                    expected_dwg = temp_output / dxf_file.stem / f"{dxf_file.stem}.dwg"
                    if not expected_dwg.exists():
                        # Try direct location
                        expected_dwg = temp_output / f"{dxf_file.stem}.dwg"

                    if expected_dwg.exists():
                        # Copy result to final location
                        dwg_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(expected_dwg, dwg_file)
                        logger.info(f"Successfully converted to DWG: {dwg_file}")
                        return True

                logger.error(f"DWG file not created")
                return False

            finally:
                # Clean up temp directories
                shutil.rmtree(temp_input, ignore_errors=True)
                shutil.rmtree(temp_output, ignore_errors=True)

        except Exception as e:
            logger.error(f"Error converting DXF to DWG: {e}")
            return False

    def _translate_dxf(self, input_file, output_file):
        """Translate DXF file (core translation logic)"""
        # Load DXF document
        doc = ezdxf.readfile(str(input_file))
        self.translated_count = 0
        self.skipped_count = 0
        self.failed_count = 0
        self.records = []
        self.manifest = None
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
        records = [self._process_slot(slot) for slot in inventory]
        self.records = records
        self.translated_count = sum(1 for r in records if r.action == "translated")
        self.skipped_count = sum(1 for r in records if r.action == "kept")
        self.failed_count = sum(1 for r in records if r.action == "failed")
        legacy = inventory.legacy_counters()
        self.gap_counters = {key: int(legacy[key]) for key in
                             ("proxy_entity_count", "anonymous_block_text_count", "gdt_lossy_count")}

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
        validation = validate(inventory, before_texts, after, after_texts, records,
                              saved=Inventory(ezdxf.readfile(str(pending))))
        delivered = validation["status"] == "passed"
        rejected_copy = None
        if delivered:
            os.replace(pending, output_file)
        else:
            rejected_copy = output_file.with_name(f"{output_file.stem}.rejected{output_file.suffix}")
            os.replace(pending, rejected_copy)
        cfg = getattr(self, "config", {}) or {}
        self.manifest = build_manifest(
            records=records, inventory=inventory, input_path=input_file, output_path=output_file,
            target_lang=cfg.get("target_lang"), demo=bool(cfg.get("demo")),
            engine_version=ENGINE_VERSION, validation=validation, delivered=delivered,
        )
        if not delivered:
            self.manifest["rejected_output"] = str(rejected_copy)
            message = rejection_message(validation)
            logger.error(message)
            raise DeliveryRejected(message, self.manifest)
        logger.info(
            f"Translated {self.translated_count} text entities; "
            f"skipped {self.skipped_count}; failed {self.failed_count}"
        )
        # H1: full DeepL outage = abort. If at least one entity translated we ship the
        # partial result (drawing resilience) but log a warning. Toggle via config.
        outage = sum(1 for r in records if r.reason == "translator_error")
        if outage > 0 and self.translated_count == 0 and not cfg.get("ignore_translation_failures"):
            raise RuntimeError(
                f"Translation failed for all {outage} translatable entities "
                f"(0 succeeded). Likely DeepL outage or invalid API key. "
                f"Override with config['ignore_translation_failures']=True to ship partial output."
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

    def _process_slot(self, slot):
        """Decide and act on one label slot; return its manifest record (exactly one state)."""
        original = slot.read()
        record = LabelRecord(
            handle=slot.handle, container=slot.container, container_kind=slot.container_kind,
            entity_type=slot.entity_type, field=slot.field, owner_handle=slot.owner_handle,
            original=original, final=original,
        )
        if slot.kind == "opaque":
            # Text that cannot be read at all (proxy entity, table without its render block).
            record.state, record.reason = UNSUPPORTED, slot.note or "unreadable"
            return record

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
            return record
        if not slot.writable:
            if translate or why in REVIEW_WHEN_KEPT:
                record.state = UNSUPPORTED
                record.reason = slot.note or self._UNSUPPORTED_REASONS.get(slot.container_kind, "not_writable")
            else:
                record.state, record.reason = PRESERVED, why
            return record
        if not translate:
            record.action = "kept"
            record.state = NEEDS_REVIEW if why in REVIEW_WHEN_KEPT else PRESERVED
            record.reason = why
            return record

        try:
            if slot.kind == "mtext":
                result_text = symbol_prefix + self._translate_string(plain)
                # apply industrial-German abbreviations if translation length expansion is
                # likely to overflow the box. Apply BEFORE _preserve_mtext_format so format
                # codes still wrap correctly.
                cfg = getattr(self, "config", {}) or {}
                if (not cfg.get("disable_overflow_abbreviations")
                        and len(result_text) > len(plain) * 1.3):
                    result_text = self._apply_overflow_abbreviations(result_text)
                # Replace text while preserving formatting codes
                final = self._preserve_mtext_format(original, plain, result_text)
            else:
                result_text = None
                final = self._translate_string(original)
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
        if slot.entity_type in DIMENSION_TYPES and slot.has_render_cache:
            review.append("dimension_block_not_regenerated")
        if slot.container_kind == ANON_U:
            review.append("anonymous_u_block")
        if slot.entity_type in MULTILEADER_TYPES:
            review.append("multileader_unverified")
        if record.safety:
            review.append("safety_text")
        if review:
            record.state, record.reason, record.notes = NEEDS_REVIEW, review[0], review[1:]
        else:
            record.state, record.reason = TRANSLATED, "translated"
        return record

    # industrial German abbreviations applied post-DeepL when
    # translation expansion would overflow the original MTEXT bounding box.
    # Company-specific German overflow rules live in the domain pack
    # (overflow_abbreviations). Generic default = none.
    OVERFLOW_ABBREVIATIONS = ()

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

    def _extract_plain_text(self, mtext):
        """Extract plain text from MTEXT removing formatting codes"""
        return "".join(token["visible"] for token in self._tokenize_mtext(mtext)).strip()

    def _preserve_mtext_format(self, original, plain_text, translated_text):
        """Preserve MTEXT formatting when replacing text.

        H2: when the original has \\P paragraph breaks AND the
        translated text has the same number of \\n separators, distribute
        translated paragraphs across the visible-token buckets so that
        per-paragraph format codes (e.g. `\\F<font>;X\\P\\F<font2>;Y`) stay
        attached to their content. Falls back to legacy single-block insertion
        when paragraph counts don't match (DeepL collapsed/expanded paragraphs).
        """
        if not plain_text or not translated_text:
            return original

        tokens = self._tokenize_mtext(original)
        visible_positions = [i for i, token in enumerate(tokens) if token["visible"]]
        if not visible_positions:
            return original

        # H2: detect \P paragraph splits and attempt structure-preserving replacement.
        paragraph_split_idxs = [i for i, t in enumerate(tokens) if t["raw"] == r"\P"]
        translated_parts = translated_text.split("\n")
        if (paragraph_split_idxs
                and len(translated_parts) == len(paragraph_split_idxs) + 1):
            # Per-paragraph distribution. Compute first-visible-token index per paragraph.
            split_set = set(paragraph_split_idxs)
            para_first_visible = []
            current_first = None
            for i, t in enumerate(tokens):
                if i in split_set:
                    para_first_visible.append(current_first)
                    current_first = None
                elif t["visible"] and current_first is None:
                    current_first = i
            para_first_visible.append(current_first)

            rendered = []
            para_idx = 0
            for index, token in enumerate(tokens):
                if index in split_set:
                    rendered.append(r"\P")
                    para_idx += 1
                    continue
                if token["visible"]:
                    if para_first_visible[para_idx] == index:
                        rendered.append(self._escape_mtext_text(translated_parts[para_idx]))
                    continue
                rendered.append(token["raw"])
            return "".join(rendered)

        # Legacy single-block path: paragraph counts mismatched or no \P at all.
        # _escape_mtext_text still converts internal \n → \P so paragraph
        # structure is partially recovered even here (format codes may stack).
        first_visible = visible_positions[0]
        last_visible = visible_positions[-1]
        rendered = []
        inserted = False

        for index, token in enumerate(tokens):
            if token["visible"]:
                if not inserted:
                    rendered.append(self._escape_mtext_text(translated_text))
                    inserted = True
                continue

            raw = token["raw"]
            if first_visible < index < last_visible and raw == r"\P":
                continue
            rendered.append(raw)

        return "".join(rendered)

    def _should_translate_text(self, text):
        """Return False for drawing metadata, dimensions, labels, and already-English text."""
        return self._classify_text(text)[0]

    _CAD_ESCAPE_RX = re.compile(r"%%[CcDdPpUuOo]")

    def _classify_text(self, text):
        """(translate?, reason). The reason is what the manifest reports for a kept label."""
        normalized = self._normalize_for_classification(text)
        if not normalized or normalized == "<>":
            return False, "empty"

        # whitelist short translatable words. Must be
        # checked BEFORE PRESERVE_PATTERNS — pattern[5] (`^[A-Z0-9...]{1,2}$`)
        # would otherwise consume "DE" / "PESO". Also bypasses the ≤4-char
        # uppercase guard and the alpha_count≥3 filter. generalization:
        # whitelist = class default ∪ cfg["short_translatable_words"].
        if normalized in self._merged_short_translatable_words():
            return True, "whitelisted_short_word"

        for pattern, reason in self._merged_preserve_rules():
            if pattern.search(normalized):
                if reason == "cad_escape":
                    # The whole label is kept because of the escape. If what is left reads as
                    # translatable text (%%UTITLE), say so instead of calling it a code.
                    rest = self._CAD_ESCAPE_RX.sub(" ", normalized).strip()
                    if rest != normalized and self._classify_text(rest)[0]:
                        return False, "cad_escape_with_text"
                elif reason == "short_code" and len(normalized) == 2 and normalized.isalpha():
                    return False, "two_letter_label"
                return False, reason

        if 1 <= len(normalized) <= 4 and normalized.isupper() and normalized.isalpha():
            return False, "short_uppercase_word"

        letters = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", normalized)
        if not letters:
            return False, "no_letters"

        en_hits = sum(1 for word in (w.lower() for w in letters) if word in self._merged_en_stopwords())
        es_hits = sum(1 for word in (w.lower() for w in letters) if word in self._merged_es_stopwords())
        if en_hits > 0 and es_hits == 0:
            if self._target_is_english():
                return False, "already_in_target_language"
            return True, "translatable"

        alpha_count = sum(1 for char in normalized if char.isalpha())
        digit_count = sum(1 for char in normalized if char.isdigit())
        if alpha_count >= 3 and not (digit_count > alpha_count and alpha_count < 5):
            return True, "translatable"
        if digit_count > alpha_count:
            return False, "mostly_digits"      # A-02, REF 12345: reads as a code
        return False, "short_label"            # Nº 5, S/N: one or two letters, may be a word

    def _translation_kwargs(self, text):
        config = getattr(self, "config", {}) or {}
        target_lang = str(config.get("target_lang", "EN-GB")).upper()
        source_lang = self._detect_source_lang(text)

        kwargs = {
            "target_lang": target_lang,
            "preserve_formatting": True,
            "model_type": "prefer_quality_optimized",
        }
        if source_lang:
            kwargs["source_lang"] = source_lang

        glossary_id = self._glossary_id_for_pair(source_lang, target_lang)
        if glossary_id:
            kwargs["glossary"] = glossary_id

        return kwargs

    # generalization: AMGDT-class symbol fonts.
    # In AutoCAD's AMGDT.SHX (and similar GD&T fonts) some lowercase ASCII
    # chars render as engineering symbols — most notably `q` → ℄ (centerline).
    # When such a glyph prefixes a translatable word (e.g. `qCONVEYOR`), DeepL
    # treats the whole thing as one technical token. We detect AMGDT-class
    # context via the MTEXT format code `\F<font>|...;` and strip the prefix
    # glyph before translation, re-prepending after.
    SYMBOL_FONTS = frozenset({"amgdt", "amgdtsym", "gdt"})
    _SYMBOL_FONT_RX = re.compile(r"\\F([A-Za-z]+)\|", re.IGNORECASE)
    _SYMBOL_PREFIX_RX = re.compile(r"^([a-z])([A-Z]{2,})")

    def _has_symbol_font(self, mtext):
        """True iff `mtext` contains an `\\F<font>|...;` directive whose
        font is in SYMBOL_FONTS (lowercase compared)."""
        for m in self._SYMBOL_FONT_RX.finditer(mtext or ""):
            if m.group(1).lower() in self.SYMBOL_FONTS:
                return True
        return False

    def _translate_string(self, text):
        # Short-word direct override (DeepL won't translate
        # ambiguous codes like "DE" alone under source=auto).
        config = getattr(self, "config", {}) or {}
        target_prefix = str(config.get("target_lang", "EN-GB")).upper().split("-")[0]
        direct_table = self._merged_short_direct_translations()
        direct = direct_table.get((text.strip().upper(), target_prefix))
        if direct is not None:
            return direct

        protected_text, protected_tokens = self._protect_translation_tokens(text)
        kwargs = self._translation_kwargs(text)
        if protected_tokens:
            kwargs["tag_handling"] = "xml"
            kwargs["ignore_tags"] = ["x"]
        result = self.translator.translate_text(protected_text, **kwargs)
        return self._restore_translation_tokens(result.text, protected_tokens)

    def _protect_translation_tokens(self, text):
        # When tag_handling='xml' is enabled in
        # DeepL kwargs, literal '&', '<', '>' in CAD text corrupt the XML parser.
        # Escape the non-token segments and emit placeholders verbatim.
        protected_tokens = []
        parts = []
        last_end = 0
        for m in self.PROTECTED_TOKEN_RX.finditer(text):
            segment = text[last_end:m.start()]
            if segment:
                parts.append(
                    segment.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                )
            protected_tokens.append(m.group(0))
            parts.append(f'<x id="{len(protected_tokens) - 1}"/>')
            last_end = m.end()
        if not protected_tokens:
            return text, []
        tail = text[last_end:]
        if tail:
            parts.append(
                tail.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            )
        return "".join(parts), protected_tokens

    def _restore_translation_tokens(self, text, protected_tokens):
        restored = text
        for index, token in enumerate(protected_tokens):
            # lambda guards against backreference chars (\1, \\, etc.) in token.
            restored = re.sub(
                rf"<x\s+id=[\"']{index}[\"']\s*/>",
                lambda m, t=token: t,
                restored,
            )
            restored = re.sub(
                rf"<x\s+id=[\"']{index}[\"']\s*>\s*</x>",
                lambda m, t=token: t,
                restored,
            )
        if protected_tokens:
            restored = (
                restored.replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&amp;", "&")
            )
        return restored

    def _detect_source_lang(self, text):
        config = getattr(self, "config", {}) or {}
        normalized = self._normalize_for_classification(text)
        words = [w.lower() for w in re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", normalized)]
        en_hits = sum(1 for word in words if word in self._merged_en_stopwords())
        es_hits = sum(1 for word in words if word in self._merged_es_stopwords())

        if en_hits > 0 and es_hits == 0:
            return "EN"
        if es_hits > 0 and en_hits == 0:
            return "ES"
        # H3: mixed-language ambiguity used to return None silently,
        # which short-circuits _glossary_id_for_pair and skips corpus terminology.
        # Try langdetect as tiebreaker BEFORE giving up. Same gating as the generic
        # fallback below (≥2 words AND ≥10 alpha chars).
        total_alpha = sum(len(w) for w in words)
        if (en_hits > 0 and es_hits > 0
                and not config.get("disable_langdetect")
                and len(words) >= 2
                and total_alpha >= 10):
            try:
                from langdetect import detect, DetectorFactory
                DetectorFactory.seed = 0  # determinism
                guess = detect(text)
                if guess in ("es", "ca", "gl"):
                    return "ES"
                if guess == "en":
                    return "EN"
            except Exception as e:
                logger.debug(f"langdetect tiebreaker failed for mixed-lang text: {e}")
        if en_hits > 0 and es_hits > 0:
            # H3: still ambiguous after langdetect — fall back to configured source_lang
            # so glossary still applies. Prior behavior returned None unconditionally.
            configured = config.get("source_lang")
            if configured:
                return str(configured).upper().split("-")[0]
            return None

        # Fallback: langdetect for texts with enough signal (≥2 words AND ≥10 alpha chars).
        # Short texts (1-2 words, <10 chars) are unreliable — let DeepL auto-detect instead.
        # Disable via config["disable_langdetect"] = True.
        if (not config.get("disable_langdetect")
                and len(words) >= 2
                and total_alpha >= 10):
            try:
                from langdetect import detect, DetectorFactory
                DetectorFactory.seed = 0  # determinism
                guess = detect(text)
                if guess in ("es", "ca", "gl"):
                    return "ES"
                if guess == "en":
                    return "EN"
                # Don't return "DE" — if it's already German, let DeepL pass it through
                # without forcing source=DE target=DE which DeepL may refuse to translate.
            except Exception as e:
                logger.debug(f"langdetect generic fallback failed: {e}")

        configured = config.get("source_lang")
        if configured and self._target_is_english():
            return str(configured).upper().split("-")[0]
        return None

    def _glossary_id_for_pair(self, source_lang, target_lang):
        if not source_lang:
            return None

        config = getattr(self, "config", {}) or {}
        source = str(source_lang).upper().split("-")[0]
        target = str(target_lang).upper().split("-")[0]
        pair = f"{source}-{target}"

        glossary_ids = config.get("glossary_ids") or {}
        if pair in glossary_ids:
            return glossary_ids[pair]

        legacy_glossary = config.get("glossary_id")
        legacy_source = str(config.get("source_lang", "ES")).upper().split("-")[0]
        legacy_target = str(config.get("target_lang", "EN-GB")).upper().split("-")[0]
        if legacy_glossary and pair == f"{legacy_source}-{legacy_target}":
            return legacy_glossary
        return None

    def _target_is_english(self):
        config = getattr(self, "config", {}) or {}
        target_lang = str(config.get("target_lang", "EN-GB")).upper()
        return target_lang.startswith("EN")

    def _normalize_for_classification(self, text):
        normalized = text.strip()
        replacements = {
            "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u", "ñ": "n",
            "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U", "Ü": "U", "Ñ": "N",
            "³": "3", "²": "2", "°": "deg",
        }
        for old, new in replacements.items():
            normalized = normalized.replace(old, new)
        return normalized

    def _tokenize_mtext(self, mtext):
        return tokenize_mtext(mtext)

    def _escape_mtext_text(self, text):
        return (
            text.replace("\\", r"\\")
            .replace("{", r"\{")
            .replace("}", r"\}")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            .replace("\n", r"\P")
        )

# Alias for compatibility with GUI
DXFTranslator = DWGDXFTranslator
