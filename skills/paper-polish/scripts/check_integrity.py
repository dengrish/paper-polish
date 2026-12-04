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
     brackets, bold `**`, and italic `*`), and separates NEW REGRESSIONS (-> BLOCKER) from
     PRE-EXISTING baseline issues (-> WARNING).

Usage:
  python3 check_integrity.py --preflight --new draft.md --supp SUPPLEMENTARY.md --refs REFERENCES.md
  python3 check_integrity.py --old git:HEAD:draft.md --new draft.md --supp SUPPLEMENTARY.md --refs REFERENCES.md
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CODE_FENCE_RE = re.compile(
    r"```.*?```|^[ \t]*~~~[^\n]*\r?\n.*?(?:^[ \t]*~~~[ \t]*\r?$|\Z)",
    re.DOTALL | re.MULTILINE,
)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
MD_LINK_RE = re.compile(r"\[[^\[\]\n]+\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_LINK_TEXT_RE = re.compile(r"\[([^\[\]\n]+)\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_REF_LINK_RE = re.compile(r"\[[^\[\]\n]*[^\d\s,\-–\[\]\n][^\[\]\n]*\]\[\s*(\d+)\s*\]")
MD_REF_DEF_RE = re.compile(
    r"(?m)^[ \t]*\[(\d+)\]:[ \t]*(?:<[^>\n]+>|(?:https?://|mailto:|/|#|\./|\.\./)\S+|\S+\.\S+)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\)))?[ \t]*\r?$"
)
BARE_URL_RE = re.compile(r"https?://[^\s<>)\]]+")
YAML_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HR_RE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")

# Numeric citation groups like [1], [1,2], [3–5], [1, 3-5, 12] (not followed by '(' for md links)
CITE_GROUP_RE = re.compile(r"\[(\s*\d+(?:\s*[,–\-]\s*\d+)*\s*)\](?!\()")

# Cross-references (singular & plural, incl. Extended Data, S-prefixed labels, uppercase/subpanel lists, Oxford commas)
# `_XID` prevents greedy `\d+` backtracking before digits/`%`/`×`/decimals/hyphenated modifiers while supporting `1A`, `1a–c`, `1a, b`, `1a and b`, `S1a–c`.
# `_XCONT_OK` stops plural `,`/`and` continuations from swallowing unrelated countable-noun/unit clauses (`and 20 cohorts`, `10 folds`, `10 mg/mL`, `37 °C`, `3 of which`).
_SUBPANEL_SEP = r"(?:[–\-][A-Za-z]|(?:,\s*and\s+|\s+and\s+|,\s*)[b-zB-Z](?![A-Za-z]))"
_XID = rf"S?\d+(?:[A-Za-z](?:{_SUBPANEL_SEP}+)?(?![0-9A-Za-z%×]|\.\d|-(?!S\d)[A-Za-z])|(?![0-9A-Za-z%×]|\.\d|-(?!S\d)[A-Za-z]))"
_XITEM = rf"{_XID}(?:\s*[–\-]\s*{_XID})?"
_XCONT_ADJ = (
    r"independent|additional|extra|total|distinct|unique|paired|matched|pooled|held-out|unseen|"
    r"external|primary|human|adult|healthy|cancer|tumor|tumour|clinical|control|biological|"
    r"technical|random|selected|tested|measured|evaluated|filtered|cleaned|significant|top|"
    r"bottom|first|last|other|more|new|different|separate|parallel|consecutive"
)
_XCONT_BLOCK_NOUNS = (
    r"cohorts?|samples?|donors?|patients?|cells?|variants?|sites?|loci|locus|genes?|peaks?|"
    r"studies|study|models?|blocks?|rows?|pairs?|tracks?|chromosomes?|tissues?|datasets?|lines?|"
    r"tumours?|tumors?|assays?|controls?|individuals?|subjects?|replicates?|experiments?|cases?|"
    r"trials?|features?|markers?|snps?|snvs?|indels?|reads?|hits?|tests?|mutations?|clusters?|"
    r"groups?|classes?|types?|points?|years?|months?|days?|hours?|minutes?|seconds?|events?|"
    r"elements?|regions?|proteins?|species|strains?|isolates?|phyla|clades?|folds?|bp|kb|Mb|Gb|pp|"
    r"pathways?|methods?|algorithms?|tools?|metrics?|scores?|measures?|variables?|parameters?|"
    r"factors?|targets?|receptors?|ligands?|enzymes?|complexes?|domains?|motifs?|exons?|introns?|"
    r"promoters?|enhancers?|isoforms?|transcripts?|alleles?|haplotypes?|genotypes?|phenotypes?|"
    r"traits?|diseases?|disorders?|cancers?|organs?|animals?|mice|rats|primates|humans|"
    r"participants?|volunteers?|centers?|centres?|hospitals?|clinics?|batches?|plates?|wells?|"
    r"lanes?|bins?|windows?|intervals?|steps?|epochs?|iterations?|runs?|seeds?|splits?|"
    r"permutations?|bootstraps?|simulations?|coverage|depth|enrichment|increase|decrease|"
    r"reduction|gain|loss|speedup|faster|higher|lower|"
    r"mg|ng|µg|ug|pg|kg|g|mL|ml|µL|µl|uL|ul|dL|dl|L|mM|µM|uM|nM|pM|fM|M|mol|mmol|µmol|umol|"
    r"nmol|pmol|kDa|Da|nm|µm|um|mm|cm|km|Hz|kHz|MHz|GHz|ms|min|hrs?|wks?|yrs?|"
    r"of\s+which|out\s+of"
)
_XCONT_OK = rf"(?!\s+(?:(?:{_XCONT_ADJ})\s+){{0,2}}(?:{_XCONT_BLOCK_NOUNS})\b|\s*(?:°[CF]?|Å|Ω))"
_XCOMMA_UNIT_GUARD = r"(?!(?<=\d[gLmshKVkMBxX])\s+(?:was|were|is|are|has|had|post|pre|after|before|later|ago|elapsed|total|applied|administered|added|injected|treated|temperature|weights?)\b)"
XREF_PLURAL_RE = re.compile(
    r"\b("
    r"Extended\s+Data\s+(?:Figs\.?|Figures|Tables)"
    r"|Supplementary\s+(?:Figs\.?|Figures|Tables|Notes)"
    r"|Supp\.?\s*(?:Figs\.?|Figures|Tables|Notes)"
    r"|Figs\.?|Figures|Tables"
    r")\s*"
    rf"({_XITEM}(?:\s*,\s*{_XITEM}{_XCOMMA_UNIT_GUARD}{_XCONT_OK})*(?:\s*(?:,\s*and\b|\band\b)\s*{_XITEM}{_XCONT_OK})?)"
)
XREF_SINGULAR_RE = re.compile(
    r"\b("
    r"Extended\s+Data\s+(?:Fig\.?|Figure|Table)"
    r"|Supplementary\s+(?:Fig\.?|Figure|Table|Note)"
    r"|Supp\.?\s*(?:Fig\.?|Figure|Table|Note)"
    r"|Fig\.?|Figure|Table"
    r")\s*"
    rf"({_XITEM})"
)

# Acronym definitions inside () or []:
# Matches (AUC), (AUCs; +0.138), (FDR: 5%), (RMSD <= 0.51 A), [LOOCV *R*²], [O/E], (mRNAs),
# (qPCR 90.1), (SuRE), (RNA-seq), (ChIP-seq), (Hi-C), (LoF), (GoF), (CpG), (IgG), (Treg),
# (CRISPRi), (CRISPRa), (RNAi), (t-SNE), (GTEx), (PCoA), (RT-qPCR), (DNase-seq), (MNase-seq),
# (SARS-CoV-2), (MS/MS), (LC-MS/MS), (T2DM), (miRNA), (IL-6)
MIXED_ACR_DEF_RE = re.compile(
    r"[\(\[]"
    r"("
    r"(?:[A-Z]{2,5}-)?[A-Z]{1,4}/[A-Z]{1,4}"
    r"|[a-z]{1,4}-?[A-Z][A-Za-z0-9\-]{1,10}s?"
    r"|[A-Z][a-z]{1,2}-?[A-Z][A-Za-z0-9\-]{0,8}s?"
    r"|[A-Z]{2,5}[a-z]{1,3}(?:-(?:[a-z]{2,5}|[A-Z0-9]{1,5})|[A-Z][A-Za-z0-9\-]{0,5})?"
    r"|T(?:regs?|h\d+)"
    r"|[A-Z]{1,4}\d+[A-Z][A-Za-z0-9\-]{0,5}"
    r"|[A-Z]{2,8}(?:-(?:[a-z]{1,2}[A-Z][A-Za-z0-9]{0,5}|[A-Z][A-Za-z0-9]{0,5}|[A-Z0-9]{1,5}|[a-z]{2,5})){0,2}(?:ases|s|i|a)?"
    r"|[A-Z]{2,5}\d+"
    r")"
    r"(?=[\)\];,]|:(?!\d)|\s+(?:[≤≥=<>~±\d\*]|versus\b|vs\b))"
)

PVAL_RE = re.compile(
    r"(?:\*[Pp]\*|(?<![</])\b[Pp])(?:_(?:\{[A-Za-z0-9\-]+\}|[A-Za-z0-9\-]+)|<sub>[^<\n]+</sub>)?\s*(?:[=>≤≥]|<(?![A-Za-z/]))"
)

NON_BODY_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(?:"
    r"(?:online\s+|star\s*[★*]?\s*|materials\s+and\s+|experimental\s+)?methods\b"
    r"|(?:main\s+)?figure\s+legends?\b"
    r"|extended\s+data\b"
    r"|supporting\s+information\b"
    r"|supplementary\s+(?:information|materials?)\b"
    r"|references\b|bibliography\b"
    r"|acknowledg(?:e?ments?)?\b"
    r"|author\s+contributions?\b"
    r"|competing\s+(?:financial\s+)?interests?\b"
    r"|declaration\s+of\s+interests?\b"
    r"|data\s+(?:and\s+code\s+)?availability\b"
    r"|code\s+availability\b"
    r"|resource\s+availability\b"
    r"|reporting\s+summary\b"
    r"|funding\b"
    r"|ethics(?:\s+(?:statement|declarations?))?\b"
    r")",
    re.IGNORECASE,
)
REFERENCES_HEADING_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:references|bibliography)\b", re.IGNORECASE)

# UK vs US spelling families (grouped by stem so cross-inflection mixes like `tumour` + `tumors` are caught)
UK_US_FAMILIES: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("defence", "defences"), ("defense", "defenses")),
    (("analyse", "analysed", "analysing"), ("analyze", "analyzed", "analyzing")),
    (("catalogue", "catalogues"), ("catalog", "catalogs")),
    (("favour", "favoured", "favouring"), ("favor", "favored", "favoring")),
    (("behaviour", "behaviours"), ("behavior", "behaviors")),
    (("modelling", "modelled"), ("modeling", "modeled")),
    (("labelled", "unlabelled", "labelling"), ("labeled", "unlabeled", "labeling")),
    (("centre", "centred", "centring"), ("center", "centered", "centering")),
    (("colour", "colours"), ("color", "colors")),
    (("tumour", "tumours"), ("tumor", "tumors")),
    (("visualise", "visualised"), ("visualize", "visualized")),
    (("summarise", "summarised"), ("summarize", "summarized")),
    (("characterise", "characterised"), ("characterize", "characterized")),
    (("organise", "organised"), ("organize", "organized")),
    (("optimise", "optimised"), ("optimize", "optimized")),
    (("prioritise", "prioritised"), ("prioritize", "prioritized")),
    (("normalise", "normalised", "normalisation"), ("normalize", "normalized", "normalization")),
    (("generalise", "generalised", "generalisation"), ("generalize", "generalized", "generalization")),
    (("specialise", "specialised"), ("specialize", "specialized")),
    (("homologue", "homologues"), ("homolog", "homologs")),
    (("orthologue", "orthologues"), ("ortholog", "orthologs")),
    (("neighbour", "neighbours", "neighbouring"), ("neighbor", "neighbors", "neighboring")),
    (("artefact", "artefacts"), ("artifact", "artifacts")),
    (("titre", "titres"), ("titer", "titers")),
    (("fibre", "fibres"), ("fiber", "fibers")),
    (("localise", "localised"), ("localize", "localized")),
    (("recognise", "recognised"), ("recognize", "recognized")),
    (("minimise", "minimised"), ("minimize", "minimized")),
    (("maximise", "maximised"), ("maximize", "maximized")),
    (("stabilise", "stabilised"), ("stabilize", "stabilized")),
    (("standardise", "standardised"), ("standardize", "standardized")),
]
UK_US_PAIRS = [(u, s) for uks, uss in UK_US_FAMILIES for u, s in zip(uks, uss)]

