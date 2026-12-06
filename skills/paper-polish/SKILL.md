---
name: paper-polish
description: >-
  Orchestrates a four-pass, idempotent, lossless editorial polish and
  adversarial integrity review for scientific manuscripts: pre-flight density
  triage with Standard vs. Focus mode confirmation, /scidedense (sentence-level
  or story-first subsection refocusing), /sciwrite, /humanizer, and a two-layer
  Pass 4 audit (deterministic script checks + fresh-context diff review) that
  guarantees zero broken claims/numbers/citations and zero churn or downgrade
  on repeated runs.
---

# Paper Polish — 4-Pass Idempotent Manuscript Orchestrator

## Purpose

Run three editing skills in strict sequence, gated by pre-flight triage and a
Pass 4 adversarial review, so rules never collide and repeat runs converge:

0. **Pre-Flight & Mode Confirmation** — Measure density, recommend `Standard` vs. `Focus` mode and per-pass scope, and confirm with the user.
1. **`scidedense`** — Losslessly relocate secondary statistics (or supporting analyses in `focus` mode) to the Supplement.
2. **`sciwrite`** — Scientific clarity, craft, and cross-document consistency.
3. **`humanizer`** — Natural voice (strip AI tells, em dashes, chatbot cadence).
4. **Pass 4 Review** — Layer A deterministic scripts + Layer B fresh-context diff audit.

Never collapse Passes 1–3 into one rewrite. Edit files directly once Step 0 is
approved; if the user picks dry-run/report-only, return Pre-Flight recommendations
without editing.

## Core Scope, Hygiene & Locks

1. **Idempotency & absolute thresholds.** Edit only for a named defect under the
   active pass—zero lateral rewrites, synonym churn, or trim quotas. Zero edits
   on a clean draft is success. When only specific sections changed, scope
   Passes 1–3 prose edits to those sections while still running full consistency
   and Pass 4 checks.
2. **Surgical body-only edits.** Edit `Abstract`, `Introduction`, `Results`, and
   `Discussion` via surgical `edit_file` calls (never full-file `write_file`).
   Leave `Methods`, `Figure Legends`, `Tables`, and `References` untouched
   unless (a) requested, (b) fixing a logged, raw-data-verified factual/typo
   bug, or (c) moving a displaced first acronym expansion into `Methods`
   when Pass 1 removes its only Main-Text occurrence (respecting any `Methods`
   word cap).
3. **Large-file hygiene (`>60 KB`).** Read body sections in chunks; inspect
   Legends, Tables, Methods, and References read-only for consistency; read only
   the target section or tail of long Supplements.
4. **Companion discovery & local verifier locks.** Before asking questions, scan
   `<draft_dir>`, any `supplement*`/`si` subfolder, and sibling or parent-level
   `scripts/`/`src/` folders (e.g. `../src/`, `../../src/<study>/`) for:
   - **Supplement(s):** `SUPPLEMENTARY*.md`, `SI*.md`, `supplement*.md`, `extended_data*.md` (repeat `--supp`; prose rules apply to `.tex`, scripts target Markdown).
   - **References & helpers:** `REFERENCES*.md`, `refs*.md`, `bibliography*.md`, `numbers.json`, `FIGURE_SPEC.md`, `COVER_LETTER.md`, and `verify_*.py`.
   Read any `verify_*.py` upfront: its hard word/char caps, forbidden-token
   lists, and sequential citation/display-item order locks override Passes 1–3
   (including `sciwrite` Pass 4 Banana Rule and Focus-mode promotions). Re-bind
   any affected secondary verifier anchors only **after** Layer B passes, and
   never weaken hard caps, forbidden tokens, or order checks.

## Sequential Procedure

### Step 0 — Pre-Flight Triage, Mode Confirmation & Checkpoints
Resolve `<scidedense_dir>` to `../scidedense` next to `<paper_polish_dir>` and
run [scripts/check_integrity.py](./scripts/check_integrity.py) before reading or
editing prose (triage `.tex` manually):
```bash
python3 "<paper_polish_dir>/scripts/check_integrity.py" --preflight --show-all \
  --new "<draft_path>" [--supp "<supp_path>" ...] [--refs "<refs_path>"]
```
Present a compact summary of the density/hygiene metrics, recommended mode &
pass scope, and any missing/ambiguous Supplement or `verify_*.py` locks, then
prompt the user (skip only if they already named `"standard mode"`, `"focus
mode"`, or `"dry-run"` upfront):
- **Standard mode** (`≤ 4.5` nums/sent, no crowded sections): sentence-level Pass 1 (`FULL`/`TARGETED`/`SKIP`) + Passes 2–4.
- **Focus mode** (`> 4.5` nums/sent, crowded sections, or thin/strengthened sections): present `scidedense/SKILL.md`'s per-section Focus Plan for approval before editing + Passes 2–4.
- **Repeat-run / Custom / Report-only** (note first polish vs. repeat run for Pass 3 scoping).

