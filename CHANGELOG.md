# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html); 0.x releases are initial development.

## [Unreleased]

### Fixed
- The CLI now honours `ENGINE_DEMO=1`, as the missing-key message promises: no key needed, labels
  are marked `[DE] …` (nothing is translated), a stderr note says so and the summary has
  `"demo": true`. The stand-in translator moved to `engine/cadlingua/demo.py`, shared with the web app.
- A missing or rejected DeepL key now stops the CLI and the web app with one line that says
  what is missing and where to put it, instead of a traceback or a half-written file.
- The DeepL client honours `REQUESTS_CA_BUNDLE` / `SSL_CERT_FILE`, so it works behind proxies
  and antivirus software that re-sign HTTPS.
- `scrub_check.py` also works in a downloaded ZIP (no `.git`): it skips logs, output and your own
  `.env` like `.gitignore` does, so `python run_tests.py` stays green after you have run the CLI.
- `scrub_check.py` scans only what git would publish, so a key in your git-ignored `.env` or a
  runtime log no longer fails the test suite.

### Changed
- Text inside anonymous `*U` blocks is now translated (a block shared by several inserts once), and
  `anonymous_block_text_count` counts only what is left: AutoCAD tables (`*T`) and dimension blocks
  (`*D`), which are a render cache that AutoCAD rebuilds from the table cells and the dimension text.

### Added
- `engine/tests/test_anon_blocks.py`: `*U` translated once, geometry and entity counts intact, `*T`/`*D` still counted.
- The CLI summary now reports the same gaps as the web app (`proxy_entity_count`,
  `anonymous_block_text_count`, `gdt_lossy_count`), and the logs go to stderr so stdout is plain JSON.
- `backend/tests/test_key_errors.py` (23 offline test files in total).

## [0.1.0] - 2026-12-16

### Added
- DXF translation with DeepL: TEXT, MTEXT, block attributes, leaders and dimension text, with
  geometry, dimensions, tolerances and drawing codes preserved.
- DeepL glossaries per language pair (`GLOSSARY_<SRC>_<TGT>`) and per-company domain packs.
- Per-file report of what could not be translated: failed labels, text in anonymous blocks,
  lossy GD&T stacks, proxy entities, completeness.
- FastAPI service with an upload page, a CLI, `SELF_HOSTED=1` single-user mode and
  `ENGINE_DEMO=1` pipeline check without a key (labels marked, not translated).
- Optional LLM second-opinion reviewer (`trust/`), model set with `CADLINGUA_REVIEW_MODEL`.
- 21 offline test files (`python run_tests.py`), Dockerfile and deployment guide.
- Contributing guide, security policy, issue and pull request templates.

[Unreleased]: https://github.com/Code2Exile/cadlingua/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Code2Exile/cadlingua/releases/tag/v0.1.0
