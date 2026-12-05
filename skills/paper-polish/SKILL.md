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

Run three complementary editing skills in strict sequence, gated by pre-flight
triage and a Pass 4 adversarial review, so rules never collide and repeat runs
on a clean draft converge with near-zero edits:

0. **Pre-Flight Triage & Mode Confirmation** — Measure density, recommend `Standard` vs. `Focus` mode and per-pass scope, and confirm with the user.
1. **`scidedense`** — Losslessly relocate secondary statistics (or supporting analyses in `focus` mode) to the Supplement.
2. **`sciwrite`** — Scientific clarity, sentence/section craft, and consistency.
3. **`humanizer`** — Natural voice (strip AI tells, em dashes, chatbot cadence).
4. **Pass 4 Review** — Layer A deterministic scripts + Layer B fresh-context diff audit.

Never collapse Passes 1–3 into one rewrite. Once the user confirms an edit mode
in Step 0, edit files directly; if they choose dry-run/report-only, return
Pre-Flight recommendations without editing files.

## Idempotency, Scope & File Hygiene

1. **Leave clean prose untouched.** Edit only for a named defect under the active
   pass; zero lateral rewrites or synonym churn.
2. **Absolute thresholds, never trim quotas.** Never relocate Rule-1 headline
   numbers just to shrink a lean draft; zero or minimal edits on a clean
   manuscript is success.
3. **Incremental scope.** If only specific sections were added or revised, limit
   Passes 1–3 prose edits to those sections while still running whole-document
   consistency checks and Pass 4 Layer A.
4. **Surgical Main-Text edits only.** Target body prose (`Abstract`,
   `Introduction`, `Results`, `Discussion`); leave `Methods`, `Figure Legends`,
   `Tables`, and `References` untouched unless asked, fixing a concrete
   factual/typo bug, or relocating an acronym's sole surviving first expansion
   into `Methods` when Pass 1 removed its only Main-Text occurrence (checking
   any `Methods` word cap in `verify_*.py`). Use surgical `edit_file`
   calls—never full-file `write_file`.
5. **Large-file hygiene (`>60 KB`).** Read body sections in chunks (skipping
   editing legends, tables, Methods, and References; spot-check them read-only
   when verifying `sciwrite` Passes 4–5 consistency) and read only the targeted
   section or tail of long Supplements.

## Companion Discovery

Before asking questions, scan `<draft_dir>` (and any `supplement*` / `si`
subfolder, plus sibling or parent-level `scripts/` / `src/` folders such as
`../src/` or `../../src/<study>/` for verifiers) for:
- **Supplement(s):** `SUPPLEMENTARY*.md`, `SI*.md`, `supplement*.md`, `extended_data*.md` (pass all via repeated `--supp`; prose rules apply to `.tex`, scripts target Markdown).
- **References & verifiers:** `REFERENCES*.md`, `refs*.md`, `bibliography*.md`; local helpers (e.g. `numbers.json`, `FIGURE_SPEC.md`, `COVER_LETTER.md`, `verify_*.py` — read any `verify_*.py` upfront to respect its hard word/char caps, sequential citation/display-item ordering locks, forbidden-token rules, and existing Note order before Pass 1, and re-run it after Pass 4).
Flag any ambiguous archival target, missing Supplement, or local verifier constraints (pinned numbers, sequential order locks, word caps, forbidden tokens) during the Step 0 confirmation prompt below.

## Sequential Procedure

