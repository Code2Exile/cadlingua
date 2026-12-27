# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html); 0.x releases are initial development.

## [Unreleased]

### Added
- `require_complete=true` on `POST /api/translate`, and a checkbox on the upload page: the rule of `--require-complete`
  for the web app. A drawing that is delivered but not settled answers 409 with the drawing as the body and
  `X-Require-Complete: not_met`. Without the field nothing changes.
- `cadlingua-review approve` marks labels of a manifest as approved by a person, and `cadlingua-review tmx` exports the
  approved ones as TMX 1.4. A new run no longer loses them: the manifest it replaces is kept as
  `<name>.approved-<n>.manifest.json`.
- `cadlingua-review sheet` writes the labels to review as an Excel sheet, one row per different text, and
  `cadlingua-review approve --sheet` reads the rows marked `yes`, corrections included. New dependency: openpyxl.
- The filled-in sheet works on its own: `cadlingua --reuse plan_DE.dxf.review.xlsx`, without approving in the manifest first.
- Web app: download the Excel sheet with the drawing and upload it filled in (`?manifest=review`, form field `review`).
- `cadlingua --reuse <manifest>` takes the translations a person approved in an earlier run instead of asking DeepL, for a new
  revision of a drawing. The labels carry the approval into the new manifest.
- `cadlingua --context` (config `deepl_context`) sends the nearest labels to DeepL as context. Off by default.
- `cadlingua-log write` logs every label (text, position, format, sizes) and every dimension (kind, measured value, unit,
  tolerance, whether the number written agrees) as JSON Lines. `cadlingua-log analyze` looks for faults in it and
  compares two runs.

### Changed
- Each different text is sent to DeepL once, up to 50 per call, instead of one call per label. A drawing with 3000 labels
  and 100 different texts needed 3000 calls and now needs a handful, and the repeated characters are no longer sent. If
  DeepL rejects a call because of a text, its texts are sent one by one, so a bad text costs only its own labels.

### Fixed
- The language of a label in capitals is guessed from its lower-case form. The detector is case-sensitive, so TUBERÍA
  ELÉCTRICA was sent to DeepL as English. On 60 Spanish labels written for the measurement, 45 are now recognised instead
  of 12 and 3 are taken for English instead of 14; on their 60 English equivalents, 47 instead of 30 and 1 instead of 5.
- `DeepLGlossaryManager.update_glossary_terms` replaces a glossary created by an earlier run. It only deleted the one
  in its own cache, so in a new process it kept the old glossary and still answered that it had been updated.

## [1.0.0] - 2026-12-18

### Removed
- The `trust/` folder: an LLM second-opinion reviewer that nothing in the engine, the command line or the web app
  called, and a draft of disclaimer texts. The disclaimer the upload page shows is unchanged.

### Changed
- If the engine returns without an error but without the translated drawing, the web app's 500 now names the request
  id and the server log records what the request's folder held. The cause of that case is still unknown: it was seen
  during manual runs and could not be reproduced.

### Fixed
- DXF R12 drawings are no longer rejected by the saved-file check (ezdxf's save stamp sits elsewhere in R12, and a file
  without handles is now compared by position).
- `--manifest` pointing at the input or the output drawing is refused instead of overwriting that drawing with the manifest.
- `--manifest` with a `.dxf` or `.dwg` name is refused: it used to replace any other drawing with that name by the JSON
  manifest and exit 0.
- When the ODA converter cannot write the DWG back, the DXF it keeps no longer replaces a file that already has that
  name (`piece_DE.dxf` for `-o piece_DE.dwg`): it goes to the first free name (`piece_DE-2.dxf`, `piece_DE-3.dxf`...),
  which the summary names.
- The target language is trimmed and upper-cased before it is checked and used (`--target`, the config file and `TARGET_LANG`),
  and `ES-419` is accepted.
- A column break in MTEXT no longer glues the two lines it separates: the translator gets them apart and the break is
  written back in its place.
- A column break, dimension wrap or paragraph break at the start or the end of an MTEXT is written back in its place
  instead of being dropped (the label was reported `needs_review` / `inline_format_moved`).
- When the translator fails for every label, the web app answers 502 with «The translator failed for every label; nothing
  was written», instead of the generic 500 (the cause stays in the server log).
- An underlined, overlined or struck-through heading in MTEXT is now translated. It was skipped as if it were a
  format code and its label was still reported as translated.
