# CADlingua

Translate the text of DXF technical drawings with DeepL while geometry, dimensions and
drawing codes stay exactly where they are. Every translated file comes with a report of what
could **not** be translated, so nobody ships a half-translated drawing thinking it is complete.

![Upload page with translation report](docs/screenshot.png)

## What it does

- Rewrites TEXT, MTEXT, block attributes, leaders and dimension text in a DXF; coordinates are untouched.
- Keeps dimensions, tolerances, scales and codes verbatim (`Ø12`, `R5`, `1:50`, `H7/h6`).
- Preserves MTEXT formatting (paragraphs, fonts, heights). Labels that would overflow their box can be shortened with abbreviations you define in a domain pack (none by default).
- Uses DeepL glossaries per language pair and optional per-company *domain packs* (brand names to keep, internal code formats, abbreviations): see `engine/domains/example_industrial.json`.
- Reports silent gaps per file: labels that failed, text inside anonymous blocks (tables, dimensions in blocks), GD&T stacks to check by hand, proxy entities, completeness.

## Try it in two minutes (no DeepL key)

```bash
git clone https://github.com/Code2Exile/cadlingua.git
cd cadlingua
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

ENGINE_DEMO=1 SELF_HOSTED=1 uvicorn app.main:app --app-dir backend --port 8000
# Windows PowerShell: $env:ENGINE_DEMO="1"; $env:SELF_HOSTED="1"; uvicorn app.main:app --app-dir backend --port 8000
```

Open http://127.0.0.1:8000 and upload a file from `public_corpus/`. In demo mode the real engine
processes the drawing but each label is only marked `[DE] …` instead of translated.

## Translate for real

Get a DeepL API key (the free plan works), then:

```bash
DEEPL_API_KEY=your-key SELF_HOSTED=1 uvicorn app.main:app --app-dir backend --port 8000
```

Or from the command line, one file at a time:

```bash
cd engine
DEEPL_API_KEY=your-key python -m cadlingua.cli drawing.dxf --target DE -o drawing_DE.dxf
```

Docker and server deployment: [DEPLOY.md](DEPLOY.md). All settings: [.env.example](.env.example).

## Your own settings stay out of git

| What | Where (git-ignored) | Template |
|---|---|---|
| Web service settings and the DeepL key | `.env` | `.env.example` |
| CLI defaults: languages, glossary ids, fixed translations | `engine/config/default_config.json` | `engine/config/default_config.example.json` |
| Company vocabulary: brand names, code formats, abbreviations | `engine/domains/private_<name>.json`, set `DOMAIN_PACK` | `engine/domains/example_industrial.json` |

## Limits worth knowing

- **DXF only** in the web app. Export DWG to DXF from your CAD tool first.
- Text inside anonymous blocks (AutoCAD tables, dimensions nested in blocks) is **counted, not translated**; the report shows how many.
- A machine translation of a drawing is an aid, not a replacement: a qualified engineer should review it before manufacturing.

## Tests

```bash
python run_tests.py      # 21 offline test files, no key and no network needed
```

## Project layout

```
engine/cadlingua/   translation engine, CLI, trust telemetry
backend/app/        FastAPI service + upload page
trust/              optional LLM second-opinion reviewer, disclaimer texts
public_corpus/      demo drawings (synthetic + ezdxf examples)
docs/ROADMAP.md     what works, open decisions, known limitations
```

## License

Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Third-party notices in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