### Step 0 — Pre-Flight Triage, Mode Confirmation & Checkpoints
Run [scripts/check_integrity.py](./scripts/check_integrity.py) before reading or editing prose (for `.tex`, triage manually; resolve `<scidedense_dir>` to `../scidedense` next to `<paper_polish_dir>`):
```bash
python3 "<paper_polish_dir>/scripts/check_integrity.py" --preflight --show-all \
  --new "<draft_path>" [--supp "<supp_path>" ...] [--refs "<refs_path>"]
```
**Always present the Pre-Flight metrics and ask the user how to proceed before editing** (skip the prompt only if the user already explicitly named the mode upfront, e.g. `"standard mode"`, `"focus mode"`, or `"dry-run"`):
1. Show a compact summary of the density metrics (body words, mean/max sentence length, `>60w` count, content parentheticals/sentence, inline numbers/sentence, any high-density sections `> 4.5` nums/sent, dense trigger count, hygiene counts) plus the **recommended mode & pass scope** (and flag any missing/ambiguous Supplement or local verifier scripts).
2. Prompt the user to choose:
   - **Standard mode** (recommended when inline numbers/sentence `≤ 4.5` and no crowded sections): sentence-level Pass 1 per Pre-Flight (`FULL`/`TARGETED`/`SKIP`) + Passes 2–4.
   - **Focus mode** (recommended when inline numbers/sentence `> 4.5`, crowded Results subsections are flagged, or thin/strengthened sections need rebalancing): present a **per-section Focus Plan** (see `scidedense/SKILL.md`) covering core results, demotions/promotions, Abstract/Discussion rebalancing, cross-section swaps, figure impact, and any local verifier updates for approval before editing + Passes 2–4.
   - **Repeat-run / Custom scope / Report-only** (e.g. repeat polish on an already-polished draft, Passes 2–3 only, specific sections, or dry-run without editing). *(Ask/note whether this is a first polish or repeat run so Pass 3 scopes its structural-tell scan cleanly.)*

Only **after** edits are approved (after Step 0 in Standard mode, or after the
per-section Focus Plan is approved in Focus mode), snapshot baselines in a
unique checkpoint folder (print and substitute the literal `<run_tmp>` path
across commands; keep until **after** the Final Report and green Layer A/verifier checks):
```bash
PP_TMP=$(mktemp -d /tmp/paper_polish.XXXXXX)
cp "<draft_path>" "$PP_TMP/baseline_draft.md"
mkdir -p "$PP_TMP/baseline_supp"
# Copy each pre-existing supplementary file with a deterministic indexed name (e.g. `01_<basename>`, `02_<basename>`)
# If confirmed Focus-Plan verifier anchor re-binding is planned, snapshot `verify_*.py` into "$PP_TMP/" too
echo "RUN_TMP=$PP_TMP"
```

