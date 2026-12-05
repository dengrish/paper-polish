---
name: scidedense
description: >-
  Losslessly de-densifies and rebalances data-heavy scientific manuscripts
  (especially Results sections) to top-journal readability (Nature / Science /
  Cell cadence) without losing any claim, control, mechanism, or statistic.
  Supports sentence-level standard mode (relocating secondary parentheticals and
  replicate splits) and story-first focus mode (anchoring each Results
  subsection on 1–2 core quantified results via a per-section plan covering
  demotions to the Supplement, promotions/restorations from the Supplement when
  results strengthen or a section grows thin, cross-section swaps, and figure
  impact), verifying 100% numeric conservation via a programmatic token diff.
---

# Lossless Scientific De-Densification

## Purpose

Redistribute statistical density across Main Text, Supplementary Notes/Tables,
Methods, and Figure Legends for *Nature* / *Science* / *Cell* cadence with
**zero loss of scientific claims, controls, or numbers**.

## Modes: Standard vs. Focus (Story-First Section Refocusing)

When invoked standalone, **always measure density first** (via `../paper-polish/scripts/check_integrity.py --preflight` when available, or a quick section count), **show the user the density metrics and your mode recommendation, and prompt them to choose** before editing prose (skip the prompt only if they already explicitly specified `standard` or `focus` upfront):

- **Standard mode (recommended when `≤ 4.5` numbers/sentence and no crowded subsections):** Sentence-level de-densification. Relocates Rule-2 secondary parentheticals, parallel replicates, and auxiliary sub-counts from triggered paragraphs while keeping Rule-1 numbers for every existing claim. Safe and idempotent on repeat passes.
- **Focus mode (recommended when `> 4.5` numbers/sentence or crowded Results subsections are flagged, or when requested):** Story-first section refocusing with a **mandatory per-section plan before editing**:
  1. **Present a per-section Focus Plan & wait for approval:** Before making any
     edits (skip the pause only if the user already gave a section plan or
     explicitly requested autonomous execution), read `Abstract`, `Discussion`,
     all `Results` subsections, companion Supplement(s), and **Figure Legends /
     `FIGURE_SPEC.md`** and lay out a concise plan for **each Results
     subsection** (marking balanced subsections as *"already balanced — leave
     untouched"* unless a promotion, thin-section restoration, or cross-section
     swap improves them):
     - **Keep quantified (Core Headline Results — two-tier multi-panel rule):**
       in standard subsections (`1–3` Main panels), anchor on **1–2 core
       headline findings** (full Rule-1 numbers) and their linked Main Figure
       panels. In multi-panel subsections (`≥4` Main panels, e.g. 5–6 panel
       *Nature* figures), choose explicitly between **(a)** proposing secondary
       panels for Extended Data in the advisory figure list (keeping crisp
       qualitative walkthroughs until figures regenerate) or **(b)** keeping **1
       core headline contrast per retained Main panel** while relocating all
       sensitivity checks, ablations, subgroup splits, and refuted alternatives
       to the Supplement.
     - **Propose moving to Supplement (what + target Note/Table + why):** each
       supporting, sensitivity, or ablation analysis—plus **refuted alternative
       explanations, ruled-out confounders, and failed/dead-end exploratory
       attempts** accumulated over revision rounds—proposed to move, *why* it is
       secondary to the subsection's story, and the **1-sentence (or brief
       clause) qualitative takeaway** (direction, null/`NS` status, scope/caveat,
       exact Supplement pointer) that stays in Main Text (purely obsolete
       exploratory dead ends may be archived wholly in the Supplement when
       explicitly approved in the plan, preserving 100% numeric conservation;
       **hard gate:** during the prose pass, **never delete the sole or
       first-appearance Main-Text citation to a reference or display item**—keep
       a minimal 1-clause anchor carrying it and log the orphaned ref/table for a
       separate post-prose renumbering/cleanup pass so Check 3 and sequential
       citation verifiers never break). **Do not bury core falsifications, primary negative
       controls, or boundary conditions limiting the paper's own main claim**—keep
       those clearly stated in Main Text.
     - **Propose promoting / restoring from Supplement (if any + why):** flag
       any Supplement result that should move (back) into Main Text—either
       because **(a) a Results subsection became too thin** (`< 1–2` quantified
       core results after a main finding was refuted, weakened, removed, or
       over-trimmed) or **(b) a Supplementary finding grew stronger/decisive**
       (e.g. after additional analyses, external replication, or orthogonal
       validation). **Default to copy-promoting** (keeping full provenance
       intact in Supplement Tables/Notes); sanitize promoted text against any
       Main-Text style locks (e.g. no backticks or internal model codes).
       Promoted values appear in `added_or_mutated` tagged `[in supp]`, `[from
       old supp]`, or `(higher: ...)` and must match their printed `supp:`
       context snippets. Plan all matching **Abstract / Discussion** numeric
       rebalancing inside Pass 1 (before snapshotting `pass1_draft.md`), and
       flag any downstream sync notes for companion `COVER_LETTER.md` /
       `FIGURE_SPEC.md` without editing them silently.
     - **Propose moving or swapping across Results subsections (if warranted +
       why):** flag when a result fits another subsection's narrative or Main
       Figure better, or when swapping a secondary analysis in a crowded
       subsection with a stronger result in another subsection gives both a
       cleaner core-result arc. **Hard gate:** never execute a cross-section
       swap during the prose pass if it reorders sequential citations, Figures,
       Tables, or Supplementary Notes enforced by venue rules or local
       verifiers—log it as an advisory post-prose restructuring item unless the
       user explicitly approves a coordinated renumbering pass.
     - **Figure & display-item impact:** apply **Main-Figure gravity**—any
       analysis occupying a dedicated Main Figure panel (`Fig. Xc`) defaults to
       staying anchored in Main Text (either as a Core Headline Result or with a
       crisp qualitative panel walkthrough pointing to `Fig. Xc` and the matching
       Supplementary Note). If a Main Figure panel only illustrates a secondary
       sensitivity/ablation, or if a cross-section swap shifts sequential Figure
       or Supplementary Note order, log it as an **advisory action item for a
       separate figure-regeneration step** (with rationale)—do not edit figure
       files, panel numbering, or legends during the prose pass, so text never
       desyncs from `.pdf`/`.png` figures. For promoted findings, note the
       supporting Supplementary/Extended Data Figure or Table (and whether a
       panel is a candidate to promote into a Main Figure). Keep every existing
       `Figure` (including every baseline-cited panel letter `a`, `b`, `c`
       defined in untouched Main/Extended Data Legends—panels cited only at
       whole-figure level or anchored in Methods at baseline need only retain
       their baseline-level anchor), `Table`, `Supplementary Table`, and
       `Supplementary Fig.` citation in Main Text until figures are regenerated (journals require all
       display items to be cited in Main Text, and Pass 4 blocks dropped refs),
       and preserve sequential first-appearance order for citations and display
       items whenever local verifiers or venue rules enforce it.
  2. **Same lossless & verifier guarantees:** Every relocated supporting
     analysis preserves its qualitative control/caveat in Main Text and must
     pass `audit_numbers.py --strict-conservation` (`0` unaccounted numbers). If
     a local verifier pins relocated secondary numbers to the main draft, flag
     it in the plan, snapshot `verify_*.py`, and (with user confirmation)
     re-bind only those secondary anchors **after** Pass 4 Layer B approves the
     prose diff—never weakening word caps, forbidden-token lists, or order locks.