- A non-breaking space in MTEXT is kept instead of being drawn as a stray backslash-tilde.
- When the translator fails for every label, no output file is written and the manifest says `aborted`; an untranslated
  drawing used to be left under the requested name with a manifest that said `delivered`.
- An output path that is the input drawing is refused instead of overwriting the original, and the manifest's input
  hash is the one the file had before the run.
- A translation with characters outside the drawing's code page (Polish into an R2000 or R2004 DXF, for example) is no
  longer rejected by the saved-file check.
- If the ODA converter cannot write the DWG back, the command line exits 1 and the summary names the DXF it kept instead
  of a `.dwg` that does not exist.
- The per-label guard now catches a changed short unit next to a number (`5 in`, `24 V`, `40 Nm`, `3 kN`): that label is
  kept as it was, with state `failed`.
- The command line refuses `--target EN` or `PT` without a region (and anything that is not a language code) before
  reading the drawing, with the same message as the web app.
- The web app refuses a write request that comes from another web origin (`Origin` of another site) or whose `Host`
  is not `localhost`, `127.0.0.1` or `::1`, with 403; list other names in `ALLOWED_HOSTS` (CORS origins are also
  accepted). Before, any page open in the user's browser could post a drawing and spend the user's DeepL quota.
- `target_lang` must be a language code such as `DE` or `EN-GB`, else 400; `EN` and `PT` without a region get 400
  with the codes to use (`EN-GB` or `EN-US`, `PT-PT` or `PT-BR`), and a `TARGET_LANG` like that stops the start. Before, they
  ended in a generic 500. A line break in it used to crash the
  response and leave the drawing in the system temp folder, and `../` ended up in the download name and the ZIP.
- The manifest the API returns (`?manifest=zip`) no longer holds the server's temporary paths; it names the uploaded
  file and the download. The request's temporary folder is removed on every path, also when writing the upload fails.
- The real-DeepL smoke test demanded 30 translations on a drawing with 11 labels, so it could not pass; its threshold
  is now the 4 labels the engine sends, kept equal to what demo mode measures by an offline test. It no longer prints
  characters of the key. The chaos test uses a synthetic drawing code.
- A config file you point at with `--config` or `CADLINGUA_CONFIG` that does not exist (or is not valid JSON, or not a
  JSON object) now stops the run with one `ERROR` line naming the path and where it came from, exit code 1, no
  output file. Before, it was ignored in silence and the built-in defaults applied as if your settings had been read.
  The optional default `engine/config/default_config.json` of a checkout stays optional.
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
- `X-Validation` can be `passed_unverified`; the web app then also sends `X-Unverified-Entities`, sets `X-Any-Silent-Risk`
  to `true` and marks the row on the page.
- The target-language rule exists once, in the engine package, and the web app uses it (before, `backend/app/security.py`
  kept a copy).
- A label whose inline format moved (a colour or height around one word) or that lost a paragraph or column break is
  reported as `needs_review` (`inline_format_moved`) instead of translated.
- Labels in a non-Latin script are reported as `unsupported` (`unsupported_script`) instead of preserved, and a label the
  engine guesses is already in the target language is `needs_review` instead of preserved; the guess now also applies to
  a Spanish target.
- The validation status is `passed_unverified` (with `unverified_entities`) instead of `passed` when some entities could
  not be fingerprinted for the geometry check.
- Before delivery, every object of the saved file (tables, blocks, entities, objects) is compared by handle, or by position in a DXF R12 without handles, with the
  drawing saved unchanged; only label text and the declared MTEXT height and width may differ. The check used to
  compare geometry in memory only. This is the main cost of the checks; the README gives the measurement.
- A label the translator returns unchanged is reported as `needs_review` (`unchanged_by_translator`) instead of translated.
- The web app imports `cadlingua` as an installed package and no longer edits `sys.path`
  (`backend/app/main.py`, `engine_iface.py`). To run it: `pip install ".[web]"` (README, DEPLOY.md and the
  Dockerfile do that; before, `pip install -r requirements.txt` and starting from the repository was enough).
  For development, `pip install -r requirements-dev.txt` installs this checkout in editable mode with the web
  extra plus pytest; CI does the same, and `python run_tests.py` stops with that instruction if `cadlingua` is
  missing or comes from somewhere else. Without the package the app says `pip install ".[web]"` instead of a
  bare ImportError. A test fails if the backend touches `sys.path` again.
