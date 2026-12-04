---
name: scidedense
description: >-
  Losslessly de-densifies data-heavy scientific manuscripts (especially Results
  sections) to top-journal readability (Nature / Science / Cell cadence) without
  losing any claim, control, mechanism, or statistic. Relocates secondary
  parenthetical numbers, replicate breakdowns, and auxiliary metrics into a
  structured Supplementary Note and verifies 100% numeric conservation via a
  programmatic token diff. Use as a complement to /sciwrite and /humanizer when
  a draft is clean at the sentence level but still reads like a wall of
  parenthetical statistics or exceeds journal word budgets.
---

# Lossless Scientific De-Densification

## Purpose

Redistribute statistical density across Main Text, Supplementary Notes/Tables,
Methods, and Figure Legends so a data-heavy manuscript reads at *Nature* /
*Science* / *Cell* cadence while guaranteeing **zero loss of scientific claims,
Reviewer #2 controls, or numbers**.

Use this skill alongside `/sciwrite` (sentence mechanics, active verbs,
terminology consistency) and `/humanizer` (AI cadence, dashes, staging). Neither
of those skills moves statistics out of paragraphs; `scidedense` handles that
editorial information-architecture pass and verifies conservation
programmatically.

## Hard Invariants

1. **Zero dropped claims, controls, or caveats.** Every finding, negative
   control, non-significance flag (`NS`), limitation/sensitivity caveat (e.g.
   subgroup undershoot, sweep range, cohort overlap), selection-bias baseline,
   and protocol provenance tag (`fold-0`, `continuous` vs `stratified`) remains
   stated in Main Text, even when secondary replicate statistics relocate to
   the Supplement.
2. **100% numeric conservation and exact binding.** Every non-redundant number
   lifted from Main Text must already live in a cited Supplementary Table /
   Note / Methods section or be written into the matching Supplementary Note,
   verified by [scripts/audit_numbers.py](./scripts/audit_numbers.py). Never
   compress two distinct thresholds (`±25%` vs `±10%`), distinct estimators, or
   distinct tests under one shared modifier or trailing `(*P* = ...)` / `[CI]`,
   and never replace a concrete contrast with vague glue (`performed similarly`,
   `inverted both`, `remained NS` without naming the comparator).
3. **Preserve voice, spelling, acronyms, en dashes, and citations.** Do not
   re-introduce em-dashes, AI staging phrases (`Strikingly`, `not X but Y`,
   one-line closers, mechanical triads), passive clutter, or >60-word body
   sentences. Preserve scientific en dashes (`–`) in numeric ranges and
   compound modifiers (`1–150 bp`, `cis–trans`) and keep UK/US spelling variety
   intact. When relocating a parenthetical that introduces an acronym's
   **first expansion** (e.g. `(95% confidence interval [CI])`), move that
   expansion onto the first remaining occurrence of the acronym in Main Text.
   When relocating a clause carrying a **numbered inline citation**, keep the
   citation attached to the remaining Main Text sentence so `[1..N]`
   first-appearance order stays unbroken.
4. **Idempotency (zero over-trimming on repeated runs).** De-densification is
   driven by **absolute density triggers**, never a mandatory percentage cut.
   Never relocate a Rule-1 Keep statistic (primary effect size, primary
   *P*-value/CI, anchor denominator, direct contrast pair, or null/falsification
   count) just to shorten text further. If a paragraph—or the entire draft—has
   no Rule-2 bloat and meets the absolute density targets below, **leave it
   untouched**; returning zero edits on an already-lean manuscript is a success.

## Triage Rules: Keep vs. Relocate vs. Drop

Evaluate each parenthetical block and numeric expression in Main Text in order:

### 1. KEEP in Main Text
- **Primary effect size + primary *P*-value (or 95% CI)** for each headline
  claim.
- **Anchor denominators** establishing scale once per section (total samples,
  clusters, studies, or cohorts).
