# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html); 0.x releases are initial development.

## [Unreleased]

### Fixed
- A `.dwg` run now reports the gap counters of the DXF the converter made, so an AutoCAD table inside
  a DWG is counted instead of passing in silence.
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

### Security
- An engine failure no longer sends its exception text to the client: the answer is a generic message
  with the request id, and the cause stays in the server log. Error responses, including the unhandled
  500, now carry the same CSP, HSTS and nosniff headers as normal ones.

### Removed
- The hosted-service (SaaS) code: billing webhook and its provider logic, daily quota and rate limiting,
  Supabase login, anonymous and tenant identity, the SQLite database and the Postgres schema
  (`backend/app/billing.py`, `quota.py`, `auth.py`, `db.py`, `models.py`, `backend/migrations/`). CADlingua is now a
  tool you run yourself, for one trusted user, with no login: what `SELF_HOSTED=1` used to switch on is the only
  mode, and that variable and `AUTH_DEV`, `DEV_TIER`, `DATABASE_URL`, `REDIS_URL`, `FREE_*`, `SUPABASE_*`,
  `BILLING_PROVIDER` and `LS_*` are gone. The tests that only exercised that code went with it
  (auth, billing, multi-tenant glossary routing, quota, rate limit, schema: six files). The `X-Glossary-Id`
  response header is gone too; glossaries come from `GLOSSARY_<SRC>_<TGT>`. The CSP no longer allows Supabase.

### Changed
- A broken domain pack (missing file, invalid JSON, wrong shape, bad regular expression) stops the CLI with one
  ERROR line and keeps the web app from starting, naming the path and the cause; it used to become an empty
  pack silently. (The engine's own silent fallback in `dxf_translator.py` is still there.)
- One version number, `cadlingua.__version__` (0.1.0), imported by the web app and tied to the CHANGELOG by a test;
  the old 4.7.5 is gone.
- The upload page and the README say what has been validated (Spanish or English to German) and the README
  explains how to create a DeepL glossary and where its ID goes.
- `REQUEST_TIMEOUT_S` is gone: nothing read it.
- Removed `engine/cadlingua/app_gui.py` (no entry point) and `engine/_test_stubs/` (a fake `deepl` that shadowed the
  real package in tests); the tests use the real one.
- DWG input: CADlingua finds the ODA File Converter you installed through `CADLINGUA_ODA_PATH`, the
  versioned install folders (`ODA/ODA File Converter 27.11.0`, `ODA/ODAFileConverter*`; the newest wins) and `PATH`; it no longer looks
  inside the program bundle (the licence does not allow redistributing it). Its messages are in
  English and go to the log (stderr), so stdout stays plain JSON for a `.dwg` run. A missing
  converter gives one ERROR line with the download page. README gets a "DWG files" section with the
  licence quoted; the round trip is tested with a stand-in script only.
- Text inside anonymous `*U` blocks is now translated (a block shared by several inserts once), and
  `anonymous_block_text_count` counts only what is left: AutoCAD tables (`*T`) and dimension blocks
  (`*D`), which are a render cache that AutoCAD rebuilds from the table cells and the dimension text.

### Added
- `.github/workflows/ci.yml`: Python 3.12 and 3.13, `run_tests.py`, `scrub_check.py` and gitleaks over the whole
  history, on every push to `main` and every pull request. Actions are pinned to commit SHAs, gitleaks is a pinned
  release checked against its SHA-256, and there are no secrets and no DeepL key. The suite was run on Linux with
  Python 3.12.3 before this was written (22/22); the workflow itself has not run on GitHub yet.
- `requirements-dev.txt` for test and CI tooling (it only pulls in `requirements.txt` for now).
- `backend/tests/test_single_user.py`: no login, 12 translations in a row without a 429, no webhook route, no SaaS modules.
- `public_corpus/web/`: four AutoCAD drawings (CC0, from omd-test-drawings) with `.dxf` and `.dwg`, provenance in
  `public_corpus/SOURCES.md`, and an Examples section in the README with their real demo-mode summaries.
- `engine/tests/test_web_corpus.py`: the examples keep the counts the README states, and SOURCES.md names every file and the commit.
- `engine/tests/test_oda_discovery.py`: discovery by variable, install folder and PATH; `.dwg` round trip through the CLI with a stand-in converter.
- `engine/tests/test_anon_blocks.py`: `*U` translated once, geometry and entity counts intact, `*T`/`*D` still counted.
- The CLI summary now reports the same gaps as the web app (`proxy_entity_count`,
  `anonymous_block_text_count`, `gdt_lossy_count`), and the logs go to stderr so stdout is plain JSON.
- `backend/tests/test_key_errors.py`: the CLI without a key, with `ENGINE_DEMO=1` and its gap counters.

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