# High-signal AI tells worth flagging for inspection
AI_TELL_PATTERNS = [
    ("staged_opener", re.compile(r"\b(Strikingly|Remarkably|Importantly|Crucially|Notably|Fascinatingly|Intriguingly)\b,")),
    ("not_x_but_y", re.compile(r"\bnot\s+(?:just|only|merely)\b[^.?!]{1,120}\bbut\b", re.IGNORECASE)),
    ("neither_nor_but", re.compile(r"\bneither\b[^.?!]{1,100}\bnor\b[^.?!]{1,100}\bbut\b", re.IGNORECASE)),
    ("stock_ai_word", re.compile(r"\b(underscores?|showcases?|testament to|tapestry|delves?|pivotal|paramount|operates as|serves as)\b", re.IGNORECASE)),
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
    t = MD_LINK_TEXT_RE.sub(r"\1", t)
    return t


def _clean_heading_text(raw: str) -> str:
    return re.sub(r"[*_`]+", "", raw).strip()


def _fence_toggle(s: str, fence_char: str | None) -> tuple[bool, str | None]:
    """Track CommonMark ``` and ~~~ code fences; returns (is_fence_line, new_fence_char)."""
    if fence_char is None:
        if s.startswith("```"):
            return (True, None if s.count("```") >= 2 else "```")
        if s.startswith("~~~"):
            return (True, None if s.count("~~~") >= 2 else "~~~")
        return (False, None)
    if s.startswith(fence_char):
        return (True, None)
    return (False, fence_char)


def strip_references_section(text: str) -> str:
    """Mask embedded References / Bibliography sections (#/##/###) with empty lines to preserve 1-based line numbers."""
    out: list[str] = []
    skip_level: int | None = None
    fence_char: str | None = None
    for ln in text.splitlines(keepends=True):
        s = ln.strip()
        is_fence, fence_char = _fence_toggle(s, fence_char)
        if is_fence:
            out.append("\n" if (skip_level is not None and ln.endswith("\n")) else ("" if skip_level is not None else ln))
            continue
        if fence_char is None:
            m = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
            if m:
                lvl = len(m.group(1))
                sec = _clean_heading_text(m.group(2))
                if skip_level is not None and lvl <= skip_level:
                    skip_level = None
                if skip_level is None and REFERENCES_HEADING_RE.match(sec):
                    skip_level = lvl
        if skip_level is not None:
            out.append("\n" if ln.endswith("\n") else "")
        else:
            out.append(ln)
    return "".join(out)


LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
FENCED_DIV_OPEN_RE = re.compile(r"^:{3,}\s*(?:\{[^}]*\}|[A-Za-z][\w-]*)")
FENCED_DIV_CLOSE_RE = re.compile(r"^:{3,}\s*$")
INLINE_NON_BODY_PARA_RE = re.compile(
    r"^(?:"
    r"!\[|"
    r"\*{1,2}(?:Extended\s+Data\s+|Supplementary\s+|Supp\.?\s*)?(?:Figure|Fig\.?|Table)\s+S?\d+[A-Za-z]?(?:\*{1,2}\s*[.:|—–]|\s*[.:|—–])|"
    r"\*(?:Abbreviations|Note|Notes)\s*[:.]|"
    r"\*Dimensions\b[^\n]*Abbreviations:|"
    r"\*[†‡]|"
    r"(?:Abbreviations|Note|Notes|Correspondence):|"
    r"\*\*Correspondence:|"
    r"[†‡]|"
    r"\*?e-mail:|"
    r"[¹²³⁴⁵⁶⁷⁸⁹][A-Z]|"
    r"\*\*[A-Z][a-z]+(?:\s+[A-Z]\.?|\s+[A-Za-z\-]+)+\*\*[¹²³⁴⁵⁶⁷⁸⁹]"
    r")",
    re.IGNORECASE,
)


def iter_paragraphs(text: str, body_only: bool = False) -> list[tuple[int, str]]:
    """
    Group consecutive prose lines into paragraphs, returning (start_line_1based, joined_text).
    Handles both unwrapped 1-line paragraphs and hard-wrapped (80-column) Markdown cleanly.
    When `body_only=True`, excludes Methods/Legends/References sections (H2/H3 anchored),
    Pandoc fenced figure divs (`:::figure ... :::`), inline figure/table legends, table
    footnotes, and author affiliation/correspondence lines.
    """
    clean = strip_yaml_frontmatter(text)
    paras: list[tuple[int, str]] = []
    buf: list[str] = []
    start_line = 0
    skip_level: int | None = None
    fence_char: str | None = None
    in_fenced_div = False
    in_blockquote = False

    def flush() -> None:
        nonlocal buf, start_line, in_blockquote
        if buf:
            joined = " ".join(buf)
            if not (body_only and INLINE_NON_BODY_PARA_RE.match(joined)):
                paras.append((start_line, joined))
            buf = []
            start_line = 0
        in_blockquote = False

    for idx, ln in enumerate(clean.splitlines(), 1):
        s = ln.strip()
        is_fence, fence_char = _fence_toggle(s, fence_char)
        if is_fence:
            flush()
            continue
        if fence_char is not None:
            continue
        if body_only:
            if not in_fenced_div and FENCED_DIV_OPEN_RE.match(s):
                flush()
                in_fenced_div = True
                continue
            if in_fenced_div:
                if FENCED_DIV_CLOSE_RE.match(s):
                    in_fenced_div = False
                continue
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
        if m:
            flush()
            if body_only:
                lvl = len(m.group(1))
                sec = _clean_heading_text(m.group(2))
                if skip_level is not None and lvl > skip_level:
                    continue
                if (lvl >= 2 and NON_BODY_HEADING_RE.match(sec)) or (lvl == 1 and REFERENCES_HEADING_RE.match(sec)):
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
        if not s or s.startswith("|") or _HR_RE.match(s):
            flush()
            continue
        if body_only and s.startswith("!["):
            flush()
            continue
        if s.startswith(">"):
            if not in_blockquote:
                flush()
                in_blockquote = True
                start_line = idx
            buf.append(re.sub(r"^>\s?", "", s))
            continue
        if in_blockquote:
            flush()
        if LIST_ITEM_RE.match(ln):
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
        r"\b(Fig|Figs|Supplementary|Supp|Extended|vs|Dr|Prof|No|Eq|Ref|Refs|ref|refs|Tab|Sec|vol|sp|subsp|var|cf|ca|approx|min|max|p|pp|ed|eds|St)\.",
        r"\1<DOT>",
        clean,
    )
    # Protect `et al.` unless followed by a capitalized new sentence
    sent_text = re.sub(r"\bal\.(?=\s*(?:\[|\(|\d|,|[a-z]))", "al<DOT>", sent_text)
    sent_text = re.sub(r"\b(i\.e|e\.g|s\.d|s\.e\.m|n\.s|U\.S|U\.K)\.", lambda m: m.group(0).replace(".", "<DOT>"), sent_text, flags=re.IGNORECASE)
    sent_text = re.sub(r"(\*[A-Z])\.(\*?\s+\*?[a-z])", r"\1<DOT>\2", sent_text)
    sent_text = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", sent_text)
    raw = [
        s.strip()
        for s in re.split(r"(?:(?<=[.!?])|(?<=[.!?]\))|(?<=[.!?][\"”]))\s+(?=[A-Z0-9`*\(\"“α-ωΑ-Ω]|[a-z]{1,3}[A-Z])", sent_text)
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


_ENTITY_LABEL_RE = re.compile(
    r"\b(?:Table|Fig\.?|Figure|Phase|Type|Stage|Cohort|Group|Mode|Step|Note|Tier|Fold|Model|"
    r"Experiment|Class|Arm|Grade|Cluster|Version|v|Part|Section|Chapter|Panel|Chromosome|Chr)\s+$",
    re.IGNORECASE,
)
_STAT_BEFORE_NUM_RE = re.compile(
    r"\b(?:median|mean|average|avg|IQR|CI|CIs|OR|HR|RR|beta|β|slope|effect|rate|score|auc|auroc|r|rho|ρ|tau|τ)\s*(?:[=:~]\s*)?$",
    re.IGNORECASE,
)


def parse_citations(text: str) -> list[int]:
    # Discover Markdown reference-link definitions `[N]: <url>` across the whole file
    # (including under ## References) before masking embedded ## References prose.
    full_no_code = CODE_FENCE_RE.sub(" ", strip_yaml_frontmatter(text))
    defined_ref_links = set(MD_REF_DEF_RE.findall(full_no_code))
    body_text = strip_references_section(text)
    clean = INLINE_CODE_RE.sub(" ", strip_non_prose(body_text))
    if defined_ref_links:
        clean = MD_REF_DEF_RE.sub(" ", clean)
        clean = MD_REF_LINK_RE.sub(
            lambda m: " " if m.group(1) in defined_ref_links else m.group(0),
            clean,
        )
    out: list[int] = []
    for m in CITE_GROUP_RE.finditer(clean):
        grp = m.group(1)
        # Reject closed numeric intervals like [0, 1], year ranges like [2020–2024], CI/IQR intervals,
        # straddling statistical point-estimate intervals (`Median 45 [32, 58]`), or padded brackets.
        if not grp or grp[0].isspace() or grp[-1].isspace():
            continue
        nums = [int(x) for x in re.findall(r"\d+", grp)]
        if any(x == 0 or x > 500 for x in nums):
            continue
        before = clean[max(0, m.start() - 40):m.start()]
        if ("," in grp or "–" in grp or "-" in grp):
            if re.search(r"\b(?:CI|CIs|IQR|interval|range)\s*[:=,]?\s*$", before, re.IGNORECASE):
                continue
            if len(nums) == 2 and nums[0] < nums[1]:
                m_prev = re.search(r"(?<![A-Za-z0-9_])(-?\d+(?:\.\d+)?)(%?)\s+$", before)
                if m_prev and nums[0] <= float(m_prev.group(1)) <= nums[1]:
                    pre_num = before[:m_prev.start()]
                    if not _ENTITY_LABEL_RE.search(pre_num) and (
                        m_prev.group(2) == "%"
                        or "." in m_prev.group(1)
                        or m_prev.group(1).startswith("-")
                        or _STAT_BEFORE_NUM_RE.search(pre_num)
                    ):
                        continue
        for part in re.split(r"\s*,\s*", grp.strip()):
            rng = re.split(r"\s*[–\-]\s*(?=S?\d)", part)
            if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit():
                a, b = int(rng[0]), int(rng[1])
                if 0 < a <= b <= 500 and (b - a) <= 50:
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
        refs_clean = CODE_FENCE_RE.sub("", strip_yaml_frontmatter(refs_text))
        for ln in refs_clean.splitlines():
            m = re.match(r"^\s*(?:[-*]\s+)?(?:\*{0,2})(?:\[(\d+)\]\.?|(\d+)(?:\\\.|[.)]))(?:\*{0,2})\s+\S", ln)
            if m:
                rid = int(m.group(1) or m.group(2))
                if 1 <= rid <= 500:
                    ref_ids.add(rid)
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
    if low.startswith("supplementary fig") or re.match(r"^supp\.?\s*fig", low):
        return "Supplementary Fig."
    if low.startswith("supplementary table") or re.match(r"^supp\.?\s*table", low):
        return "Supplementary Table"
    if low.startswith("supplementary note") or re.match(r"^supp\.?\s*note", low):
        return "Supplementary Note"
    if low.startswith("table"):
        return "Table"
    return "Fig."


def _add_xref_spec(bases: set[str], prefix: str, nums_spec: str) -> None:
    def norm_label(pref: str, s_flag: str, num: int) -> str:
        # Canonicalize `Table S1`, `Supplementary Table S1`, and `Supplementary Table 1` identically
        # (and likewise `Fig. S1` == `Supplementary Fig. S1` == `Supplementary Fig. 1`).
        if s_flag:
            if pref == "Table":
                pref = "Supplementary Table"
            elif pref == "Fig.":
                pref = "Supplementary Fig."
        return f"{pref} {num}"

    for part in re.split(r"\s*(?:,\s*and\b|,|\band\b)\s*", nums_spec):
        part = part.strip()
        if not part:
            continue
        rng = re.split(r"\s*[–\-]\s*(?=S?\d)", part)
        if len(rng) == 2:
            a_m = re.match(r"^(S?)(\d+)", rng[0])
            b_m = re.match(r"^(S?)(\d+)", rng[1])
            if a_m and b_m:
                s_flag = a_m.group(1) or b_m.group(1)
                a, b = int(a_m.group(2)), int(b_m.group(2))
                if 0 < a <= b:
                    if (b - a) <= 50:
                        for k in range(a, b + 1):
                            bases.add(norm_label(prefix, s_flag, k))
                    else:
                        bases.add(norm_label(prefix, s_flag, a))
                        bases.add(norm_label(prefix, s_flag, b))
                    continue
        num_m = re.match(r"^(S?)(\d+)", part)
        if num_m:
            bases.add(norm_label(prefix, num_m.group(1), int(num_m.group(2))))


def extract_xref_bases(text: str, strip_inline_code: bool = True) -> set[str]:
    """Extract canonical base targets (ignoring YAML/HTML comments/code fences/## References, keeping link labels)."""
    no_refs = strip_references_section(strip_yaml_frontmatter(text))
    clean = MD_LINK_TEXT_RE.sub(r"\1", CODE_FENCE_RE.sub(" ", no_refs))
    if strip_inline_code:
        clean = INLINE_CODE_RE.sub(" ", clean)
    bases: set[str] = set()
    # Match plural multi-number specs first, masking them so singular regex doesn't re-match inside them
    occupied: list[tuple[int, int]] = []
    for m in XREF_PLURAL_RE.finditer(clean):
        occupied.append((m.start(), m.end()))
        _add_xref_spec(bases, canonical_xref_prefix(m.group(1)), m.group(2))
    for m in XREF_SINGULAR_RE.finditer(clean):
        if any(s <= m.start() < e for s, e in occupied):
            continue
        _add_xref_spec(bases, canonical_xref_prefix(m.group(1)), m.group(2))
    return bases


SUPP_FIG_HEADING_RE = re.compile(
    r"(?m)^(?:#{1,4}\s+(?:\*{1,2})?(?:\d+(?:\.\d+)*\.?\s+)?|\*{1,2})(?:(?:Supplementary|Supp\.?)\s+(?:Fig\.?|Figure)\s+S?\d+[A-Za-z]?|(?:Fig\.?|Figure)\s*S\d+[A-Za-z]?)\b",
    re.IGNORECASE,
)


def find_missing_supp_targets(bases: set[str], supp_text: str) -> list[str]:
    if not supp_text:
        return []
    missing = []
    supp_norm = re.sub(r"\s+", " ", supp_text)
    supp_bases = extract_xref_bases(supp_text, strip_inline_code=False)
    supp_has_figs = bool(SUPP_FIG_HEADING_RE.search(supp_text))
    for lbl in sorted(bases):
        is_supp_target = (
            lbl.startswith("Supplementary Table")
            or lbl.startswith("Supplementary Note")
            or (supp_has_figs and lbl.startswith("Supplementary Fig."))
        )
        if is_supp_target:
            if lbl in supp_bases:
                continue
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


def _clean_for_acronyms(text: str) -> str:
    """Strip YAML/comments/code fences/## References and mask inline code preserving offsets and line numbers."""
    t = strip_non_prose(strip_references_section(text))
    return INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), t)


