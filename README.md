# paper-polish

Agent skills and deterministic audit scripts for **lossless, idempotent editorial polishing** of data-heavy scientific manuscripts.

This repository provides two complementary skills designed to work alongside [`sciwrite`](https://github.com/labarba/sciwrite) and [`humanizer`](https://github.com/blader/humanizer):

1. **`scidedense`** (`skills/scidedense/`) — Losslessly de-densifies and rebalances statistically crowded Results prose to top-journal readability (*Nature* / *Science* / *Cell* cadence) in **standard** mode (relocating secondary parenthetical numbers, parallel replicates, and auxiliary thresholds) or opt-in **`focus`** mode (anchoring each Results subsection on 1–2 core quantified results via an approved per-section plan covering demotions of supporting analyses and refuted alternative explanations/dead-end checks to the Supplement, promotions/restorations from the Supplement when findings strengthen or a section grows thin, cross-section swaps, and figure impact), verifying **100% numeric conservation** programmatically.
2. **`paper-polish`** (`skills/paper-polish/`) — A 4-pass idempotent orchestrator that runs pre-flight readiness triage, `scidedense`, `sciwrite`, `humanizer`, and a two-layer **Pass 4 adversarial integrity & anti-churn review** (deterministic script checks + fresh-context diff audit) so passes never collide, no claim/number/citation/acronym silently breaks, and repeated runs on an already-polished draft converge cleanly without downgrades.

## Why separate skills instead of one merged prompt?

| Skill | Responsibility | Why it stays separate |
|---|---|---|
| [`scidedense`](skills/scidedense/SKILL.md) | Information architecture (Main Text vs. Supplement) | Intentionally lifts secondary statistics out of Main Text and audits numeric conservation across files. |
| [`sciwrite`](https://github.com/labarba/sciwrite) | Scientific craft (clutter, verbs, structure, consistency, Abstract moves) | Tightens sentences while keeping every remaining Main Text statistic intact. |
| [`humanizer`](https://github.com/blader/humanizer) | Natural voice (removes AI tells, dashes, staging, forced triads) | Preserves every claim and number while stripping chatbot cadence; also useful outside scientific papers. |
| [`paper-polish`](skills/paper-polish/SKILL.md) | Sequential orchestration + Pass 4 integrity & anti-churn review | Prevents rule collisions (relocating numbers first, then polishing voice/mechanics), short-circuits already-clean drafts via pre-flight triage, and audits the final diff. |

Running **`scidedense` → `sciwrite` → `humanizer` → Pass 4 Review** in sequence avoids polishing parentheticals that are about to move to the Supplement, lets `sciwrite` and `humanizer` strictly enforce zero number loss on the locked Main Text, and gates every run with deterministic scripts plus a fresh-context diff review.

## Prerequisites (Companion Skills)

Install both companion skills in your agent environment before using `paper-polish` (or use `scidedense` standalone):

- **`sciwrite`** — [labarba/sciwrite](https://github.com/labarba/sciwrite) (CC-BY-4.0, based on Kristin Sainani's *Writing in the Sciences*)
- **`humanizer`** — [blader/humanizer](https://github.com/blader/humanizer) (MIT)

Scripts require only **Python 3.9+** (standard library only, zero external packages).

## Installation

Install as a plugin or copy the folders under `skills/` into your agent's skills directory:

### Global (all workspaces)
- **Antigravity (plugin):**
  Install via the Antigravity Plugins Manager, or copy this repository into `~/.gemini/config/plugins/paper-polish/` (standalone skills copy also works in `~/.gemini/config/skills/`).
- **Claude Code:**
  ```bash
  cp -r skills/scidedense skills/paper-polish ~/.claude/skills/
  ```
- **Codex:**
  ```bash
  cp -r skills/scidedense skills/paper-polish ~/.codex/skills/
  ```

### Project-local (checked into a manuscript repo)
```bash
mkdir -p .agents/skills
cp -r skills/scidedense skills/paper-polish .agents/skills/
```

## Usage

### Via your coding/writing agent
Point `/paper-polish` at your main draft—it automatically discovers sibling supplementary files (`SUPPLEMENTARY*.md`, `SI*.md`, `extended_data*.md`), `REFERENCES*.md`, and local verification helpers, runs Step 0 Pre-Flight, presents the density metrics and recommended scope (**Standard** vs. **Focus** mode), and asks how you want to proceed before making edits (skipping the prompt if you specify a mode upfront). In **Focus mode**, it lays out a **per-section plan** (what stays quantified, what moves to Supplement, what promotes/restores from Supplement when a result strengthens or a section is too thin, any cross-section swaps with rationale, and how Main/Extended Data/Supplementary figures are affected) for your approval before editing:
```text
Run /paper-polish on draft.md
```

Or run `scidedense` standalone (it likewise reports density metrics + recommendation, asks whether to run **Standard** or **Focus** mode unless specified upfront, and presents the per-section Focus Plan + figure impact for approval before editing in Focus mode):
```text
Run /scidedense on draft.md
```

### Standalone CLI Scripts

Both verification scripts work independently of any agent on Markdown manuscripts (both unwrapped and 80-column hard-wrapped):

```bash
# Pre-flight readiness triage (recommends FULL / TARGETED / SURGICAL / SKIP per pass)
python3 skills/paper-polish/scripts/check_integrity.py \
  --preflight \
  --show-all \
  --new draft.md \
  --supp SUPPLEMENTARY.md \
  --refs REFERENCES.md

# Lossless numeric conservation & mutation audit (Main Text + Supplement; exits 1 on unaccounted drops)
python3 skills/scidedense/scripts/audit_numbers.py \
  --show-all \
  --strict-conservation \
  --old git:HEAD:draft.md \
  --new draft.md \
  --old-supp git:HEAD:SUPPLEMENTARY.md \
  --supp SUPPLEMENTARY.md

# Strict zero-drop / zero-mutation lock check (exits 1 on any drop, unarchived count drop, sign flip, unit swap, or typo)
python3 skills/scidedense/scripts/audit_numbers.py \
  --show-all \
  --strict-no-add \
  --old pass1_draft.md \
  --new draft.md

# Post-polish structural, citation, cross-reference, display-item order, acronym & hygiene audit
python3 skills/paper-polish/scripts/check_integrity.py \
  --show-all \
  --old git:HEAD:draft.md \
  --new draft.md \
  --old-supp git:HEAD:SUPPLEMENTARY.md \
  --supp SUPPLEMENTARY.md \
  --refs REFERENCES.md
```

Both scripts also support `--json` for programmatic consumption.

## What the Audit Scripts Check

- **`audit_numbers.py`**
  - **Density metrics:** Body vs. full-file word counts (excluding Methods, Figure Legends, Extended Data, Additional information, back-matter, and References), parenthetical counts, and `>60`-word body sentences (preserving bracketed numeric intervals like `[0, 1]` and `CI [12, 18]`).
  - **Exact numeric conservation:** Tracks Main Text and Supplement numbers with exact `Decimal` keys, normalizing scientific notation (`10⁻⁸⁵` == `10^{-85}` == `1e-85`, `0.0054` == `5.4 × 10⁻³`), SI/magnitude unit suffixes, range-left unit propagation (`3.4–8.6-fold`, `13.6–37.5%`, `2.3-, 3.4-, and 4.5-fold`), range dashes, and leading-dot decimals while preserving sign and unit class (`+0.115` ≠ `-0.115`, `5.2%` ≠ `5.2×`, `302k` ≠ `302`) and ignoring YAML frontmatter, comments, code fences, URLs, citations, display-item cross-references (`Fig.`, `Table`, `Extended Data`, `Supplementary Note`), and symbol superscripts/subscripts (`R²`, `R<sub>adj</sub><sup>2</sup>`, `Ca<sup>2+</sup>`).
  - **Rounding & multiset checks:** Matches higher-precision Supplement values (`-0.0089` ↔ `-0.00891` with matching sign, unit, and ≥2 sig figs), prints Supplement context snippets for promoted/added numbers (`--show-all`), flags repeated-numeral count drops against `--old-supp` (pass `--old-supp /dev/null` for brand-new Supplements), exits `1` under `--strict-conservation` on any unaccounted drop, and exits `1` under `--strict-no-add` on any drop, unarchived count drop (`NOT in supp`), or mutation.
- **`check_integrity.py`**
  - **Pre-flight triage (`--preflight`):** Measures body density (including inline numbers/sentence—excluding semver strings, ordinals, and HTML symbol subscripts/superscripts—and crowded subsections `> 4.5` numbers/sentence), stacked *P*-values, and prose hygiene (body vs. non-body em-dashes and spaced en-dashes) to recommend `FULL`, `TARGETED`/`SURGICAL`, or `SKIP` per pass (plus an advisory `focus` mode prompt when sections are numerically overloaded despite short sentences), listing dense trigger line numbers (`--show-all`).
  - **Hard `BLOCKER`s (exit `1`, strictly high-precision mechanical regressions vs. baseline):** Dropped citations, new unresolved citations vs. `--refs`, dropped body-only, narrative+Methods, or full-file Figure/Table/Supplementary cross-references (not masked by `Methods` or embedded Figure Legends), newly missing Supplement targets vs. `--old-supp` (matched per-file against defined Supplement headings/caption lead-ins, catching deleted sections, deleted figure sections, and emptied `--supp` files even when a TOC/overview survives), newly unbalanced structural delimiters (`()`, `[]`, backticks, `$$`) in draft or modified `--supp` (including confirmed GFM table cells, with multiset diffing), and newly malformed GFM Markdown tables (incl. truncated headers/separators/rows) in draft or `--supp` (pass `--old-supp /dev/null` for brand-new Supplements). Pre-existing baseline defects are separated under `PRE-EXISTING BASELINE ISSUES`.
  - **Advisory `WARNING`s (exit `0`, adjudicated semantically by Pass-4 Layer B):** Potential unbalanced emphasis markers (`*` / `**`), possible lost or used-before-defined acronyms, out-of-order first-appearance citations and display items (`Fig.`, `Extended Data Fig.`, `Supplementary Table`, `Supplementary Note`), uncited `REFERENCES.md` entries, prose em-dashes (with body vs. Methods/Legends split), spaced parenthetical en-dashes (` – `), `>60`-word body sentences, mixed UK/US spelling pairs, and regex-flagged AI tells.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
