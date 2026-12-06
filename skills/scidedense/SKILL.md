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

When invoked standalone, measure density first (via
`"<scidedense_dir>/../paper-polish/scripts/check_integrity.py" --preflight --show-all --new "<draft_path>" [--supp "<supp_path>" ...] [--refs "<refs_path>"]` when available, or a
section count), show the metrics + recommendation, and prompt the user to choose
before editing (skip only if they named `standard` or `focus` upfront):

- **Standard mode (`≤ 4.5` numbers/sentence, no crowded subsections):** Sentence-level de-densification. Relocates Rule-2 secondary parentheticals, parallel replicates, and auxiliary sub-counts from triggered paragraphs while keeping Rule-1 numbers for every claim.
- **Focus mode (`> 4.5` numbers/sentence, crowded Results subsections, or on request):** Story-first subsection rebalancing requiring a **per-section Focus Plan approved before editing** (skip the pause only if the user already gave a plan or requested autonomous execution). Read `Abstract`, `Discussion`, all `Results` subsections, Supplement(s), and Figure Legends / `FIGURE_SPEC.md`, marking balanced subsections *"leave untouched"* and specifying for every edited subsection:
  - **Core Headline Results (two-tier multi-panel rule):** In `1–3` panel subsections, keep **1–2 core findings** quantified (full Rule-1 numbers). In `≥4`-panel subsections, choose explicitly between **(a)** logging secondary panels for Extended Data (keeping crisp qualitative walkthroughs until figures regenerate) or **(b)** keeping **1 core contrast per retained Main panel** while relocating all sensitivity checks, ablations, subgroup splits, and refuted alternatives.
  - **Move to Supplement (what + target Note/Table + why):** Supporting/sensitivity/ablation analyses, refuted alternative explanations, ruled-out confounders, and failed exploratory dead ends. Keep a **1-sentence (or brief clause) qualitative takeaway** (direction, null/`NS` status, scope/caveat, exact Supplement pointer) in Main Text; purely obsolete exploratory dead ends may be archived wholly in the Supplement only when explicitly approved. **Hard gates:** never bury core falsifications, primary negative controls, or main-claim boundary conditions; never delete the **sole or first-appearance Main-Text citation** to a reference or display item during the prose pass (keep a 1-clause anchor and log orphaned items for a separate renumbering pass).
  - **Promote / restore from Supplement (if any + why):** Flag Supplement results that strengthen a thin subsection (`< 1–2` core results) or became decisive after new validation. **Default to copy-promoting** (keeping Supplement provenance intact), sanitize promoted text to Main-Text style locks (e.g. no backticks or internal codes), plan matching `Abstract`/`Discussion` numeric rebalancing inside Pass 1, and log downstream sync notes for `COVER_LETTER.md` / `FIGURE_SPEC.md` without editing them silently.
  - **Cross-section moves/swaps (if warranted + why):** Propose moving or swapping results to improve subsection arc. **Hard gate:** never execute a swap during the prose pass if it breaks enforced sequential order of citations, Figures, Tables, or Notes—log it as an advisory post-prose restructuring item unless coordinated renumbering is approved.
  - **Figure & display-item impact:** Apply **Main-Figure gravity** (dedicated Main Figure panels stay anchored in Main Text as core results or crisp qualitative walkthroughs). Never edit figure files, panel numbering, or legends during the prose pass—log candidate figure/panel moves or promotions as advisory items for figure regeneration. Keep every existing `Figure` (including every baseline-cited panel letter `a`, `b`, `c` defined in untouched Main/Extended Data Legends; panels cited only at whole-figure level or in Methods at baseline need only keep their baseline anchor), `Table`, `Extended Data Fig.`, `Supplementary Table`, `Supplementary Fig.`, and `Supplementary Note` citation plus sequential order intact.
  - **Local verifier anchors:** If a local `verify_*.py` pins relocated secondary numbers to Main Text, flag it in the plan, snapshot `verify_*.py`, and re-bind only those secondary anchors **after** verifying the prose diff (or after Pass 4 Layer B under `paper-polish`; never weaken word caps, forbidden tokens, or order locks).

## Hard Invariants