_ACR_STOPWORDS = frozenset({
    "a", "an", "the", "of", "in", "on", "to", "for", "by", "with", "from", "at",
    "as", "and", "or", "is", "are", "was", "were", "be", "this", "that", "these",
    "those", "its", "their", "our", "each", "all", "into", "over", "via", "per",
    "we", "they", "it",
})
_LATIN_IN_NEXT = frozenset({"situ", "vitro", "vivo", "silico", "utero", "planta", "ovo", "nucleo"})


def _valid_acr_start(prev_words: list[str], start_wi: int, letters: list[str]) -> bool:
    """Allow starting an expansion on any content word, leading `the` for >=4-letter acronyms, or Latin `in <X>`."""
    w = prev_words[start_wi]
    if w not in _ACR_STOPWORDS:
        return True
    if w == "the" and len(letters) >= 4:
        return True
    if w == "in" and start_wi + 1 < len(prev_words) and prev_words[start_wi + 1] in _LATIN_IN_NEXT:
        return True
    return False


def _distinct_prefix_assign(segs: list[str], words: list[str]) -> bool:
    """Return True iff each segment in `segs` can match `w.startswith(seg)` on a distinct word index."""
    if len(segs) > len(words):
        return False
    cands = [[i for i, w in enumerate(words) if w.startswith(seg)] for seg in segs]
    if any(not c for c in cands):
        return False
    order = sorted(range(len(segs)), key=lambda k: len(cands[k]))
    used: set[int] = set()

    def backtrack(idx: int) -> bool:
        if idx == len(order):
            return True
        for wi in cands[order[idx]]:
            if wi not in used:
                used.add(wi)
                if backtrack(idx + 1):
                    return True
                used.remove(wi)
        return False

    return backtrack(0)