## Hard Invariants

1. **Zero dropped claims, controls, or caveats.** Every finding, negative
   control, `NS` flag, sensitivity caveat, baseline, and protocol qualifier
   stays in Main Text even when secondary statistics relocate *(purely obsolete
   exploratory dead ends may be archived wholly in the Supplement only when
   explicitly approved in a Focus Plan, with 100% numeric conservation)*.
2. **100% numeric conservation and exact binding.** Every non-redundant number
   lifted from Main Text must live in a cited Supplementary Table/Note or
   Methods section, verified by [scripts/audit_numbers.py](./scripts/audit_numbers.py).
   Never collapse distinct thresholds, estimators, or tests under one shared
   modifier or `(*P* = ...)` / `[CI]`, and never replace a concrete contrast
   with vague filler that drops the comparator. Relocate Rule-2 stats or split
   sentences cleanly—never cosmetically unwrap Rule-1 parentheticals into inline
   prose or invent ranking/glue adjectives (`led by`, `approaching`) just to
   lower paren counts.
3. **Preserve voice, acronyms, en dashes, spelling, and citations.** Do not add
   em dashes, AI staging, passive clutter, or `>60w` sentences; keep en dashes
   (`–`) and existing UK/US spelling. If a relocated, promoted, or swapped
   paragraph shifts an acronym's **first expansion**, move that expansion to its
   new earliest Main-Text occurrence (if relocation removes the sole Main-Text
   occurrence of an acronym still used bare in untouched `Methods` or `Figure
   Legends`, either retain its expansion in the Main-Text qualitative summary
   when Legends use it or surgically move its first expansion to its earliest
   `Methods` occurrence while respecting any `Methods` word cap), and do not
   strip shorthand/backticked symbols still referenced in Figure Legends. Keep
   inline citations attached and flag any citation-order shift introduced by
   cross-section swaps.
