# CADlingua

CADlingua translates the text of DXF technical drawings with DeepL for engineering teams that
send drawings abroad, keeps geometry, dimensions and codes untouched, and reports per file what it
could not translate.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Python 3.12 | 3.13 tested](https://img.shields.io/badge/python-3.12%20%7C%203.13%20tested-3776AB?logo=python&logoColor=white)](.github/workflows/ci.yml)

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
    D --> E[Rebuild the DXF with the same coordinates; moved format is flagged, shrunk text is listed in the manifest]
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
pip install ".[web]"                # the package and the web app's dependencies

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

The CLI prints a JSON summary on stdout (logs go to stderr), so you can pipe it to `jq`: the labels
counted by state (`labels`), a verdict (`coverage`), the result of the checks run before delivery
(`validation`) and the path of the per-label manifest it wrote next to the drawing
(`<output>.manifest.json`, or `--manifest PATH`, which is refused if it is the input or the output drawing or ends in `.dxf` or `.dwg`). See [What you get](#what-you-get). The older
counters (`translated_count`, `skipped_count`, `failed_count`, `proxy_entity_count`,
`anonymous_block_text_count`, `gdt_lossy_count`) are still there. The command line refuses, and writes nothing,
for an output path that is the input drawing (it would overwrite the original) and a target language DeepL would not accept
(`EN` or `PT` without a region: use `EN-GB`, `EN-US`, `PT-PT` or `PT-BR`). The target is trimmed and upper-cased (` de ` is `DE`)
and a numeric region such as `ES-419` is accepted; only the shape is checked, so `DE-DE` passes the check and DeepL refuses it.

The web app imports `cadlingua` as an installed package, so the install above is not optional.
`pip install .` alone gives the engine, its three dependencies and a `cadlingua` command anywhere,
without the web app (`.[web]` adds FastAPI and uvicorn):

```bash
pip install .
DEEPL_API_KEY=your-key cadlingua path/to/drawing.dxf --target DE
```

Installed this way it writes `output/` and `logs/` in the folder you run it from, and reads a
config file only from `--config PATH` or the `CADLINGUA_CONFIG` variable (there is no default
config file outside the repository). Run from the repository as above, nothing changes: it keeps
using `engine/output`, `engine/logs` and `engine/config/default_config.json`.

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

Docker and server deployment: [DEPLOY.md](DEPLOY.md), which lists every setting; [.env.example](.env.example) is a template of the usual ones.

## What you get

The translated drawing, `<name>_<LANG>.dxf`, and a report that says what happened to **every
label**, not a percentage.

**One record per label.** The manifest (`<output>.manifest.json` from the CLI) lists each label
with its handle, where it sits (layout or block), its entity type, the text before and after, and
exactly one state. Real output, **produced by the demo mode below, so the states are real but
nothing was translated** (`public_corpus/demo_piece_es.dxf`, six labels):

```text
8A TEXT  translated    translated                    CHAPA DE ACERO      -> [DE] CHAPA DE ACERO
8B TEXT  preserved     view_label_or_scale           DETALLE A
8C TEXT  preserved     dimension_or_number           Ø12
8D TEXT  preserved     dimension_or_number           R5
8E TEXT  preserved     view_label_or_scale           ESC. 1:50
8F MTEXT needs_review  stacked_tolerance_flattened   AJUSTE \SH7^h6; mm  -> [DE] AJUSTE H7/h6 mm
```

| State | Meaning |
|---|---|
| `translated` | Sent to the translator and written back. |
| `preserved` | Kept verbatim on purpose; the reason names the rule: a number or size (`dimension_or_number`), a view label or scale, a one-character mark, a code with more digits than letters (`A-02`), a GD&T frame. |
| `needs_review` | Written or kept, but look at it: a short label kept by a length rule (`NO`, `EJE`, `PLAN`, `Nº 5`), a label kept whole because of a `%%U` escape, text in an anonymous `*U` block or a MULTILEADER (not checked in AutoCAD), a dimension override whose drawn block is not regenerated, a stacked tolerance flattened to `H7/h6`, a safety warning, a label the translator gave back unchanged (`unchanged_by_translator`), a label whose inline format moved (`inline_format_moved`: a colour or height around one word, or a paragraph or column break the translator merged), a label the engine guesses is already in the target language (`already_in_target_language`). |
| `unsupported` | Real text the engine cannot write: an AutoCAD table or dimension block, a proxy entity, a multiline attribute, an entity type it does not know, text in a non-Latin script (`unsupported_script`: Cyrillic, Greek, CJK; the classifier only knows Latin). |
| `failed` | The translator raised an error, or its answer was empty, kept a protection tag or changed a number, code, unit or tolerance. The label stays as it was. |

**A verdict instead of a ratio.** `coverage` is `complete` only when every label has a state and that state
is `translated`, or `preserved` by a rule the manifest names. It says nothing about how good the translation is, how the
drawing looks, or what AutoCAD will do with the written text: a `complete` drawing still needs an engineer's review.
Otherwise `needs_review`, `incomplete` (something failed or is unsupported),
`unknown` (an entity whose text cannot be read) or `no_labels`. The CLI exits 0 when the drawing is
delivered and prints `WARNING: not every label was translated: …` on stderr when it is not `complete`.

`delivery` says what happened to the file: `delivered`; `rejected` (a check before delivery failed: nothing is written under
the requested name); or `aborted` (the translator failed for every label: nothing is written and `output` is `null`).
The manifest also lists, under `unreadable_objects`, the proxy objects that are not drawn (OBJECTS section), so every
proxy the counter reports is named.

**Exit codes of the command line:**

| Code | Meaning |
|---|---|
| 0 | Delivered. Read the warning on stderr if the verdict is not `complete`. |
| 1 | An error: no key, a file that cannot be read, a failed conversion, every label failed (`aborted`), an output path, or a `--manifest` path, that is the same as the input or the output drawing, a `--manifest` path ending in `.dxf` or `.dwg`, a target such as `EN` or `PT` without a region. |
| 2 | The input file does not exist. |
| 3 | A check before delivery failed (`rejected`). |
| 4 | `--require-complete` was given and the drawing was delivered but is not settled: its verdict is not `complete` or `no_labels`, or the checks could not compare everything (`passed_unverified`). |

`--require-complete` is for unattended runs: it keeps a script from taking a `needs_review` drawing for a finished one.

**Checks before delivery.** The drawing is saved under a temporary name, read back, and only gets
the name you asked for if five checks pass: every label has a record and none appeared or vanished;
numbers, codes, units, tolerances and `<>` are the same in every label before and after; no
protection tag is left in a text; the label guard also holds short units next to a number (`5 in`, `24 V`);
and the saved file as a whole matches the drawing: before translating, the drawing is saved unchanged as a baseline,
and at the end both files are read raw and every object is compared by handle (by position in a DXF R12, which has no handles) in TABLES, BLOCKS, ENTITIES and OBJECTS
(HEADER, CLASSES and the dictionary entry where ezdxf stamps its version and the time are left out). Only the text of
the labels and the height and width of an MTEXT, as the label's record declares them, may differ. If one check fails, the
CLI exits with code 3, writes nothing under the requested name (the file is kept as `<name>.rejected.dxf`) and the
manifest lists each violation with the handle of the entity; the web app answers 422 with the reason.

`validation` is `passed`, `failed`, or `passed_unverified` when some entities could not be fingerprinted for the comparison
(the count is `unverified_entities`; the CLI warns on stderr and `--require-complete` refuses it).

These checks cost time: on a synthetic drawing with 75,000 entities a run took 15.7 s instead of
6.3 s (about 2.5 times; measured in demo mode, without the DeepL calls).

**From the web app.** The response headers carry the counts, and the upload page shows them:

```text
public_corpus/demo_piece_es.dxf -> demo_piece_es_DE.dxf
X-Labels-Total: 6
X-Labels-Translated: 1
X-Labels-Preserved: 4        kept on purpose: Ø12, R5, ESC. 1:50, DETALLE A
X-Labels-Needs-Review: 1     the stacked tolerance H7/h6
X-Labels-Unsupported: 0
X-Labels-Failed: 0
X-Coverage: needs_review
X-Validation: passed         or passed_unverified, or not_run

public_corpus/ezdxf_mit/acad_table_simple.dxf -> acad_table_simple_DE.dxf
X-Labels-Total: 7
X-Labels-Preserved: 6        the cells 1 to 6
X-Labels-Unsupported: 1      the cell "Title": text inside an AutoCAD table, NOT translated
X-Coverage: incomplete
```

`X-Validation` is `passed_unverified` when some entities could not be compared (then `X-Unverified-Entities` gives the
count, `X-Any-Silent-Risk` is `true` and the page marks the row). The answers that are not a download: 400 for a target
that is not a language code (`EN` and `PT` need a region), 403 for a request from another origin or host, 415 for a file that
is not a DXF, 413 for an upload over the limit, 422 when a check before delivery failed, and 502 when the translator
failed for every label (nothing is written).

With the form field `require_complete=true`, a drawing that is delivered but not settled answers **409** instead of 200, by the
same rule as `--require-complete`. The drawing is still the body of that answer, and `X-Require-Complete` is `met` or `not_met`.
Read that header to tell it from an error: `curl -f` drops the body of a 409. The upload page has it as a checkbox, which downloads
the ZIP below and says in red when the translation is not complete.

`POST /api/translate?manifest=zip` returns a ZIP with the drawing and its manifest; `?manifest=review` adds the Excel sheet to
review, and the form field `review` takes it back filled in (`X-Reused-Approvals` counts the labels that used it). The older
headers (`X-Translated-Count`, `X-Skipped-Count`, `X-Failed-Count`, `X-Anon-Block-Count`,
`X-Gdt-Lossy-Count`, `X-Proxy-Entity-Count`, `X-Any-Silent-Risk`) are still sent; `X-Completeness`
is gone, because it left out everything that was skipped and read 1.0 for an empty drawing.

## Give DeepL context

A label is sent on its own, and a short one can be ambiguous: PLANTA is a storey, a factory or a plant. With `--context` (or
`"deepl_context": true` in the config file) each label travels with up to 8 of the nearest labels of the same layout or
block. DeepL uses them to choose the translation, does not translate them and, by its documentation, does not bill them.

```bash
cadlingua plan.dxf --target DE --context
```

Only labels that are sent to be translated anyway are used as context. It is off by default: it has not been measured with a
real key whether it improves drawings, and the same word can now get two translations in two places. It is also slower:
without it each different text is sent once, up to 50 per call; with it nearly every label needs its own call. To find out with yours,
translate a drawing with and without it, log both with `cadlingua-log write` and compare with `cadlingua-log analyze --before`.

## Approve translations and reuse them (TMX)

`translated` means a machine did it. `cadlingua-review` records which translations a person approved, and writes only
those to a TMX file, the exchange format of translation memories:

The easy way is an Excel sheet, with one row per different text and what needs a look first:

```bash
cadlingua-review sheet plan_DE.dxf.manifest.json                               # writes plan_DE.dxf.review.xlsx
cadlingua plan.dxf --target DE -o plan_DE.dxf --reuse plan_DE.dxf.review.xlsx     # the drawing with your corrections
```

Between the two commands, open the sheet, write `yes` in the rows you approve, and correct the translation
where it is wrong. Rows without `yes` are not approved, and a mistake in one row stops all of them and says which row it is.
The web app does the same without a terminal: tick the box for the Excel sheet, fill it in, and upload it with the original drawing.
To keep your name and the date in the manifest, or to export a TMX, record the sheet there:
`cadlingua-review approve plan_DE.dxf.manifest.json --sheet plan_DE.dxf.review.xlsx --by "Your name"`.
If the sheet says to look at the drawing, do it: an approval settles the text, not a format that moved.

The same, label by label:

```bash
cadlingua-review approve plan_DE.dxf.manifest.json --all --by "Your name"      # every `translated` label but safety text
cadlingua-review approve plan_DE.dxf.manifest.json --label 8F                  # one label, by its handle
cadlingua-review approve plan_DE.dxf.manifest.json --label 8A --text "Stahlblech"   # approve a correction
cadlingua-review tmx plan_DE.dxf.manifest.json other_DE.dxf.manifest.json --source ES -o memory.tmx
```

- Read the labels before `--all`: it is your approval, not a check. `needs_review` labels and safety text always have to
  be named one by one, and the command lists the ones that are left.
- A correction (`--text`, or in the sheet) does not change the drawing you already have: translate it again with `--reuse`.
  A correction that changes a number, a code or a unit is refused.
- The export stops if the same text was approved with two translations. `--source` is the language of the originals: the manifest
  does not record it, so do not mix drawings in different languages.
- `--undo` removes a mark. If you translate a drawing again, the manifest with your approvals is kept as
  `<name>.approved-1.manifest.json` and the summary names it.
- Demo manifests are refused. The TMX quotes the drawing, so it is as private as the drawing (git ignores it here).

CADlingua does not load the TMX into DeepL, and importing it into DeepL or a CAT tool has not been tried. When a new
revision of the drawing arrives, use the manifest itself:

```bash
cadlingua plan_rev2.dxf --target DE --reuse plan_DE.dxf.manifest.json
```

- A label whose text was approved gets exactly that translation, corrections included. It is not sent to DeepL, its reason is
  `approved` and the mark goes on to the new manifest, so the next revision can reuse that one.
- It also settles short words the engine keeps for review (EJE, DE) and safety text, when you approved that same text. Labels
  that need a look for another reason, such as format that moved, still ask for it.
- The match is the whole text of the label. The same words can mean something else in another drawing: reuse related ones.
- `--reuse` can be repeated. Two different approved translations of one text stop the run.

## Log everything that is read, and look for faults

`cadlingua-log` writes every label and dimension the engine reads from a drawing, one JSON object per line. It runs on
its own, so translating does not get slower:

```bash
cadlingua-log write plan.dxf --manifest plan_DE.dxf.manifest.json -o run1.jsonl   # the original drawing; several allowed
cadlingua-log analyze run1.jsonl                       # what looks wrong, grouped, most frequent first
cadlingua-log analyze run2.jsonl --before run1.jsonl   # and what changed since an earlier log
```

- **Labels:** text as stored and as read, container, layer, position, style, font, height, colour, format codes, and the
  sizes it states (`4x Ø12 H7`, `M8x1.25`, `R5`, `25 ±0.1`). With `--manifest`, also state, reason and translation.
- **Dimensions:** kind, value from the geometry, declared unit, tolerance, text shown, and whether both agree
  (`agrees`; `null` when they cannot be compared).
- **`analyze` looks for:** text that could not be read, format codes read as text, broken characters, dimensions typed over
  with another number, labels not translated by reason, translations that may not fit, and the same text translated in
  two ways. Each is a place to look at, not a verdict. `--json` gives it to another program.
- To improve the engine: log the same drawings before and after a change, and compare. Drawings are matched by file hash.
- Positions are in the coordinates of the container. A block is logged once, however many times it is inserted.
- The unit is the one the file declares, which many drawings leave wrong.
- The log quotes the drawing, so it is as private as the drawing (git ignores `*.jsonl` here).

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

`public_corpus/web/` holds five drawings: four made in AutoCAD LT and published under CC0, each as `.dxf` plus the `.dwg` AutoCAD saved, and one civil-engineering section under Apache-2.0 (`EXA-CIV-SEC-001.dxf`, used with attribution: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Source and commit of each: [public_corpus/SOURCES.md](public_corpus/SOURCES.md). They are in
English, so they show what CADlingua counts and keeps; for a Spanish drawing see `public_corpus/demo_piece_es.dxf`.
The summaries below are real output in demo mode (no key, labels only marked, nothing translated):

```bash
cd engine
ENGINE_DEMO=1 python -m cadlingua.cli ../public_corpus/web/table-2018.dxf --target DE -o table-2018_DE.dxf
```

| Example | What it holds | What the summary says |
|---|---|---|
| `table-2018.dxf` | One AutoCAD table | `translated_count` 0, `anonymous_block_text_count` **7**: the cells sit in a `*T` block the engine does not write. They are the single letters `A` to `G`, so the manifest has 7 `preserved`, coverage `complete` |
| `omd-plan-2018.dxf` | Floor plan with 8 dimensions, A3 layout, 2 viewports | `translated_count` 0, `anonymous_block_text_count` **8**: the dimension text sits in `*D` blocks and is all numbers (`10000`, `R1000`, `27°`): 8 `preserved`, coverage `complete` |
| `attrib-2018.dxf` | Title block with attributes `HOUSE` and `A-02` | `translated_count` 1 (`HOUSE`), `skipped_count` 3: the sheet codes `A-02` and `A-01` are `preserved`, the default `PLAN` is `needs_review` (four capitals are kept as if they were a code) |
| `leader-2018.dxf` | A leader with the note `NOTE 1` | `translated_count` 1, coverage `complete` |
| `EXA-CIV-SEC-001.dxf` | A channel typical section with its title block (82 labels) | `translated_count` 28 (`TYPICAL SECTION`, `CHANNEL TYPICAL SECTION`…), 44 `preserved` (dimensions, dates, single letters), 10 `needs_review` (`REV`, `BY`, `AB`: short capitals kept as if they were codes), no gaps |

The expected manifest of each corpus drawing is in `public_corpus/expected_manifests/`; a test
compares them label by label.

With a DeepL key, drop `ENGINE_DEMO=1` and set `DEEPL_API_KEY`. The `.dwg` files go through the
[DWG flow](#dwg-files).

## What it does

- Rewrites TEXT, MTEXT, block attributes, leaders and dimension text in a DXF; coordinates are untouched.
- Keeps dimensions, tolerances, scales and codes verbatim (`Ø12`, `R5`, `1:50`, `H7/h6`).
- Keeps MTEXT paragraphs and fonts. A translation more than 1.3 times longer than the original makes the MTEXT height shrink, down to 65 % of it, and its width follow the box it sits in; abbreviations you define in a domain pack (none by default) can shorten labels too. Each change is listed per label under `adjustments` in the manifest. The CLI can switch the shrink off (`disable_overflow_shrink` in the config); the web app cannot.
- Uses DeepL glossaries per language pair and optional per-company *domain packs* (brand names to keep, code formats, abbreviations, short title-block words with a fixed translation): see `engine/domains/example_industrial.json` and, for `PESO` and `Hoja 1 DE 2` in Spanish to German, `public_corpus/domains/titleblock_es_de.json`. The engine itself carries no word of any language: without a pack those two short labels are kept as they are.
- Reports what happened to every label (translated, preserved, to review, unsupported, failed) in a per-label manifest, and checks before delivery that numbers, codes and geometry did not change: see [What you get](#what-you-get).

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

- **Tested so far in demo mode only:** Spanish or English source drawings, German as the target. No translation
  quality has been measured with a real DeepL key (the test suite uses a stand-in translator), so how well DeepL
  translates technical drawings with this tool is not established here. The source language is detected as
  Spanish or English only, and the text-fit logic is tuned for German. The page offers other targets
  (French, Italian, Portuguese, Polish, Dutch, English, Spanish): they go through DeepL, but nobody has checked
  their results or the fit.

- The rule «this label is already in the target language» knows only English and Spanish word lists: for any other pair it guesses nothing and sends the label to DeepL.
- In a DXF older than R2007 a character outside its code page (a Polish letter in an R2000 or R2004 file) is saved as `\U+XXXX`, which CAD programs read as the character, but a plain-text search of the file will not find.
- The list of short units the guard protects next to a number (`5 in`, `24 V`, `40 Nm`) is closed: a unit that is not in it is not protected by that guard.
- **DXF only** in the web app; the CLI opens DWG only if you install the ODA File Converter yourself (see [DWG files](#dwg-files); non-commercial use unless you are an ODA member).
- Text inside anonymous `*U` blocks is translated. Text in AutoCAD tables (`*T`) and in dimension blocks (`*D`) is **counted, not translated**: those blocks are only a drawing cache that AutoCAD rebuilds from the table cells and the dimension text, which the library cannot edit reliably. The report shows how many labels this leaves.
- Behind a proxy or antivirus that re-signs HTTPS, point `REQUESTS_CA_BUNDLE` (or `SSL_CERT_FILE`) to your CA bundle; CADlingua passes it to the DeepL client. If you reach DeepL through an HTTP proxy, note that the command line clears the proxy variables (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`) by default and the web app does not: pass `--keep-proxy` to keep them.
- A machine translation of a drawing is an aid, not a replacement: a qualified engineer should review it before manufacturing.
- CADlingua is a tool you run yourself, for one trusted user: there is no login, account system or billing. Do not expose it to the internet without access control (see [DEPLOY.md](DEPLOY.md)); it also refuses write requests (the upload) that do not come from `localhost` or `127.0.0.1` unless you list other names in `ALLOWED_HOSTS`, while the page, its script and `/api/health` answer any host name.

## Tests

```bash
pip install -r requirements-dev.txt     # this checkout as an editable package, with the web extra, plus pytest and pytest-cov
python run_tests.py                     # all the offline tests, no key and no network needed
```

`run_tests.py` runs pytest and then four whole-run checks (fuzzed drawings, a dry run over the
corpora, the demo corpus, a secret-shape scan). It also fails if the coverage of the pytest run
drops under the minimum in `pyproject.toml`. One file at a time:
`python -m pytest engine/tests/test_inventory.py`, or just `python engine/tests/test_inventory.py`.

## Project layout

```
engine/cadlingua/   translation engine, CLI, trust telemetry
backend/app/        FastAPI service + upload page
public_corpus/      sample drawings (synthetic + ezdxf examples)
docs/ROADMAP.md     what works, what is planned, known limitations
```

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report security
problems privately as described in [SECURITY.md](SECURITY.md).

## License

Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Third-party notices in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