def _best_ordered_match(
    words: list[str],
    start_wi: int,
    letters: list[str],
    require_first_initial: bool = True,
) -> tuple[int, int, int, int] | None:
    """
    Find an ordered subsequence match of `letters` in `words[start_wi:]` maximizing
    `(content_init_hits, distinct_words, last_wi, last_was_init)`.
    Returns None if not all `letters` can be matched in order.
    """
    if require_first_initial and not words[start_wi].startswith(letters[0]):
        return None
    n_let = len(letters)
    n_words = len(words)
    memo: dict[tuple[int, int, int], tuple[int, int, int, int] | None] = {}

    def dfs(li: int, wi: int, ci: int) -> tuple[int, int, int, int] | None:
        if li == n_let:
            return (0, 0, -1, 0)
        if wi >= n_words:
            return None
        key = (li, wi, ci)
        if key in memo:
            return memo[key]
        best: tuple[int, int, int, int] | None = None
        w = words[wi]
        if li == 0 and require_first_initial:
            pos = 0 if (ci == 0 and w.startswith(letters[0])) else -1
        else:
            pos = w.find(letters[li], ci)
        if pos != -1:
            sub = dfs(li + 1, wi, pos + 1)
            if sub is not None:
                add_cinit = 1 if (pos == 0 and w not in _ACR_STOPWORDS) else 0
                add_word = 1 if ci == 0 else 0
                last_wi = wi if sub[2] == -1 else sub[2]
                last_init = (1 if pos == 0 else 0) if sub[2] == -1 else sub[3]
                best = (sub[0] + add_cinit, sub[1] + add_word, last_wi, last_init)
        if not (li == 0 and require_first_initial) and wi + 1 < n_words:
            sub2 = dfs(li, wi + 1, 0)
            if sub2 is not None and (best is None or sub2 > best):
                best = sub2
        memo[key] = best
        return best

    return dfs(0, start_wi, 0)