**Only after edits are approved** (after Step 0 in Standard mode, or after Focus
Plan approval in Focus mode), snapshot baselines into a unique `<run_tmp>`
folder (print and substitute the literal path across all commands):
```bash
PP_TMP=$(mktemp -d /tmp/paper_polish.XXXXXX)
cp "<draft_path>" "$PP_TMP/baseline_draft.md"
mkdir -p "$PP_TMP/baseline_supp"
# Copy each pre-existing Supplement as "$PP_TMP/baseline_supp/01_<basename>", `02_<basename>`, ...
# If confirmed Focus-Plan verifier re-binding is planned, copy `verify_*.py` into "$PP_TMP/" too
echo "RUN_TMP=$PP_TMP"
```

### Pass 1 — Lossless De-Densification (`scidedense`)
- **`SKIP` (Standard mode):** Zero Pass 1 edits.
- **Otherwise, read `scidedense/SKILL.md` first:**
  - *Standard `TARGETED` (`TARGETED_OR_SKIP`):* inspect only Pre-Flight dense trigger sentences for Rule-2 bloat.
  - *Standard `FULL`:* run `scidedense`'s full surgical workflow.
  - *`focus` mode:* follow `scidedense/SKILL.md`'s Focus Plan approval workflow and display-item/order hard gates, executing **all** approved numeric edits—including `Abstract` and `Discussion` rebalancing—inside Pass 1 before snapshotting `pass1_draft.md`.
- **Post-Pass-1 checks (whenever Pass 1 edits):**
  1. Run `audit_numbers.py --show-all --strict-conservation` from `<run_tmp>/baseline_draft.md` to `<draft_path>` (pass `--old-supp /dev/null` for brand-new Supplements; use two-phase dry-check first on large Supplements) until `0` `unaccounted` drops (`exit 0`), `0` unintended `partial_count_drops`, and `0` typos/sign/unit flips in `added_or_mutated` (verifying promoted `[in supp]` / `[from old supp]` / `(higher: ...)` values against `supp:` snippets).
  2. Re-run `check_integrity.py --preflight --new "<draft_path>" ...` to record **`After Pass 1`** metrics and check if Pass 2 can narrow from `FULL` to `SURGICAL`.
- **Always** snapshot `cp "<draft_path>" "<run_tmp>/pass1_draft.md"` before Pass 2 (even after 0 edits).

### Scientific-Register Overrides for Passes 2–3
Apply whenever companion defaults conflict:
- **Scope & headings:** Follow Core Scope #2–#4 (not report-only, not full-file overwrite); never rewrite `#`–`###` headings unless asked (`humanizer` §20).
- **Dashes & punctuation:** Zero body em dashes (`—`); keep en dashes (`–`) for ranges, intervals, and equal compounds (`1–150 m`, `dose–response`), preserve Unicode minus (`−`), forbid spaced parenthetical en dashes (` – `), and never replace dashes with parentheses (`sciwrite` Pass 3 em-dash advice, `humanizer` §8).
- **Register & vocabulary:** Keep non-causal phrasing (`associated with`, `linked to`, `tied to`, `correlated with`; `humanizer` §14), substantive mechanistic/falsification contrasts (`not X, but Y` / `X rather than Y`; `humanizer` §1), domain-accurate verbs (`functions as`, `represents`, `maintains`, `refers to`; `humanizer` §18), scientific predicate compounds (`humanizer` §10), provenance signposting (`humanizer` §25), and domain terms (`humanizer` §12); formal register (no contractions/asides); never invent details.
- **Formatting, acronyms & spelling:** Keep functional bold (`**Figure 1.**`, lead-ins, vectors; `humanizer` §19), existing Abstract and dual `Abstract` + Main-Text first-use acronym definitions (`summary-paragraph.md`, `scidedense` same-file duplicate drop), existing heading casing/quotes (`humanizer` §20–21), and UK/US spelling.
- **Number, claim & venue lock:** Preserve Pass-1 locked numbers, citations, and claims/caveats—never cut `Abstract`/`Results`/`Discussion` numbers or re-round sig figs in Pass 2 (`section-guidance.md` L60/L72, `summary-paragraph.md` Step 5); treat `summary-paragraph.md` move/budget findings and `section-guidance.md` structure gaps as **advisory notes**; override `humanizer` **Steps 2 & 4** (do not reorder/merge paragraphs or cut sentences if that drops claims or breaks citation/acronym order).