- **Direct contrast pairs** showing direction and magnitude (e.g. `64.2% versus
  41.8%`, `18 of 20 versus 5 of 20`).
- **Falsification, caveats, and null bounds** qualifying a claim (e.g. `0 of
  12`, `0 / 15 controls`, `*P* = 0.41 NS`, borderline 95% CI when no *P*-value
  is shown, unconditional selection-bias baselines, cohort-overlap counts, and
  protocol tags such as `fold-0` or `continuous` vs `stratified`).
- **One explicit pointer** per de-densified paragraph to the exact Supplementary
  Note or Table holding its relocated numbers.

### 2. RELOCATE to Supplementary Note (or Table / Methods)
- **Parallel replicate datasets** once the primary dataset is quantified: keep
  the replication statement in Main Text ("replicating across Cohort B and
  Cohort C"), move the replicate point estimates and *P*-values.
- **Secondary metrics for the same test**: keep headline *R*² and primary
  *P*-value in Main Text; relocate worst jackknife *P*, auxiliary sub-metric
  slopes, or alternate-threshold splits.
- **Sub-group sample sizes (`n = ...`)** when the parent denominator is already
  stated and the sub-count is not needed to judge statistical power.
- **Intermediate pipeline/QC thresholds** (e.g. probability cutoffs, identity
  bin widths, minimum-sample filters) -> Methods or Supplementary Note.
- **Stacked *P*-values inside one sentence**: keep 1–2 primary *P*-values per
  sentence (preferring omnibus/interaction *P*); relocate per-subgroup
  *P*-values.

### 3. DROP ONLY IF Purely Redundant
- **Arithmetic duplicates** implied by adjacent figures in the same clause
  (e.g. `16 of 20 (80.0%)` -> `16 of 20`; `4 of 5 (80%)` -> `4 of 5`;
  `15–20% versus 85–90% (+70 points)` -> drop the redundant difference).
- **Same-file duplicates** already stated in the immediately preceding sentence,
  a cited figure legend, or Methods in the same document.

## Absolute Density Triggers & Stopping Rules (Main Text Results)

Only edit a paragraph when it hits at least one concrete trigger below (or when
the manuscript exceeds an explicit journal word budget):
- **Parenthetical pile-up:** a sentence has **≥ 4 parenthetical blocks**
  (automated Pre-Flight dense-trigger threshold) or **≥ 3 stacked statistical
  parentheticals** / nested `[...]` inside `(...)` beyond a first acronym/CI
  definition, or a section averages **> 1.85 parentheticals per sentence**.
- **Stacked *P*-values:** a sentence carries **≥ 3 *P*-values** or parallel
  replicate statistics that belong in the Supplement.
- **Overlong stat-heavy sentences:** a body sentence exceeds **60 words** due to
  embedded secondary numbers, cutoffs, or sub-counts.
- **One-breath check:** reading a sentence aloud forces two pauses to parse
  nested parentheticals.

**Stopping rule (fixed point):** Once a paragraph has ≤ 2 parentheticals and
≤ 2 *P*-values per sentence, 0 sentences > 60 words, and only Rule-1 Keep
numbers remaining, **stop—do not trim it further on repeat passes**. (On a first
pass of an overcrowded draft, these triggers typically cut ~12–18% of words and
~15–25% of numeric tokens; on a second pass of an already-clean draft, they
should trigger ~0% edits.)

## Procedure

1. **Discover companions & snapshot the baseline.** If the user only names the
   main draft (e.g. `draft.md`), automatically scan `<draft_dir>` (and any
   `supplement*` / `si` subfolder) for sibling supplementary files
   (`SUPPLEMENTARY*.md`, `SI*.md`, `supplement*.md`, `extended_data*.md`). If
   the workspace is not clean in git, record or copy the pre-edit text before
   editing so Step 4 has an exact baseline.
2. **De-densify section by section via surgical edits.** Work through Results
   (and Abstract / Discussion only if parenthetically bloated) one subsection at
   a time using the Triage Rules. Skip inline figure legends, `:::figure` blocks,
   tables, and Methods unless explicitly requested. Apply targeted
   paragraph-level edits (`edit_file`) **only** to paragraphs that hit an
   absolute density trigger—never overwrite the entire manuscript in a single
   `write_file` call, which causes accidental drops in untouched clauses and
   churn on clean sentences. Note that expanding ultra-telegraphic slash
   shorthand into readable prose can temporarily raise whitespace word count on
   budget-tight drafts; keep at most **one** Supplement pointer per
   de-densified paragraph and monitor journal whitespace word caps as you go.
   Keep a running list of every lifted sub-number grouped by subsection and
   source experiment/table ID.
3. **Archive relocated statistics without breaking sequential Note order.**
   - **Existing section-mapped Supplement (`Supplementary Notes 1..N`):** First
     check which lifted tokens are **already present** in existing Notes/Tables
     (often the majority already exist!). Append **only genuinely missing**
     statistics into the **matching existing Supplementary Note** for that
     subsection rather than creating an out-of-order catch-all `Supplementary
     Note N+1` cited in Results §1 (which violates *Nature*-family sequential
     Note ordering).
   - **New or flat Supplement:** If no section-mapped Notes exist yet, create
     one structured `Supplementary Note` (matching Main Text section order) and
     update any `## Contents` TOC. Never renumber existing Supplementary Notes
     or Tables, and never use meta-editing headings (`"during editorial
     de-densification"`).
   - **Formatting & exact pointers:** Never put Markdown `*italics*` inside
     backticks (`` `*P* = 0.68` `` renders literal asterisks; write `*P* = 0.68`
     or `` `P = 0.68` ``). Ensure every de-densified Main Text paragraph cites
     the **exact** Supplementary Note or Table holding its relocated values
     (and never add a Note pointer to a paragraph from which zero numbers were
     relocated).
4. **Run the programmatic conservation audit (mandatory):**
   Run this skill's bundled [scripts/audit_numbers.py](./scripts/audit_numbers.py):
   ```bash
   python3 <scidedense_dir>/scripts/audit_numbers.py \
     --show-all \
     --old git:HEAD:path/to/draft.md \
     --new path/to/draft.md \
     --old-supp git:HEAD:path/to/SUPPLEMENTARY.md \
     --supp path/to/SUPPLEMENTARY.md
   ```
   (Pass file paths instead of `git:<rev>:<path>` when not diffing against git,
   omit `--old-supp` if creating a new Supplement, and repeat `--supp` if
   statistics span several files.)
5. **Close all unaccounted gaps and check for mutations or partial drops.**
   Inspect every token under `unaccounted`, `added_or_mutated`, AND
   `partial_count_drops` (which catches silent drops of repeated numerals whose
   bare digits still appear elsewhere in Main Text):
   - Higher-precision matches already in the Supplement (e.g. `−0.0089` in Main
     Text vs `−0.00891` in a Supplementary Table) are reported separately under
     `Archived in supp (higher)` and do not require duplication.
   - If a token under `unaccounted` (or an unexplained drop under
     `partial_count_drops`) is a real statistic, restore it to Main Text or
     archive it in the Supplementary Note.
   - Only leave a token out of the Supplement if it is verifiably a pure
     arithmetic duplicate (e.g. `80.0%` for `16/20`) or rounding equivalence
     (e.g. `100.0%` -> `100%`).
   - Confirm `added_or_mutated` contains `0` accidental typos, sign flips, or
     unit swaps (`%` <-> `×`).
   Re-run `audit_numbers.py` until zero substantive numbers are unaccounted for
   or mutated.
6. **Report the audit.** Present a concise summary with:
   - Main text word count before -> after (and per-section breakdown if useful)
   - Parenthetical block count and numeric token count before -> after
   - Max body sentence length and count of >60-word sentences
   - Conservation verdict: count relocated to Supplement, count classified as
     pure arithmetic duplicates, and confirmation of `0` unintended data losses.