def extract_defined_acronyms(text: str) -> dict[str, int]:
    """Return acronym -> character offset of earliest parenthetical definition in prose."""
    clean = _clean_for_acronyms(text)
    defs: dict[str, int] = {}
    for m in MIXED_ACR_DEF_RE.finditer(clean):
        acr = m.group(1)
        if len(acr) < 2:
            continue
        # Ensure an expansion phrase in the current sentence/paragraph precedes '(' or '['
        # (allow single `\n` line wraps in 80-col Markdown and trailing bold/italic/quote markers)
        prefix = re.split(r"[.!?;\)\]]|\n[ \t]*\n", clean[max(0, m.start() - 130):m.start()])[-1]
        if not re.search(r"[A-Za-z]+(?:[\s\-]+\d+)?[*_\"'”’]*\s*$", prefix):
            continue
        # Unified matcher for both plain `(ACR)` and value-bearing `(ACR = ...)`, `(ACR; ...)`, `(ACR: ...)`:
        # rejects non-defining parentheticals (`by the sequence aligner (BLAST)`, `public consortium data (ENCODE)`,
        # `on an unseen cohort (AUC = 0.85)`, `standard threshold (FDR < 0.05)`, `deep learning methods (LLM)`,
        # `standard statistical tests (TSS)`) while supporting initialisms (incl. internal stopwords `LOD`/`IBD`/`GOF`/`ANOVA`,
        # `The ... (TCGA)`, Latin `in situ/vitro (ISH/IVF)`), reversed immune labels (`Treg`/`TCM`/`TEM`),
        # literal-prefix phrases (`the WASP2 pipeline (WASP2)`), slash-tandem (`MS/MS`, `LC-MS/MS`, `O/E`),
        # numbered compounds (`IL-6`), camelCase (`microRNA (miRNA)`), and syllabic/hyphenated forms (`Hi-C`, `SuRE`, `GTEx`, `PCoA`, `t-SNE`, `snATAC-seq`).
        if len(acr) >= 4:
            base = re.sub(r"(?:ases|s)$", "", acr)
        elif len(acr) == 3 and acr.endswith("s") and acr[-2].isupper():
            base = acr[:-1]
        else:
            base = acr
        base_for_letters = re.sub(r"([A-Z]{2,4})/\1$", r"\1", base)
        letters = [ch.lower() for ch in base_for_letters if ch.isalpha()]
        prev_words: list[str] = []
        for tok in re.findall(r"[A-Za-z]+", prefix):
            for part in re.split(r"(?<=[a-z])(?=[A-Z])", tok):
                if part:
                    prev_words.append(part.lower())
        prev_words = prev_words[-14:]
        if not letters or not prev_words:
            continue

        content_words = [w for w in prev_words if w not in _ACR_STOPWORDS]
        if not content_words:
            continue
        local_content = content_words[-6:]
        span_limit = max(len(letters) + 4, 8)

        # 1. Exact/stem token already present in local preceding content words (`WASP2 ... (WASP2)`, `CRISPR-... (CRISPR-Cas9)`, `DNase ... (DNase-seq)`)
        acr_parts = [p.lower() for p in re.split(r"[-/]", base) if len(p) >= 2]
        literal_hit = base.lower() in local_content or any(
            len(p) >= 4 and any(w.startswith(p) for w in local_content) for p in acr_parts
        )
        if not literal_hit:
            # 2. Ordered word-initial initialism across `prev_words` (allowing internal stopwords, leading `the` for len>=4, Latin `in X`)
            ordered_init_ok = False
            for start_wi, sw in enumerate(prev_words):
                if len(prev_words) - start_wi > span_limit:
                    continue
                if not sw.startswith(letters[0]) or not _valid_acr_start(prev_words, start_wi, letters):
                    continue
                li = 0
                c_inits = 0
                last_wi = start_wi
                for wi in range(start_wi, len(prev_words)):
                    if li < len(letters) and prev_words[wi][0] == letters[li]:
                        if prev_words[wi] not in _ACR_STOPWORDS:
                            c_inits += 1
                        last_wi = wi
                        li += 1
                if (
                    li == len(letters)
                    and c_inits >= min(len(letters), 2)
                    and last_wi >= len(prev_words) - 2
                    and (sw != "the" or (c_inits >= len(letters) - 1 and last_wi == len(prev_words) - 1))
                ):
                    ordered_init_ok = True
                    break

            # 3. Ordered syllabic/portmanteau/hyphenated match anchored at a valid starting word initial
            syllabic_ok = False
            if not ordered_init_ok:
                for start_wi, sw in enumerate(prev_words):
                    if len(prev_words) - start_wi > span_limit:
                        continue
                    if not sw.startswith(letters[0]) or not _valid_acr_start(prev_words, start_wi, letters):
                        continue
                    res = _best_ordered_match(prev_words, start_wi, letters, require_first_initial=True)
                    if res is None:
                        continue
                    c_inits, d_words, last_wi, last_init = res
                    if d_words < min(len(letters), 2) or c_inits < 2 or last_wi < len(prev_words) - 2:
                        continue
                    if sw == "the" and not (c_inits >= 3 and last_wi == len(prev_words) - 1):
                        continue
                    if base.isupper() and len(letters) <= 3:
                        # Tight 2-word syllabic allowance for 3-letter all-caps (`DNA`, `RNA`, `ATP`, `PGS`, `IQR`)
                        if start_wi < len(prev_words) - 2:
                            continue
                        if last_init == 0 and prev_words[last_wi].endswith("s") and letters[-1] == "s":
                            continue
                    syllabic_ok = True
                    break
                # Hyphenated mixed-case fallback (`chromosome conformation capture (Hi-C)`)
                if not syllabic_ok and "-" in acr and not base.isupper():
                    upper_anchors = {ch.lower() for ch in base if ch.isupper()}
                    if any(w[0] in upper_anchors for w in local_content):
                        res = _best_ordered_match(local_content, 0, letters, require_first_initial=False)
                        if res is not None and res[1] >= min(len(letters), 2) and res[2] >= len(local_content) - 2:
                            syllabic_ok = True
                # Single-word numbered-compound fallback (`interleukin-6 (IL-6)`, `interferon-1 (IFN-1)`)
                if not syllabic_ok and re.search(r"-\d+$", base) and prev_words[-1] not in _ACR_STOPWORDS:
                    num_sfx = re.search(r"-(\d+)$", base).group(1)
                    if re.search(rf"[\s\-]+{re.escape(num_sfx)}[*_\"'”’]*\s*$", prefix):
                        res = _best_ordered_match([prev_words[-1]], 0, letters, require_first_initial=True)
                        if res is not None:
                            syllabic_ok = True

            # 4. Reversed immune-cell labels (`regulatory T (Treg)`, `central memory CD4+ T (TCM)`, `effector memory CD8+ T (TEM)`)
            reversed_prefix = False
            if not ordered_init_ok and not syllabic_ok:
                rev_segs = [seg.lower() for seg in re.findall(r"[A-Z][a-z]*", base)]
                if len(rev_segs) == 1 and len(base) >= 3 and base[0].isupper() and base[1:].islower():
                    rev_segs = [base[0].lower(), base[1:].lower()]
                if (
                    len(rev_segs) >= 2
                    and (not base.isupper() or rev_segs[0] in local_content)
                    and _distinct_prefix_assign(rev_segs, local_content)
                ):
                    reversed_prefix = True

            if not (ordered_init_ok or syllabic_ok or reversed_prefix):
                continue
        defs.setdefault(acr, m.start())
    return defs