### Pass 2 — Scientific Clarity & Consistency (`sciwrite`)
1. Read `sciwrite/SKILL.md`. If Step 0 flagged `FULL` for `mean >36w` or `>60w` sentences that Pass 1 cleared, narrow to **`SURGICAL`**. In `SURGICAL` mode, skip `references/section-guidance.md` and `references/summary-paragraph.md` unless Abstract/structure is flagged.
2. Apply `sciwrite` Passes 1–5 (plus Pass 6 if `summary-paragraph.md` loaded) under the Pass-1 number lock (`SURGICAL`: concrete defects, cross-doc consistency, and wording/transitions in Pass-1-edited paragraphs, `Abstract`, and `Discussion`).
3. Fix Pass-5 factual/numeric bugs only when verified against raw source data/JSONs, and log each fix explicitly.

### Pass 3 — Natural Voice (`humanizer`)
1. Skip on a **repeat run** with `0` Pre-Flight body em/spaced-en dashes or AI tells AND `0` edits in Passes 1–2.
2. Read `humanizer/SKILL.md` and surgically fix genuine AI tells under the overrides above: on a **first polish**, scan body prose for non-regex structural tells (forced triads, shallow `-ing` phrases, staged openers, one-line closers) even if Pre-Flight says `SURGICAL`/`SURGICAL_OR_SKIP`; on a **repeat run** in `SURGICAL`/`SURGICAL_OR_SKIP` mode, review only flagged lines and paragraphs touched in Passes 1–2.

### Pass 4 — Adversarial Integrity, Fidelity & Anti-Churn Review (Mandatory)

#### Layer A — Deterministic Script Checks
Snapshot hashes with a bash/zsh-portable helper, then run Checks 1–4 plus any `verify_*.py` (if Pass 1 made `0` edits, omit Checks 1 & 4; pass `--old-supp /dev/null` for brand-new Supplements in Checks 1 & 3):
```bash
_sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
_sha256 "<draft_path>" [<supp_paths...>] > "<run_tmp>/layer_a.sha256"

# 1. End-to-end numeric conservation (baseline -> final)
python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-conservation \
  --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" \
  [--old-supp "<run_tmp>/baseline_supp/01_<basename>" ...] [--supp "<supp_path>" ...]
# 2. Pass 2–3 Main-Text number lock (pass1 -> final)
python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-no-add \
  --old "<run_tmp>/pass1_draft.md" --new "<draft_path>"
# 3. Structural, display-item order & hygiene audit (baseline -> final)
python3 "<paper_polish_dir>/scripts/check_integrity.py" --show-all \
  --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" \
  [--old-supp "<run_tmp>/baseline_supp/01_<basename>" ...] [--supp "<supp_path>" ...] [--refs "<refs_path>"]
# 4. Supplement non-deletion (each pre-existing modified Supplement; skip if brand-new;
#    add `--supp "<draft_path>"` only if prose was cut-promoted into Main Text)
python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-conservation \
  --old "<run_tmp>/baseline_supp/01_<basename>" --new "<supp_path>" [--supp "<draft_path>"]
```
- **Checks 1, 2 & 4 gates:** Must exit `0` (`0` `unaccounted`, and `0` unintended `partial_count_drops` in Checks 1 & 4); a non-zero exit is allowed **only** when every `unaccounted`/mutated/partial-drop token is an explicitly logged, raw-data-verified, Layer-B-confirmed Pass-5 fix. If Pass 4 fixes a Pass-1 numeric defect (restoring over-trimmed baseline numbers or correcting a Pass-1 sign/unit/transcription/promotion error), patch **only** that clause into `pass1_draft.md`—never `cp "<draft_path>" "<run_tmp>/pass1_draft.md"`—and re-verify Checks 1 & 2.
- **Check 3 boundary:** Hard `BLOCKER`s (`exit 1`) = dropped / newly unresolved citations, dropped body/narrative/full-file Fig/Supp cross-refs, newly missing Supplement targets vs. `--old-supp`, newly unbalanced structural delimiters (backticks, `$$`, `()`, `[]`) in draft or `--supp` (incl. confirmed table cells), and newly malformed GFM tables in draft or `--supp`. Advisory `WARNING`s (emphasis `*`/`**`, acronyms, citation/display-item order, uncited `REFERENCES.md` entries, mixed spelling, AI tells, em dashes, spaced en dashes ` – `, `>60w` sentences) go to Layer B.

