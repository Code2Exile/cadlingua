from __future__ import annotations

import json
import logging
import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .engines.deepl_glossary_manager import DeepLGlossaryManager
from .engines.dxf_translator import DWGDXFTranslator, _same_file
from .manifest import default_manifest_path, keep_approved, summary_of, write_manifest
from .postconditions import DeliveryRejected


APP_NAME = "CADLINGUA"
PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "default_config.json"
GLOSSARY_CACHE_PATH = CONFIG_DIR / "glossary_ids.json"

PROXY_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "GIT_HTTP_PROXY",
    "GIT_HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


CONFIG_ENV = "CADLINGUA_CONFIG"


def in_source_tree() -> bool:
    """True when the package runs from the repository (a clone, a ZIP, `pip install -e .`): its
    parent folder is then `engine/`, which holds `config/default_config.example.json`."""
    return (PROJECT_ROOT / "config" / "default_config.example.json").is_file()


def app_root() -> Path:
    """Where `output/` and `logs/` are written and the default `config/` is looked for.

    From the repository: its `engine/` folder. Installed with pip: the current folder, because
    the package's parent is then site-packages and nothing may be written there.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    if in_source_tree():
        return PROJECT_ROOT
    return Path.cwd()


def config_file(config_path: str | Path | None = None) -> Path | None:
    """The config file in use: `--config`, else the CADLINGUA_CONFIG variable, else (only from
    the repository) `engine/config/default_config.json`. Installed with pip there is no default
    file: without one of the first two the built-in defaults apply."""
    if config_path:
        return Path(config_path)
    from_env = os.environ.get(CONFIG_ENV, "").strip()
    if from_env:
        return Path(from_env)
    if getattr(sys, "frozen", False) or in_source_tree():
        path = app_root() / "config" / "default_config.json"
        return path if path.exists() else DEFAULT_CONFIG_PATH
    return None


def glossary_cache_file(config_path: str | Path | None = None) -> Path | None:
    """Where the DeepL glossary ids are remembered. From the repository: `engine/config/`, as
    always. Installed with pip: next to the config file in use, or nowhere if there is none."""
    if getattr(sys, "frozen", False) or in_source_tree():
        return app_root() / "config" / "glossary_ids.json"
    chosen = config_file(config_path)
    return chosen.parent / "glossary_ids.json" if chosen else None


def clear_proxy_env() -> None:
    for key in PROXY_ENV_KEYS:
        os.environ.pop(key, None)


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    tmp_path.replace(path)


# The shape of a DeepL target code: DE, EN-GB, ZH-HANS, and a numeric region such as ES-419.
_TARGET_LANG_RX = re.compile(r"^[A-Z]{2}(-(?:[A-Z]{2,4}|[0-9]{3}))?$")
# DeepL takes these two only with a region as a target; the bare code is an error at the first call.
REGION_REQUIRED = {"EN": "EN-GB or EN-US", "PT": "PT-PT or PT-BR"}


def normalize_target_lang(value: str | None) -> str:
    """The code as it is used from here on: no spaces around it, upper case (" de " -> "DE")."""
    return (value or "").strip().upper()


def target_lang_error(value: str | None) -> str | None:
    """Why `value` cannot be a target language, in the words the web app uses, or None."""
    code = normalize_target_lang(value)
    if not _TARGET_LANG_RX.match(code):
        return "target_lang must be a language code such as DE, FR or EN-GB."
    if code in REGION_REQUIRED:
        return f"{code} needs a region as a target language: use {REGION_REQUIRED[code]}."
    return None


class ConfigError(RuntimeError):
    """A config file that was asked for (`--config` or CADLINGUA_CONFIG) and cannot be used."""


def _read_asked_config(path: Path, source: str) -> dict[str, Any]:
    """Read a config the user pointed at. Missing, unreadable or not-JSON stops the run naming the path:
    ignoring it would run with the built-in defaults, as if the settings had been applied."""
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path} (from {source})")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Config file {path} (from {source}) cannot be read: {exc.strerror or exc}") from None
    except ValueError as exc:
        raise ConfigError(f"Config file {path} (from {source}) is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"Config file {path} (from {source}) must be a JSON object, not {type(data).__name__}")
    return data


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    path = config_file(config_path)
    if path and config_path:
        config = _read_asked_config(path, "--config")
    elif path and os.environ.get(CONFIG_ENV, "").strip():
        config = _read_asked_config(path, CONFIG_ENV)
    else:       # the default file of the repository is optional
        config = load_json(path, {}) if path else {}
    config.setdefault("target_lang", "DE")
    config.setdefault("source_lang", "auto")
    config.setdefault("use_glossaries", True)
    config.setdefault("clear_proxy_env", True)
    config.setdefault("disable_langdetect", False)
    config.setdefault("deepl_api_key", "")
    config.setdefault("glossary_ids", {})
    return config


def configure_logging(log_dir: str | Path | None = None, verbose: bool = False) -> Path:
    root = app_root()
    target_dir = Path(log_dir) if log_dir else root / "logs"
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / "cadlingua.log"
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stderr),  # stdout stays clean: the JSON summary
        ],
        force=True,
    )
    return log_path


def normalize_lang(value: str | None, default: str | None = None) -> str | None:
    if value is None:
        return default
    cleaned = value.strip()
    if not cleaned or cleaned.lower() == "auto":
        return None
    return cleaned.upper()


def prepare_config(
    *,
    config_path: str | Path | None = None,
    api_key: str | None = None,
    source_lang: str | None = None,
    target_lang: str | None = None,
    use_glossaries: bool | None = None,
    deepl_context: bool | None = None,
    reuse: Iterable[str | Path] = (),
    clear_proxy: bool | None = None,
    demo: bool = False,
) -> dict[str, Any]:
    config = load_config(config_path)

    if api_key:
        config["deepl_api_key"] = api_key
    elif os.environ.get("DEEPL_API_KEY"):
        config["deepl_api_key"] = os.environ["DEEPL_API_KEY"]

    if source_lang is not None:
        normalized_source = normalize_lang(source_lang)
        if normalized_source:
            config["source_lang"] = normalized_source
        else:
            config.pop("source_lang", None)
    elif str(config.get("source_lang", "")).lower() == "auto":
        config.pop("source_lang", None)

    if target_lang:
        config["target_lang"] = target_lang
    # Normalised BEFORE it is checked and used: what is validated is what names the output file
    # and what DeepL receives (" de " used to pass the check and travel on with its spaces).
    config["target_lang"] = normalize_target_lang(config.get("target_lang"))
    problem = target_lang_error(config["target_lang"])
    if problem:         # before any drawing is read or any label is sent
        raise ConfigError(problem)

    if use_glossaries is not None:
        config["use_glossaries"] = use_glossaries

    if deepl_context is not None:
        config["deepl_context"] = deepl_context

    if reuse:
        from .review import load_approvals
        config["approved_translations"] = load_approvals(reuse, config["target_lang"])

    if clear_proxy is not None:
        config["clear_proxy_env"] = clear_proxy

    if config.get("clear_proxy_env"):
        clear_proxy_env()

    if config.get("domain_pack"):
        from .domain_pack import check_domain_pack
        check_domain_pack(config["domain_pack"])      # a broken pack stops the run with path and cause

    if demo:
        # Demo mode (ENGINE_DEMO=1): stand-in translator, so no key and no glossaries.
        config["demo"] = True
        config["deepl_api_key"] = config.get("deepl_api_key") or "demo"
        config["use_glossaries"] = False
        return config

    if not config.get("deepl_api_key"):
        from .keycheck import MISSING
        raise ValueError(MISSING)

    if config.get("use_glossaries"):
        config["glossary_ids"] = resolve_glossaries(config, glossary_cache_file(config_path))

    return config


def resolve_glossaries(config: dict[str, Any], cache_path: Path | None = None) -> dict[str, str]:
    cached = load_json(cache_path, {}) if cache_path else {}
    glossary_ids = dict(cached)
    glossary_ids.update(config.get("glossary_ids") or {})

    target = str(config.get("target_lang", "DE")).upper().split("-")[0]
    pairs: list[tuple[str, str]] = []

    source = config.get("source_lang")
    if source:
        pairs.append((str(source).upper().split("-")[0], target))
    else:
        pairs.extend([("ES", target), ("EN", target)])

    manager = DeepLGlossaryManager(config["deepl_api_key"])
    for source_lang, target_lang in pairs:
        pair = f"{source_lang}-{target_lang}"
        if pair in glossary_ids:
            continue
        glossary_id = manager.get_or_create_glossary(source_lang, target_lang)
        if glossary_id:
            glossary_ids[pair] = glossary_id

    if cache_path:
        save_json(cache_path, glossary_ids)
    return glossary_ids


def output_path_for(input_path: str | Path, output_dir: str | Path | None, target_lang: str) -> Path:
    source = Path(input_path)
    directory = Path(output_dir) if output_dir else app_root() / "output"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{source.stem}_{target_lang.upper()}{source.suffix.lower()}"


def translate_file(input_path: str | Path, output_path: str | Path, config: dict[str, Any],
                   manifest_path: str | Path | None = None) -> dict[str, Any]:
    """Translate one drawing and write its per-label manifest next to it.

    The manifest goes to `manifest_path`, or to `<output>.manifest.json`. It is written whenever
    the engine got as far as building one: also when the post-translation checks reject the
    drawing (summary `ok` false, `delivery` "rejected", no file under the requested name) and
    when the engine aborts afterwards (the exception is re-raised).
    """
    translator = DWGDXFTranslator(config)
    if config.get("demo"):
        from .demo import DemoTranslator
        translator.translator = DemoTranslator()
    target = Path(manifest_path) if manifest_path else default_manifest_path(output_path)
    for role, drawing in (("input drawing", input_path), ("output drawing", output_path)):
        if _same_file(target, Path(drawing)):
            # Writing the manifest there would replace the drawing with a JSON file.
            raise ValueError(
                f"The manifest path is the {role} itself ({target}). Choose another name for the "
                f"manifest: CADlingua does not overwrite a drawing with it."
            )
    if target.suffix.lower() in (".dxf", ".dwg"):
        # Another drawing (or the DXF kept when the conversion back to DWG fails) would be
        # replaced by a JSON file.
        raise ValueError(
            f"The manifest path {target} has a drawing extension. The manifest is JSON: give it "
            f"another name (for example ending in .json). CADlingua does not overwrite a drawing with it."
        )
    error = None
    result = None
    try:
        result = translator.translate_document(input_path, output_path)
    except DeliveryRejected as exc:
        error = str(exc)
    except Exception:
        if getattr(translator, "manifest", None):
            keep_approved(target)
            write_manifest(target, translator.manifest)
        raise
    manifest = getattr(translator, "manifest", None)
    # Same walk the engine translated from (for a .dwg, the DXF the ODA converter made).
    gaps = dict(getattr(translator, "gap_counters", None) or {})
    summary = {
        "ok": bool(result) and error is None,
        "input": str(input_path),
        "output": str(output_path) if error is None else None,
        "translated_count": translator.translated_count,
        "skipped_count": translator.skipped_count,
        # Trust telemetry: failed_count was DISCARDED here previously — a file
        # could ship with silent per-entity failures. Now surfaced (see telemetry.py).
        "failed_count": getattr(translator, "failed_count", 0),
        "target_lang": config.get("target_lang"),
        "glossary_pairs": sorted((config.get("glossary_ids") or {}).keys()),
        "glossary_active": bool(config.get("glossary_ids")),
        "demo": bool(config.get("demo")),
        **gaps,
    }
    if manifest:
        # What happened to every label, by state; a verdict instead of a percentage.
        summary.update(summary_of(manifest))
        kept = keep_approved(target)
        if kept:
            summary["approved_manifest"] = str(kept)   # the approvals of the run this one replaces
        summary["manifest"] = str(write_manifest(target, manifest))
    if error is not None:
        summary["error"] = error
        summary["rejected_output"] = (manifest or {}).get("rejected_output")
    elif result and Path(result) != Path(output_path):
        # A .dwg was asked for and the converter could not write it back: the translation exists,
        # as DXF, under another name. Name the file that is really there and do not call it ok.
        summary["ok"] = False
        summary["output"] = str(result)
        summary["error"] = (f"The translated drawing could not be converted back to DWG, so "
                            f"{Path(output_path).name} was not written. The translation was saved "
                            f"as DXF: {result}")
    return summary