def acr_variants(acr: str) -> list[str]:
    out = [acr]
    if acr.endswith("s") and not acr.endswith("ss") and (len(acr) >= 4 or (len(acr) == 3 and acr[-2].isupper())):
        out.append(acr[:-1])
    return out


def acr_usage_variants(acr: str) -> list[str]:
    """Usage variants for bare-prose lookups: includes plural `ACRs` for singular-defined acronyms (`SNP` -> `SNPs`)."""
    out = acr_variants(acr)
    if not acr.endswith("s") and len(acr) >= 2 and acr[-1].isalnum():
        out.append(acr + "s")
    return out


def find_used_before_defined(text: str, defs: dict[str, int]) -> list[dict]:
    """Flag acronyms used bare in prose earlier than their earliest parenthetical definition."""
    clean = _clean_for_acronyms(text)
    masked_lines = []
    in_fenced_div = False
    in_inline_non_body = False
    for ln in clean.splitlines(keepends=True):
        s = ln.strip()
        if not in_fenced_div and FENCED_DIV_OPEN_RE.match(s):
            in_fenced_div = True
            in_inline_non_body = False
            masked_lines.append(" " * len(ln))
            continue
        if in_fenced_div:
            if FENCED_DIV_CLOSE_RE.match(s):
                in_fenced_div = False
            masked_lines.append(" " * len(ln))
            continue
        if not s or ln.lstrip().startswith("#") or ln.lstrip().startswith("|"):
            in_inline_non_body = False
            masked_lines.append(" " * len(ln) if (ln.lstrip().startswith("#") or ln.lstrip().startswith("|")) else ln)
            continue
        if INLINE_NON_BODY_PARA_RE.match(s):
            in_inline_non_body = True
            masked_lines.append(" " * len(ln))
            continue
        if in_inline_non_body:
            masked_lines.append(" " * len(ln))
            continue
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
        pat_parts = [re.escape(v) for v in acr_usage_variants(acr)]
        pat = re.compile(rf"(?<![A-Za-z0-9_])(?:{'|'.join(pat_parts)})(?![A-Za-z0-9_])")
        for m in pat.finditer(masked):
            # Ignore acronym suffixes embedded inside capitalized proper tool names (e.g. `ToolX-MSA`)
            if m.start() > 0 and masked[m.start() - 1] == "-":
                if re.search(r"[A-Z][A-Za-z0-9]*-$", masked[max(0, m.start() - 30):m.start()]):
                    continue
            if m.start() + 5 < def_pos:
                # Ignore self-referencing expansion phrases immediately preceding `(ACR)`, e.g.
                # `the WASP2 allele-specific pipeline (WASP2)` (allowing single `\n` line wraps, no clause/blank-line break)
                between = clean[m.end():def_pos]
                if (def_pos - m.start()) <= 60 and not re.search(r"[.!?;:]|\n[ \t]*\n", between):
                    continue
                first_line = clean[:m.start()].count("\n") + 1
                def_line = clean[:def_pos].count("\n") + 1
                issues.append({"acronym": acr, "first_used_line": first_line, "defined_line": def_line})
            break
    return issues