1. **Zero dropped claims, controls, or caveats.** Every finding, negative control, `NS` flag, sensitivity caveat, baseline, and protocol qualifier stays in Main Text (except explicitly approved Focus-Plan archiving of obsolete exploratory dead ends).
2. **100% numeric conservation & exact binding.** Every non-redundant lifted number must live in a cited Supplementary Table/Note or Methods section, verified by [scripts/audit_numbers.py](./scripts/audit_numbers.py). Never collapse distinct thresholds/tests under one shared modifier or `*P*`/`[CI]`, drop comparators into vague filler, cosmetically unwrap Rule-1 parentheticals, or invent ranking/glue adjectives (`led by`, `approaching`) just to lower paren counts.
3. **Preserve voice, acronyms, dashes, spelling, and citations.** Add zero em dashes, AI staging, passive clutter, or `>60w` sentences; keep en dashes (`–`), existing UK/US spelling, inline citations attached, and shorthand/backticked symbols still used in Legends. If an edit shifts an acronym's **first expansion**, move it to the new earliest Main-Text occurrence; if it removes the sole Main-Text occurrence of an acronym still used bare in untouched `Methods` or `Figure Legends`, either keep the expansion in the Main-Text qualitative summary (when Legends use it) or surgically move it to its earliest `Methods` occurrence (respecting any `Methods` word cap).
4. **Idempotency.** Edit only on absolute density triggers (or an approved Focus Plan)—never a trim quota or Rule-1 cut; zero edits on a lean draft is success.

## Triage Rules: Keep vs. Relocate vs. Drop

1. **KEEP in Main Text** *(every claim in Standard mode; the 1–2 Core Headline Results per subsection in Focus mode—supporting analyses follow Rule 2 while retaining qualitative takeaways and display-item pointers)*:
   - Primary effect size + primary *P*-value (or 95% CI) per headline claim.
   - Anchor denominators once per section (samples, cohorts) and direct contrast pairs (`64.2% vs. 41.8%`, `18 of 20 vs. 5 of 20`).
   - Falsifications, caveats, and null bounds on core claims/controls (`0 of 12`, `*P* = 0.41 NS`, borderline `0.05–0.10` *P*, primary-threshold nulls, sub-chance ranges, per-unit caveats, headline endpoints, borderline 95% CI without *P*, selection baselines, protocol qualifiers).
   - One explicit pointer per de-densified paragraph to its exact Supplementary Note or Table.
