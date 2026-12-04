---
name: paper-polish
description: >-
  Orchestrates a four-pass, idempotent, lossless editorial polish and
  adversarial integrity review for scientific manuscripts: pre-flight triage,
  /scidedense, /sciwrite, /humanizer, and a two-layer Pass 4 audit
  (deterministic script checks + fresh-context diff review) that guarantees zero
  broken claims/numbers/citations and zero churn or downgrade on repeated runs.
---

# Paper Polish — 4-Pass Idempotent Scientific Manuscript Orchestrator

## Purpose

Coordinate three complementary editing skills in strict sequential order—gated
by pre-flight readiness triage and an independent adversarial review pass—so
their rules never collide, nothing breaks across rewrites, and **re-running on
an already-polished draft converges cleanly with near-zero edits**:

0. **Pre-Flight Readiness Triage** — Measure absolute density and hygiene before
   editing to decide `FULL`, `TARGETED`/`SURGICAL`, or `SKIP` per pass.
1. **`scidedense`** — Information architecture (what stays in Main Text vs.
   relocates losslessly to the Supplement).
2. **`sciwrite`** — Scientific craft (clutter, smothered verbs, sentence/section
   structure, acronym/term/number consistency, Abstract move order).
3. **`humanizer`** — Final voice pass (AI tells, em-dashes, staged openers,
   forced triads, stock phrasing).
4. **Integrity, Fidelity & Anti-Churn Review** — Two-layer verification
   (deterministic scripts + fresh-context adversarial diff review) catching both
   broken facts/citations and gratuitous churn or over-trimming.

Do **not** collapse Passes 1–3 into a single rewrite. Complete and gate each
pass before reading and executing the next skill.

**Default mode:** `/paper-polish` runs in **edit mode** (overriding `sciwrite`'s
report-only default) and applies Passes 1–4 directly to the files. If the user
explicitly asks for a dry-run / review-only audit, run Step 0 Pre-Flight plus
report-only recommendations without modifying any files.

## Global Idempotency & No-Downgrade Contract

These rules govern **every pass** so running `/paper-polish` twice (or after a
small experimental update) never degrades an already-clean manuscript:

1. **Default action = leave untouched.** Edit a sentence *only* when you can
   name a concrete defect under the active pass's rules (Rule-2 stat pile-up,
   clutter/smothered verb/buried predicate, factual/term/number inconsistency,
   em-dash, AI tell, >60-word body sentence, broken citation/acronym).
2. **Zero lateral rewrites (no synonym churn).** Never paraphrase an
   already-clean sentence into an equivalent variant (`showed` -> `demonstrated`,
   `hit` -> `achieved`/`reached`, `beat` -> `outperformed`, `vs` -> `versus`,
   reordering a clear clause, or shifting tense mid-Discussion) just to generate
   a diff. Lateral churn adds noise and unnecessarily breaks workspace verifier
   anchors.
3. **Absolute thresholds, never forced trim quotas.** In Pass 1, never relocate
   Rule-1 Keep numbers (headline effect size, primary *P*/CI, anchor
   denominator, direct contrast pair, null/falsification count) just to shrink
   an already-lean draft further.
4. **Zero-edit / minimal-edit convergence is success.** On an already-polished
   manuscript, skipping Pass 1, making 0–5 surgical fixes in Passes 2–3, and
   passing Pass 4 is the intended fixed point.
5. **Incremental scope when updating a polished draft.** If only specific
   paragraphs/sections were added or revised since the last polish, override a
   whole-document Pre-Flight `SKIP` for those updated paragraphs: restrict
   Passes 1–3 prose edits to the updated sections while still running
   whole-document consistency checks (`sciwrite` Passes 4–5 and Pass 4 Layer A).