def check_acronyms(old_text: str, new_text: str) -> dict:
    old_defs = extract_defined_acronyms(old_text)
    new_defs = extract_defined_acronyms(new_text)
    new_def_variants = set()
    for a in new_defs:
        new_def_variants.update(acr_variants(a))
    new_clean = _clean_for_acronyms(new_text)

    lost_definitions = []
    for acr in sorted(set(old_defs) - set(new_defs)):
        if any(v in new_def_variants for v in acr_variants(acr)):
            continue
        pat_parts = [re.escape(v) for v in acr_usage_variants(acr)]
        if re.search(rf"(?<![A-Za-z0-9_])(?:{'|'.join(pat_parts)})(?![A-Za-z0-9_])", new_clean):
            lost_definitions.append(acr)

    used_before = find_used_before_defined(new_text, new_defs)

    return {
        "old_defined_count": len(old_defs),
        "new_defined_count": len(new_defs),
        "lost_definitions_still_used": lost_definitions,
        "used_before_defined": used_before,
    }


def _strip_commonmark_code_spans(para: str) -> tuple[str, bool]:
    """Strip CommonMark inline code spans (supporting escaped `\\`` and multi-backtick spans); returns (stripped, has_unclosed)."""
    out: list[str] = []
    i = 0
    n = len(para)
    unclosed = False
    while i < n:
        if para[i] == "\\" and i + 1 < n and para[i + 1] == "`":
            out.append(" ")
            i += 2
            continue
        if para[i] == "`":
            j = i
            while j < n and para[j] == "`":
                j += 1
            ticks = para[i:j]
            k = j
            found = -1
            while k < n:
                if para[k] == "`":
                    k2 = k
                    while k2 < n and para[k2] == "`":
                        k2 += 1
                    if (k2 - k) == len(ticks):
                        found = k2
                        break
                    k = k2
                else:
                    k += 1
            if found != -1:
                out.append(" ")
                i = found
            else:
                unclosed = True
                out.append(ticks)
                i = j
        else:
            out.append(para[i])
            i += 1
    return "".join(out), unclosed


_NON_MARKUP_STAR_RE = re.compile(
    r"(?:"
    r"(?:(?<=[¹²³⁴⁵⁶⁷⁸⁹%])(\*{1,3})|(?<!\*)\b\d+(?:\.\d+)?(\*{1,3})|(?<![\w*])[A-Za-z](\*))(?=[\s,.;:)\]/=\-]|$)"
    r"|(?<=[A-Z0-9])(\*)(?=\d+(?!\*))"
    r"|(?<![\w*])[A-Za-z](\*)(?=[A-Za-z][A-Za-z0-9]*(?!\*))"
    r")"
)


