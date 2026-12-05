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
   `Tables`, and `References` untouched unless asked or fixing a concrete
   factual/typo bug. Use surgical `edit_file` calls—never full-file `write_file`.
5. **Large-file hygiene (`>60 KB`).** Read body sections in chunks (skipping
   editing legends, tables, Methods, and References; spot-check them read-only
   when verifying `sciwrite` Passes 4–5 consistency) and read only the targeted
   section or tail of long Supplements.

## Companion Discovery

Before asking questions, scan `<draft_dir>` (and any `supplement*` / `si`
subfolder, plus sibling `scripts/` or `src/` folders for verifiers) for:
- **Supplement(s):** `SUPPLEMENTARY*.md`, `SI*.md`, `supplement*.md`, `extended_data*.md` (pass all via repeated `--supp`; prose rules apply to `.tex`, scripts target Markdown).
- **References & verifiers:** `REFERENCES*.md`, `refs*.md`, `bibliography*.md`; local helpers (e.g. `numbers.json`, `FIGURE_SPEC.md`, `COVER_LETTER.md`, `verify_*.py` — read any `verify_*.py` upfront to respect its hard word/char caps, sequential citation/display-item ordering locks, forbidden-token rules, and existing Note order before Pass 1, and re-run it after Pass 4).
Flag any ambiguous archival target, missing Supplement, or local verifier constraints (pinned numbers, sequential order locks, word caps, forbidden tokens) during the Step 0 confirmation prompt below.

## Sequential Procedure

### Step 0 — Pre-Flight Triage, Mode Confirmation & Checkpoints
Run [scripts/check_integrity.py](./scripts/check_integrity.py) before reading or editing prose (for `.tex`, triage manually; resolve `<scidedense_dir>` to `../scidedense` next to `<paper_polish_dir>`):
```bash
python3 <paper_polish_dir>/scripts/check_integrity.py --preflight --show-all \
  --new "<draft_path>" [--supp "<supp_path>"] [--refs "<refs_path>"]
```
**Always present the Pre-Flight metrics and ask the user how to proceed before editing** (skip the prompt only if the user already explicitly named the mode upfront, e.g. `"standard mode"`, `"focus mode"`, or `"dry-run"`):
1. Show a compact summary of the density metrics (body words, mean/max sentence length, `>60w` count, content parentheticals/sentence, inline numbers/sentence, any high-density sections `> 4.5` nums/sent, dense trigger count, hygiene counts) plus the **recommended mode & pass scope** (and flag any missing/ambiguous Supplement or local verifier scripts).
2. Prompt the user to choose:
   - **Standard mode** (recommended when inline numbers/sentence `≤ 4.5` and no crowded sections): sentence-level Pass 1 per Pre-Flight (`FULL`/`TARGETED`/`SKIP`) + Passes 2–4.
   - **Focus mode** (recommended when inline numbers/sentence `> 4.5`, crowded Results subsections are flagged, or thin/strengthened sections need rebalancing): present a **per-section Focus Plan** (see `scidedense/SKILL.md`) covering core results, demotions/promotions, cross-section swaps, figure impact, and any local verifier updates for approval before editing + Passes 2–4.
   - **Custom scope / report-only** (e.g. Passes 2–3 only, specific sections, or dry-run without editing).

Only **after** edits are approved (after Step 0 in Standard mode, or after the
per-section Focus Plan is approved in Focus mode), snapshot baselines in a
unique checkpoint folder (print and substitute the literal `<run_tmp>` path
across commands; remove after Pass 4):
```bash
PP_TMP=$(mktemp -d /tmp/paper_polish.XXXXXX)
cp "<draft_path>" "$PP_TMP/baseline_draft.md"
mkdir -p "$PP_TMP/baseline_supp"
# Copy each pre-existing supplementary file into "$PP_TMP/baseline_supp/"
echo "RUN_TMP=$PP_TMP"
```