#### Layer B — Fresh-Context Adversarial Diff Review
Skip only if **both** `baseline_draft -> final_draft` and every `baseline_supp -> final_supp` have empty diffs. Otherwise invoke a **fresh read-only subagent** (e.g. `research`; fallback: inline diff audit):
- Generate diffs explicitly checking exit status (`rc=0; git diff --no-index -U0 --word-diff=plain "<run_tmp>/baseline_draft.md" "<draft_path>" > "<run_tmp>/draft.diff" || rc=$?; [ "$rc" -le 1 ] || exit "$rc"`; repeat per modified Supplement, using plain `-U0` for `/dev/null` new files).
- Supply diffs + verbatim Layer A outputs (`WARNING`s, `unaccounted`, `added_or_mutated` with `supp:` contexts, `partial_count_drops`, `archived_in_supp`, `archived_in_supp_rounded`) + verifier output + approved Focus Plan (if active): inline if `<= 40 KB`, else write to `<run_tmp>/{draft.diff,supp_*.diff,layer_a.txt,verifier.txt,focus_plan.md}` alongside workspace paths to draft, Supplement, refs, and provenance files.

Audit every changed paragraph on 7 points:
1. **Claim strength:** No silent strengthening, weakening, or dropped scope/caveats.
2. **Number & sign binding:** Values, CIs, complements, thresholds, signs, units, and bare *P*-values stay bound to exact cohorts/estimands/comparators.
3. **Controls & qualifiers:** Core negative controls, `NS` flags, exclusions, limitations, and protocol tags stay intact *(approved Focus-mode relocation of refuted alternatives/dead ends is intended)*.
4. **Relocation, panel & Focus-Plan accuracy:**
   - *Supplement & pointers:* Archived values match baseline with zero Supplement contradictions; exact Note/Table pointers (no duplicate identical pointers per paragraph or spurious pointers).
   - *Panel anchors:* Every baseline-cited panel letter (`a`, `b`, `c`...) defined in untouched Main/Extended Data Legends retains a coherent Main-Text anchor *(panels cited only at whole-figure level or in Methods at baseline need only keep their baseline anchor)*.
   - *Focus mode (when active):* Matches approved plan; cross-section swaps preserve acronym first-definition order (flagging citation/Figure/Note order shifts); promoted values (`[in supp]`/`[from old supp]`/`(higher: ...)`) match Supplement context *(expected pre-rebind verifier anchor failures in approved Focus Plans do not fail Layer B)*.
5. **Terminology & Layer A warnings:** Adjudicate flagged emphasis `*`/`**`, acronyms, order, mixed spelling, AI tells, partial drops, and rounding matches (watch for cross-section collisions); no domain distortion.
6. **Cross-pass regressions:** No em dashes, spaced en dashes (` – `), AI staging, paren inflation, awkward seams, or `>60w` sentences.
7. **Anti-churn:** No Rule-1 over-trimming, gratuitous lateral rewrites, or localized style drift *(approved Focus-mode qualitative takeaways for supporting analyses are not over-trimming)*.

Require a `PASS`/`FAIL` verdict (`PASS` = `0 BLOCKER` and `0 MAJOR`; `FAIL` = `≥1 BLOCKER` or `MAJOR`) tagging **`BLOCKER`** (factual, numeric, sign, entity, claim-strength, citation/ref, or dropped-control error), **`MAJOR`** (lost acronym, broken `*`/`**`, mixed spelling, term distortion, over-trimming, churn, or skill regression), or **`MINOR`**.

#### Fix, Revert & Re-Verify (Max 2 Iterations)
Before patching, verify hashes (`if command -v sha256sum >/dev/null 2>&1; then sha256sum -c "<run_tmp>/layer_a.sha256"; else shasum -a 256 -c "<run_tmp>/layer_a.sha256"; fi`; stop if files changed externally). Fix every `BLOCKER`/`MAJOR` (sentence-level reverts for churn/over-trimming), re-run Layer A (refreshing `layer_a.sha256`, `draft.diff`, `supp_*.diff`, `layer_a.txt`, and `verifier.txt` if present), and invoke a fresh read-only Layer B subagent (max **2 iterations**). Only **after** Layer B passes, apply user-confirmed `verify_*.py` secondary-anchor re-bindings and re-run it. Draft the Final Report **before** cleanup, and run `rm -rf "<run_tmp>"` **only** if Layer A (per gate rules above), Layer B, and local verifiers are green (else preserve `<run_tmp>` for rollback).

## Final Report Format

One table comparing **Baseline -> After Pass 1 -> Final**: chosen mode (`Standard`
vs. `Focus`) and Pre-Flight scopes, body/full words, body parens (content/total
& per-sentence), inline numbers/sentence & crowded sections (`> 4.5`), max
sentence (`>60w`), unique numeric tokens, Layer A/B verdicts (fixes, reverts,
Pass-5 fixes), advisory Focus-Plan figure items, and downstream sync notes for
companion bundle files (`COVER_LETTER.md`, `FIGURE_SPEC.md`).
