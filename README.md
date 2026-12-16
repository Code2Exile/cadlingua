# CADlingua

CADlingua translates the text of DXF technical drawings with DeepL for engineering teams that
send drawings abroad, keeps geometry, dimensions and codes untouched, and reports per file what it
could not translate.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Python 3.13 tested](https://img.shields.io/badge/python-3.13%20tested-3776AB?logo=python&logoColor=white)](requirements.txt)

**Before you start:**
- **A [DeepL API](https://www.deepl.com/pro-api) key is required to translate.** DeepL does the
  translation; CADlingua reads the drawing, protects what must not change, rebuilds the DXF and
  reports the gaps. There is no offline translator.
- **DXF only** in the web app. Export DWG to DXF from your CAD tool first.
- **A qualified engineer should review** a translated drawing before manufacturing.

```mermaid
flowchart LR
    A[DXF drawing] --> B[Read labels: TEXT, MTEXT, attributes, leaders, dimension text]
    B --> C[Protect dimensions, tolerances, scales and codes]
    C --> D[DeepL with a glossary per language pair]
    D --> E[Rebuild the DXF with the same coordinates and formatting]
    B --> F[Gap scan: table and block text, GD&T stacks, proxy entities]
    E --> G[Translated DXF]
    F --> H[Report per file]
    E --> H
```

## Translate a drawing

```bash
git clone https://github.com/Code2Exile/cadlingua.git
cd cadlingua
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate · Git Bash: source .venv/Scripts/activate
pip install -r requirements.txt

DEEPL_API_KEY=your-key uvicorn app.main:app --app-dir backend --port 8000
# Windows PowerShell: $env:DEEPL_API_KEY="your-key"; uvicorn app.main:app --app-dir backend --port 8000
```

To keep the key out of your shell history, copy `.env.example` to `.env`, put the key there and
start with `uvicorn app.main:app --app-dir backend --port 8000 --env-file .env` instead.
Without a key, or with one DeepL rejects, the app stops with a one-line message saying what is
missing.

Open http://127.0.0.1:8000, upload a `.dxf` (there are samples in `public_corpus/`), pick the
target language and download the translated drawing with its report.

From the command line, one file at a time:

```bash
cd engine
DEEPL_API_KEY=your-key python -m cadlingua.cli ../public_corpus/demo_piece_es.dxf --target DE -o demo_piece_es_DE.dxf
```

The CLI prints a JSON summary on stdout (logs go to stderr): translated, skipped and failed labels,
plus the gaps `proxy_entity_count`, `anonymous_block_text_count` and `gdt_lossy_count`, so you
can pipe it to `jq`.

## DWG files

The web app takes DXF only. The command line also takes **DWG**, by converting it to DXF, translating
it and converting the result back, with the **ODA File Converter**. You install it yourself:

1. Download it from the official page, <https://www.opendesign.com/guestfiles/oda_file_converter>
   (Windows x64, Linux deb, rpm or AppImage, macOS).
2. Mind its licence, quoted from <https://www.opendesign.com/node/3218>: "If you are not an ODA
   member, you can use them for non-commercial applications only." CADlingua does not include or
   redistribute the converter; whether your use is allowed is yours to check.
3. Run the CLI on the DWG:

```bash
cd engine
DEEPL_API_KEY=your-key python -m cadlingua.cli ../drawing.dwg --target DE -o drawing_DE.dwg
```

CADlingua looks for the converter in this order: the `CADLINGUA_ODA_PATH` variable (the executable
or its folder), an `ODAFileConverter` folder next to the program, the usual install folders
(`C:\Program Files\ODA\ODA File Converter 27.11.0`, which is where the official installer puts it,
and similar names; the newest version wins; `/Applications` on macOS;
`/usr/bin` and `/opt` on Linux) and your `PATH`. For an AppImage, set `CADLINGUA_ODA_PATH` to the file.

What CADlingua runs, for reference (the ODA page does not publish the command line, so this is not
official): `ODAFileConverter <input folder> <output folder> ACAD2018 DXF 0 1`, then the same with
`DWG` as the output type. The result is written as ACAD2018. The summary carries the gap counters
of the converted DXF, so a table inside a DWG is counted and not passed over in silence.

**What was tried:** on 16 December 2026, the round trip ran with the ODA File Converter 27.11 (Windows
x64) in demo mode, without a DeepL key, on `attrib-2018.dwg`, `table-2018.dwg` and `omd-plan-2018.dwg`
from [omd-test-drawings](https://github.com/005SNN/omd-test-drawings): each gave a DWG back, and the
attribute `HOUSE` came back as `[DE] HOUSE`. Not tried: other converter versions or systems, and a real
DeepL translation of a DWG. The automated tests use a stand-in script with the same command line.
Open the translated DWG in your CAD tool and review it before use.

Docker and server deployment: [DEPLOY.md](DEPLOY.md). All settings: [.env.example](.env.example).

## What you get

The web app returns `<name>_<LANG>.dxf` (for example `demo_piece_es_DE.dxf`) and the report in the
response headers, which the upload page shows as a table. A real excerpt, **produced by the demo
mode below, so the counts are real but nothing was translated**:

```text
public_corpus/demo_piece_es.dxf -> demo_piece_es_DE.dxf
X-Translated-Count: 2        labels sent to the translator
X-Skipped-Count: 4           kept as-is: codes, dimensions, already in target
X-Gdt-Lossy-Count: 1         GD&T stack (H7/h6) to verify by hand
X-Any-Silent-Risk: true

public_corpus/ezdxf_mit/acad_table_simple.dxf -> acad_table_simple_DE.dxf
X-Translated-Count: 0
X-Anon-Block-Count: 7        labels inside an AutoCAD table: counted, NOT translated
X-Completeness: 0.0
X-Any-Silent-Risk: true
```

## Check the pipeline without a key: labels are marked, not translated

`ENGINE_DEMO=1` runs the real engine with a stand-in translator. **Nothing is translated**: each
label is only marked `[DE] …`. It shows which labels would go to DeepL, what is protected and what
the report flags; the page says so in a banner and its footer reads `engine: demo, no translation`.

```bash
ENGINE_DEMO=1 uvicorn app.main:app --app-dir backend --port 8000
```

The command line honours it too, with no key:

```bash
cd engine
ENGINE_DEMO=1 python -m cadlingua.cli ../public_corpus/demo_piece_es.dxf --target DE -o demo_piece_es_DE.dxf
```

## Examples

`public_corpus/web/` holds four drawings made in AutoCAD LT and published under CC0 (source and commit in
[public_corpus/SOURCES.md](public_corpus/SOURCES.md)), each as `.dxf` plus the `.dwg` AutoCAD saved. They are in
English, so they show what CADlingua counts and keeps; for a Spanish drawing see `public_corpus/demo_piece_es.dxf`.
The summaries below are real output in demo mode (no key, labels only marked, nothing translated):

```bash
cd engine
ENGINE_DEMO=1 python -m cadlingua.cli ../public_corpus/web/table-2018.dxf --target DE -o table-2018_DE.dxf
```

| Example | What it holds | What the summary says |
|---|---|---|
| `table-2018.dxf` | One AutoCAD table | `translated_count` 0, `anonymous_block_text_count` **7**: the cells are a gap, counted and not hidden |
| `omd-plan-2018.dxf` | Floor plan with 8 dimensions, A3 layout, 2 viewports | `translated_count` 0, `anonymous_block_text_count` **8**: the dimension text sits in `*D` blocks |
| `attrib-2018.dxf` | Title block with attributes `HOUSE` and `A-02` | `translated_count` 1 (`HOUSE`), `skipped_count` 3: the sheet code `A-02` is kept |
| `leader-2018.dxf` | A leader with the note `NOTE 1` | `translated_count` 1, no gaps |

With a DeepL key, drop `ENGINE_DEMO=1` and set `DEEPL_API_KEY`. The `.dwg` files go through the
[DWG flow](#dwg-files).

## What it does

- Rewrites TEXT, MTEXT, block attributes, leaders and dimension text in a DXF; coordinates are untouched.
- Keeps dimensions, tolerances, scales and codes verbatim (`Ø12`, `R5`, `1:50`, `H7/h6`).
- Preserves MTEXT formatting (paragraphs, fonts, heights). Labels that would overflow their box can be shortened with abbreviations you define in a domain pack (none by default).
- Uses DeepL glossaries per language pair and optional per-company *domain packs* (brand names to keep, code formats, abbreviations): see `engine/domains/example_industrial.json`.
- Reports silent gaps per file: labels that failed, text inside anonymous blocks (tables, dimensions in blocks), GD&T stacks to check by hand, proxy entities, completeness.

## Your own settings stay out of git

| What | Where (git-ignored) | Template |
|---|---|---|
| Web service settings and the DeepL key | `.env` | `.env.example` |
| CLI defaults: languages, glossary ids, fixed translations | `engine/config/default_config.json` | `engine/config/default_config.example.json` |
| Company vocabulary: brand names, code formats, abbreviations | `engine/domains/private_<name>.json`, set `DOMAIN_PACK` | `engine/domains/example_industrial.json` |

## Glossaries

CADlingua uses a DeepL glossary only when you give it the glossary's ID. It does not create one for you and
none ships with it. Create the glossary in your DeepL account (the website, or the API as below), copy the ID
and set it for the language pair: `GLOSSARY_ES_DE=<id>` for the web app, or `"glossary_ids": {"ES-DE": "<id>"}`
in `engine/config/default_config.json` for the CLI.

```python
import deepl

client = deepl.DeepLClient("your-key")
glossary = client.create_glossary("my-terms", source_lang="ES", target_lang="DE",
                                  entries={"chapa": "Blech", "soldadura": "Schweißnaht"})
print(glossary.glossary_id)
```

That snippet was checked against the signatures of `deepl` 2.1 and not run, because there is no DeepL key on the
machine it was written on. Without a glossary ID the run still works: DeepL translates without your
terminology and `glossary_active` is `false` in the summary.

## Limits worth knowing

- **Validated so far:** Spanish or English drawings translated to German. The source language is detected as
  Spanish or English only, and the text-fit logic is tuned for German. The page offers other targets
  (French, Italian, Portuguese, Polish, Dutch, English, Spanish): they go through DeepL, but nobody has checked
  their results or the fit.

- **DXF only** in the web app; the CLI opens DWG only if you install the ODA File Converter yourself (see [DWG files](#dwg-files); non-commercial use unless you are an ODA member).
- Text inside anonymous `*U` blocks is translated. Text in AutoCAD tables (`*T`) and in dimension blocks (`*D`) is **counted, not translated**: those blocks are only a drawing cache that AutoCAD rebuilds from the table cells and the dimension text, which the library cannot edit reliably. The report shows how many labels this leaves.
- Behind a proxy or antivirus that re-signs HTTPS, point `REQUESTS_CA_BUNDLE` (or `SSL_CERT_FILE`) to your CA bundle; CADlingua passes it to the DeepL client.
- A machine translation of a drawing is an aid, not a replacement: a qualified engineer should review it before manufacturing.
- CADlingua is a tool you run yourself, for one trusted user: there is no login, account system or billing. Do not expose it to the internet without access control (see [DEPLOY.md](DEPLOY.md)).

## Tests

```bash
python run_tests.py      # all the offline test files, no key and no network needed
```

## Project layout

```
engine/cadlingua/   translation engine, CLI, trust telemetry
backend/app/        FastAPI service + upload page
trust/              optional LLM second-opinion reviewer, disclaimer texts
public_corpus/      sample drawings (synthetic + ezdxf examples)
docs/ROADMAP.md     what works, open decisions, known limitations
```

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report security
problems privately as described in [SECURITY.md](SECURITY.md).

## License

Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Third-party notices in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
