# Liability / disclaimer copy — ready-to-use product strings

Drop straight into UI/PDF/legal. Principle: a product that *shows* its limitations **per file, where the user acts** has a far stronger liability posture than one that buries them in an EULA. These strings pair with the telemetry `flags[]` (`engine/cadlingua/telemetry.py`) — show the relevant one when its counter > 0.

DE translations marked `⟦DE⟧` are pending a native pass (do not ship machine-translated legal text — that would be self-refuting for a translation product).

---

## 1 · Non-warranty banner (UI, persistent near the download button)

- **EN:** "Machine-generated translation. May contain errors. **Not a substitute for review by a qualified engineer** before manufacturing or construction. Verify all dimensions, tolerances and safety text against the source drawing."
- **ES:** "Traducción generada por máquina. Puede contener errores. **No sustituye la revisión por un ingeniero cualificado** antes de fabricación o construcción. Verifique cotas, tolerancias y textos de seguridad contra el plano original."
- ⟦DE⟧ pending native review.

## 2 · Source-is-controlling-document clause (stamp on every PDF/report export)

- **EN:** "The original-language drawing remains the controlling document. This translation is an aid, not a replacement."
- **ES:** "El plano en el idioma original sigue siendo el documento que prevalece. Esta traducción es una ayuda, no un reemplazo."

## 3 · Per-file surfaced limitations (show only when the matching counter > 0)

| Telemetry trigger | Badge text (EN) |
|---|---|
| `proxy_entity_count > 0` | "⚠ {N} proxy entities (AutoCAD MEP/Electrical) on layer(s) {layers} — their text is plotted but not machine-readable and was **not translated**. Open it in the originating AutoCAD vertical or check it visually against the source." |
| `glossary_active == false` | "⚠ No domain glossary active for {ES→EN-GB}. Technical terms may read fluently but be domain-wrong. Recommended: configure a glossary for this language pair or review flagged labels." |
| `failed_count > 0` | "⚠ {N} of {M} translatable labels failed (translation-service error). **Output is incomplete** — retry or review." |
| `anonymous_block_text_count > 0` | "ⓘ {N} labels inside dimension/table blocks were not processed (anonymous-block limitation). This is an upper bound — some are numeric and need no translation." |
| `gdt_lossy_count > 0` | "⚠ {N} tolerance / GD&T stacks (e.g. H7/h6 fits) were flattened for translation — **verify against the source before manufacturing.**" |

## 4 · Mock / demo watermark (hard gate — must be impossible to miss)

- **Banner (EN):** "DEMO MODE — output is **placeholder text, not a real translation.** Do not use."
- **On-canvas / on-export watermark:** "DEMO — NOT A REAL TRANSLATION" (diagonal, every page).
- Engine signal: `X-Mock-Translation: true` header + `mock_mode` in `/api/health` (web) — extend the visible banner to CLI/core.

## 5 · Tolerance & safety verification notice (Tier-0 review prompt)

- **EN:** "Labels flagged RED (tolerances, dimensions, safety/operating instructions, proxy-layer text) carry the highest risk. A wrong character here can scrap a part or create liability — **review each against the source before use.**"
- **ES:** "Las etiquetas marcadas en ROJO (tolerancias, cotas, instrucciones de seguridad/operación, texto en capa proxy) son las de mayor riesgo. Un carácter mal aquí puede chatarrear una pieza o crear responsabilidad — **revise cada una contra el original antes de usarla.**"

## 6 · Data / processing transparency (privacy page)

- "Document text you upload is sent to the translation provider (DeepL) for translation. If the optional second-opinion reviewer is enabled, flagged labels are additionally sent to the review model (Claude). No data beyond the drawing text you upload is transmitted. Files are retained {TTL} then deleted." *(TTL: see retention.py.)*

---

**Implementation note:** §1, §2, §4, §5 are static strings (ship now). §3 badges are data-driven off the telemetry counters — wire each to its `flags[]`/counter. None of this is legal advice; EULA and terms of service are out of scope for this repo.