6. **Surgical paragraph-level edits only (Main Text prose scope).** Across
   Passes 1–3, target Main Text body prose (`Abstract`, `Introduction`,
   `Results`, `Discussion`) and leave `Methods`, `Figure Legends`, `Tables`,
   and `References` untouched unless the user explicitly asks to edit them or a
   concrete factual/typo/acronym fix is needed. Apply targeted paragraph-level
   edits (`edit_file`) strictly to paragraphs with named defects—never
   overwrite the entire manuscript with a full-file `write_file` call
   (overriding `humanizer` File mode's whole-file write).
7. **Cross-skill overrides for scientific journal register.** When companion
   skill rules conflict, these overrides govern all passes:
   - **Dashes:** Use **zero em dashes (`—`)** across all passes (overriding
     `sciwrite` Pass 3's dash suggestion), while **preserving scientific en
     dashes (`–`)** for numeric ranges, intervals, and equal compound modifiers
     (e.g. `1–150 bp`, `chr7–9`, `cis–trans`; overriding `humanizer` §8's
     en-dash ban).
   - **Statistical & technical vocabulary:** Keep `associated with`,
     `linked to`, and `correlated with` for non-causal statistical relationships
     (overriding `humanizer` §14), and preserve technical uses of `align with`,
     `landscape`, `enhance`, `features`, `represents`, `maintains`, and
     `refers to` (overriding `humanizer` §12/§18 when domain-standard).
   - **No invented details or formatting churn:** Never add unverified details
     (overriding `humanizer` Step 2); preserve functional scientific bold
     (`**Figure 1.**`, bold lead-ins, vector symbols) and acronym expansions
     (overriding `humanizer` §19); and keep the author's existing heading
     casing and quotation-mark style (overriding `humanizer` §20–21).
   - **Abstract number lock & venue rules:** Perform any Abstract number
     relocations in **Pass 1**; treat `sciwrite` Pass 6 Step 5 (cutting
     Abstract numbers) as advisory during Pass 2 so Pass 2 never breaks the
     `--strict-no-add` lock. Preserve target-journal Abstract constraints (such
     as strict word caps or *Nature Genetics* zero-acronym Abstracts) across
     Passes 1–3.
8. **Large-file context hygiene.** On large manuscripts (`>60 KB`) or long
   Supplements, read only the target body sections (`Abstract` through
   `Discussion`, skipping inline figure legends, tables, Methods, and
   References) in section-sized chunks, and read only the targeted section or
   tail of the Supplement—do **not** dump entire `>80 KB` manuscripts and
   Supplements into context at once (overriding `humanizer` File mode's
   whole-file read when files are large).

## Inputs & Automatic Companion Discovery

The user only needs to provide the **main draft file** (e.g. `draft.md`). Before
asking any questions, automatically inspect `<draft_dir>` (and any
`<draft_dir>/supplement*` or `<draft_dir>/si` subfolder) to discover sibling
files:

- **Companion supplementary file(s)** (case-insensitive): `SUPPLEMENTARY*.md`,
  `SI*.md`, `supplement*.md`, `extended_data*.md` (Markdown primary; prose rules
  also apply to `.tex` equivalents, while deterministic scripts target Markdown),
  excluding `<draft_path>`. If multiple supplementary files exist (e.g. separate
  notes and tables), pass **all** of them via repeated `--supp` flags to both
  scripts.
- **References file** (case-insensitive): `REFERENCES*.md`, `refs*.md`,
  `bibliography*.md` (if present).
- **Local verification / provenance helpers** (if present in `<draft_dir>` or a
  sibling `src/` / `scripts/` folder): e.g. `numbers.json`, `FIGURE_SPEC.md`,
  or `verify_*.py`. When a local verifier script enforces sequential
  Supplementary Note numbering or verbatim prose-anchor regexes, inspect its
  constraints **before Pass 1**: prefer appending missing relocated statistics
  into matching existing Supplementary Notes (preserving Note sequence) and
  include a post-Pass-4 verifier sync check (or flag which anchors will need
  updating after polishing).
- **Optional user-supplied inputs:** target journal / word budget (e.g. *Nature*
  ~3,500–4,500w Main Text, ≤250w Abstract) or incremental scope (specific
  recently edited sections).

Only pause to ask the user if multiple ambiguous supplementary files make the
archival target unclear, or if no Supplement exists yet, Step 0 recommends
`FULL` Pass 1, and it is ambiguous whether the user wants a standalone edit vs.
creating `<draft_dir>/SUPPLEMENTARY.md`.

- **Per-run checkpoint directory & baseline snapshots** (never hardcode a single
  `/tmp/paper_polish_*.md` path so concurrent runs cannot collide; because shell
  variables do **not** persist across separate command calls, print the created
  path and substitute that literal `<run_tmp>` path—e.g.
  `/tmp/paper_polish.a1B2c3`—into all later commands):
  ```bash
  PP_TMP=$(mktemp -d /tmp/paper_polish.XXXXXX)
  cp "<draft_path>" "$PP_TMP/baseline_draft.md"
  mkdir -p "$PP_TMP/baseline_supp"
  # Copy every discovered supplementary file (if any) preserving relative path or unique name:
  # cp "<supp_path_1>" "$PP_TMP/baseline_supp/supp_1.md"
  echo "RUN_TMP=$PP_TMP"
  ```
  If no companion Supplement exists yet and Step 0 recommends `FULL` Pass 1,
  create `<draft_dir>/SUPPLEMENTARY.md` when the user requested a full polish
  (or ask first if they intended a standalone edit without a Supplement). Remove
  `<run_tmp>` after Pass 4 completes.

## Sequential Procedure

### Step 0 — Pre-Flight Readiness Triage
For Markdown drafts, run this skill's bundled [scripts/check_integrity.py](./scripts/check_integrity.py)
before reading or editing any prose (add `--show-all` to list every dense
trigger sentence without truncation; for `.tex` files, skip the Markdown-only
scripts and triage density manually):
```bash
python3 <paper_polish_dir>/scripts/check_integrity.py \
  --preflight \
  --show-all \
  --new "<draft_path>" \
  [--supp "<supp_path>"] \
  [--refs "<refs_path>"]
```
*(Note: when Pass 1 is skipped, `<scidedense_dir>` resolves to the sibling skill
folder `../scidedense` next to `<paper_polish_dir>`.)*
Use its `Recommended Pass Scope` output (`FULL` vs `TARGETED`/`SURGICAL` vs
`SKIP`) to set each pass's mode below. If every pass reports `SKIP` or
`SURGICAL` with zero defects found, do **not** manufacture edits—just run any
needed surgical fixes and verify with Pass 4.

### Pass 1 — Lossless De-Densification (`scidedense`)
- **If Pre-Flight recommends `SKIP`** (standalone edit without a Supplement, or
  draft already satisfies absolute density targets and word budget): skip Pass 1
  edits.
- **If `TARGETED`:** inspect only the dense trigger sentences listed by
  Pre-Flight and relocate strictly Rule-2 bloat; leave clean paragraphs untouched.
- **If `FULL`:** read the installed `scidedense` skill (`SKILL.md`) and run its
  full workflow using surgical paragraph-level edits (`edit_file`)—never a
  full-file `write_file` overwrite.
- Whenever Pass 1 edits the draft:
  1. Run `scidedense`'s numeric conservation audit (passing `--old-supp` for
     every pre-existing supplementary snapshot so partial count-drops are
     checked too):
     ```bash
     python3 <scidedense_dir>/scripts/audit_numbers.py \
       --show-all \
       --old <run_tmp>/baseline_draft.md \
       --new <draft_path> \
       [--old-supp <run_tmp>/baseline_supp/<supp_name>] \
       --supp <supp_path>
     ```
  2. **Gate:** Do not advance to Pass 2 until every substantive token under
     `unaccounted` (and any real dropped statistic under `partial_count_drops`)
     is archived in the Supplement or restored to Main Text (higher-precision
     supplement matches are already separated automatically) and
     `added_or_mutated` contains `0` accidental typos/sign/unit flips.
- **Always** save the Pass-1 checkpoint copy unconditionally before starting
  Pass 2 (even if Pass 1 was skipped or made `0` edits in `TARGETED` mode):
  ```bash
  cp <draft_path> <run_tmp>/pass1_draft.md
  ```

### Pass 2 — Scientific Clarity & Consistency (`sciwrite`)
1. Read the installed `sciwrite` skill (`SKILL.md`, plus its
   `references/section-guidance.md` and `references/summary-paragraph.md` when
   applicable).
2. Apply Passes 1–6 in **`FULL`** or **`SURGICAL`** mode per Step 0:
   - In `SURGICAL` mode, touch *only* sentences with concrete defects (clutter,
     smothered verbs, >60w sentences, buried predicates, term/spelling/number
     inconsistencies, or Abstract move-order flaws); leave clean sentences intact.
   - Preserve 100% of Main Text numbers locked after Pass 1, all inline
     citations, and the author's UK/US spelling convention.
3. Fix any factual/numeric inconsistencies caught by `sciwrite` Pass 5 directly
   against raw source data/JSONs (and log those fixes explicitly in the final
   report).

### Pass 3 — Natural Voice & AI-Tell Removal (`humanizer`)
1. On a **repeat run** of an already-polished draft where Pre-Flight found `0`
   em-dashes and `0` AI tells AND Passes 1–2 made zero edits, **skip Pass 3**
   (nothing new could have entered). On a **first polish pass**, still run a
   targeted `humanizer` check even if regex AI-tell hits are `0`, because
   structural tells (forced triads, shallow `-ing` phrases, one-line closers)
   are not regex-detectable.
2. Read the installed `humanizer` skill (`SKILL.md`) and apply its voice review
   with surgical `edit_file` edits subject to Rule 7 overrides (in `SURGICAL`
   mode, review only flagged lines and paragraphs touched by Passes 1–2 or
   newly added since the last polish).
3. Keep every scientific claim, number, citation, field term of art, en dash,
   and spelling convention intact; maintain formal scientific journal register
   (no conversational contractions, rhetorical questions, or informal asides);
   zero lateral rewrites of clean prose.

### Pass 4 — Adversarial Integrity, Fidelity & Anti-Churn Review (Mandatory)

#### Layer A — Deterministic Script Checks
Run the relevant checks below (plus any workspace-local verifier such as
`verify_draft.py`):
1. **End-to-end numeric conservation** (`baseline -> final` + optional Supplement;
   if Pass 1 was skipped with no Supplement, run only Command 2 with
   `<run_tmp>/baseline_draft.md`):
   ```bash
   python3 <scidedense_dir>/scripts/audit_numbers.py \
     --show-all \
     --old <run_tmp>/baseline_draft.md \
     --new <draft_path> \
     [--old-supp <run_tmp>/baseline_supp/<supp_name>] \
     [--supp <supp_path>]
   ```
2. **Main-text lock check for Passes 2–3** (`Pass 1 -> final`):
   ```bash
   python3 <scidedense_dir>/scripts/audit_numbers.py \
     --strict-no-add \
     --old <run_tmp>/pass1_draft.md \
     --new <draft_path>
   ```
   A non-zero exit (`rc=1`) is acceptable **only** when every flagged dropped or
   added token matches an explicitly logged `sciwrite` Pass 5 source-data
   correction verified against raw data/JSON; any other discrepancy is a
   `BLOCKER`. *(Note: after a Pass 4 Fix/Revert iteration that legitimately
   restores over-trimmed baseline numbers into Main Text, sync those restored
   hunks into `<run_tmp>/pass1_draft.md` before re-running `--strict-no-add`
   without `--supp`, rather than adding `--supp` to the lock check—so
   accidental drops of Main Text numbers that also exist in the Supplement
   still fail.)*
3. **Structural, citation, cross-reference, acronym & hygiene audit**
   ([scripts/check_integrity.py](./scripts/check_integrity.py)):
   ```bash
   python3 <paper_polish_dir>/scripts/check_integrity.py \
     --old <run_tmp>/baseline_draft.md \
     --new <draft_path> \
     [--supp <supp_path>] \
     [--refs <refs_path>]
   ```

#### Layer B — Fresh-Context Adversarial Diff Review
If the diff (`baseline -> final`) is empty, skip Layer B and report that the
draft is already at fixed point. Otherwise, invoke a **fresh read-only
`research` subagent** (falling back to an explicit inline paragraph-by-paragraph
diff audit only if subagent tools are unavailable).

- **How to hand off the diff cleanly (especially for unwrapped Markdown
  paragraphs):**
  1. **Always generate the word-level diff yourself** (do not assume a
     read-only `research` subagent has shell/git access or read access to
     `/tmp`):
     ```bash
     git diff --no-index --word-diff=plain "<run_tmp>/baseline_draft.md" "<draft_path>" || true
     ```
     and likewise for each modified supplementary file (using `/dev/null` for a
     newly created Supplement).
  2. Paste the word-level diff + Layer A outputs inline into the reviewer
     prompt when `<= 40 KB`. If the diff exceeds ~40 KB, split the review by
     top-level section (e.g. Intro + Results §1–3, Results §4–6 + Discussion +
     SI) or invoke a fresh read-only reviewer that can read staged diff files
     directly.
  3. Always pass the workspace paths to `<draft_path>`, `<supp_path>`,
     `<refs_path>`, and any discovered provenance/spec companions (e.g.
     `numbers.json`, `FIGURE_SPEC.md`) so the reviewer can cross-check entity
     bindings, row-level statistics, and panel alignment directly.
  4. Include any `partial_count_drops` and `archived_in_supp_rounded` matches
     reported by `audit_numbers.py` in the Layer A summary so the reviewer
     verifies none is a silent data loss.

Instruct the reviewer to assume Passes 1–3 introduced subtle defects or
unnecessary churn and audit every changed paragraph against this 7-point
checklist:
1. **Claim-strength & epistemic fidelity:** Did any hedged or associative claim
   silently strengthen (`associated with` -> `drives`, `trended` -> `rose`,
   `suggests` -> `proves`), weaken, or drop its scope/caveat?
2. **Number-to-entity, threshold, comparator & sign binding:** Is every number,
   95% CI, threshold (`±25%` vs `±10%`), and *P*-value still attached to the
   exact same cohort, estimator, comparator, sign (`+`/`−`, no double negatives
   like `fell by −24.9 pp` or false `"inverted both"`), unit, and test after
   sentence splits or merges?
3. **Non-numeric controls, caveats & mechanisms:** Did any Reviewer #2 negative
   control, non-significance flag (`NS`), dataset-overlap disclosure,
   exclusion criterion, limitation, protocol provenance tag (`fold-0`,
   `continuous` vs `stratified`), or mechanism disappear?
4. **Relocation accuracy:** Does every statistic archived in `<supp_path>`
   accurately match its original baseline value, metric, sign, label, and
   source (with zero contradictions against pre-existing Supplementary Notes),
   does every de-densified paragraph point to the right Note/Table, and are
   there zero spurious citations to untouched Notes or literal `*` inside
   backticks?
5. **Domain terminology precision:** Did `/humanizer` flatten or distort any
   technical term of art, gene/protein symbol, or methodological label?
6. **Cross-pass regressions & flow:** Did Passes 2–3 re-introduce em-dashes, AI
   staging, awkward seams around relocated stats, or >60-word body sentences?
7. **No-downgrade & anti-churn check:** Did Pass 1 over-trim a Rule-1 headline
   number from an already-lean paragraph, or did Passes 2–3 perform gratuitous
   lateral rewrites / synonym churn on already-clean sentences that made the
   prose no better (or worse)?

Require the reviewer to return a `PASS` or `FAIL` verdict with every finding
tagged:
- **`BLOCKER`**: factual/numeric/sign/entity error, strengthened claim, broken
  citation/cross-reference, or dropped control/caveat.
- **`MAJOR`**: lost acronym definition, mixed UK/US spelling, domain-term
  distortion, over-trimming of Rule-1 numbers, gratuitous downgrade/churn that
  should be reverted, or clear regression against any of the 3 skills.
- **`MINOR`**: optional phrasing or flow polish.

#### Fix, Revert & Re-Verify Loop (Max 2 Iterations)
- Fix **every `BLOCKER` and `MAJOR`** finding from Layer A and Layer B (**revert**
  any hunk flagged for over-trimming or gratuitous churn back to baseline).
- Re-run Layer A after patching/reverting (and re-check repaired `BLOCKER` and
  `MAJOR` hunks with the reviewer).
- Cap the Fix/Revert cycle at **2 iterations**: if any non-trivial ambiguity
  remains after 2 cycles, stop and surface it concisely to the user rather than
  churning.
- Remove `<run_tmp>` (`rm -rf <run_tmp>`) once clean.

## Final Report Format

Present one concise table comparing **Baseline -> After Pass 1 -> Final (After
Pass 4)**:
- Pre-flight scope selected for Passes 1–3 (`FULL` / `TARGETED` / `SURGICAL` / `SKIP`)
- Body word count (excl. Methods & Legends) and full-file word count
- Body parentheticals (total and per-sentence)
- Max body sentence length and count of >60-word body sentences
- Unique numeric tokens in Main Text
- Layer A verdict and Layer B reviewer verdict (`BLOCKER` / `MAJOR` caught and
  fixed or reverted, plus any `sciwrite` Pass 5 source-data bug fixes).
