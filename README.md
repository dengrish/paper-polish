# paper-polish

Agent skills and deterministic audit scripts for **lossless, idempotent editorial polishing** of data-heavy scientific manuscripts.

This repository provides two complementary skills designed to work alongside [`sciwrite`](https://github.com/labarba/sciwrite) and [`humanizer`](https://github.com/blader/humanizer):

1. **`scidedense`** (`skills/scidedense/`) — Losslessly de-densifies statistically crowded Results prose to top-journal readability (*Nature* / *Science* / *Cell* cadence) by relocating secondary parenthetical numbers, parallel replicate stats, and auxiliary thresholds into a structured Supplementary Note while verifying **100% numeric conservation** programmatically.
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

Scripts require only **Python 3.10+** (standard library only, zero external packages).

## Installation

Copy the folders under `skills/` into your agent's skills directory:

### Global (all workspaces)
- **Antigravity:**
  ```bash
  cp -r skills/scidedense skills/paper-polish ~/.gemini/config/skills/
  ```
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
Point `/paper-polish` at your main draft—it automatically discovers sibling supplementary files (`SUPPLEMENTARY*.md`, `SI*.md`, `extended_data*.md`), `REFERENCES*.md`, and local verification helpers in the same directory:
```text
Run /paper-polish on draft.md
```

Or run `scidedense` standalone when a draft is already clean at the sentence level but overloaded with parenthetical statistics:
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

# Lossless numeric conservation & mutation audit (Main Text + Supplement)
python3 skills/scidedense/scripts/audit_numbers.py \
  --old git:HEAD:draft.md \
  --new draft.md \
  --old-supp git:HEAD:SUPPLEMENTARY.md \
  --supp SUPPLEMENTARY.md

# Strict zero-drop / zero-mutation lock check (exits 1 on any drop, sign flip, unit swap, or typo)
python3 skills/scidedense/scripts/audit_numbers.py \
  --strict-no-add \
  --old pass1_draft.md \
  --new draft.md

# Post-polish structural, citation, cross-reference, acronym & hygiene audit
python3 skills/paper-polish/scripts/check_integrity.py \
  --old git:HEAD:draft.md \
  --new draft.md \
  --supp SUPPLEMENTARY.md \
  --refs REFERENCES.md
```

Both scripts also support `--json` for programmatic consumption.

## What the Audit Scripts Check

- **`audit_numbers.py`**
  - Word counts (body vs. full file, excluding Methods / Figure Legends / Extended Data / References with heading-level tracking), parenthetical counts, and >60-word sentence detection.
  - Numeric token conservation across Main Text and Supplement, normalizing Unicode/LaTeX scientific notation (`10⁻⁸⁵` == `10^-85` == `10^{-85}` == `1e-85`, `0.0054` == `5.4 × 10⁻³`, extreme exponents like `10⁻⁴⁰⁰`), magnitude/unit suffixes (`302k`, `3.49M`, `10kb`, `200aa`), and leading-dot decimals (`.05`, `-.12`), while ignoring symbol superscripts (`R²`, `χ²`, `σ⁷⁰`), YAML frontmatter, HTML comments, code fences, and URLs/DOIs.
  - Higher-precision supplement rounding matching (`-0.0089` in Main Text ↔ `-0.00891` in a Supplementary Table, strictly preserving sign and unit) plus `--old-supp` multiset partial occurrence-drop detection to catch silent losses of repeated numerals that survive set-based diffing.
  - Strict sign and unit-class preservation (`+0.115` ≠ `-0.115`, `5.2%` ≠ `5.2×`, `302k` ≠ `302`) plus `added_or_mutated` detection to catch digit typos and hallucinated numbers.
- **`check_integrity.py`**
  - Pre-flight density & hygiene triage (with `--show-all` and offending trigger line numbers in both pre-flight and post-polish modes) so repeated runs on already-polished drafts converge cleanly without churn.
  - Citation continuity, sequential first-appearance ordering, `REFERENCES.md` alignment, and exclusion of footnotes (`[^1]`), `[0, 1]` intervals, and defined Markdown reference links (`[label][1]` with `[1]: <url>`) without misparsing bracketed-acronym citations (`[AUC][26]`).
  - Singular and plural cross-reference tracking (`Fig.`, `Extended Data Fig.`, `Extended Data Table`, `Table`, `Supplementary Fig./Table/Note`, ranges, and Oxford commas) plus target verification in `SUPPLEMENTARY.md`.
  - Acronym retention (detects definitions accidentally stripped during de-densification as a `BLOCKER`) and used-before-defined checks (ignoring hyphen-joined proper tool names such as `ToolX-MSA`).
  - Hygiene & markup checks across both unwrapped and hard-wrapped paragraphs: em-dashes, >60-word body sentences, mixed UK/US spelling pairs, high-signal AI tells, and unbalanced `()`, `[]`, `` ` ``, `**`, and `*`.
  - Separates **new regressions** (`BLOCKER`, exit code `1`) from **pre-existing baseline issues** (`WARNING`).

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
