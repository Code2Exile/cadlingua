from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .demo import NOTE as DEMO_NOTE, demo_enabled
from .keycheck import key_problem
from .manifest import is_settled
from .runtime import configure_logging, output_path_for, prepare_config, translate_file


EXIT_REJECTED = 3   # the post-translation checks rejected the drawing
EXIT_INCOMPLETE = 4  # --require-complete: delivered, but not every label is settled


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cadlingua",
        description="Translate DWG/DXF technical drawings with DeepL while preserving CAD geometry.",
    )
    parser.add_argument("input", help="Input .dxf or .dwg file")
    parser.add_argument("-o", "--output", help="Output file. Defaults to output/<name>_<target>.<ext>")
    parser.add_argument("--output-dir", help="Output directory when --output is not passed")
    parser.add_argument("--manifest", help="Per-label manifest (JSON). Defaults to <output>.manifest.json")
    parser.add_argument("--require-complete", action="store_true",
                        help="Exit with code 4 unless every label is translated or preserved on purpose "
                             "and the checks before delivery compared everything (for unattended runs)")
    parser.add_argument("--config", help="JSON config path")
    parser.add_argument("--api-key", help="DeepL API key. Prefer DEEPL_API_KEY for unattended runs")
    parser.add_argument("--source", default=None, help="Source language, e.g. ES, EN, or auto")
    parser.add_argument("--target", default=None, help="Target language, e.g. DE, FR, EN-GB (default: config, else DE)")
    parser.add_argument("--no-glossaries", action="store_true", help="Do not create/use DeepL glossaries")
    parser.add_argument("--context", action="store_true",
                        help="Send DeepL the nearest labels as context with each one (not billed)")
    parser.add_argument("--reuse", action="append", default=[], metavar="FILE",
                        help="Take the translations a person approved instead of asking DeepL: the filled-in sheet of "
                             "`cadlingua-review sheet` (.xlsx), or the manifest of an earlier drawing or revision; "
                             "repeat for more")
    parser.add_argument("--keep-proxy", action="store_true", help="Keep HTTP proxy environment variables")
    parser.add_argument("--verbose", action="store_true", help="Verbose logs")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(verbose=args.verbose)

    demo = demo_enabled()
    if demo:
        print(DEMO_NOTE, file=sys.stderr)

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"Input file not found: {input_path}", file=sys.stderr)
        return 2

    try:
        config = prepare_config(
            config_path=args.config,
            api_key=args.api_key,
            source_lang=args.source,
            target_lang=args.target,
            use_glossaries=not args.no_glossaries,
            deepl_context=args.context or None,      # not given: the config file decides
            reuse=args.reuse,
            clear_proxy=not args.keep_proxy,
            demo=demo,
        )
        problem = None if demo else key_problem(config.get("deepl_api_key"))
        if problem:
            print(f"ERROR: {problem}", file=sys.stderr)
            return 1
        output_path = Path(args.output) if args.output else output_path_for(input_path, args.output_dir, config["target_lang"])
        summary = translate_file(input_path, output_path, config, manifest_path=args.manifest)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, indent=2, ensure_ascii=False))
    labels = summary.get("labels") or {}
    attention = [f"{labels[state]} {name}" for state, name in
                 (("failed", "failed"), ("unsupported", "unsupported"), ("needs_review", "to review"))
                 if labels.get(state)]
    if attention and summary.get("delivery") != "rejected":
        # Exit code stays 0 (the drawing was delivered), so say it where a person sees it.
        print(f"WARNING: not every label was translated: {', '.join(attention)}. "
              f"See {summary.get('manifest')}", file=sys.stderr)
    if summary.get("validation") == "passed_unverified":
        print(f"WARNING: {summary.get('unverified_entities')} entities could not be fingerprinted, so the "
              f"checks before delivery did not compare their geometry (validation: passed_unverified).",
              file=sys.stderr)
    if summary.get("delivery") == "rejected":
        # A post-translation check failed: nothing was written under the requested name.
        print(f"ERROR: {summary['error']} See {summary.get('manifest')}", file=sys.stderr)
        return EXIT_REJECTED
    if not summary["ok"] and summary.get("error"):
        print(f"ERROR: {summary['error']}", file=sys.stderr)
    if summary["ok"] and args.require_complete and not is_settled(
            summary.get("coverage"), summary.get("validation")):
        # The drawing is there and the manifest says what is open; an unattended run must not
        # take it for a finished translation.
        print(f"ERROR: --require-complete: the drawing was delivered but is not complete "
              f"(coverage {summary.get('coverage')}, validation {summary.get('validation')}). "
              f"See {summary.get('manifest')}", file=sys.stderr)
        return EXIT_INCOMPLETE
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

