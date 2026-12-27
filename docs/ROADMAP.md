# Roadmap

What works today, what is planned and what is known not to work.

## Works today

- DXF translation with DeepL, preserving geometry, dimensions, drawing codes and MTEXT formatting.
- Per-language-pair DeepL glossaries and per-company domain packs.
- Per-label manifest per file (each label: translated, preserved, to review, unsupported or failed) and checks before delivery (protected tokens, geometry by handle, saved file); the older counters stay: failed labels, text in anonymous blocks, lossy GD&T stacks, proxy entities.
- Web API + upload page and CLI, for one trusted user running it themselves.
- `cadlingua --require-complete`: an unattended run exits 4 when the delivered drawing is not settled (failed, unsupported or to-review labels, or checks that could not compare everything). The web app has the same rule: `require_complete=true` answers 409, with the drawing as the body, and the upload page has a checkbox.
- Checks before delivery over the whole saved file, object by object by handle against a baseline saved unchanged; a total translator failure writes nothing (`delivery: aborted`).
- `cadlingua-review`: a person approves labels in the manifest and exports the approved ones as TMX.
- `cadlingua-log`: everything read from a drawing as JSON Lines, an analysis that looks for faults, and a comparison of two runs.
- Test coverage of the pytest run, including the command line it starts in other processes, with a minimum that CI enforces.

**Not part of the project:** a hosted multi-user service. Accounts, quotas and billing were removed on 16 December 2026: CADlingua is a tool you run yourself.

## Planned (no date promised)

- Use the approved translations when a new revision of a drawing arrives (today the TMX is written, not read).
- Validate the final re-read DWG, not only the DXF the engine wrote before converting it back.
- A timeout per translation process (the engine would run in a process that can be killed), instead of none.
- A `cadlingua-web` entry point to start the web app without calling `uvicorn` by hand.
- A linguistic benchmark: translations judged against a reference, with a real DeepL key.
- Visual QA: render the original and the translated drawing and compare them.

## Known limitations

- **DXF only** in the web API. The CLI opens DWG only through the ODA File Converter, which the user installs (not included or redistributed; non-commercial use unless you are an ODA member). The DWG round trip was tried with ODA File Converter 27.11 on Windows x64 in demo mode (no DeepL); other versions and systems are untried, and the automated tests use a stand-in script.
- **Text in AutoCAD tables (`*T` blocks) and dimension blocks (`*D`)** is detected and counted, not translated: the block is a render cache that AutoCAD rebuilds from the ACAD_TABLE cells and the DIMENSION text override, and ezdxf cannot edit table cells reliably. Text in anonymous `*U` blocks is translated; if a `*U` block is the evaluated state of a dynamic block, AutoCAD may rebuild it from the dynamic definition and bring the original text back (not tested without AutoCAD). Next step if wanted: edit the raw ACAD_TABLE cell tags and verify the result in AutoCAD.
- **Stacked tolerances and fractions in MTEXT** (`\SH7^h6;`) are flattened to plain text (`H7/h6`) before translation and the stack is not rebuilt (`engine/cadlingua/mtext.py`, marked "lossy by design"). They are counted as `gdt_lossy_count` so you can check them by hand.