### Pass 1 — Lossless De-Densification (`scidedense`)
- **`SKIP` (Standard mode):** No Pass 1 edits (unless the user chose **`focus` mode** in Step 0).
- **Otherwise, read `scidedense/SKILL.md` first** so all relocation invariants apply:
  - *Standard `TARGETED` (`TARGETED_OR_SKIP`):* inspect only Pre-Flight dense trigger sentences for Rule-2 bloat.
  - *Standard `FULL`:* run `scidedense`'s full surgical workflow.
  - *`focus` mode (story-first section refocusing & rebalancing):*
    - **Plan & approval:** Before editing (unless the user already gave a section plan or requested autonomous execution), inspect `Abstract`, `Discussion`, all `Results` subsections, Supplement(s), and Figure Legends / `FIGURE_SPEC.md`, present `scidedense/SKILL.md`'s **per-section Focus Plan** (rationale, Abstract/Discussion rebalancing, figure/Note/citation-order impact, and affected `verify_*.py` anchors), and wait for approval.
    - **Pass-1 numeric lock:** Execute **all approved numeric/content edits—including `Abstract` and `Discussion` rebalancing—inside Pass 1** (before snapshotting `pass1_draft.md`, so Pass 2 never fights Check 2's `--strict-no-add` lock).
    - **Display-item & order lock:** Keep current figure numbering, every existing display-item citation, and sequential citation/display-item order intact during the prose pass (log figure/panel moves, orphaned refs, or order-changing swaps as advisory items for a separate post-prose pass).
    - **Deferred verifier updates:** Apply any user-confirmed `verify_*.py` secondary-anchor re-binding only **after** Pass 4 Layer B approves the prose diff (never loosen hard caps, forbidden-token lists, or order checks).
- **Conservation gate & post-Pass-1 triage** (whenever Pass 1 edits):
  1. Run `python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-conservation --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" [--old-supp "<run_tmp>/baseline_supp/01_<basename>" ...] [--supp "<supp_path>" ...]` (pass `--old-supp /dev/null` for a brand-new Supplement; use two-phase archival on large Supplements: dry-check first to list exact missing tokens before opening/editing long Supplements). Archive or restore every substantive `unaccounted` token and real dropped statistic in `partial_count_drops`, with `0` typos/sign/unit flips in `added_or_mutated` (in `focus` mode, entries tagged `[in supp]`, `[from old supp]`, or `(higher: ...)` must match their printed `supp:` context snippets).
  2. Run `python3 "<paper_polish_dir>/scripts/check_integrity.py" --preflight --new "<draft_path>" [--supp "<supp_path>" ...] [--refs "<refs_path>"]` to record exact **`After Pass 1`** metrics for the Final Report table and determine whether Pass 2 can narrow from `FULL` to `SURGICAL`.
- **Always** snapshot `<run_tmp>/pass1_draft.md` (`cp "<draft_path>" "<run_tmp>/pass1_draft.md"`) before Pass 2, even after zero edits.

### Scientific-Register Overrides for Passes 2–3
Apply across both Passes 2 and 3 whenever companion defaults conflict:
- **Edit mode, scope & chunking:** Surgical `edit_file` edits directly on Main
  Text body prose only (skip `Methods`, `Figure Legends`, `Tables`, and
  `References` except confirmed concrete factual/typo bugs or a single
  displaced first acronym expansion moved into `Methods`; not report-only, not
  full-file overwrite); chunk files `>60 KB`.
- **Local verifier & bundle locks:** Hard word/character caps, forbidden-token
  lists (e.g. pre-Methods model-ID bans, zero backticks), and sequential
  citation/display-item order rules from any discovered `verify_*.py` override
  all Passes 1–3 (including `sciwrite` Pass 4 Banana Rule and Focus-mode
  promotions from the Supplement). Never rewrite `# Title` or `###` heading
  wording/length unless explicitly asked (overrides `humanizer` §20).
- **Dashes & punctuation:** Zero body em dashes (`—`); keep en dashes (`–`) for
  ranges, intervals, and equal compounds (e.g. `1–150 m`, `dose–response`),
  preserve Unicode minus (`−`), forbid spaced parenthetical en dashes (` – `),
  and never replace dashes with parentheses (overrides `sciwrite` Pass 3 em-dash advice and `humanizer` §8).
- **Register & vocabulary:** Keep non-causal statistical phrasing (`associated
  with`, `linked to`, `tied to`, `correlated with`; overrides `humanizer` §14),
  substantive scientific contrasts (`not X, but Y` / `X rather than Y` or
  split-sentence falsification contrasts when both halves carry
  mechanistic/falsification content; overrides `humanizer` §1), domain-accurate
  verbs (`functions as`, `represents`, `maintains`, `refers to`; overrides
  `humanizer` §18), scientific predicate compounds (`humanizer` §10), provenance
  signposting (`humanizer` §25), and domain terms (`humanizer` §12); formal
  register (no contractions/asides); never invent unverified details.
- **Formatting, acronyms & spelling:** Keep functional bold (`**Figure 1.**`,
  lead-ins, vectors; overrides `humanizer` §19), dual `Abstract` + Main-Text
  first-use acronym definitions (overrides `summary-paragraph.md` acronym
  stripping and `scidedense` same-file duplicate drop), existing heading casing
  and quotation marks (overrides `humanizer` §21), and UK/US spelling.
- **Number, claim & venue lock:** Keep Pass-1 locked numbers, citations, and
  claims/caveats intact across Passes 2–3—do not cut `Abstract`, `Results`, or
  `Discussion` numbers or re-round sig figs in Pass 2 (overrides
  `section-guidance.md` L60/L72 and `summary-paragraph.md` Step 5), treat
  `summary-paragraph.md` move/budget findings (never forcing pre-2019 referenced
  Nature Letter moves) or section-level `section-guidance.md` structure gaps as
  **advisory notes** rather than structural rewrites, and override `humanizer`
  **Steps 2 & 4** (do not reorder/merge paragraphs or cut sentences if that
  drops claims or breaks citation/acronym order).

### Pass 2 — Scientific Clarity & Consistency (`sciwrite`)
1. Read `sciwrite/SKILL.md`. If Step 0 flagged `FULL` solely for `>60w` sentences that Pass 1 already cleared (confirmed by post-Pass-1 `--preflight`), narrow Pass 2 to **`SURGICAL`**. In **`SURGICAL`** mode, **skip**
   `references/section-guidance.md` and `references/summary-paragraph.md` unless
   Abstract or section structure is flagged; load them in `FULL` mode as needed.
2. Apply `sciwrite` Passes 1–5 (plus Pass 6 when `summary-paragraph.md` is loaded)
   per active scope (`SURGICAL`: concrete defects, cross-doc consistency, and—after
   `focus` mode—wording/framing transitions in Pass-1-rewritten paragraphs,
   `Abstract`, and `Discussion`; zero lateral rewrites of clean untouched prose),
   strictly honoring the Pass-1 number lock.
3. Fix `sciwrite` Pass-5 factual/numeric bugs only when verified against raw
   source data/JSONs, and log each fix explicitly.

### Pass 3 — Natural Voice (`humanizer`)
1. Skip Pass 3 on a **repeat run** with `0` Pre-Flight body em dashes/AI tells
   AND `0` edits in Passes 1–2.
2. Read `humanizer/SKILL.md` and apply surgical edits only to genuine AI tells
   under the overrides above (override `humanizer` **Steps 2 & 4**—do not
   reorder paragraphs or rewrite clean prose wholesale): on a **first polish**,
   scan body prose for non-regex structural tells (forced triads, shallow `-ing`
   phrases, staged openers, one-line closers) even if Pre-Flight reports
   `SURGICAL` / `SURGICAL_OR_SKIP`; on a **repeat run** in `SURGICAL` mode,
   review only flagged lines and paragraphs touched by Passes 1–2.

### Pass 4 — Adversarial Integrity, Fidelity & Anti-Churn Review (Mandatory)

#### Layer A — Deterministic Script Checks
First snapshot content hashes for staleness checking using a bash/zsh-portable helper, then run the applicable checks (plus any workspace verifier; if Pass 1 made **0 edits**, omit Checks 1 & 4 and run Check 2 against `baseline_draft.md`):
```bash
_sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
_sha256 "<draft_path>" [<supp_paths...>] > "<run_tmp>/layer_a.sha256"

# 1. End-to-end numeric conservation (baseline -> final; pass `--old-supp /dev/null` for brand-new Supplements)
python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-conservation \
  --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" \
  [--old-supp "<run_tmp>/baseline_supp/01_<basename>" ...] [--supp "<supp_path>" ...]
# 2. Pass 2–3 Main-Text number lock (pass1 -> final; exits 1 on any drop, count drop, or mutation)
python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-no-add \
  --old "<run_tmp>/pass1_draft.md" --new "<draft_path>"
# 3. Structural, display-item order & hygiene audit (baseline -> final; pass `--old-supp /dev/null` for brand-new Supplements)
python3 "<paper_polish_dir>/scripts/check_integrity.py" --show-all \
  --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" \
  [--old-supp "<run_tmp>/baseline_supp/01_<basename>" ...] [--supp "<supp_path>" ...] [--refs "<refs_path>"]
# 4. Supplement non-deletion check (run for each pre-existing modified Supplement; skip for brand-new Supplements;
#    pass `--supp "<draft_path>"` only if prose was cut-promoted out of the Supplement into Main Text)
python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-conservation \
  --old "<run_tmp>/baseline_supp/01_<basename>" --new "<supp_path>" [--supp "<draft_path>"]
```
- **Conservation & Lock rules (Checks 1–2):** Checks 1–2 must exit `0` (`0`
  `unaccounted`); a non-zero exit on Check 1 or Check 2 is allowed **only** when
  every `unaccounted`/mutated token is an explicitly logged, raw-data-verified,
  Layer-B-confirmed Pass-5 bug fix. *(If Pass 4 fixes a Pass-1 numeric
  defect—restoring over-trimmed baseline numbers or correcting a Pass-1
  sign/unit/transcription/promotion error—patch ONLY the exact fixed numeric
  clause into `pass1_draft.md`—never run `cp "<draft_path>" "<run_tmp>/pass1_draft.md"`—and
  re-verify Check 1 against immutable `baseline_draft.md` plus Check 2.)*
- **Integrity boundary (Check 3):** Hard `BLOCKER`s (exit `1`) cover strictly
  high-precision mechanical regressions: dropped/unresolved citations, dropped
  body-only / narrative+Methods / full-file Fig/Supp cross-refs, newly missing
  Supplement targets vs `--old-supp`, newly unbalanced structural delimiters
  (backticks, `$$`, `()`, `[]`) in draft or `--supp` (incl. confirmed table
  cells), and newly malformed GFM Markdown tables in draft or `--supp`. Advisory
  `WARNING`s (emphasis markers `*`/`**`, acronyms, citation or display-item
  first-appearance order, mixed spelling, AI tells, em dashes, spaced en dashes
  ` – `, `>60w` sentences) go to Layer B.
- **Supplement non-deletion (Check 4):** Must exit `0` (`0` `unaccounted`) AND
  confirm `0` unintended `partial_count_drops` from pre-existing Supplement text
  (new archived entries in `added_or_mutated` are expected; a non-zero exit is
  allowed **only** for explicitly logged, raw-data-verified, Layer-B-confirmed
  Pass-5 bug fixes).

#### Layer B — Fresh-Context Adversarial Diff Review
Skip Layer B only if **both** `baseline_draft -> final_draft` and every
`baseline_supp -> final_supp` have empty diffs (fixed point). Otherwise
invoke a **fresh read-only subagent** (e.g. `research` where available; fallback:
inline paragraph diff audit if subagents are unavailable):
- Generate diffs yourself checking exit status explicitly (`rc=0; git diff --no-index -U0 --word-diff=plain "<run_tmp>/baseline_draft.md" "<draft_path>" > "<run_tmp>/draft.diff" || rc=$?; [ "$rc" -le 1 ] || exit "$rc"`; do the same for each modified Supplement, using plain `-U0` without `--word-diff=plain` for `/dev/null` new files).
- Save or paste the diff + verbatim Layer A outputs (`WARNING`s, `unaccounted`,
  `added_or_mutated` with `supp:` contexts, `partial_count_drops`, preexisting
  `archived_in_supp` and `archived_in_supp_rounded` snippets) + any local
  verifier output **plus the approved Focus Plan (in `focus` mode)**: paste
  inline if combined text is `<= 40 KB`; if `> 40 KB`, write them to
  `<run_tmp>/{draft.diff,supp_*.diff,layer_a.txt,verifier.txt,focus_plan.md}`
  and pass those exact paths so the read-only subagent reads them in chunks
  without losing cross-section visibility (acronyms, swaps, collisions). Always
  pass workspace paths to draft, Supplement, refs, and provenance files to
  cross-check Notes, Legends, and Tables.

Audit every changed paragraph on 7 points:
1. **Claim strength:** No silent strengthening, weakening, or dropped scope/caveats.
2. **Number & sign binding:** Values, CIs, arithmetic complements, thresholds, signs (no double negatives), units, and bare *P*-values stay bound to exact cohorts/estimands/comparators after splits or merges.
3. **Controls & qualifiers:** Negative controls, `NS` flags, exclusions, limitations, and protocol tags on core claims remain intact *(in `focus` mode, relocating refuted alternative explanations, ruled-out confounders, or obsolete dead-end attempts to the Supplement per the approved section plan is intended—do not confuse with burying main-claim limitations)*.
4. **Relocation, panel & Focus-Plan accuracy:**
   - *Supplement & pointers:* Archived values match baseline with zero Supplement contradictions; exact Note/Table pointers (no duplicate identical Note pointers per paragraph and no spurious pointers).
   - *Panel anchors:* Every baseline-cited panel letter (`a`, `b`, `c`...) defined in untouched Main/Extended Data Figure Legends retains a coherent narrative prose anchor in Main Text *(Extended Data panels cited only at whole-figure level or anchored in Methods at baseline need only retain their baseline-level anchor)*.
   - *Focus mode (when active):* Edits match the approved section plan; cross-section swaps preserve acronym first-definition order (flagging any citation or Figure/Note order shifts); Supplement-promoted numbers (`[in supp]` / `[from old supp]` / `(higher: ...)` in `added_or_mutated`) match their Supplement context.
5. **Terminology & Layer A warnings:** Adjudicate flagged emphasis markers (`*`/`**`), acronyms, citation/display-item order, mixed spelling, AI tells, partial drops, and rounding matches (watch for cross-section collisions); no domain term distortion.
6. **Cross-pass regressions:** No re-introduced em dashes, spaced parenthetical en dashes (` – `), AI staging, parenthetical-count inflation, awkward seams, or `>60w` body sentences.
7. **Anti-churn:** No over-trimming of headline/primary statistics (Rule-1); no gratuitous lateral rewrites or localized style drift (`vs` -> `versus` only on edited lines). *(In `focus` mode, relocating supporting/sensitivity analysis numbers per the approved section plan while keeping a crisp qualitative takeaway, null/caveat status, and exact pointer in Main Text is intended—not over-trimming.)*

Require a `PASS`/`FAIL` verdict (`PASS` = `0 BLOCKER` and `0 MAJOR`; `FAIL` = `≥1 BLOCKER` or `MAJOR`) tagging each finding **`BLOCKER`** (factual, numeric, sign, entity, claim-strength, citation/ref, or dropped-control error), **`MAJOR`** (real lost acronym, real broken `*`/`**` formatting, mixed spelling, term distortion, over-trimming, churn to revert, or skill regression), or **`MINOR`**.

#### Fix, Revert & Re-Verify (Max 2 Iterations)
Before applying Pass 4 patches, confirm neither the draft nor modified
Supplements changed externally since Layer A ran (`_sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }; _sha256 -c "<run_tmp>/layer_a.sha256"`);
if anything changed, stop and report rather than patching a stale diff. Fix
every `BLOCKER`/`MAJOR` using **sentence-level** reverts for over-trimmed or
churned clauses (preserving valid Pass 2/3 fixes elsewhere in the same
paragraph), re-run Layer A (updating `layer_a.sha256` and regenerating
`draft.diff`, `supp_*.diff`, `layer_a.txt`, and `verifier.txt` if present), and
invoke a **fresh** read-only Layer B subagent to re-check patched hunks (max
**2 iterations**; surface remaining ambiguities concisely). Only **after** Layer
B passes, apply any user-confirmed `verify_*.py` secondary-anchor re-bindings
and re-run the local verifier. Draft the Final Report **before** cleaning up,
and run `rm -rf "<run_tmp>"` **only** if Layer A (with Check 3 green and Checks
1/2/4 either green or holding solely logged, raw-data-verified,
Layer-B-confirmed Pass-5 fixes), Layer B, and local verifiers are green
(otherwise preserve `<run_tmp>` and report its path for rollback).

## Final Report Format

One table comparing **Baseline -> After Pass 1 -> Final**: chosen mode (`Standard`
vs. `Focus`) and Pre-Flight scopes, body/full words, body parentheticals
(content/total & per-sentence), inline numbers/sentence & crowded sections (`> 4.5`),
max sentence (`>60w`), unique numeric tokens, Layer A/B verdicts (fixes, reverts,
Pass-5 fixes), any advisory figure-regeneration items from the Focus Plan, and
any downstream sync notes for companion bundle files (`COVER_LETTER.md`, `FIGURE_SPEC.md`).