2. **RELOCATE to Supplementary Note (or Table / Methods):** Parallel replicate estimates/*P*-values (keep the replication statement); secondary metrics/alternate splits for the same test; subgroup `n = ...` unneeded for power when parent denominator is stated; intermediate pipeline/QC cutoffs; per-subgroup *P*-values when `≥ 3` *P*-values stack in one sentence (keep 1–2 omnibus/primary *P*-values).
3. **DROP ONLY IF Purely Redundant:** Arithmetic duplicates (`16 of 20 (80.0%)` -> `16 of 20`) **only** when the dropped token already appears in (or is archived into) the Supplement or same file so `--strict-conservation` exits `0`; same-file duplicates already stated in the prior sentence, a cited legend, or Methods.

## Absolute Density Triggers & Stopping Rule

Edit a paragraph only when it hits a trigger below (or exceeds a journal word cap):
- **Parenthetical pile-up:** `≥ 4` content parentheticals in one sentence (excluding standalone acronyms and pure Fig/Table/Note pointers), `≥ 3` stacked statistical parentheticals / nested `[...]` during `FULL` mode, or `> 1.50` content parentheticals/sentence in a section.
- **Stacked *P*-values:** `≥ 3` *P*-values or parallel replicate stats in one sentence.
- **Overlong stat-heavy sentence:** `> 60` words due to embedded secondary stats, or forcing two pauses read aloud.
- **Section numeric overload (`focus` mode advisory):** Body prose or any non-Abstract section (`≥ 5` sentences) averages **`> 4.5` inline numbers/sentence**.

**Stopping rule:** In Standard mode, stop at `≤ 2` content parentheticals and `≤ 2` *P*-values per sentence, `0` sentences `> 60w`, and only Rule-1 numbers left. In `focus` mode, stop once each Results subsection anchors on its approved Core Headline Results (`~2.5–4.0` nums/sent for 1–3 panel subsections, or ~1–2 core contrasts per retained panel for 4–6 panel subsections; `≤ 1.0` content paren/sent) with supporting analyses summarized qualitatively.

## Procedure

1. **Discover companions, triage & confirm mode/plan.** Scan `<draft_dir>`, any `supplement*`/`si` subfolder, and sibling/parent `scripts/`/`src/` folders for Supplements, `FIGURE_SPEC.md`/legends, and any `verify_*.py` locks. Run density triage, confirm `Standard` vs. `Focus` (presenting the per-section Focus Plan above for approval in Focus mode), and snapshot baselines once approved (standalone only—under `paper-polish`, reuse its `<run_tmp>` and defer cleanup to Pass 4: `SD_TMP=$(mktemp -d /tmp/scidedense.XXXXXX)`; copy `<draft_path>` to `"$SD_TMP/baseline_draft.md"` and each pre-existing Supplement to `"$SD_TMP/baseline_supp/01_<basename>"`, substituting `"$SD_TMP"` for `<run_tmp>` below and removing it only after a clean audit).
2. **De-densify via surgical `edit_file` edits.** Work section by section through `Results` (plus `Abstract`/`Discussion` if bloated or in the Focus Plan), skipping figure legends, `:::figure` divs, tables, and Methods unless explicitly asked. Keep at most one Supplement pointer per de-densified paragraph and track lifted values by subsection.
3. **Two-phase archival preserving sequential Note order.**
   - *Dry-check first:* run `audit_numbers.py --show-all` against untouched Supplement(s) to list exact missing `unaccounted` tokens and `partial_count_drops` before opening long Supplements.
   - *Section-mapped Supplement (`Supplementary Notes 1..N`):* append missing values (plus concise narrative context for Focus-mode relocated analyses) into the **matching existing Note**—never cite an out-of-order Note `N+1` in §1.
   - *New/flat Supplement:* create one structured `Supplementary Note` in Main-Text order and update any TOC. Never renumber existing Notes/Tables or use meta-editing headings (`"during de-densification"`). Add pointers only where values relocated.
4. **Run the mandatory numeric conservation audit:**
   ```bash
   python3 "<scidedense_dir>/scripts/audit_numbers.py" --show-all --strict-conservation \
     --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" \
     --old-supp "<run_tmp>/baseline_supp/01_<basename>" --supp "<supp_path>"
   ```
   *(Or `git:HEAD:...` on a clean git tree; pass `--old-supp /dev/null` for brand-new Supplements in both `audit_numbers.py` and `check_integrity.py`; repeat `--supp`/`--old-supp` for multiple files. When invoked standalone, also run `"<scidedense_dir>/../paper-polish/scripts/check_integrity.py" --show-all --old "<run_tmp>/baseline_draft.md" --new "<draft_path>" [--old-supp "<run_tmp>/baseline_supp/01_<basename>" ...] [--supp "<supp_path>" ...] [--refs "<refs_path>"]` when available and any discovered `verify_*.py` before removing `SD_TMP`.)*
5. **Close gaps & verify mutations.** Higher-precision Supplement matches (`−0.0089` vs. `−0.00891` under `Archived in supp (higher)`) and format equivalents (`100.0%` -> `100%`) match automatically. Restore or archive every remaining `unaccounted` token (including arithmetic duplicates absent from the Supplement) and real `partial_count_drops` until `--strict-conservation` exits `0` with `0` unintended `partial_count_drops`. Confirm `0` typos/sign/unit flips in `added_or_mutated` (in `focus` mode, `[in supp]`/`[from old supp]`/`(higher: ...)` tags are valid only for intentional Supplement promotions matching their printed `supp:` context snippets).
6. **Report:** Chosen mode (`Standard` vs. `Focus`), main-text words, parentheticals, inline numbers/sentence & crowded subsections (`> 4.5`), unique numeric tokens, max sentence (`>60w`) before -> after, and conservation verdict (relocated, promoted/swapped if any, arithmetic duplicates, `0` unintended losses).