### Pass 1 — Lossless De-Densification (`scidedense`)
- **`SKIP` (Standard mode):** No Pass 1 edits (unless the user chose **`focus` mode** in Step 0).
- **Otherwise, read `scidedense/SKILL.md` first** so all relocation invariants apply:
  - *Standard `TARGETED` (`TARGETED_OR_SKIP`):* inspect only Pre-Flight dense trigger sentences for Rule-2 bloat.
  - *Standard `FULL`:* run `scidedense`'s full surgical workflow.
  - *`focus` mode (story-first section refocusing & rebalancing):* before editing (unless the user already supplied a section plan or asked to run autonomously), inspect all Results subsections, Supplement(s), and Figure Legends / `FIGURE_SPEC.md`, present `scidedense/SKILL.md`'s **per-section Focus Plan** (with rationale, figure/Note/citation-order impact, and any affected local verifier anchors), and wait for approval. Then execute the approved prose plan—keeping current figure numbering and every existing display-item citation intact (log figure/panel moves as an advisory list for a separate figure-regeneration step), and re-binding relocated secondary verifier anchors only when confirmed.
- **Conservation gate** (whenever Pass 1 edits): run
  `python3 <scidedense_dir>/scripts/audit_numbers.py --show-all --old <run_tmp>/baseline_draft.md --new <draft_path> [--old-supp <run_tmp>/baseline_supp/<name>] [--supp <supp_path>]`.
  Archive or restore every substantive `unaccounted` token and real dropped
  statistic in `partial_count_drops`, with `0` typos/sign/unit flips in
  `added_or_mutated` (in `focus` mode, entries tagged `[in supp]`, `[from old supp]`, or `(higher: ...)` are valid when intentionally promoted from the Supplement).
- **Always** snapshot `<run_tmp>/pass1_draft.md` (`cp <draft_path> <run_tmp>/pass1_draft.md`) before Pass 2, even after zero edits.

### Scientific-Register Overrides for Passes 2–3
Apply across both Passes 2 and 3 whenever companion defaults conflict:
- **Edit mode, scope & chunking:** Surgical `edit_file` edits directly on Main
  Text body prose only (skip Methods/Legends/Tables/References; not report-only,
  not full-file overwrite); chunk files `>60 KB`.
- **Dashes:** Zero em dashes (`—`); keep en dashes (`–`) for ranges, intervals,
  and equal compounds (e.g. `1–150 m`, `dose–response`).
- **Register & vocabulary:** Keep non-causal statistical phrasing (`associated
  with`, `linked to`, `correlated with`), substantive scientific contrasts (`not
  X, but Y` / `X rather than Y` when both halves carry mechanistic or
  falsification content), and domain terms; formal register (no
  contractions/asides); never invent unverified details (Supplement/data-verified
  clarifications are fine).
- **Formatting & spelling:** Keep functional bold (`**Figure 1.**`, lead-ins,
  vectors), acronym expansions, existing heading casing/quotes, and UK/US spelling.
- **Number, claim & venue lock:** Keep Pass-1 locked numbers, citations, and
  claims/caveats intact across Passes 2–3—do not cut Abstract numbers or re-round
  sig figs in Pass 2, or cut/reorder sentences in Pass 3 if that drops claims or
  breaks citation/acronym order. Preserve target-journal Abstract rules.

### Pass 2 — Scientific Clarity & Consistency (`sciwrite`)
1. Read `sciwrite/SKILL.md`. If Step 0 flagged `FULL` solely for `>60w` sentences that Pass 1 already cleared (re-check post-Pass-1 density), narrow Pass 2 to **`SURGICAL`**. In **`SURGICAL`** mode, **skip**
   `references/section-guidance.md` and `references/summary-paragraph.md` unless
   Abstract or section structure is flagged; load them in `FULL` mode as needed.