def _strip_non_markup_stars(text_s: str) -> str:
    """
    Parity-aware exemption for scientific stars (`Jones²*`, `0.42*`, `P < 0.01**`,
    `0.001***`, `x*`, `x*/y*`, `x*=0.5`, `HLA-B*27`, `CYP2D6*4`, `O(n*log n)`, `N*k`):
    strips a candidate star run ONLY when preceding bold/italic counts are even, so closing
    markup like `*Figure 1*`, `*P < 0.05*`, `**20%**`, `*R²*`, `**P < 0.01**`, and
    `*J. R. Stat. Soc. B*` stays balanced.
    """
    out_parts: list[str] = []
    last = 0
    for m in _NON_MARKUP_STAR_RE.finditer(text_s):
        grp_idx = next(i for i in range(1, 6) if m.group(i) is not None)
        star_start, star_end = m.start(grp_idx), m.end(grp_idx)
        k = star_end - star_start
        bold_add, italic_add = k // 2, k % 2
        prefix_so_far = "".join(out_parts) + text_s[last:star_start]
        prior_runs = [len(r.group(0)) for r in re.finditer(r"\*+", prefix_so_far)]
        prior_bold = sum(r // 2 for r in prior_runs)
        prior_italic = sum(r % 2 for r in prior_runs)
        if (bold_add == 0 or prior_bold % 2 == 0) and (italic_add == 0 or prior_italic % 2 == 0):
            out_parts.append(text_s[last:star_start])
            last = star_end
    out_parts.append(text_s[last:])
    return "".join(out_parts)


def _find_unbalanced_markup_with_fp(text: str) -> list[tuple[dict, tuple[str, str]]]:
    """Check balanced backticks, parens, brackets, bold `**`, and italic `*` per paragraph."""
    unbalanced: list[tuple[dict, tuple[str, str]]] = []
    for line_no, para in iter_paragraphs(text, body_only=False):
        fp_prefix = para[:60]

        def add_issue(issue: str) -> None:
            unbalanced.append(({"line": line_no, "issue": issue}, (issue, fp_prefix)))

        no_code, bad_ticks = _strip_commonmark_code_spans(para)
        if bad_ticks:
            add_issue("odd_backticks")
        # Strip complete Markdown links (broken links won't match MD_LINK_RE and remain caught)
        clean_p = MD_LINK_RE.sub(" ", no_code)
        # Strip display math `$$...$$`, exempt standalone currency (`$5`, `$500`, `$1,200.50`, `$5M`),
        # then strip Pandoc-style inline `$...$` (leaving escaped `\$` alone)
        no_math = re.sub(r"\$\$[\s\S]+?\$\$", " ", clean_p)
        no_math = re.sub(
            r"(?<!\\)\$\d+(?:,\d{3})*(?:\.\d+)?(?:[kMB])?(?=[\s,.;:)\]\–\-]|$)(?!\s+[*/=<>^\\])",
            " ",
            no_math,
        )
        no_math = re.sub(r"(?<!\\)\$(?!\s)(?:\\.|[^$\\\n])*?(?<!\s)(?<!\\)\$(?!\d)", " ", no_math)
        # Exempt mathematical half-open numeric intervals like `[0, 1)`, `(0, 1]`, `[0%, 100%)`
        # strictly on numeric endpoints so nested CIs like `(+18.4 pp [+13.5, +23.4])` stay untouched
        _ep = r"[-+−]?(?:\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?|∞|inf)"
        no_intervals = re.sub(rf"\[{_ep},\s*{_ep}\)", " ", no_math)
        no_intervals = re.sub(rf"\({_ep},\s*{_ep}\]", " ", no_intervals)
        if no_intervals.count("(") != no_intervals.count(")"):
            add_issue(f"unbalanced_parens ({no_intervals.count('(')} vs {no_intervals.count(')')})")
        if no_intervals.count("[") != no_intervals.count("]"):
            add_issue(f"unbalanced_brackets ({no_intervals.count('[')} vs {no_intervals.count(']')})")
        no_bullet = re.sub(r"^\s*\*\s+", "", no_math)
        no_esc = no_bullet.replace(r"\*", "")
        # Strip standalone statistical significance markers like `(*, P < 0.05; **, ...; ***, ...)` or line-initial `*, P < 0.05;`
        # and literal filesystem/glob wildcards like `scripts/foo/*.py` or `dir/*/` (without touching `1/*k*`)
        no_sig = re.sub(r"(?:^|(?<=[\(\s,;]))\*{1,3}(?=[\)\s,;:])", "", no_esc)
        no_sig = re.sub(r"(?<=/)\*(?=\.[A-Za-z0-9]+|/|\s|$)|(?<=\s)\*(?=/)", "", no_sig)
        no_sig = _strip_non_markup_stars(no_sig)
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
    """Count word occurrences while skipping Title-Case proper nouns (e.g. `National Center`, `eQTL Catalogue`, `Center for Genomics`)."""
    count = 0
    for m in re.finditer(rf"\b{word}\b", prose, re.IGNORECASE):
        tok = m.group(0)
        if tok[0].isupper():
            before = prose[max(0, m.start() - 40):m.start()]
            after = prose[m.end():m.end() + 12]
            if re.search(r"\b(?:[A-Z]|[a-z]{1,3}[A-Z])[A-Za-z0-9\-]*[ \t]+$", before):
                continue
            # Mid-sentence proper institution like `the Center for Genomics` (not sentence-initial `Modeling of ...`)
            if before.strip() and not re.search(r"[.!?]\s*$", before) and re.match(r"[ \t]+(?:of|for)\b", after):
                continue
        count += 1
    return count


def count_em_dashes_prose(text: str) -> tuple[int, list[int]]:
    clean = strip_references_section(strip_yaml_frontmatter(text))
    total = 0
    lines = []
    fence_char: str | None = None
    for i, ln in enumerate(clean.splitlines(), 1):
        s = ln.lstrip()
        is_fence, fence_char = _fence_toggle(s.strip(), fence_char)
        if is_fence:
            continue
        if fence_char is not None or s.startswith("|"):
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

    prose_only = INLINE_CODE_RE.sub(" ", strip_non_prose(strip_references_section(new_text)))
    mixed_spelling = []
    for uk_forms, us_forms in UK_US_FAMILIES:
        uk_hits = [(w, count_prose_spelling(w, prose_only)) for w in uk_forms]
        us_hits = [(w, count_prose_spelling(w, prose_only)) for w in us_forms]
        n_uk = sum(c for _, c in uk_hits)
        n_us = sum(c for _, c in us_hits)
        if n_uk > 0 and n_us > 0:
            uk_lbl = "/".join(w for w, c in uk_hits if c > 0)
            us_lbl = "/".join(w for w, c in us_hits if c > 0)
            mixed_spelling.append({"uk": uk_lbl, "uk_count": n_uk, "us": us_lbl, "us_count": n_us})

    ai_hits = []
    # 1. Decorative horizontal rules in body prose (outside YAML frontmatter, code fences, and non-body sections)
    fence_char: str | None = None
    skip_hr_level: int | None = None
    for i, ln in enumerate(strip_yaml_frontmatter(new_text).splitlines(), 1):
        s = ln.strip()
        is_fence, fence_char = _fence_toggle(s, fence_char)
        if is_fence:
            continue
        if fence_char is not None:
            continue
        mh = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
        if mh:
            lvl = len(mh.group(1))
            sec = _clean_heading_text(mh.group(2))
            if skip_hr_level is not None and lvl > skip_hr_level:
                continue
            if (lvl >= 2 and NON_BODY_HEADING_RE.match(sec)) or (lvl == 1 and REFERENCES_HEADING_RE.match(sec)):
                skip_hr_level = lvl
                continue
            if skip_hr_level is not None and lvl <= skip_hr_level:
                skip_hr_level = None
            continue
        if skip_hr_level is None and _HR_RE.match(s):
            ai_hits.append({"line": i, "kind": "horizontal_rule", "match": s})
    # 2. Phrase-level AI tells across joined body paragraphs (catches wrapped patterns without flagging Methods/Legends/Refs)
    for line_no, para in iter_paragraphs(new_text, body_only=True):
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
    elif n_trig > 0:
        supp_note = "" if has_supp else "; no supplement"
        p1 = f"TARGETED_OR_SKIP (already lean: mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} parens/sent; inspect only {n_trig} dense sentence(s) if Rule-2 bloat exists{supp_note})"
    else:
        supp_note = "" if has_supp else "; no supplement"
        p1 = f"SKIP (already lean: mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} parens/sent, 0 triggers{supp_note})"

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
    old_text = new_text if args.preflight else load_text(args.old)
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
        if args.preflight or not new_ooo_only:
            ooo_slice = cites["out_of_order_first_appearance"] if args.show_all else cites["out_of_order_first_appearance"][:5]
            preexisting.append(f"Out-of-order first-appearance citations (pre-existing): {ooo_slice}")
        else:
            ooo_slice = new_ooo_only if args.show_all else new_ooo_only[:5]
            blockers.append(f"Out-of-order first-appearance citations: {ooo_slice}")

    if cites["unresolved_cites"]:
        new_unres = sorted(set(cites["unresolved_cites"]) - set(cites["old_unresolved_cites"]))
        if args.preflight or not new_unres:
            preexisting.append(f"Unresolved citation numbers (pre-existing): {cites['unresolved_cites']}")
        else:
            blockers.append(f"Unresolved citation numbers not in REFERENCES: {new_unres}")

    if cites["uncited_refs"]:
        warnings.append(f"Uncited entries in REFERENCES: {cites['uncited_refs']}")

    if xrefs["dropped_figure_or_supp_refs"]:
        blockers.append(f"Dropped Figure/Supplementary cross-refs: {xrefs['dropped_figure_or_supp_refs']}")

    if xrefs["missing_supp_targets"]:
        newly_missing = sorted(set(xrefs["missing_supp_targets"]) - set(xrefs["old_missing_supp_targets"]))
        if args.preflight or not newly_missing:
            preexisting.append(f"Cited Supplementary targets missing from --supp (pre-existing): {xrefs['missing_supp_targets']}")
        else:
            blockers.append(f"Cited Supplementary targets missing from --supp: {newly_missing}")

    if hyg["markup_unbalanced"]:
        newly_unbal = hyg["new_markup_unbalanced"]
        if args.preflight or not newly_unbal:
            preexisting.append(f"Unbalanced markdown/parens/brackets (pre-existing): {hyg['markup_unbalanced']}")
        else:
            blockers.append(f"Unbalanced markdown/parens/brackets on lines: {newly_unbal}")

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
