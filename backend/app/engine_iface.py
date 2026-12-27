"""Engine interface (engine contract) — the contract every engine implements.

The real DXF engine lives in engine/cadlingua and is imported lazily, stateless
per call (target_lang + glossary_id per call, no singleton mutation).

This module defines the Protocol both must satisfy, a LocalMockEngine the
contract tests run against, and RealEngineAdapter for the DeepL-backed engine.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class TranslatorEngine(Protocol):
    """Per-call, STATELESS. No mutation of shared config between calls.

    Returns a counters dict: {"translated_count", "skipped_count", "failed_count"}, plus,
    from the real engine, the gap counters and "manifest" (one record per label).
    """
    mock_mode: bool

    def translate_document(
        self,
        in_path: Path,
        out_path: Path,
        *,
        target_lang: str,
        glossary_id: str | None = None,
        approved: dict | None = None,
    ) -> dict: ...


class LocalMockEngine:
    """Offline mock for contract tests. Echoes target_lang + glossary_id into the
    output file so per-call routing is verifiable WITHOUT DeepL or ezdxf.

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
        approved: dict | None = None,
    ) -> dict:
        # Record the per-call routing — proves no state bleeds from one call to the next.
        self.calls.append({"target_lang": target_lang, "glossary_id": glossary_id,
                           **({"approved": approved} if approved else {})})
        try:
            raw = Path(in_path).read_text(errors="ignore")
        except Exception:
            raw = ""
        # Output marks what routing THIS call used (echo) — the test asserts on it.
        Path(out_path).write_text(
            f"[{target_lang}|glossary={glossary_id}] {raw}"
        )
        return {"translated_count": 1, "skipped_count": 0, "failed_count": 0}


class RealEngineAdapter:
    """Wraps the DeepL-backed DXF engine (engine/cadlingua) behind the contract.

    A fresh DWGDXFTranslator is built per call, so target_lang and glossary_id never
    leak from one request to the next.
    """

    mock_mode = False

    def __init__(self, settings, demo: bool = False) -> None:
        self.demo = demo
        self.mock_mode = demo
        import os
        from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: F401  (fail fast)
        from cadlingua.demo import DemoTranslator
        self._demo_cls = DemoTranslator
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
            from cadlingua.domain_pack import check_domain_pack
            check_domain_pack(domain_pack)   # a broken pack stops startup with its path and the cause
            self._base["domain_pack"] = domain_pack

    def translate_document(
        self,
        in_path: Path,
        out_path: Path,
        *,
        target_lang: str,
        glossary_id: str | None = None,
        approved: dict | None = None,
    ) -> dict:
        cfg = dict(self._base)
        cfg["target_lang"] = target_lang
        if glossary_id:
            cfg["glossary_id"] = glossary_id
        if approved:
            cfg["approved_translations"] = approved
        translator = self._cls(cfg)
        if self.demo:
            translator.translator = self._demo_cls()
            cfg["demo"] = True
        from cadlingua.postconditions import DeliveryRejected
        try:
            translator.translate_document(in_path, out_path)
        except RuntimeError as exc:
            if (getattr(translator, "manifest", None) or {}).get("delivery") != "aborted":
                raise
            # The translator failed for every label: the engine wrote nothing. A bad gateway, not an internal error.
            logging.getLogger(__name__).warning("translator-failed-for-every-label: %s", exc)
            from fastapi import HTTPException
            raise HTTPException(
                502, "The translator failed for every label; nothing was written. "
                     "Check the DeepL key and that DeepL is reachable.") from exc
        except DeliveryRejected as exc:
            # A post-translation check failed (a number, a code or the geometry changed, or a
            # label is unaccounted for): nothing is delivered, and the client is told why.
            from fastapi import HTTPException
            raise HTTPException(422, str(exc)) from exc
        counters = {
            "translated_count": translator.translated_count,
            "skipped_count": translator.skipped_count,
            "failed_count": getattr(translator, "failed_count", 0),
        }
        # Trust telemetry: what the engine cannot translate (text in anonymous blocks,
        # proxy entities, lossy GD&T stacks), from the same walk it translated from, so the
        # response never reports "no risk" for a drawing that has silent gaps.
        counters.update(getattr(translator, "gap_counters", None) or {})
        counters["manifest"] = getattr(translator, "manifest", None)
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
    adapter = RealEngineAdapter(settings)
    from cadlingua.keycheck import key_problem
    problem = key_problem(getattr(settings, "deepl_api_key", ""))
    if problem:
        raise RuntimeError(problem)
    return adapter