- The tests run with pytest (`pytest==9.1.1` in `requirements-dev.txt`, configured in
  `pyproject.toml`). `python run_tests.py` is still the one command: it runs pytest over every test
  file and then four whole-run checks, and
  prints PASS/FAIL per file. It now needs `pip install -r requirements-dev.txt`; every test file
  still runs on its own with plain `python`. A root `conftest.py` gives each test the same
  offline environment and restores it afterwards, and turns the failed checks that two older
  files only recorded in a list into test failures (under pytest they would have passed).
- Where the CLI writes when it is installed with pip. It used to hang `output/`, `logs/` and
  `config/` from the folder above the package, which for an installed package is `site-packages`
  (measured: `site-packages/output/demo_piece_es_DE.dxf` and `site-packages/logs/`). Now an
  installed CLI writes `output/` and `logs/` in the current folder, reads a config only from
  `--config` or the new `CADLINGUA_CONFIG` variable, and keeps the glossary-id cache next to that
  config file (or nowhere). Run from the repository nothing changes: `engine/output`,
  `engine/logs`, `engine/config/`.
- `engine/cadlingua/engines/dxf_translator.py` (1166 lines, one class doing six things) is split by
  concern. Each method moved as it was, into one mixin per file: `rules.py` (what is kept and what
  counts as language), `classify.py` (translate or keep, source language), `translate_call.py` (the
  call to the translator and the shielded number-with-unit tokens), `mtext_format.py`, `overflow.py`
  and `dwg.py` (ODA conversion). `dxf_translator.py` keeps the engine itself. No
  behaviour change: the labels of the corpus manifests are identical.
- A broken domain pack (missing file, invalid JSON, wrong shape, bad regular expression) stops the CLI with one
  ERROR line and keeps the web app from starting, naming the path and the cause; it used to become an empty
  pack silently. The engine no longer falls back to an empty pack either: `translate_document` loads the pack
  first and raises `DomainPackError`, so a library user gets the same path and cause.
- The core no longer carries language-specific words. `PESO` and the page indicator `DE` (`Hoja 1 DE 2` ->
  `Blatt 1 VON 2`), which used to be fixed in `dxf_translator.py`, now come from a domain pack through the new keys
  `short_translatable_words` and `short_direct_translations` (`"DE|DE": "VON"`), validated like the rest of the
  pack. Example: `public_corpus/domains/titleblock_es_de.json`. Without a pack, `PESO` and `DE` are kept as
  they are (before, they went to DeepL); the expected manifests of the corpus did not change, because no
  corpus drawing has those labels alone.
- One version number, `cadlingua.__version__`, imported by the web app and tied to the CHANGELOG by a test;
  the old 4.7.5 is gone.
- The upload page and the README say what has been tested (Spanish or English to German, in demo mode only) and the README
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
- One walk over the drawing (`engine/cadlingua/inventory.py`): layouts, named and anonymous blocks,
  attributes of nested inserts, dimensions, multileaders, tolerances, tables and proxy entities are
  visited once, and the engine translates from the same list the report counts. Before, the engine
  walked the drawing in three passes and the report read the file a second time.
- The engine now keeps one record per label (`engine/cadlingua/manifest.py`): handle, container,
  entity type, original and final text, and one state: `translated`, `preserved` (with the rule
  that kept it), `failed`, `unsupported` or `needs_review`. Short labels kept by a length rule
  (`NO`, `EJE`, `Nº 5`), labels kept whole because of a `%%U` escape, text in `*U` blocks, flattened
  stacked tolerances and safety warnings are `needs_review`, not silently "skipped".
- MULTILEADER text is now translated (state `needs_review`: not checked in AutoCAD). The engine
  looked for it in an attribute ezdxf does not have, so it was neither translated nor counted.
  A DIMENSION text override inside a named block is now translated like one in a layout.
- In a `*T` or `*D` block, a plain number is reported as `preserved` and only real text as
  `unsupported`; `anonymous_block_text_count` still counts both (an upper bound).
- Postconditions before delivery (`engine/cadlingua/postconditions.py`). The drawing is saved
  under a temporary name, read back, and gets the requested name only if five checks pass:
  every label has a record and nothing appeared or vanished; numbers, codes, units, tolerances
  and `<>` are the same multiset in every label; no protection tag is left; every entity keeps
  its handle, type and all DXF tags except the label text (an MTEXT may shrink only where its
  record declares it); the file on disk holds each record's final text. If one fails the engine
  raises `DeliveryRejected`, the file is kept as `<name>.rejected.dxf` and the manifest lists the
  violations with their handles.
- A translator answer that is empty, keeps a protection tag or changes a number, code, unit or
  tolerance is no longer written: that label stays as it was with state `failed` and the reason,
  and the rest of the drawing is delivered. Not measured with a real DeepL key: how often its
  answers trip this guard.
