from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .demo import NOTE as DEMO_NOTE, demo_enabled
from .keycheck import key_problem
from .runtime import configure_logging, output_path_for, prepare_config, translate_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cadlingua",
        description="Translate DWG/DXF technical drawings with DeepL while preserving CAD geometry.",
    )
    parser.add_argument("input", help="Input .dxf or .dwg file")
    parser.add_argument("-o", "--output", help="Output file. Defaults to output/<name>_<target>.<ext>")
    parser.add_argument("--output-dir", help="Output directory when --output is not passed")
    parser.add_argument("--config", help="JSON config path")
    parser.add_argument("--api-key", help="DeepL API key. Prefer DEEPL_API_KEY for unattended runs")
    parser.add_argument("--source", default=None, help="Source language, e.g. ES, EN, or auto")
    parser.add_argument("--target", default=None, help="Target language, e.g. DE, FR, EN-GB (default: config, else DE)")
    parser.add_argument("--no-glossaries", action="store_true", help="Do not create/use DeepL glossaries")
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
            clear_proxy=not args.keep_proxy,
            demo=demo,
        )
        problem = None if demo else key_problem(config.get("deepl_api_key"))
        if problem:
            print(f"ERROR: {problem}", file=sys.stderr)
            return 1
        output_path = Path(args.output) if args.output else output_path_for(input_path, args.output_dir, config["target_lang"])
        summary = translate_file(input_path, output_path, config)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

