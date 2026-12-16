"""Engine interface (engine contract) — the contract every engine implements.

The real DXF engine lives in engine/cadlingua and is imported lazily, stateless
per call (target_lang + glossary_id per call, no singleton mutation).

This module defines the Protocol both must satisfy, a LocalMockEngine the
contract tests run against, and RealEngineAdapter for the DeepL-backed engine.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class TranslatorEngine(Protocol):
    """Per-call, STATELESS. No mutation of shared config between calls.

    Returns a counters dict: {"translated_count", "skipped_count", "failed_count"}.
    """
    mock_mode: bool

    def translate_document(
        self,
        in_path: Path,
        out_path: Path,
        *,
        target_lang: str,
        glossary_id: str | None = None,
    ) -> dict: ...


class LocalMockEngine:
    """Offline mock for contract tests. Echoes target_lang + glossary_id into the
    output file so multi-tenant routing is verifiable WITHOUT DeepL or ezdxf.

    NOT the product engine — see RealEngineAdapter.
    """

    mock_mode = True

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def translate_document(
        self,
        in_path: Path,
        out_path: Path,
        *,
        target_lang: str,
        glossary_id: str | None = None,
    ) -> dict:
        # Record the per-call routing — proves no singleton bleed across tenants.
        self.calls.append({"target_lang": target_lang, "glossary_id": glossary_id})
        try:
            raw = Path(in_path).read_text(errors="ignore")
        except Exception:
            raw = ""
        # Output marks what routing THIS call used (echo) — the test asserts on it.
        Path(out_path).write_text(
            f"[{target_lang}|glossary={glossary_id}] {raw}"
        )
        return {"translated_count": 1, "skipped_count": 0, "failed_count": 0}


class _DemoResult:
    def __init__(self, text: str) -> None:
        self.text = text


class _DemoTranslator:
    """Stands in for deepl.Translator in ENGINE_DEMO mode: marks each label with the
    target language instead of translating it. No network, no key."""

    def translate_text(self, text, target_lang="DE", **kwargs):
        if isinstance(text, list):
            return [_DemoResult(f"[{target_lang}] {t}") for t in text]
        return _DemoResult(f"[{target_lang}] {text}")

    def list_glossaries(self):
        return []


class RealEngineAdapter:
    """Wraps the DeepL-backed DXF engine (engine/cadlingua) behind the contract.

    A fresh DWGDXFTranslator is built per call, so target_lang and glossary_id never
    leak between requests (tenants).
    """

    mock_mode = False

    def __init__(self, settings, demo: bool = False) -> None:
        self.demo = demo
        self.mock_mode = demo
        import os
        import sys
        engine_dir = Path(__file__).resolve().parents[2] / "engine"
        if str(engine_dir) not in sys.path:
            sys.path.insert(0, str(engine_dir))
        from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: F401  (fail fast)
        self._cls = DWGDXFTranslator
        self._base = {
            "deepl_api_key": settings.deepl_api_key or "demo",
            "source_lang": getattr(settings, "source_lang", "ES"),
            "glossary_ids": dict(getattr(settings, "glossary_ids", {}) or {}),
            "use_glossaries": True,
            "disable_langdetect": False,
        }
        domain_pack = os.environ.get("DOMAIN_PACK", "").strip()
        if domain_pack:
            self._base["domain_pack"] = domain_pack

    def translate_document(
        self,
        in_path: Path,
        out_path: Path,
        *,
        target_lang: str,
        glossary_id: str | None = None,
    ) -> dict:
        cfg = dict(self._base)
        cfg["target_lang"] = target_lang
        if glossary_id:
            cfg["glossary_id"] = glossary_id
        translator = self._cls(cfg)
        if self.demo:
            translator.translator = _DemoTranslator()
        translator.translate_document(in_path, out_path)
        counters = {
            "translated_count": translator.translated_count,
            "skipped_count": translator.skipped_count,
            "failed_count": getattr(translator, "failed_count", 0),
        }
        # Trust telemetry: scan the INPUT for what the engine cannot translate
        # (text in anonymous blocks, proxy entities, lossy GD&T stacks), so the
        # response never reports "no risk" for a drawing that has silent gaps.
        from cadlingua.telemetry import scan_doc
        scan = scan_doc(in_path)
        for key in ("proxy_entity_count", "anonymous_block_text_count", "gdt_lossy_count"):
            counters[key] = int(scan.get(key, 0))
        return counters


def build_engine(settings) -> TranslatorEngine:
    """Return the engine for this process.

    ENGINE_MOCK=1 -> LocalMockEngine (offline contract tests, no DeepL, no ezdxf).
    ENGINE_DEMO=1 -> real DXF engine with a fake translator: valid output DXF,
                     every label marked "[<LANG>] ...". Try it without a key.
    Otherwise    -> RealEngineAdapter, which needs DEEPL_API_KEY. Without a key we
    refuse to start instead of silently serving mock output as if it were real.
    """
    if getattr(settings, "use_mock", False):
        return LocalMockEngine()
    if getattr(settings, "demo", False):
        return RealEngineAdapter(settings, demo=True)
    if not getattr(settings, "deepl_api_key", ""):
        raise RuntimeError(
            "DEEPL_API_KEY is not set. Set it to use the real engine, "
            "or run with ENGINE_DEMO=1 for an offline demo."
        )
    return RealEngineAdapter(settings)


def capability_summary(engine: TranslatorEngine) -> dict:
    return {
        "accepts_dxf": True,
        "accepts_dwg": False,  # DXF-only at launch (DWG needs a separately licensed converter)
        "translator_type": type(engine).__name__,
        "mock_mode": getattr(engine, "mock_mode", False),
    }