- The report is label counts by state and a verdict, not a ratio. CLI summary: `labels`
  (`translated`, `preserved`, `failed`, `unsupported`, `needs_review`, `total`), `coverage`,
  `validation`, `delivery` and `manifest`. Response headers: `X-Labels-Total`, `X-Labels-Translated`,
  `X-Labels-Preserved`, `X-Labels-Failed`, `X-Labels-Unsupported`, `X-Labels-Needs-Review`,
  `X-Coverage`, `X-Validation`; the upload page shows them. `X-Any-Silent-Risk` is also true when
  coverage is not `complete`. The older counters and headers are still sent.
- The CLI writes the manifest to `<output>.manifest.json` (or `--manifest PATH`), also when the
  drawing is rejected. It exits with code 3 on a rejected drawing and prints a `WARNING` line on
  stderr when a delivered drawing has failed, unsupported or to-review labels (exit code 0).
  `*.manifest.json` is git-ignored: a manifest quotes every label of a drawing.
- `POST /api/translate?manifest=zip` returns the drawing and its manifest in one ZIP; a rejected
  drawing is a 422 with the reason and no file.
- MTEXT: `\U+00B0` and the like (a character written as its code point, as AutoCAD does for the
  degree sign) is read as that character instead of being dropped as a format code, so `27°`
  in a dimension block is a number and not text.
- The translation checks add run time; the README gives the one measurement.

### Added
- The manifest lists proxy objects that are not drawn (OBJECTS section) under `unreadable_objects`, so every proxy the
  counter reports is named.
- `cadlingua --require-complete` exits with code 4 when the delivered drawing has failed, unsupported or to-review
  labels, or the checks could not compare everything.
- A fifth example, `public_corpus/web/EXA-CIV-SEC-001.dxf` (a civil-engineering typical section, 82 labels, from
  African River Corridors' technical_drawings_for_agents, Apache-2.0, commit c225b86, unmodified), with its
  licence and NOTICE beside it, an entry in `THIRD_PARTY_NOTICES.md`, a row in the README Examples table and its
  expected manifest. Demo mode: 28 translated, 54 kept, no gaps.
- `pyproject.toml`: the engine is an installable package (`pip install .`) with a `cadlingua`
  command; the version comes from `cadlingua.__version__`, the dependencies are the ones of
  `requirements.txt` (the web ones as the `web` extra), which stays the way to install everything.
  `engine/tests/test_packaging.py` checks that the two lists agree and where an installed CLI writes.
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
- `engine/tests/test_inventory.py`: on every corpus drawing the engine's records equal an
  independent walk of the input; every label has one state; a drawing with every kind of text
  holder gets the expected state per label and the saved file holds each record's final text.
- `engine/tests/test_postconditions.py`: clean drawings pass the five checks; a translator that
  changes a number costs one label; a translator that touches a dimension it was not given, moves
  a line, or a save that writes something else, gets the delivery rejected.
- `public_corpus/expected_manifests/` with `engine/tests/test_corpus_manifests.py`: every corpus
  drawing is compared label by label with their expected manifest
  (`--update` regenerates them after an intended change).
- `engine/tests/test_manifest_cli.py`: default and explicit manifest path, summary by state,
  warning on stderr, exit code 3 with no output file on a rejected drawing.
- `backend/tests/test_demo_engine.py`: `X-Labels-*` headers, the manifest ZIP and the 422 on a
  rejected drawing. `backend/tests/test_telemetry_api.py` fails if a completeness ratio comes back.

### Removed
- The `X-Completeness` header and the copy of its formula in `backend/app/main.py`.
- `telemetry.completeness()` and `telemetry.build_telemetry()`: the ratio left out everything that
  was skipped and read 1.0 for a drawing with nothing to translate, and nothing called
  `build_telemetry`. Their tests now check the verdict that replaces the ratio
  (`manifest.coverage`: `complete`, `needs_review`, `incomplete`, `no_labels`, `unknown`).
  The old counters (`translated_count`, `skipped_count`, `failed_count`, `proxy_entity_count`,
  `anonymous_block_text_count`, `gdt_lossy_count`) stay, because the CLI summary, the response
  headers and their tests read them; they are now derived from the same walk.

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

[Unreleased]: https://github.com/Code2Exile/cadlingua/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Code2Exile/cadlingua/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/Code2Exile/cadlingua/releases/tag/v0.1.0