2. Apply `sciwrite` Passes 1–5 (plus Pass 6 when `summary-paragraph.md` is loaded)
   per active scope (`SURGICAL`: concrete defects, cross-doc consistency, and—after
   `focus` mode—narrative transitions in Pass-1-rewritten paragraphs plus
   Abstract/Discussion consistency with moved/promoted results; zero lateral
   rewrites of clean untouched prose), keeping Pass-1 locked numbers and citations intact.
3. Fix `sciwrite` Pass-5 factual/numeric bugs only when verified against raw
   source data/JSONs, and log each fix explicitly.

### Pass 3 — Natural Voice (`humanizer`)
1. Skip Pass 3 on a **repeat run** with `0` Pre-Flight em dashes/AI tells AND `0`
   edits in Passes 1–2.
2. Read `humanizer/SKILL.md` and apply surgical edits only to genuine AI tells
   under the overrides above (override `humanizer` step 4—do not rewrite clean
   paragraphs wholesale): on a **first polish**, scan body prose for non-regex
   structural tells (forced triads, shallow `-ing` phrases, staged openers,
   one-line closers) even if Pre-Flight reports `SURGICAL` / `SURGICAL_OR_SKIP`;
   on a **repeat run** in `SURGICAL` mode, review only flagged lines and
   paragraphs touched by Passes 1–2.

### Pass 4 — Adversarial Integrity, Fidelity & Anti-Churn Review (Mandatory)

#### Layer A — Deterministic Script Checks
Run the applicable checks (plus any workspace verifier; if Pass 1 skipped with no
Supplement, omit Check 1 and run Check 2 against `baseline_draft.md`):
```bash
# 1. End-to-end numeric conservation (baseline -> final)
python3 <scidedense_dir>/scripts/audit_numbers.py --show-all \
  --old <run_tmp>/baseline_draft.md --new <draft_path> \
  [--old-supp <run_tmp>/baseline_supp/<name>] [--supp <supp_path>]
# 2. Pass 2–3 Main-Text number lock (pass1 -> final)
python3 <scidedense_dir>/scripts/audit_numbers.py --strict-no-add \
  --old <run_tmp>/pass1_draft.md --new <draft_path>
# 3. Structural, display-item order & hygiene audit (baseline -> final, incl. modified Supplement markup/tables)
python3 <paper_polish_dir>/scripts/check_integrity.py --show-all \
  --old <run_tmp>/baseline_draft.md --new <draft_path> \
  [--old-supp <run_tmp>/baseline_supp/<name>] [--supp <supp_path>] [--refs <refs_path>]
# 4. Supplement non-deletion check (run for each modified Supplement)
python3 <scidedense_dir>/scripts/audit_numbers.py --show-all \
  --old <run_tmp>/baseline_supp/<name> --new <supp_path>
```
- **Lock rule (Check 2):** Non-zero exit is allowed only for logged Pass-5
  source-data fixes. *(If Pass 4 restores over-trimmed baseline numbers, sync
  those hunks into `pass1_draft.md` before re-running Check 2.)*
- **Integrity boundary (Check 3):** Hard `BLOCKER`s (exit `1`) cover strictly
  mechanical regressions (dropped/unresolved citations, dropped/missing Fig/Supp
  targets, newly unbalanced Markdown/math delimiters in draft or `--supp`, newly
  malformed Markdown tables in `--supp`). Advisory `WARNING`s (acronyms,
  citation or display-item first-appearance order, mixed spelling, AI tells, em
  dashes, `>60w` sentences) go to Layer B.
- **Supplement non-deletion (Check 4):** Confirm `0` unintended `unaccounted`
  drops from pre-existing Supplement text (new archived entries in
  `added_or_mutated` are expected).