_LEGACY_HEADERS = (
    ("X-Translated-Count", "translated_count"),
    ("X-Skipped-Count", "skipped_count"),
    ("X-Failed-Count", "failed_count"),
    ("X-Proxy-Entity-Count", "proxy_entity_count"),
    ("X-Anon-Block-Count", "anonymous_block_text_count"),
    ("X-Gdt-Lossy-Count", "gdt_lossy_count"),
)
_STATE_HEADERS = (
    ("X-Labels-Total", "total"),
    ("X-Labels-Translated", "translated"),
    ("X-Labels-Preserved", "preserved"),
    ("X-Labels-Failed", "failed"),
    ("X-Labels-Unsupported", "unsupported"),
    ("X-Labels-Needs-Review", "needs_review"),
)


def report_headers(counters: dict) -> dict[str, str]:
    """Report headers of /api/translate: label counts by state and a verdict, never a percentage.

    X-Labels-* come from the per-label manifest. X-Coverage is `complete` only when every label
    is translated or preserved on purpose; without a manifest (the mock engine) it is `unknown`.
    The older counters stay because the upload page and existing clients read them.
    """
    headers = {name: str(int(counters.get(key, 0) or 0)) for name, key in _LEGACY_HEADERS}
    manifest = counters.get("manifest")
    legacy_risk = any(int(counters.get(key, 0) or 0) for _, key in _LEGACY_HEADERS[2:])
    if manifest:
        counts = manifest["counts"]
        headers.update({name: str(counts.get(key, 0)) for name, key in _STATE_HEADERS})
        headers["X-Coverage"] = manifest["coverage"]
        if manifest.get("reused_approvals"):
            headers["X-Reused-Approvals"] = str(manifest["reused_approvals"])
        validation = manifest.get("validation") or {}
        headers["X-Validation"] = validation.get("status", "not_run")
        attention = manifest["coverage"] not in ("complete", "no_labels")
        if headers["X-Validation"] == "passed_unverified":
            # The geometry check could not compare some entities: say how many, and do not report "no risk".
            headers["X-Unverified-Entities"] = str(int(validation.get("unverified_entities", 0) or 0))
            attention = True
    else:
        headers["X-Coverage"] = "unknown"
        headers["X-Validation"] = "not_run"
        attention = False
    headers["X-Any-Silent-Risk"] = "true" if (legacy_risk or attention) else "false"
    return headers


def public_manifest(manifest: dict | None, *, upload_name: str, download_name: str, server_dir) -> dict | None:
    """The manifest as the API returns it: no path of the server.

    The engine records the files it read and wrote (a temporary folder with the user's system name in it).
    The API replaces them with the names the client knows, and removes the folder from any other text."""
    if manifest is None:
        return None
    import copy
    clean = copy.deepcopy(manifest)
    if isinstance(clean.get("input"), dict):
        clean["input"]["path"] = Path(upload_name).name or "input.dxf"
    if isinstance(clean.get("output"), dict):
        clean["output"]["path"] = Path(download_name).name
    folder = str(server_dir)
    spellings = {folder, folder.replace("\\", "/"), folder.replace("/", "\\")}

    def scrub(value):
        if isinstance(value, str):
            for spelling in spellings:
                value = value.replace(spelling, "")
            return value
        if isinstance(value, list):
            return [scrub(item) for item in value]
        if isinstance(value, dict):
            return {key: scrub(item) for key, item in value.items()}
        return value

    return scrub(clean)


def approvals_from_sheet(path: Path, upload_name: str, target_lang: str, *, demo: bool) -> dict:
    """What a person approved in an uploaded review sheet; a problem in it is a 400 that names the row."""
    from cadlingua.review import ReviewError, load_approvals
    try:
        return load_approvals([path], target_lang, allow_demo=demo)
    except ReviewError as exc:
        from fastapi import HTTPException
        raise HTTPException(400, str(exc).replace(str(path), Path(upload_name).name or "sheet")) from exc


def manifest_bundle(out_path: Path, manifest: dict | None, stem: str, *, sheet: bool = False) -> Path:
    """ZIP with the translated drawing and its manifest, for `POST /api/translate?manifest=zip`.

    With `sheet` (`?manifest=review`) it also holds the Excel sheet to review the translations."""
    import json
    import zipfile
    bundle = Path(out_path).with_suffix(".zip")
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(out_path, f"{stem}.dxf")
        archive.writestr(f"{stem}.dxf.manifest.json",
                         json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        if sheet and manifest:
            from cadlingua.review_sheet import write_sheet
            page = bundle.with_suffix(".review.xlsx")
            write_sheet(page, manifest)
            archive.write(page, f"{stem}.review.xlsx")
    return bundle


def capability_summary(engine: TranslatorEngine) -> dict:
    return {
        "accepts_dxf": True,
        "accepts_dwg": False,  # DXF-only at launch (DWG needs a separately licensed converter)
        "translator_type": type(engine).__name__,
        "mock_mode": getattr(engine, "mock_mode", False),
    }