4. **Idempotency.** Edit only on absolute density triggers (or an approved Focus
   Plan in `focus` mode)—never a percentage cut quota. Never relocate Rule-1
   Keep numbers (all claims in standard mode; the 1–2 Core Headline Results per
   subsection in `focus` mode) just to shorten further; zero edits on a lean
   draft is success.

## Triage Rules: Keep vs. Relocate vs. Drop

Evaluate each parenthetical and numeric expression in Main Text in order:

### 1. KEEP in Main Text
*(Applies to every claim in **Standard mode**, and to each subsection's **1–2 Core Headline Results** in **Focus mode**; supporting/sensitivity analyses in Focus mode follow Rule 2 below while keeping their qualitative takeaway, null/caveat status, and existing display-item pointers in Main Text.)*
- **Primary effect size + primary *P*-value (or 95% CI)** per headline claim.
- **Anchor denominators** establishing scale once per section (samples, cohorts).
- **Direct contrast pairs** showing direction and magnitude (`64.2% vs. 41.8%`,
  `18 of 20 vs. 5 of 20`).
- **Falsification, caveats, and null bounds on core claims/controls** (`0 of 12`,
  `*P* = 0.41 NS`, borderline *P*-values in `0.05–0.10`, primary-threshold null
  *P*-values, sub-chance failure ranges, per-unit caveats such as per-sample
  medians, headline range endpoints, borderline 95% CI without *P*, selection
  baselines, scope/protocol qualifiers).
- **One explicit pointer** per de-densified paragraph to the exact Supplementary
  Note or Table holding its relocated values.

### 2. RELOCATE to Supplementary Note (or Table / Methods)
- **Parallel replicate datasets** once the primary dataset is quantified: keep
  the replication statement in Main Text; relocate replicate estimates and *P*-values.
- **Secondary metrics for the same test:** keep headline effect size and primary
  *P*; relocate sensitivity *P*-values, auxiliary sub-metrics, or alternate splits.
- **Sub-group sample sizes (`n = ...`)** when the parent denominator is stated
  and the sub-count is unneeded to judge statistical power.
- **Intermediate pipeline/QC cutoffs** -> Methods or Supplementary Note.
- **Stacked *P*-values in one sentence:** keep 1–2 primary *P*-values (preferring
  omnibus/interaction *P*); relocate per-subgroup *P*-values.

### 3. DROP ONLY IF Purely Redundant
- **Arithmetic duplicates** implied by adjacent figures in the same clause
  (`16 of 20 (80.0%)` -> `16 of 20`; redundant differences)—drop from Main Text
  only when the dropped token already appears in (or is archived into) the
  Supplement or elsewhere in the same file, so `--strict-conservation` still
  exits `0`.
- **Same-file duplicates** already stated in the previous sentence, a cited
  legend, or Methods in the same file.

## Absolute Density Triggers & Stopping Rule

Edit a paragraph only when it hits a trigger below (or exceeds a journal word cap):
- **Parenthetical pile-up:** `≥ 4` content parentheticals in one sentence
  (Pre-Flight threshold, excluding standalone acronym definitions and pure
  Fig/Table/Note pointers), `≥ 3` stacked statistical parentheticals / nested
  `[...]` inspected during `FULL` mode beyond a first acronym/CI definition, or
  `> 1.50` content parentheticals/sentence in a section.
- **Stacked *P*-values:** `≥ 3` *P*-values or parallel replicate stats in one sentence.
- **Overlong stat-heavy sentence:** `> 60` words due to embedded secondary
  numbers/cutoffs, or forcing two pauses when read aloud.
- **Section numeric overload (advisory trigger for `focus` mode):** body prose
  or any non-Abstract body section (`≥ 5` sentences) averages **`> 4.5` inline
  numbers per sentence** even when individual sentences stay `≤ 60w` and `≤ 2` *P*-values.

**Stopping rule:** In standard mode, stop once a paragraph has `≤ 2` content
parentheticals and `≤ 2` *P*-values per sentence, `0` sentences `> 60w`, and
only Rule-1 Keep numbers left. In `focus` mode, stop once each Results
subsection anchors on its approved Core Headline Results (`~2.5–4.0`
numbers/sentence for 1–3 panel subsections, or ~1–2 core numbers per retained
Main panel in 4–6 panel subsections; `≤ 1.0` content paren/sentence) with
supporting analyses summarized in crisp qualitative sentences pointing to the Supplement.

## Procedure

1. **Discover companions, run Pre-Flight & confirm mode (plus Focus Plan).** Scan
   `<draft_dir>` (and any `supplement*` / `si` subfolder) for `SUPPLEMENTARY*.md`,
   `SI*.md`, `supplement*.md`, `extended_data*.md` (plus `FIGURE_SPEC.md` or
   figure legends). Run density triage, present the metrics + recommendation
   (`Standard` vs. `Focus`), and wait for the user's choice (unless already
   specified upfront). If **`Focus` mode** is chosen, inspect `Abstract`,
   `Discussion`, all `Results` subsections, Supplement(s), and Figure Legends,
   present the **per-section Focus Plan** (what stays, what moves to Supplement,
   what promotes/restores from Supplement, Abstract/Discussion rebalancing, any
   cross-section swaps with rationale, and figure/Note/citation impact), and
   wait for approval before editing. Save a `/tmp` baseline snapshot once edits
   are approved.