#### Layer B — Fresh-Context Adversarial Diff Review
Skip Layer B if `baseline -> final` has an empty diff (fixed point). Otherwise
invoke a **fresh read-only `research` subagent** (fallback: inline paragraph diff
audit if subagents are unavailable):
- Generate the word diff yourself (`git diff --no-index -U0 --word-diff=plain "<run_tmp>/baseline_draft.md" "<draft_path>" || true`, plus each modified Supplement using `/dev/null` for new files).
- Paste the diff + verbatim Layer A outputs (`WARNING`s, `unaccounted`,
  `added_or_mutated`, `partial_count_drops`, preexisting `archived_in_supp` and
  `archived_in_supp_rounded` snippets) **plus the approved Focus Plan (in `focus`
  mode)** inline if `<= 40 KB` (else split by section). Pass workspace paths to
  draft, Supplement, refs, and provenance files to cross-check Notes, Legends,
  and Tables.

Audit every changed paragraph on 7 points:
1. **Claim strength:** No silent strengthening, weakening, or dropped scope/caveats.
2. **Number & sign binding:** Values, CIs, arithmetic complements, thresholds, signs (no double negatives), units, and bare *P*-values stay bound to exact cohorts/estimands/comparators after splits or merges.
3. **Controls & qualifiers:** Negative controls, `NS` flags, exclusions, limitations, and protocol tags on core claims remain intact *(in `focus` mode, relocating refuted alternative explanations, ruled-out confounders, or obsolete dead-end attempts to the Supplement per the approved section plan is intended—do not confuse with burying main-claim limitations)*.
4. **Relocation accuracy:** Archived values match baseline with zero Supplement contradictions; exact Note/Table pointers (no duplicate identical Note pointers per paragraph and no spurious pointers); in `focus` mode, edits match the approved section plan, every cited Main Figure panel retains a coherent narrative anchor in Main Text, cross-section swaps preserve acronym first-definition order (flagging any citation or Figure/Note order shifts), and Supplement-promoted numbers (`[in supp]` / `[from old supp]` / `(higher: ...)` in `added_or_mutated`) match the Supplement.
5. **Terminology & Layer A warnings:** Adjudicate flagged acronyms, citation order, mixed spelling, AI tells, partial drops, and rounding matches (watch for cross-section collisions); no domain term distortion.
6. **Cross-pass regressions:** No re-introduced em dashes, AI staging, parenthetical-count inflation, awkward seams, or `>60w` body sentences.
7. **Anti-churn:** No over-trimming of headline/primary statistics (Rule-1); no gratuitous lateral rewrites or localized style drift (`vs` -> `versus` only on edited lines). *(In `focus` mode, relocating supporting/sensitivity analysis numbers per the approved section plan while keeping a crisp qualitative takeaway, null/caveat status, and exact pointer in Main Text is intended—not over-trimming.)*

Require a `PASS`/`FAIL` verdict tagging each finding **`BLOCKER`** (factual,
numeric, sign, entity, claim-strength, citation/ref, or dropped-control error),
**`MAJOR`** (real lost acronym, mixed spelling, term distortion, over-trimming,
churn to revert, or skill regression), or **`MINOR`**.

#### Fix, Revert & Re-Verify (Max 2 Iterations)
Before applying Pass 4 patches, confirm the draft has not changed externally
since Layer A ran (e.g. via `shasum -a 256` / `sha256sum`); if it changed, stop and report rather
than patching a stale diff. Fix every `BLOCKER`/`MAJOR` (revert over-trimmed/churned
hunks to baseline), re-run Layer A, and re-check patched hunks in Layer B (max
**2 iterations**; surface remaining ambiguities concisely), then run
`rm -rf <run_tmp>`.

## Final Report Format

One table comparing **Baseline -> After Pass 1 -> Final**: chosen mode (`Standard`
vs. `Focus`) and Pre-Flight scopes, body/full words, body parentheticals
(content/total & per-sentence), inline numbers/sentence & crowded sections (`> 4.5`),
max sentence (`>60w`), unique numeric tokens, Layer A/B verdicts (fixes, reverts,
Pass-5 fixes), any advisory figure-regeneration items from the Focus Plan, and
any downstream sync notes for companion bundle files (`COVER_LETTER.md`, `FIGURE_SPEC.md`).
