#!/usr/bin/env python3
"""
Deterministic Layer-A integrity & pre-flight readiness checker for `paper-polish`.

Two modes:
  1. Pre-flight mode (`--preflight --new draft.md [--supp ...] [--refs ...]`):
     Measures absolute prose density & hygiene (mean sentence length, >60w
     sentences, parentheticals/sentence, stacked P-values, em-dashes, AI tells,
     mixed UK/US spelling, citation/cross-ref/acronym health), lists dense
     trigger line numbers directly, and recommends FULL vs TARGETED vs SKIP.
  2. Post-polish audit mode (`--old <baseline> --new draft.md [--supp ...] [--refs ...]`):
     Audits citations, singular & plural Fig/Supp cross-references, acronym
     retention (incl. value-bearing, slash, and plural definitions) and
     used-before-defined order, prose/markup hygiene (backticks, parens, square
     brackets, bold `**`), and separates NEW REGRESSIONS (-> BLOCKER) from
     PRE-EXISTING baseline issues (-> WARNING).

Usage:
  python3 check_integrity.py --preflight --new draft.md --supp SUPPLEMENTARY.md --refs REFERENCES.md
  python3 check_integrity.py --old git:HEAD:draft.md --new draft.md --supp SUPPLEMENTARY.md --refs REFERENCES.md
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
MD_LINK_RE = re.compile(r"\[[^\]]+\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_LINK_TEXT_RE = re.compile(r"\[([^\]]+)\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_REF_LINK_RE = re.compile(r"\[[^\]]*[^\d\s,\-–\]][^\]]*\]\[\s*(\d+)\s*\]")
MD_REF_DEF_RE = re.compile(
    r"(?m)^[ \t]*\[(\d+)\]:[ \t]*(?:<[^>\n]+>|(?:https?://|mailto:|/|#|\./|\.\./)\S+|\S+\.\S+)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\)))?[ \t]*$"
)
BARE_URL_RE = re.compile(r"https?://[^\s<>)\]]+")
YAML_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

# Numeric citation groups like [1], [1,2], [3–5], [1, 3-5, 12] (not followed by '(' for md links)
CITE_GROUP_RE = re.compile(r"\[(\s*\d+(?:\s*[,–\-]\s*\d+)*\s*)\](?!\()")

# Cross-references (singular & plural, incl. Extended Data Tables, main Tables, Oxford comma, and wrapped lines)
XREF_RE = re.compile(
    r"\b("
    r"Extended\s+Data\s+Figs?\.?|Extended\s+Data\s+Figures?"
    r"|Extended\s+Data\s+Tables?"
    r"|Supplementary\s+Figs?\.?|Supplementary\s+Figures?"
    r"|Supplementary\s+Tables?"
    r"|Supplementary\s+Notes?"
    r"|Figs?\.?|Figures?"
    r"|Tables?"
    r")\s*"
    r"(\d+[a-z]?(?:\s*(?:[–\-]|,\s*and\b|,|\band\b)\s*\d+[a-z]?)*)"
)

# Acronym definitions inside () or []:
# Matches (AUC), (AUCs; +0.138), (FDR, 5%), (RMSD <= 0.51 A), [LOOCV *R*²], [O/E], (mRNAs), (qPCR 90.1)
MIXED_ACR_DEF_RE = re.compile(
    r"[\(\[]"
    r"("
    r"[a-z]{1,4}[A-Z][A-Za-z0-9\-]{1,8}s?"
    r"|[A-Z]{2,8}(?:-[A-Z0-9]{1,5})?(?:ases|s)?"
    r"|[A-Z]/[A-Z]"
    r"|[A-Z]{2,5}\d+"
    r")"
    r"(?=[\)\];,]|\s+(?:[≤≥=<>~±\d\*]|versus\b|vs\b))"
)

PVAL_RE = re.compile(r"\*P\*(?:_[A-Za-z0-9]+)?|\bP(?:_[A-Za-z0-9]+)?\s*[=<>≤≥]")

NON_BODY_SECTIONS = (
    "methods", "online methods", "star methods",
    "figure legend", "main figure legend", "extended data",
    "references", "acknowledg", "author contribution", "competing interest",
    "data availability", "code availability",
)
BODY_SECTIONS = ("abstract", "summary", "introduction", "results", "discussion", "conclusion", "main")

# UK vs US spelling pairs (checked case-insensitively on plain prose outside backticks)
UK_US_PAIRS = [
    ("defence", "defense"),
    ("defences", "defenses"),
    ("analyse", "analyze"),
    ("analysed", "analyzed"),
    ("analyses", "analyzes"),
    ("analysing", "analyzing"),
    ("catalogue", "catalog"),
    ("catalogues", "catalogs"),
    ("favour", "favor"),
    ("favoured", "favored"),
    ("favouring", "favoring"),
    ("behaviour", "behavior"),
    ("behaviours", "behaviors"),
    ("modelling", "modeling"),
    ("modelled", "modeled"),
    ("labelled", "labeled"),
    ("unlabelled", "unlabeled"),
    ("labelling", "labeling"),
    ("centre", "center"),
    ("centred", "centered"),
    ("centring", "centering"),
    ("colour", "color"),
    ("characterise", "characterize"),
    ("characterised", "characterized"),
    ("organise", "organize"),
    ("organised", "organized"),
    ("optimise", "optimize"),
    ("optimised", "optimized"),
    ("prioritise", "prioritize"),
    ("summarised", "summarized"),
    ("normalised", "normalized"),
    ("normalisation", "normalization"),
    ("generalise", "generalize"),
    ("generalisation", "generalization"),
    ("specialised", "specialized"),
    ("homologue", "homolog"),
    ("homologues", "homologs"),
    ("orthologue", "ortholog"),
    ("orthologues", "orthologs"),
    ("neighbour", "neighbor"),
    ("neighbours", "neighbors"),
    ("neighbouring", "neighboring"),
    ("artefact", "artifact"),
    ("artefacts", "artifacts"),
    ("titre", "titer"),
    ("titres", "titers"),
    ("fibre", "fiber"),
    ("fibres", "fibers"),
    ("localise", "localize"),
    ("localised", "localized"),
    ("recognise", "recognize"),
    ("recognised", "recognized"),
    ("minimise", "minimize"),
    ("minimised", "minimized"),
    ("maximise", "maximize"),
    ("maximised", "maximized"),
    ("stabilise", "stabilize"),
    ("stabilised", "stabilized"),
    ("standardise", "standardize"),
    ("standardised", "standardized"),
]

# High-signal AI tells worth flagging for inspection
AI_TELL_PATTERNS = [
    ("staged_opener", re.compile(r"\b(Strikingly|Remarkably|Importantly|Crucially|Notably|Fascinatingly|Intriguingly)\b,")),
    ("not_x_but_y", re.compile(r"\bnot\s+(?:just|only|merely)\b[^.?!]{1,120}\bbut\b", re.IGNORECASE)),
    ("neither_nor_but", re.compile(r"\bneither\b[^.?!]{1,100}\bnor\b[^.?!]{1,100}\bbut\b", re.IGNORECASE)),
    ("stock_ai_word", re.compile(r"\b(underscores?|showcases?|testament to|tapestry|delves?|pivotal|paramount|operates as|serves as|parsimonious|harmonized|harmonised)\b", re.IGNORECASE)),
    ("ai_filler", re.compile(r"\b(highlights? the importance of|sheds? light on|paves? the way|it is worth noting|plays? a (?:crucial|pivotal|key) role)\b", re.IGNORECASE)),
    ("saying_deep", re.compile(r"\b(at its core|the real question is|what really matters|in reality,)\b", re.IGNORECASE)),
]


def load_text(spec: str) -> str:
    if spec.startswith("git:"):
        rest = spec[4:]
        if ":" not in rest:
            raise ValueError(f"Invalid git spec {spec!r}; expected git:<rev>:<path>")
        rev, path = rest.split(":", 1)
        try:
            return subprocess.check_output(["git", "show", f"{rev}:{path}"], text=True, stderr=subprocess.DEVNULL)
        except subprocess.CalledProcessError:
            if not path.startswith("./") and not path.startswith("/"):
                return subprocess.check_output(["git", "show", f"{rev}:./{path}"], text=True)
            raise
    return Path(spec).read_text(encoding="utf-8")


def strip_yaml_frontmatter(text: str) -> str:
    """Replace leading YAML frontmatter and HTML comments with matching newlines so 1-based line numbers stay exact."""
    t = YAML_FRONTMATTER_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text, count=1)
    return HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t)


def strip_non_prose(text: str) -> str:
    t = strip_yaml_frontmatter(text)
    t = CODE_FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t)
    t = MD_LINK_RE.sub(" ", t)
    return t


LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")


def iter_paragraphs(text: str, body_only: bool = False) -> list[tuple[int, str]]:
    """
    Group consecutive prose lines into paragraphs, returning (start_line_1based, joined_text).
    Handles both unwrapped 1-line paragraphs and hard-wrapped (80-column) Markdown cleanly.
    """
    clean = strip_yaml_frontmatter(text)
    paras: list[tuple[int, str]] = []
    buf: list[str] = []
    start_line = 0
    skip_level: int | None = None
    in_code = False

    def flush() -> None:
        nonlocal buf, start_line
        if buf:
            paras.append((start_line, " ".join(buf)))
            buf = []
            start_line = 0

    for idx, ln in enumerate(clean.splitlines(), 1):
        s = ln.strip()
        if s.startswith("```"):
            flush()
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
        if m:
            flush()
            if body_only:
                lvl = len(m.group(1))
                sec = m.group(2).lower()
                if skip_level is not None and lvl > skip_level:
                    continue
                if any(k in sec for k in NON_BODY_SECTIONS):
                    skip_level = lvl
                    continue
                if skip_level is not None and lvl <= skip_level:
                    skip_level = None
            continue
        if s.startswith("#"):
            flush()
            continue
        if body_only and skip_level is not None:
            continue
        if not s or s.startswith("|") or s in ("---", "***", "___"):
            flush()
            continue
        if LIST_ITEM_RE.match(ln) or s.startswith(">"):
            flush()
            start_line = idx
            buf.append(s)
            continue
        if not buf:
            start_line = idx
        buf.append(s)

    flush()
    return paras


def body_lines_with_numbers(text: str) -> list[tuple[int, str]]:
    """Return (1-based start_line, paragraph_text) for body prose."""
    return iter_paragraphs(text, body_only=True)


def split_sentences(line: str) -> list[str]:
    clean = CITE_GROUP_RE.sub("", line)
    sent_text = re.sub(
        r"\b(Fig|Figs|Supplementary|Supp|Extended|al|vs|Dr|Prof|No|Eq|Ref|Refs|Tab|Sec|vol|sp|subsp|var|cf|ca)\.",
        r"\1<DOT>",
        clean,
    )
    sent_text = re.sub(r"\b(i\.e|e\.g|s\.d|s\.e\.m|n\.s)\.", lambda m: m.group(0).replace(".", "<DOT>"), sent_text, flags=re.IGNORECASE)
    sent_text = re.sub(r"(\*[A-Z])\.(\*?\s+\*?[a-z])", r"\1<DOT>\2", sent_text)
    sent_text = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", sent_text)
    raw = [
        s.strip()
        for s in re.split(r"(?:(?<=[.!?])|(?<=[.!?]\))|(?<=[.!?][\"”]))\s+(?=[A-Z0-9`*\(\"“])", sent_text)
        if s.strip()
    ]
    return [s.replace("<DOT>", ".") for s in raw]


def compute_density(text: str) -> dict:
    lines = body_lines_with_numbers(text)
    total_words = 0
    total_sents = 0
    total_parens = 0
    max_len = 0
    max_pvals = 0
    gt60 = []
    dense_sents = []
    sents_3plus_parens = 0
    sents_4plus_parens = 0
    sents_3plus_pvals = 0

    for line_no, ln in lines:
        clean_ln = BARE_URL_RE.sub(" ", MD_LINK_TEXT_RE.sub(r"\1", ln))
        for s in split_sentences(clean_ln):
            total_sents += 1
            w = len(re.findall(r"\b[\w'’-]+\b", s))
            p_cnt = len(re.findall(r"\([^)]*\)", s))
            pv_cnt = len(PVAL_RE.findall(s))
            total_words += w
            total_parens += p_cnt
            if w > max_len:
                max_len = w
            if pv_cnt > max_pvals:
                max_pvals = pv_cnt
            if w > 60:
                gt60.append({"line": line_no, "words": w, "preview": s[:110] + "..."})
            if p_cnt >= 3:
                sents_3plus_parens += 1
            if p_cnt >= 4:
                sents_4plus_parens += 1
            if pv_cnt >= 3:
                sents_3plus_pvals += 1
            if w > 60 or p_cnt >= 4 or pv_cnt >= 3:
                dense_sents.append({
                    "line": line_no,
                    "words": w,
                    "parens": p_cnt,
                    "pvals": pv_cnt,
                    "preview": s[:95] + ("..." if len(s) > 95 else ""),
                })

    mean_w = round(total_words / max(total_sents, 1), 1)
    parens_per_s = round(total_parens / max(total_sents, 1), 2)
    return {
        "body_words": total_words,
        "body_sentences": total_sents,
        "mean_sentence_words": mean_w,
        "body_max_sentence_words": max_len,
        "body_sentences_gt_60w": gt60,
        "total_parens": total_parens,
        "parens_per_sentence": parens_per_s,
        "sents_3plus_parens": sents_3plus_parens,
        "sents_4plus_parens": sents_4plus_parens,
        "sents_3plus_pvals": sents_3plus_pvals,
        "max_pvals_in_sentence": max_pvals,
        "dense_trigger_sentences": dense_sents,
    }


def parse_citations(text: str) -> list[int]:
    # Strip Markdown reference-style links `[label][N]` and their `[N]: <url>` definitions
    # only when `[N]: <url>` is defined in the document; otherwise `[acronym][26]` is a real citation.
    no_code = CODE_FENCE_RE.sub(" ", strip_yaml_frontmatter(text))
    defined_ref_links = set(MD_REF_DEF_RE.findall(no_code))
    clean = strip_non_prose(text)
    if defined_ref_links:
        clean = MD_REF_DEF_RE.sub(" ", clean)
        clean = MD_REF_LINK_RE.sub(
            lambda m: " " if m.group(1) in defined_ref_links else m.group(0),
            clean,
        )
    out: list[int] = []
    for m in CITE_GROUP_RE.finditer(clean):
        grp = m.group(1)
        # Reject closed numeric intervals like [0, 1] (citations are strictly 1-indexed) or padded brackets
        if not grp or grp[0].isspace():
            continue
        if any(int(x) == 0 for x in re.findall(r"\d+", grp)):
            continue
        for part in re.split(r"\s*,\s*", grp.strip()):
            rng = re.split(r"\s*[–\-]\s*", part)
            if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit():
                a, b = int(rng[0]), int(rng[1])
                if 0 < a <= b and (b - a) <= 50:
                    out.extend(range(a, b + 1))
            elif len(rng) == 1 and rng[0].isdigit():
                n = int(rng[0])
                if 0 < n <= 500:
                    out.append(n)
    return out


def first_appearance_out_of_order(cites: list[int]) -> list[dict]:
    first_order = []
    seen = set()
    for n in cites:
        if n not in seen:
            seen.add(n)
            first_order.append(n)
    ooo = []
    max_so_far = 0
    for idx, n in enumerate(first_order):
        if n != max_so_far + 1:
            ooo.append({"position": idx + 1, "cited": n, "expected": max_so_far + 1})
        if n > max_so_far:
            max_so_far = n
    return ooo


def check_citations(old_text: str, new_text: str, refs_text: str | None) -> dict:
    old_c = parse_citations(old_text)
    new_c = parse_citations(new_text)

    old_seen = set(old_c)
    new_seen = set(new_c)

    old_ooo = first_appearance_out_of_order(old_c)
    new_ooo = first_appearance_out_of_order(new_c)

    dropped = sorted(old_seen - new_seen)
    added = sorted(new_seen - old_seen)

    ref_ids = set()
    uncited_refs = []
    old_unresolved = []
    new_unresolved = []
    if refs_text:
        for ln in refs_text.splitlines():
            m = re.match(r"^\s*(?:[-*]\s+)?(?:\*{0,2})(?:\[(\d+)\]|(\d+)\.)(?:\*{0,2})\s+\S", ln)
            if m:
                ref_ids.add(int(m.group(1) or m.group(2)))
        if ref_ids:
            uncited_refs = sorted(ref_ids - new_seen)
            old_unresolved = sorted(old_seen - ref_ids)
            new_unresolved = sorted(new_seen - ref_ids)

    return {
        "old_unique": len(old_seen),
        "new_unique": len(new_seen),
        "new_total_mentions": len(new_c),
        "dropped_from_old": dropped,
        "added_vs_old": added,
        "old_out_of_order_count": len(old_ooo),
        "old_out_of_order_cited": sorted({x["cited"] for x in old_ooo}),
        "out_of_order_first_appearance": new_ooo,
        "refs_total": len(ref_ids) if refs_text else None,
        "uncited_refs": uncited_refs,
        "old_unresolved_cites": old_unresolved,
        "unresolved_cites": new_unresolved,
    }


def canonical_xref_prefix(prefix: str) -> str:
    p = re.sub(r"\s+", " ", prefix.strip())
    low = p.lower()
    if low.startswith("extended data table"):
        return "Extended Data Table"
    if low.startswith("extended data"):
        return "Extended Data Fig."
    if low.startswith("supplementary fig"):
        return "Supplementary Fig."
    if low.startswith("supplementary table"):
        return "Supplementary Table"
    if low.startswith("supplementary note"):
        return "Supplementary Note"
    if low.startswith("table"):
        return "Table"
    return "Fig."


def extract_xref_bases(text: str) -> set[str]:
    """Extract canonical base targets (ignoring YAML/HTML comments/code fences, keeping link labels)."""
    clean = MD_LINK_TEXT_RE.sub(r"\1", CODE_FENCE_RE.sub(" ", strip_yaml_frontmatter(text)))
    bases: set[str] = set()
    for m in XREF_RE.finditer(clean):
        prefix = canonical_xref_prefix(m.group(1))
        nums_spec = m.group(2)
        for part in re.split(r"\s*(?:,\s*and\b|,|\band\b)\s*", nums_spec):
            part = part.strip()
            if not part:
                continue
            rng = re.split(r"\s*[–\-]\s*", part)
            if len(rng) == 2:
                a_m, b_m = re.match(r"^(\d+)", rng[0]), re.match(r"^(\d+)", rng[1])
                if a_m and b_m:
                    a, b = int(a_m.group(1)), int(b_m.group(1))
                    if 0 < a <= b and (b - a) <= 20:
                        for k in range(a, b + 1):
                            bases.add(f"{prefix} {k}")
                        continue
            num_m = re.match(r"^(\d+)", part)
            if num_m:
                bases.add(f"{prefix} {int(num_m.group(1))}")
    return bases


def find_missing_supp_targets(bases: set[str], supp_text: str) -> list[str]:
    if not supp_text:
        return []
    missing = []
    supp_norm = re.sub(r"\s+", " ", supp_text)
    for lbl in sorted(bases):
        if lbl.startswith("Supplementary Table") or lbl.startswith("Supplementary Note"):
            pat = re.compile(rf"(?m)^#{{1,4}}\s+.*?\b{re.escape(lbl)}\b", re.IGNORECASE)
            word_pat = re.compile(rf"\b{re.escape(lbl)}\b", re.IGNORECASE)
            if not pat.search(supp_text) and not word_pat.search(supp_norm):
                missing.append(lbl)
    return missing


def check_xrefs(old_text: str, new_text: str, supp_text: str) -> dict:
    old_bases = extract_xref_bases(old_text)
    new_bases = extract_xref_bases(new_text)

    dropped_bases = sorted(old_bases - new_bases)
    old_missing = find_missing_supp_targets(old_bases, supp_text)
    new_missing = find_missing_supp_targets(new_bases, supp_text)

    return {
        "old_refs": len(old_bases),
        "new_refs": len(new_bases),
        "dropped_figure_or_supp_refs": dropped_bases,
        "old_missing_supp_targets": old_missing,
        "missing_supp_targets": new_missing,
    }


def extract_defined_acronyms(text: str) -> dict[str, int]:
    """Return acronym -> character offset of earliest parenthetical definition in prose."""
    clean = strip_non_prose(text)
    defs: dict[str, int] = {}
    for m in MIXED_ACR_DEF_RE.finditer(clean):
        acr = m.group(1)
        if len(acr) < 2:
            continue
        # Ensure at least one alphabetic word precedes the '(' or '['
        prefix = clean[max(0, m.start() - 60):m.start()]
        if not re.search(r"[A-Za-z]{3,}\s*$", prefix):
            continue
        # For value-bearing parentheticals like "(RMSD <= 0.5)" vs "(Model-A 20 / 25)",
        # require an ordered initial-letter match in the preceding expansion phrase
        # (including the final base letter matching one of the last 2 words) so ordinary
        # parenthetical model/cohort stats aren't misread as acronym definitions.
        closer = clean[m.end():m.end() + 1]
        if closer not in (")", "]"):
            base = re.sub(r"(?:ases|s)$", "", acr) if len(acr) >= 4 else acr
            letters = [ch.lower() for ch in base if ch.isalpha()]
            prev_words = [w.lower() for w in re.findall(r"[A-Za-z]+", prefix)][-8:]
            if not letters or not prev_words:
                continue
            # Final acronym letter must appear in the last 2 words (initial or strong stem)
            if not any(w.startswith(letters[-1]) for w in prev_words[-2:]):
                continue
            # At least 2 acronym letters (or all if len==1) must match initials in order
            li = 0
            for w in prev_words:
                if li < len(letters) and w[0] == letters[li]:
                    li += 1
            if li < min(len(letters), 2):
                continue
        defs.setdefault(acr, m.start())
    return defs


def acr_variants(acr: str) -> list[str]:
    out = [acr]
    if acr.endswith("s") and len(acr) >= 4 and not acr.endswith("ss"):
        out.append(acr[:-1])
    return out


def find_used_before_defined(text: str, defs: dict[str, int]) -> list[dict]:
    """Flag acronyms used bare in prose earlier than their earliest parenthetical definition."""
    clean = strip_non_prose(text)
    masked_lines = []
    for ln in clean.splitlines(keepends=True):
        if ln.lstrip().startswith("#") or ln.lstrip().startswith("|"):
            masked_lines.append(" " * len(ln))
        else:
            masked_lines.append(INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), ln))
    masked = "".join(masked_lines)

    skip_short = {
        "OR", "ID", "NO", "IN", "AT", "US", "AM", "PM", "IS", "IT", "AS", "TO",
        "OF", "ON", "BY", "AI", "ML", "DNA", "RNA", "GC", "TM", "3D", "SE", "SD", "CI",
    }
    issues = []
    for acr, def_pos in sorted(defs.items()):
        if acr in skip_short:
            continue
        pat_parts = [re.escape(v) for v in acr_variants(acr)]
        pat = re.compile(rf"(?<![A-Za-z0-9_])(?:{'|'.join(pat_parts)})(?![A-Za-z0-9_])")
        for m in pat.finditer(masked):
            # Ignore acronym suffixes embedded inside capitalized proper tool names (e.g. `ToolX-MSA`)
            if m.start() > 0 and masked[m.start() - 1] == "-":
                if re.search(r"[A-Z][A-Za-z0-9]*-$", masked[max(0, m.start() - 30):m.start()]):
                    continue
            if m.start() + 5 < def_pos:
                first_line = clean[:m.start()].count("\n") + 1
                def_line = clean[:def_pos].count("\n") + 1
                if first_line < def_line:
                    issues.append({"acronym": acr, "first_used_line": first_line, "defined_line": def_line})
            break
    return issues


def check_acronyms(old_text: str, new_text: str) -> dict:
    old_defs = extract_defined_acronyms(old_text)
    new_defs = extract_defined_acronyms(new_text)
    new_def_variants = set()
    for a in new_defs:
        new_def_variants.update(acr_variants(a))
    new_clean = INLINE_CODE_RE.sub(" ", strip_non_prose(new_text))

    lost_definitions = []
    for acr in sorted(set(old_defs) - set(new_defs)):
        if any(v in new_def_variants for v in acr_variants(acr)):
            continue
        pat_parts = [re.escape(v) for v in acr_variants(acr)]
        if re.search(rf"(?<![A-Za-z0-9_])(?:{'|'.join(pat_parts)})(?![A-Za-z0-9_])", new_clean):
            lost_definitions.append(acr)

    used_before = find_used_before_defined(new_text, new_defs)

    return {
        "old_defined_count": len(old_defs),
        "new_defined_count": len(new_defs),
        "lost_definitions_still_used": lost_definitions,
        "used_before_defined": used_before,
    }


def _find_unbalanced_markup_with_fp(text: str) -> list[tuple[dict, tuple[str, str]]]:
    """Check balanced backticks, parens, brackets, bold `**`, and italic `*` per paragraph."""
    unbalanced: list[tuple[dict, tuple[str, str]]] = []
    for line_no, para in iter_paragraphs(text, body_only=False):
        fp_prefix = para[:60]

        def add_issue(issue: str) -> None:
            unbalanced.append(({"line": line_no, "issue": issue}, (issue, fp_prefix)))

        if para.count("`") % 2 != 0:
            add_issue("odd_backticks")
        # Strip inline code and complete Markdown links (broken links won't match MD_LINK_RE and remain caught)
        clean_p = MD_LINK_RE.sub(" ", INLINE_CODE_RE.sub("", para))
        if clean_p.count("(") != clean_p.count(")"):
            add_issue(f"unbalanced_parens ({clean_p.count('(')} vs {clean_p.count(')')})")
        if clean_p.count("[") != clean_p.count("]"):
            add_issue(f"unbalanced_brackets ({clean_p.count('[')} vs {clean_p.count(']')})")
        # Strip display math `$$...$$` and inline `$...$` before checking asterisks
        no_math = re.sub(r"\$\$[\s\S]+?\$\$", "", clean_p)
        no_math = re.sub(r"\$[^$\n]+\$", "", no_math)
        no_bullet = re.sub(r"^\s*\*\s+", "", no_math)
        no_esc = no_bullet.replace(r"\*", "")
        # Strip standalone statistical significance markers like `(*, P < 0.05; **, ...; ***, ...)`
        no_sig = re.sub(r"(?<=[\(\s,;])\*{1,3}(?=[\)\s,;:])", "", no_esc)
        # Decompose every asterisk run of length k into `k // 2` bold markers and `k % 2` italic markers
        # so valid nested `**bold *italic***` and `***bold italic***` balance cleanly.
        runs = [len(m.group(0)) for m in re.finditer(r"\*+", no_sig)]
        bold_cnt = sum(k // 2 for k in runs)
        italic_cnt = sum(k % 2 for k in runs)
        if bold_cnt % 2 != 0:
            add_issue(f"odd_bold_markers ({bold_cnt})")
        if italic_cnt % 2 != 0:
            add_issue(f"odd_italic_markers ({italic_cnt})")
    return unbalanced


def find_unbalanced_markup(text: str) -> list[dict]:
    """Check balanced backticks, parens, brackets, bold `**`, and italic `*` per paragraph."""
    return [item for item, _ in _find_unbalanced_markup_with_fp(text)]


def count_prose_spelling(word: str, prose: str) -> int:
    """Count word occurrences while skipping Title-Case proper nouns (e.g. `National Center`)."""
    count = 0
    for m in re.finditer(rf"\b{word}\b", prose, re.IGNORECASE):
        tok = m.group(0)
        if tok[0].isupper():
            before = prose[max(0, m.start() - 40):m.start()]
            if re.search(r"\b[A-Z][A-Za-z0-9\-]+[ \t]+$", before):
                continue
        count += 1
    return count


def count_em_dashes_prose(text: str) -> tuple[int, list[int]]:
    clean = strip_yaml_frontmatter(text)
    total = 0
    lines = []
    in_code = False
    for i, ln in enumerate(clean.splitlines(), 1):
        if ln.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        c = INLINE_CODE_RE.sub("", ln).count("—")
        if c:
            total += c
            lines.append(i)
    return total, lines


def check_hygiene(old_text: str, new_text: str) -> dict:
    old_em, _ = count_em_dashes_prose(old_text)
    new_em, new_em_lines = count_em_dashes_prose(new_text)

    density = compute_density(new_text)

    prose_only = INLINE_CODE_RE.sub(" ", strip_non_prose(new_text))
    mixed_spelling = []
    for uk, us in UK_US_PAIRS:
        n_uk = count_prose_spelling(uk, prose_only)
        n_us = count_prose_spelling(us, prose_only)
        if n_uk > 0 and n_us > 0:
            mixed_spelling.append({"uk": uk, "uk_count": n_uk, "us": us, "us_count": n_us})

    ai_hits = []
    # 1. Decorative horizontal rules (outside YAML frontmatter & code fences)
    in_code = False
    for i, ln in enumerate(strip_yaml_frontmatter(new_text).splitlines(), 1):
        if ln.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if not in_code and ln.strip() in ("---", "***", "___"):
            ai_hits.append({"line": i, "kind": "horizontal_rule", "match": ln.strip()})
    # 2. Phrase-level AI tells across joined paragraphs (catches wrapped patterns)
    for line_no, para in iter_paragraphs(new_text, body_only=False):
        clean_p = INLINE_CODE_RE.sub(" ", MD_LINK_RE.sub(" ", para))
        for kind, pat in AI_TELL_PATTERNS:
            for m in pat.finditer(clean_p):
                ai_hits.append({"line": line_no, "kind": kind, "match": m.group(0)[:60]})
    ai_hits.sort(key=lambda x: x["line"])

    old_unbal_pairs = _find_unbalanced_markup_with_fp(old_text)
    new_unbal_pairs = _find_unbalanced_markup_with_fp(new_text)
    old_unbal_fps = {fp for _, fp in old_unbal_pairs}
    new_unbal = [item for item, _ in new_unbal_pairs]
    newly_unbal = [item for item, fp in new_unbal_pairs if fp not in old_unbal_fps]

    return {
        "em_dashes_old": old_em,
        "em_dashes_new": new_em,
        "em_dash_lines": new_em_lines,
        "density": density,
        "body_max_sentence_words": density["body_max_sentence_words"],
        "body_sentences_gt_60w": density["body_sentences_gt_60w"],
        "mixed_uk_us_spelling": mixed_spelling,
        "ai_tell_hits": ai_hits,
        "old_markup_unbalanced_count": len(old_unbal_pairs),
        "markup_unbalanced": new_unbal,
        "new_markup_unbalanced": newly_unbal,
    }


def preflight_recommendations(hyg: dict, has_supp: bool) -> dict:
    d = hyg["density"]
    n_gt60 = len(d["body_sentences_gt_60w"])
    n_trig = len(d["dense_trigger_sentences"])
    needs_full_p1 = (
        d["parens_per_sentence"] > 1.85
        or d["mean_sentence_words"] > 36.0
        or d["sents_4plus_parens"] >= 12
        or d["sents_3plus_pvals"] >= 12
        or n_gt60 >= 3
    )

    if needs_full_p1:
        supp_note = "" if has_supp else " — create companion SUPPLEMENTARY.md (or SKIP only if standalone)"
        p1 = f"FULL (mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} parens/sent, {n_trig} dense sentences{supp_note})"
    elif not has_supp:
        p1 = f"SKIP (already lean: mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} parens/sent; no supplement)"
    elif n_trig > 0:
        p1 = f"TARGETED_OR_SKIP (already lean: mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} parens/sent; inspect only {n_trig} dense sentence(s) if Rule-2 bloat exists)"
    else:
        p1 = f"SKIP (already lean: mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} parens/sent, 0 triggers)"

    if d["mean_sentence_words"] > 36.0 or n_gt60 >= 3 or len(hyg["mixed_uk_us_spelling"]) > 0:
        p2 = "FULL (clarity, >60w sentences, or spelling consistency defects detected)"
    else:
        p2 = "SURGICAL (draft appears mechanically clean; fix only concrete defects & cross-doc consistency; zero lateral rewrites)"

    if hyg["em_dashes_new"] > 0 or len(hyg["ai_tell_hits"]) >= 3:
        p3 = f"FULL ({hyg['em_dashes_new']} em-dashes, {len(hyg['ai_tell_hits'])} AI-tell hits)"
    elif len(hyg["ai_tell_hits"]) > 0:
        p3 = f"SURGICAL ({len(hyg['ai_tell_hits'])} AI-tell hit(s); touch only flagged lines)"
    else:
        p3 = "SURGICAL_OR_SKIP (0 em-dashes, 0 AI-tell hits; scan only newly edited paragraphs)"

    return {
        "pass1_scidedense": p1,
        "pass2_sciwrite": p2,
        "pass3_humanizer": p3,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Pre-flight readiness & Layer-A integrity checker for paper-polish.")
    ap.add_argument("--preflight", action="store_true", help="Pre-flight readiness mode (no --old required)")
    ap.add_argument("--old", default=None, help="Baseline file path or git:<rev>:<path> (required unless --preflight)")
    ap.add_argument("--new", required=True, help="Draft file path or git:<rev>:<path>")
    ap.add_argument("--supp", action="append", default=[], help="Companion supplementary file(s)")
    ap.add_argument("--refs", default=None, help="Optional REFERENCES.md file")
    ap.add_argument("--show-all", action="store_true", help="Print all dense trigger sentences and warnings without truncation")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    if not args.preflight and not args.old:
        ap.error("--old is required unless --preflight is set")

    new_text = load_text(args.new)
    old_text = load_text(args.old) if args.old else new_text
    supp_text = "\n\n".join(load_text(p) for p in args.supp)
    refs_text = load_text(args.refs) if args.refs else None

    cites = check_citations(old_text, new_text, refs_text)
    xrefs = check_xrefs(old_text, new_text, supp_text)
    acros = check_acronyms(old_text, new_text)
    hyg = check_hygiene(old_text, new_text)
    recs = preflight_recommendations(hyg, has_supp=bool(args.supp))

    blockers = []
    preexisting = []
    warnings = []

    if cites["dropped_from_old"]:
        blockers.append(f"Dropped citations vs baseline: {cites['dropped_from_old']}")

    if cites["out_of_order_first_appearance"]:
        old_ooo_cited = set(cites["old_out_of_order_cited"])
        new_ooo_only = [x for x in cites["out_of_order_first_appearance"] if x["cited"] not in old_ooo_cited]
        if not args.preflight and not new_ooo_only:
            ooo_slice = cites["out_of_order_first_appearance"] if args.show_all else cites["out_of_order_first_appearance"][:5]
            preexisting.append(f"Out-of-order first-appearance citations (pre-existing): {ooo_slice}")
        else:
            items = new_ooo_only if (not args.preflight and new_ooo_only) else cites["out_of_order_first_appearance"]
            ooo_slice = items if args.show_all else items[:5]
            blockers.append(f"Out-of-order first-appearance citations: {ooo_slice}")

    if cites["unresolved_cites"]:
        new_unres = sorted(set(cites["unresolved_cites"]) - set(cites["old_unresolved_cites"]))
        if not args.preflight and not new_unres:
            preexisting.append(f"Unresolved citation numbers (pre-existing): {cites['unresolved_cites']}")
        else:
            blockers.append(f"Unresolved citation numbers not in REFERENCES: {new_unres or cites['unresolved_cites']}")

    if cites["uncited_refs"]:
        warnings.append(f"Uncited entries in REFERENCES: {cites['uncited_refs']}")

    if xrefs["dropped_figure_or_supp_refs"]:
        blockers.append(f"Dropped Figure/Supplementary cross-refs: {xrefs['dropped_figure_or_supp_refs']}")

    if xrefs["missing_supp_targets"]:
        newly_missing = sorted(set(xrefs["missing_supp_targets"]) - set(xrefs["old_missing_supp_targets"]))
        if not args.preflight and not newly_missing:
            preexisting.append(f"Cited Supplementary targets missing from --supp (pre-existing): {xrefs['missing_supp_targets']}")
        else:
            blockers.append(f"Cited Supplementary targets missing from --supp: {newly_missing or xrefs['missing_supp_targets']}")

    if hyg["markup_unbalanced"]:
        newly_unbal = hyg["new_markup_unbalanced"]
        if not args.preflight and not newly_unbal:
            preexisting.append(f"Unbalanced markdown/parens/brackets (pre-existing): {hyg['markup_unbalanced']}")
        else:
            blockers.append(f"Unbalanced markdown/parens/brackets on lines: {newly_unbal or hyg['markup_unbalanced']}")

    if acros["lost_definitions_still_used"]:
        # Deterministic Pass-1 regression: promote to BLOCKER in audit mode
        blockers.append(f"Acronyms defined in baseline but undefined in final: {acros['lost_definitions_still_used']}")

    if acros["used_before_defined"]:
        ubd = acros["used_before_defined"] if args.show_all else acros["used_before_defined"][:8]
        warnings.append(f"Acronyms used bare before earliest definition: {ubd}")
    if hyg["em_dashes_new"] > 0:
        warnings.append(f"Em-dashes remaining ({hyg['em_dashes_new']}) on lines: {hyg['em_dash_lines']}")
    if hyg["body_sentences_gt_60w"]:
        warnings.append(f"Body sentences >60 words ({len(hyg['body_sentences_gt_60w'])}; max {hyg['body_max_sentence_words']}w)")
    if hyg["mixed_uk_us_spelling"]:
        warnings.append(f"Mixed UK/US spelling pairs: {hyg['mixed_uk_us_spelling']}")
    if hyg["ai_tell_hits"]:
        ai_slice = hyg["ai_tell_hits"] if args.show_all else hyg["ai_tell_hits"][:8]
        warnings.append(f"Potential AI tells/rules ({len(hyg['ai_tell_hits'])}): {ai_slice}")

    verdict = "FAIL" if blockers else ("PASS_WITH_WARNINGS" if (warnings or preexisting) else "PASS")
    report = {
        "mode": "preflight" if args.preflight else "audit",
        "verdict": verdict,
        "preflight_recommendations": recs,
        "blockers": blockers,
        "preexisting": preexisting,
        "warnings": warnings,
        "citations": cites,
        "cross_references": xrefs,
        "acronyms": acros,
        "hygiene": hyg,
    }

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        d = hyg["density"]
        hdr = "Pre-Flight Readiness" if args.preflight else f"Layer-A Integrity Verdict: {verdict}"
        print(f"=== {hdr} ===")
        print(f"Density:    {d['body_words']:,} body words | {d['body_sentences']} sents (mean {d['mean_sentence_words']}w, max {d['body_max_sentence_words']}w, >60w: {len(d['body_sentences_gt_60w'])})")
        print(f"            {d['total_parens']} parens ({d['parens_per_sentence']}/sent; >=3: {d['sents_3plus_parens']}, >=4: {d['sents_4plus_parens']}) | >=3 P-vals: {d['sents_3plus_pvals']} (max {d['max_pvals_in_sentence']})")
        print(f"Citations:  {cites['old_unique']} -> {cites['new_unique']} unique ({cites['new_total_mentions']} mentions)"
              + (f" | refs={cites['refs_total']}" if cites["refs_total"] is not None else ""))
        print(f"Cross-refs: {xrefs['old_refs']} -> {xrefs['new_refs']} unique Fig/Supp targets")
        if not args.preflight:
            print(f"Acronyms:   {acros['old_defined_count']} -> {acros['new_defined_count']} defined"
                  f" | lost={acros['lost_definitions_still_used']}"
                  f" | used_before_def={len(acros['used_before_defined'])}")
        else:
            print(f"Acronyms:   {acros['new_defined_count']} defined | used_before_def={len(acros['used_before_defined'])}")
        print(f"Hygiene:    em-dashes {hyg['em_dashes_old']} -> {hyg['em_dashes_new']}"
              f" | mixed UK/US={len(hyg['mixed_uk_us_spelling'])}"
              f" | AI tells={len(hyg['ai_tell_hits'])}"
              f" | unbalanced={len(hyg['markup_unbalanced'])}")
        if args.preflight:
            print("\nRecommended Pass Scope:")
            print(f"  Pass 1 (scidedense): {recs['pass1_scidedense']}")
            print(f"  Pass 2 (sciwrite):   {recs['pass2_sciwrite']}")
            print(f"  Pass 3 (humanizer):  {recs['pass3_humanizer']}")
            if d["dense_trigger_sentences"]:
                limit = None if args.show_all else 20
                shown = d["dense_trigger_sentences"][:limit]
                suffix = "" if len(shown) == len(d["dense_trigger_sentences"]) else f", showing {len(shown)} (pass --show-all for all)"
                print(f"\nDense Trigger Sentences ({len(d['dense_trigger_sentences'])} total{suffix}):")
                for s in shown:
                    print(f"  - L{s['line']:3d} ({s['words']:2d}w, {s['parens']} parens, {s['pvals']} P): {s['preview']}")
        if blockers:
            print("\nBLOCKERS (NEW REGRESSIONS):")
            for b in blockers:
                print(f"  [!] {b}")
        if preexisting:
            print("\nPRE-EXISTING BASELINE ISSUES (not introduced by polish):")
            for p in preexisting:
                print(f"  [~] {p}")
        if warnings:
            print("\nWARNINGS:")
            for w in warnings:
                print(f"  [*] {w}")
        if not args.preflight and d["dense_trigger_sentences"]:
            limit = None if args.show_all else 15
            shown = d["dense_trigger_sentences"][:limit]
            suffix = "" if len(shown) == len(d["dense_trigger_sentences"]) else f", showing {len(shown)} (pass --show-all for all)"
            print(f"\nDense Trigger Sentences (>60w, >=4 parens, or >=3 P-vals; {len(d['dense_trigger_sentences'])} total{suffix}):")
            for s in shown:
                print(f"  - L{s['line']:3d} ({s['words']:2d}w, {s['parens']} parens, {s['pvals']} P): {s['preview']}")

    return 0 if args.preflight else (1 if blockers else 0)


if __name__ == "__main__":
    sys.exit(main())