2. **De-densify via surgical `edit_file` edits.** Work section by section through
   Results (and Abstract/Discussion if bloated or included in the approved Focus
   Plan), leaving figure legends and `:::figure` divs untouched (log
   panel/figure moves as advisory items for a separate figure-regeneration step)
   and skipping tables/Methods unless explicitly asked. In Standard mode, edit
   only triggered paragraphs; in Focus mode, execute the approved per-section
   plan—never full-file `write_file`. Keep at most one Supplement pointer per
   de-densified paragraph and track lifted values by subsection.
3. **Two-phase archival preserving sequential Note order.**
   - *Dry-check first (avoids scanning 100+ KB Supplements manually):* run
     `audit_numbers.py --show-all` against the untouched Supplement(s) to list
     exact `unaccounted` tokens and `partial_count_drops` missing from existing
     Tables/Notes.
   - *Section-mapped Supplement (`Supplementary Notes 1..N`):* append missing
     values—plus concise narrative context when relocating a whole supporting
     analysis or refuted alternative in Focus mode—into the **matching existing
     Note** (never cite an out-of-order Note `N+1` in §1).
   - *New/flat Supplement:* Create one structured `Supplementary Note` in Main
     Text order and update any TOC. Never renumber existing Notes/Tables or use
     meta-editing headings (`"during de-densification"`).
   - Cite the exact Note/Table holding each paragraph's relocated values (and add
     no pointer when nothing relocated).
4. **Run the numeric conservation audit (mandatory):**
   ```bash
   # Use a unique temp folder (`SD_TMP=$(mktemp -d /tmp/scidedense.XXXXXX)`) for baseline snapshots
   python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-conservation \
     --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" \
     --old-supp "<run_tmp>/baseline_supp/01_<basename>" --supp "<supp_path>"
   ```
   *(Or use `git:HEAD:...` only on a clean git tree; pass `--old-supp /dev/null`
   for a brand-new Supplement in both `audit_numbers.py` and `check_integrity.py`;
   repeat `--supp` / `--old-supp` for multiple files.)*
5. **Close gaps and check mutations.** Inspect `unaccounted`, `added_or_mutated`,
   and `partial_count_drops`. Higher-precision Supplement matches (`−0.0089` vs
   `−0.00891`) appear under `Archived in supp (higher)` and need no copy, and
   format equivalents (`100.0%` -> `100%`) match automatically. Restore or
   archive every remaining `unaccounted` token—including dropped arithmetic
   duplicates not yet present in the Supplement—so `--strict-conservation`
   exits `0`, confirm `0` typos/sign/unit flips in `added_or_mutated` (in
   `focus` mode, entries tagged `[in supp]`, `[from old supp]`, or `(higher:
   ...)` are valid only when intentionally promoted from the Supplement), and
   re-run until clean.
6. **Report:** Chosen mode (`Standard` vs. `Focus`), main-text words,
   parentheticals, inline numbers/sentence & crowded subsections (`> 4.5`),
   unique numeric tokens, max sentence length (`>60w` count) before -> after,
   and conservation verdict (relocated, promoted/restored or swapped across
   sections if any, arithmetic duplicates, `0` unintended losses).
