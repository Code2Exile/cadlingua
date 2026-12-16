# Roadmap and open decisions

What works today and what is deliberately left open. Code paths that depend on an open
decision fail loudly (`NotImplementedError` or HTTP 501) instead of faking a result.

## Works today

- DXF translation with DeepL, preserving geometry, dimensions, drawing codes and MTEXT formatting.
- Per-language-pair DeepL glossaries and per-company domain packs.
- Per-label manifest per file (each label: translated, preserved, to review, unsupported or failed) and checks before delivery (protected tokens, geometry by handle, saved file); the older counters stay: failed labels, text in anonymous blocks, lossy GD&T stacks, proxy entities.
- Web API + upload page, CLI, self-hosted mode (`SELF_HOSTED=1`).
- Hosted-service building blocks: Supabase JWT verification for registered users, daily quota, rate limiting, billing webhook ordering and idempotency.

**Not implemented:** free-tier (anonymous) identity raises `NotImplementedError`, and the billing provider's signature check and event mapping return HTTP 501. A hosted service is not usable end to end yet; for your own use run `SELF_HOSTED=1`.

## Open decisions (named as referenced in the code)

| Decision | What is open | Where it shows up |
|---|---|---|
| Free identity | Free-tier identity for a hosted service: anonymous (cookie + IP) or e-mail, and the daily cap | `backend/app/auth.py`, `backend/app/main.py` |
| Billing provider | Billing provider (Lemon Squeezy or Paddle): signature check and event → tier mapping | `backend/app/billing.py` |
| Reviewer | Enabling the LLM second-opinion reviewer (needs an Anthropic key; model via `CADLINGUA_REVIEW_MODEL`) | `trust/adjudicator.py` |

## Known limitations

- **DXF only** in the web API. The CLI opens DWG only through the ODA File Converter, which the user installs (not included or redistributed; non-commercial use unless you are an ODA member). The DWG round trip was tried with ODA File Converter 27.11 on Windows x64 in demo mode (no DeepL); other versions and systems are untried, and the automated tests use a stand-in script.
- **Text in AutoCAD tables (`*T` blocks) and dimension blocks (`*D`)** is detected and counted, not translated: the block is a render cache that AutoCAD rebuilds from the ACAD_TABLE cells and the DIMENSION text override, and ezdxf cannot edit table cells reliably. Text in anonymous `*U` blocks is translated; if a `*U` block is the evaluated state of a dynamic block, AutoCAD may rebuild it from the dynamic definition and bring the original text back (not tested without AutoCAD). Next step if wanted: edit the raw ACAD_TABLE cell tags and verify the result in AutoCAD.
- **Stacked tolerances and fractions in MTEXT** (`\SH7^h6;`) are flattened to plain text (`H7/h6`) before translation and the stack is not rebuilt (`engine/cadlingua/engines/dxf_translator.py`, marked "lossy by design"). They are counted as `gdt_lossy_count` so you can check them by hand.
- Quota and account data live in SQLite (in memory by default, a file with `DATABASE_URL=sqlite:///path/cadlingua.db`). Postgres is **not implemented** yet; `backend/migrations/0001_init.postgres.sql` is the target schema for a hosted deployment.
- German disclaimer texts in `trust/DISCLAIMERS.md` need a native review.
