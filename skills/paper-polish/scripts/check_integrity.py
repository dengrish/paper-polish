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
     Audits citations, singular & plural Fig/Supp cross-references, markup
     balance (backticks, parens, brackets, bold `**`, italic `*`, display `$$`),
     and advisory prose checks (acronyms, citation order, em-dashes, >60w
     sentences, UK/US spelling, AI tells). Hard BLOCKERs (exit 1) cover strictly
     new mechanical regressions; NLP/prose heuristics report as advisory WARNINGs.

Usage:
  python3 check_integrity.py --preflight --new draft.md --supp SUPPLEMENTARY.md --refs REFERENCES.md
  python3 check_integrity.py --old git:HEAD:draft.md --new draft.md --supp SUPPLEMENTARY.md --refs REFERENCES.md
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CODE_FENCE_RE = re.compile(
    r"^[ \t]*(`{3,})[^`\n]*\r?\n.*?(?:^[ \t]*\1`*[ \t]*\r?$|\Z)|^[ \t]*(~{3,})[^\n]*\r?\n.*?(?:^[ \t]*\2~*[ \t]*\r?$|\Z)",
    re.DOTALL | re.MULTILINE,
)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
MD_IMAGE_RE = re.compile(r"!\[[^\[\]\n]*\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_LINK_RE = re.compile(r"\[[^\[\]\n]+\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_LINK_TEXT_RE = re.compile(r"\[([^\[\]\n]+)\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_REF_LINK_RE = re.compile(r"\[[\d \t,\-–]*[^\d\s,\-–\[\]\n][^\[\]\n]*\]\[\s*(\d+)\s*\]")
MD_REF_DEF_RE = re.compile(
    r"(?m)^[ \t]*\[(\d+)\]:[ \t]*(?:<[^>\n]+>|(?:https?://|mailto:|/|#|\./|\.\./)\S+|\S+\.[A-Za-z]{2,}\S*)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\)))?[ \t]*\r?$"
)
BARE_URL_RE = re.compile(r"https?://[^\s<>)\]]+")
YAML_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HR_RE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")

# Numeric citation groups like [1], [1,2], [3–5], [1, 3-5, 12] (not followed by '(' for md links)
CITE_GROUP_RE = re.compile(r"\[(\s*\d+(?:\s*[,–\-]\s*\d+)*\s*)\](?!\()")

# Cross-references (singular & plural, incl. Extended Data, S-prefixed labels, subpanel lists, Oxford commas).
# `_XCOMMA_FOLLOW` and the strict allowlist `_XAND_FOLLOW` / `_XAND_PUNCT_ONLY` prevent coordinate clauses
# (`Tables 1–2, and 3 negative controls`, `Figs. 1–2, and 5/12 samples`, `Tables 1–2, 5–10%`) from chaining.
_XWS = r"(?:[ \t]+|[ \t]*\r?\n(?![ \t]*(?:\r?\n|#))[ \t]*)"
_XWS_OPT = r"(?:[ \t]*|[ \t]*\r?\n(?![ \t]*(?:\r?\n|#))[ \t]*)"
_SUBPANEL_SEP = (
    r"(?:[–\-][A-Za-z]|(?:,\s*and\s+|\s+and\s+|,\s*)[b-zB-Z]"
    r"(?![A-Za-z0-9_^⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉\*]|</?(?:sup|sub)\b|\s*[=<>≤≥≈~]))"
)
_XID_PANEL = rf"S?\d+[A-Za-z](?:{_SUBPANEL_SEP}+)?(?![0-9A-Za-z%×]|_{{1,3}}[A-Za-z0-9]|\.\d|,\d{{3}}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
_XITEM_PANEL = rf"{_XID_PANEL}(?:[ \t]*[–\-][ \t]*{_XID_PANEL}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_XID_PANEL_UNAMBIG = (
    rf"(?:S\d+[A-Za-z]|\d+[a-fA-FijlnopqrtuvwyzIJNOQRTUWYZ])"
    rf"(?:{_SUBPANEL_SEP}+)?(?![0-9A-Za-z%×]|_{{1,3}}[A-Za-z0-9]|\.\d|,\d{{3}}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
)
_XITEM_PANEL_UNAMBIG = rf"{_XID_PANEL_UNAMBIG}(?:[ \t]*[–\-][ \t]*{_XID_PANEL}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_XID = (
    rf"S?\d+(?:[A-Za-z](?:{_SUBPANEL_SEP}+)?(?![0-9A-Za-z%×]|_{{1,3}}[A-Za-z0-9]|\.\d|,\d{{3}}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
    r"|(?![0-9A-Za-z%×]|_{1,3}[A-Za-z0-9]|\.\d|,\d{3}(?!\d)|/\d|-(?!S\d)[A-Za-z]))"
)
_XITEM = rf"{_XID}(?:[ \t]*[–\-][ \t]*{_XID}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_XID_UNAMBIG = (
    rf"(?:S\d+(?:[A-Za-z](?:{_SUBPANEL_SEP}+)?)?|\d+[a-fA-FijlnopqrtuvwyzIJNOQRTUWYZ](?:{_SUBPANEL_SEP}+)?)"
    r"(?![0-9A-Za-z%×]|_{1,3}[A-Za-z0-9]|\.\d|,\d{3}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
)
_XITEM_UNAMBIG = rf"{_XID_UNAMBIG}(?:[ \t]*[–\-][ \t]*{_XID}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_XCOMMA_FOLLOW = (
    r"(?=[ \t]*(?:[,.;:\)\]\[\*_—–\"”'’?!]|$"
    r"|\r?\n(?=[ \t]*(?:\r?\n|$|[,.;:\)\]\[\*_—–\"”'’?!]|\band\b|\bor\b))"
    r"|\((?![\d±−\-+]|n\s*=)"
    r"|\band\b|\bor\b"
    r"|\bfor\b(?=\s+(?:details|comparison|summary|overview|full|extended|additional|complete|all)\b)"
    r"|\bin\b(?=\s+(?:the\s+(?:Supplement|Supplementary|Appendix|Methods|main)|Supplement|Methods)\b)))"
)
_XAND_VERBS = (
    r"show|shows|showed|shown|confirm|confirms|confirmed|reveal|reveals|revealed"
    r"|demonstrate|demonstrates|demonstrated|indicate|indicates|indicated|suggest|suggests|suggested"
    r"|illustrate|illustrates|illustrated|summarize|summarizes|summarized|summarise|summarises|summarised"
    r"|compare|compares|compared|provide|provides|provided|present|presents|presented"
    r"|contain|contains|contained|include|includes|included|capture|captures|captured"
    r"|depict|depicts|depicted|quantify|quantifies|quantified|establish|establishes|established"
    r"|validate|validates|validated|verify|verifies|verified|explain|explains|explained"
    r"|describe|describes|described|reproduce|reproduces|reproduced|corroborate|corroborates|corroborated"
    r"|refute|refutes|refuted|falsify|falsifies|falsified|evaluate|evaluates|evaluated"
    r"|assess|assesses|assessed|examine|examines|examined|explore|explores|explored"
    r"|identify|identifies|identified|detect|detects|detected|separate|separates|separated"
    r"|distinguish|distinguishes|distinguished|resolve|resolves|resolved|reconcile|reconciles|reconciled"
    r"|connect|connects|connected|remain|remains|remained|hold|holds|held|persist|persists|persisted"
    r"|differ|differs|differed|vary|varies|varied|exceed|exceeds|exceeded|outperform|outperforms|outperformed"
    r"|require|requires|required|allow|allows|allowed|enable|enables|enabled|produce|produces|produced"
    r"|generate|generates|generated|represent|represents|represented|reflect|reflects|reflected"
    r"|imply|implies|implied|prove|proves|proved|report|reports|reported|list|lists|listed"
    r"|track|tracks|tracked|span|spans|spanned|support|supports|supported|match|matches|matched"
    r"|plot|plots|plotted|map|maps|mapped|rank|ranks|ranked|test|tests|tested|tabulate|tabulates|tabulated"
    r"|document|documents|documented|highlight|highlights|highlighted|uncover|uncovers|uncovered"
    r"|clarify|clarifies|clarified|display|displays|displayed|motivate|motivates|motivated"
    r"|yield|yields|yielded|give|gives|gave|detail|detailed|outline|outlines|outlined"
    r"|compile|compiles|compiled|catalog|catalogs|catalogue|catalogues|aggregate|aggregates"
    r"|use|used|employ|employs|employed|measure|measured|estimate|estimated|compute|computes|computed"
    r"|calculate|calculates|calculated|combine|combines|combined|integrate|integrates|integrated"
    r"|stratify|stratifies|stratified|apply|applies|applied|align|aligns|aligned|agree|agrees|agreed"
    r"|diverge|diverges|diverged|converge|converges|converged|cover|covered|feature|featured"
    r"|restrict|restricts|restricted|reinforce|reinforces|reinforced|underscore|underscores|underscored"
    r"|characterize|characterizes|characterized|characterise|characterises|characterised"
    r"|benchmark|benchmarks|benchmarked|profile|profiles|profiled|contrast|contrasts|contrasted"
    r"|dissect|dissects|dissected|partition|partitions|partitioned|classify|classifies|classified"
    r"|correlate|correlates|correlated|offer|offers|offered"
    r"|extend|extends|complement|complements|address|addresses|exclude|excludes|omit|omits"
    r"|follow|follows|precede|precedes|underlie|underlies|correspond|corresponds|relate|relates"
    r"|reduce|reduces|improve|improves|strengthen|strengthens|weaken|weakens|depend|depends|rely|relies"
    r"|become|becomes|appear|appears|seem|seems|tend|tends|fail|fails|lack|lacks|avoid|avoids"
    r"|prevent|prevents|constrain|constrains|define|defines|determine|determines|govern|governs"
    r"|mediate|mediates|predict|predicts|recover|recovers|retain|retains|preserve|preserves"
    r"|maintain|maintains|achieve|achieves"
)
_XAND_PARTICIPLES = (
    r"showing|confirming|revealing|demonstrating|indicating|suggesting|illustrating|summarizing|summarising"
    r"|comparing|providing|presenting|containing|including|capturing|depicting|quantifying|listing|reporting"
    r"|describing|spanning|covering|stratifying|detailing|highlighting|plotting|mapping|ranking|testing"
    r"|tabulating|documenting|combining|integrating|separating|distinguishing|evaluating|assessing|examining"
    r"|exploring|supporting|matching|linking|outlining|using|regarding|concerning"
)
_XAND_OBJ_DET = r"(?:the|a|an|this|these|that|those|our|its|their|each|all|both|how|whether|why|what|when|where)\b"
_XAND_TRANS_VERB = (
    r"(?!(?:of|out|in|for|per|by|at|on|to|with|from|mg|ng|ug|pg|kg|ml|ul|dl|mm|nm|um|cm|km|hz|ms|min|hr|bp|kb|mb|gb|aa|nt|pp"
    r"|thousand|million|billion|mice|rats|taxa|loci|foci|bacteria|fungi|archaea|criteria|phenomena|spectra|data|people|children|women|men|percent)\b)"
    rf"(?:[a-z]{{3,}}(?<!s)|details|covers|features|measures|estimates|uses)(?=\s+{_XAND_OBJ_DET})"
)
_XAND_LY_ADV = (
    rf"[a-z]{{3,}}ly(?=\s+(?:{_XAND_VERBS}|is|are|was|were|have|has|had|do|does|did|can|could|may|might|will|would|should|must|not|only)\b)"
)
_XAND_FOLLOW_WORD = (
    rf"(?:{_XAND_VERBS}|{_XAND_PARTICIPLES}"
    r"|and|or|is|are|was|were|have|has|had|do|does|did|can|could|may|might|will|would|should|must"
    r"|that|which|where|when|while|whereas|each|not|only|respectively|separately|jointly|together|alone|also|still|further|specifically|collectively"
    r"|across|below|above|before|after|via|as|both|versus|vs|throughout|beyond|without"
    r"|in(?=\s+(?:the\s+(?:Supplement|Supplementary|Appendix|Methods|main|text|paper|manuscript|study)|Supplement|Supplementary|Appendix|Methods)\b)"
    r"|for(?=\s+(?:details|comparison|summary|overview|full|extended|additional|complete|all|each|both|the)\b)"
    r"|of(?=\s+(?:our|this|these|the\s+(?:study|paper|manuscript|text|article|work|supplement|supplementary|appendix|main|present|current))\b)"
    r"|from(?=\s+(?:our|this|the)\b))\b"
)
_XAND_UNIT_GUARDED_VERB = (
    rf"(?<!\d[kMBghdmsLVKxX])(?:[ \t]+|[ \t]*\r?\n[ \t]*)(?:{_XAND_TRANS_VERB}|{_XAND_LY_ADV})\b"
)
_XAND_UNIT_GUARDED_PREP = (
    r"(?<!\d[kMBghdmsLVKxX])[ \t]+(?:with|by|at|on|under|within|between|among|to|during)\b"
)
_XAND_TITLE_WORD = (
    r"(?<!\d[kMBghdmsLVKxX])[ \t]+(?:Overview|Summary|Comparison|Analysis|Details|Legends?|Captions?|Results|Methods|Data|Notes?|Tables?|Figs?\.?|Figures?|Supplementary|Extended)\b"
)
_XAND_PUNCT = r"(?:[,.;:\)\]\[\*_—–\"”'’?!]|$|\((?!\d+(?:\.\d+)?%\)))"
_XAND_PUNCT_STRICT = r"(?:[,.;:\)\]\[\*_—–\"”'’?!]|$|\((?![\d±−\-+]|n\s*=))"
_XAND_FOLLOW = (
    rf"(?=[ \t]*{_XAND_PUNCT}"
    rf"|[ \t]*\r?\n(?=[ \t]*(?:\r?\n|$|{_XAND_PUNCT}|{_XAND_FOLLOW_WORD}))"
    rf"|[ \t]+{_XAND_FOLLOW_WORD}"
    rf"|{_XAND_UNIT_GUARDED_VERB}"
    rf"|{_XAND_UNIT_GUARDED_PREP}"
    rf"|{_XAND_TITLE_WORD})"
)
_XAND_PUNCT_ONLY = (
    rf"(?=[ \t]*{_XAND_PUNCT_STRICT}"
    rf"|[ \t]*\r?\n(?=[ \t]*(?:\r?\n|$|{_XAND_PUNCT_STRICT})))"
)
_XPLURAL_TAIL = (
    rf"(?:(?:{_XWS_OPT},{_XWS_OPT}{_XITEM}{_XCOMMA_FOLLOW})+"
    rf"(?:{_XWS_OPT}(?:,{_XWS_OPT}and\b|\band\b){_XWS}(?:{_XITEM_UNAMBIG}|{_XITEM}{_XAND_FOLLOW}))?"
    rf"|{_XWS_OPT}\band\b{_XWS}(?:{_XITEM_UNAMBIG}|{_XITEM}{_XAND_FOLLOW})"
    rf"|{_XWS_OPT},{_XWS_OPT}and\b{_XWS}(?:{_XITEM_UNAMBIG}|{_XITEM}{_XAND_PUNCT_ONLY}))?"
)
_XSINGULAR_FIG_TAIL = (
    rf"(?:(?:{_XWS_OPT},{_XWS_OPT}{_XITEM_PANEL}{_XCOMMA_FOLLOW})+"
    rf"(?:{_XWS_OPT}(?:,{_XWS_OPT}and\b|\band\b){_XWS}(?:{_XITEM_PANEL_UNAMBIG}|{_XITEM_PANEL}{_XAND_FOLLOW}))?"
    rf"|{_XWS_OPT}\band\b{_XWS}(?:{_XITEM_PANEL_UNAMBIG}|{_XITEM_PANEL}{_XAND_FOLLOW})"
    rf"|{_XWS_OPT},{_XWS_OPT}and\b{_XWS}(?:{_XITEM_PANEL_UNAMBIG}|{_XITEM_PANEL}{_XAND_PUNCT_ONLY}))?"
)
_XREF_LEAD = r"(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)(?<![A-Za-z0-9]___)"
XREF_PLURAL_RE = re.compile(
    rf"{_XREF_LEAD}("
    rf"Extended{_XWS}Data{_XWS}(?:Figs\.?|Figures|Tables)"
    rf"|Supplementary{_XWS}(?:Figs\.?|Figures|Tables|Notes)"
    rf"|Supp\.?{_XWS_OPT}(?:Figs\.?|Figures|Tables|Notes)"
    r"|Figs\.?|Figures|Tables"
    rf"){_XWS_OPT}"
    rf"({_XITEM}{_XPLURAL_TAIL})"
)
XREF_SINGULAR_RE = re.compile(
    rf"{_XREF_LEAD}(?:"
    r"("
    rf"Extended{_XWS}Data{_XWS}(?:Fig\.?|Figure)"
    rf"|Supplementary{_XWS}(?:Fig\.?|Figure)"
    rf"|Supp\.?{_XWS_OPT}(?:Fig\.?|Figure)"
    r"|Fig\.?|Figure"
    rf"){_XWS_OPT}"
    rf"({_XITEM}{_XSINGULAR_FIG_TAIL})"
    r"|("
    rf"Extended{_XWS}Data{_XWS}Table"
    rf"|Supplementary{_XWS}(?:Table|Note)"
    rf"|Supp\.?{_XWS_OPT}(?:Table|Note)"
    r"|Table"
    rf"){_XWS_OPT}"
    rf"({_XITEM})"
    r")"
)

# Advisory parenthetical acronym detector (`(AUC)`, `(RNA-seq)`, `(FDR: 5%)`, `[O/E]`)
ACR_DEF_RE = re.compile(
    r"[\(\[]([A-Za-z][A-Za-z0-9\-/]{1,12})(?=[\)\];,]|:(?!\d)|\s+(?:[≤≥=<>~±\d\*]|versus\b|vs\b))"
)

PVAL_RE = re.compile(
    r"(?:\*[Pp]\*|(?<![A-Za-z0-9])_[Pp]_|<(?:i|em)>[Pp]</(?:i|em)>|\*[Pp](?=<sub>)|(?<![A-Za-z0-9])_[Pp](?=<sub>)|(?<![</])\b[Pp])"
    r"(?:_(?:\{(?:[^{}\n]|\{[^{}\n]*\})+\}|[A-Za-z0-9\-]+)|<sub>[^<\n]+</sub>)?[\*_\$]?\s*"
    r"(?:[=>≤≥]|<(?![A-Za-z/])|\\(?:le|leq|ge|geq)\b)",
    re.IGNORECASE,
)

_POST_METHODS_NON_NARRATIVE_BODY = (
    r"(?:main\s+)?figure\s+legends?\b"
    r"|(?:main\s+)?tables?$"
    r"|extended\s+data\b"
    r"|supporting\s+information\b"
    r"|supplementary\s+(?:information|materials?)\b"
    r"|additional\s+information\b"
    r"|peer\s+review\s+information\b"
    r"|publisher['’]?s?\s+note\b"
    r"|reprints\s+and\s+permissions\b"
    r"|open\s+access\b"
    r"|materials\s+and\s+correspondence\b"
    r"|correspondence(?:\s+(?:and\s+(?:requests|materials)|to|information))?$"
    r"|references\b|bibliography\b"
    r"|acknowledg(?:e?ments?)?\b"
    r"|author\s+contributions?\b"
    r"|competing\s+(?:financial\s+)?interests?\b"
    r"|conflicts?\s+of\s+interests?\b"
    r"|declaration\s+of\s+(?:competing\s+)?interests?\b"
    r"|availability\s+of\s+(?:data|code|materials)\b"
    r"|(?:data|code|software|materials|resource)(?:(?:,\s*and\s+|,\s*|\s+and\s+)(?:data|code|software|materials|resource))*\s+availability\b"
    r"|reporting\s+summary\b"
    r"|funding\b"
    r"|(?:inclusion\s+and\s+)?ethics(?:\s+(?:statement|declarations?))?\b"
)
_POST_METHODS_NON_NARRATIVE_RE = re.compile(
    rf"^(?:\d+(?:\.\d+)*\.?\s+)?(?:{_POST_METHODS_NON_NARRATIVE_BODY})",
    re.IGNORECASE,
)
NON_BODY_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(?:"
    r"(?:online\s+|star\s*[★*]?\s*|materials\s+and\s+|experimental\s+)?methods\b"
    rf"|{_POST_METHODS_NON_NARRATIVE_BODY}"
    r")",
    re.IGNORECASE,
)
REFERENCES_HEADING_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:references|bibliography)\b", re.IGNORECASE)

# UK vs US spelling families (grouped by stem so cross-inflection mixes like `tumour` + `tumors` are caught)
UK_US_FAMILIES: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("defence", "defences", "defenceome", "defenceomes"), ("defense", "defenses", "defenseome", "defenseomes")),
    (("analyse", "analysed", "analysing"), ("analyze", "analyzed", "analyzing")),
    (("catalogue", "catalogues"), ("catalog", "catalogs")),
    (("favour", "favoured", "favouring"), ("favor", "favored", "favoring")),
    (("behaviour", "behaviours"), ("behavior", "behaviors")),
    (("modelling", "modelled", "remodelling", "remodelled"), ("modeling", "modeled", "remodeling", "remodeled")),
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
    (("harbour", "harbours", "harboured", "harbouring"), ("harbor", "harbors", "harbored", "harboring")),
    (("grey",), ("gray",)),
    (("catalyse", "catalysed", "catalysing"), ("catalyze", "catalyzed", "catalyzing")),
    (("localise", "localised"), ("localize", "localized")),
    (("recognise", "recognised"), ("recognize", "recognized")),
    (("minimise", "minimised"), ("minimize", "minimized")),
    (("maximise", "maximised"), ("maximize", "maximized")),
    (("stabilise", "stabilised"), ("stabilize", "stabilized")),
    (("standardise", "standardised"), ("standardize", "standardized")),
]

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
        if not rev or rev.startswith("-"):
            raise ValueError(f"Invalid git revision {rev!r} in {spec!r}")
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
    """Track CommonMark ``` and ~~~ code fences (matching >= opening length & empty closing line); returns (is_fence_line, new_fence_char)."""
    if fence_char is None:
        if s.startswith("```"):
            rest = s.lstrip("`")
            if "`" in rest:
                return (False, None)
            return (True, s[:len(s) - len(rest)])
        if s.startswith("~~~"):
            rest = s.lstrip("~")
            if "~~~" in rest:
                return (True, None)
            return (True, s[:len(s) - len(rest)])
        return (False, None)
    ch = fence_char[0]
    if s.startswith(fence_char) and not s.lstrip(ch):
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
    r"\*\*[A-Z][a-z]+(?:\s+(?:[A-Z]\.|[A-Za-z\-]+))+\*\*[¹²³⁴⁵⁶⁷⁸⁹]"
    r")",
    re.IGNORECASE,
)


def iter_paragraphs(
    text: str,
    body_only: bool = False,
    skip_heading_re: re.Pattern[str] = NON_BODY_HEADING_RE,
) -> list[tuple[int, str]]:
    """
    Group consecutive prose lines into paragraphs, returning (start_line_1based, joined_text).
    Handles both unwrapped 1-line paragraphs and hard-wrapped (80-column) Markdown cleanly.
    When `body_only=True`, excludes sections matching `skip_heading_re` (default: Methods/Legends/
    Back-matter/References), Pandoc fenced figure divs (`:::figure ... :::`), inline figure/table
    legends, table footnotes, and author affiliation/correspondence lines.
    """
    clean = strip_yaml_frontmatter(text)
    paras: list[tuple[int, str]] = []
    buf: list[str] = []
    start_line = 0
    skip_level: int | None = None
    fence_char: str | None = None
    in_fenced_div = False
    in_blockquote = False
    in_display_math = False

    def flush() -> None:
        nonlocal buf, start_line, in_blockquote, in_display_math
        if buf:
            joined = " ".join(buf)
            if not (body_only and INLINE_NON_BODY_PARA_RE.match(joined)):
                paras.append((start_line, joined))
            buf = []
            start_line = 0
        in_blockquote = False
        in_display_math = False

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
        if not s:
            flush()
            continue
        dd_count = _count_display_math_delims(s)
        if in_display_math:
            if not (body_only and skip_level is not None):
                buf.append(s)
            if dd_count % 2 == 1:
                in_display_math = False
            continue
        if dd_count % 2 == 1 and not s.startswith("|"):
            if not (body_only and skip_level is not None):
                if not buf:
                    start_line = idx
                buf.append(s)
            in_display_math = True
            continue
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
        if m:
            flush()
            if body_only:
                lvl = len(m.group(1))
                sec = _clean_heading_text(m.group(2))
                if skip_level is not None and lvl > skip_level:
                    continue
                if (lvl >= 2 and skip_heading_re.match(sec)) or (lvl == 1 and REFERENCES_HEADING_RE.match(sec)):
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
        if s.startswith("|") or _HR_RE.match(s) or MD_REF_DEF_RE.match(ln):
            flush()
            continue
        if not body_only and (FENCED_DIV_OPEN_RE.match(s) or FENCED_DIV_CLOSE_RE.match(s)):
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


HTML_INLINE_TAG_RE = re.compile(
    r"</?(?:sub|sup|em|strong|i|b|u|s|code|span|small|mark|del|ins|abbr|br|p|div|a|img|kbd|var|cite|q)"
    r"(?:\s+[A-Za-z_:][\w:.-]*\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))*\s*/?>",
    re.IGNORECASE,
)
_HAS_WORD_CHAR_RE = re.compile(r"\w")


def count_words(s: str) -> int:
    """Count prose words without inflating on HTML tags (<sub>), decimals, slashes, or standalone operators."""
    plain = HTML_INLINE_TAG_RE.sub("", s).replace("—", " ")
    return sum(1 for tok in plain.split() if _HAS_WORD_CHAR_RE.search(tok))


def _parse_valid_cite_group(grp: str, before: str, after: str = "") -> list[int] | None:
    """Validate and expand a numeric citation bracket group; return None for numeric intervals/dates/padded brackets."""
    if not grp or grp[0].isspace() or grp[-1].isspace():
        return None
    if re.fullmatch(r"[1-9]\d{0,2}(?:,\d{3}){1,6}", grp) or (
        re.search(r"(?<!\d)[1-9]\d{0,2}(?:,\d{3}){1,6}(?!\d)", grp) and re.search(r",\s+|[–\-]", grp)
    ):
        return None
    parts = re.split(r"\s*,\s*", grp.strip())
    expanded: list[int] = []
    endpoints: list[int] = []
    for part in parts:
        rng = re.split(r"\s*[–\-]\s*", part)
        if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit():
            if len(rng[0]) > 4 or len(rng[1]) > 4 or (len(rng[0]) > 1 and rng[0].startswith("0")) or (len(rng[1]) > 1 and rng[1].startswith("0")):
                return None
            a, b = int(rng[0]), int(rng[1])
            if not (0 < a <= b <= 500 and (b - a) <= 50):
                return None
            expanded.extend(range(a, b + 1))
            endpoints.extend([a, b])
        elif len(rng) == 1 and rng[0].isdigit():
            if len(rng[0]) > 4 or (len(rng[0]) > 1 and rng[0].startswith("0")):
                return None
            n = int(rng[0])
            if not (0 < n <= 500):
                return None
            expanded.append(n)
            endpoints.append(n)
        else:
            return None
    if re.search(r"(?:\\in|∈|∉|⊂|⊆|\\times|[=≈~×+])\s*\$?\s*$", before) or (
        before.endswith("$") and after.startswith("$")
    ):
        return None
    if "," in grp or "–" in grp or "-" in grp:
        if len(endpoints) == 2 and endpoints[0] <= endpoints[1]:
            if re.search(
                r"(?:(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:CI|CIs|IQR|PI|CrI|HDI|HPD)[\*_]{0,2}\s*[:=,]?"
                r"|(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:confidence|credible|prediction|posterior|tolerance|uncertainty|bootstrap|reference)\s+interval[\*_]{0,2}\s*[:=,]?"
                r"|(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}interquartile\s+range[\*_]{0,2}\s*[:=,]?"
                r"|(?:^|[(\[,;:]\s*)[\*_]{0,2}(?:interval|range)[\*_]{0,2}\s*[:=,]?"
                r"|(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:interval|range)[\*_]{0,2}\s*[:=])\s*$",
                before,
                re.IGNORECASE,
            ):
                return None
            m_prev = re.search(
                r"(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_`$]{0,2}(-?(?:[1-9]\d{0,2}(?:,\d{3}){1,6}|\d+)(?:\.\d+)?)(?:[A-Za-zµμ%°/]{1,6})?[\*_`$]{0,2}(?:\s*(?:±|\\pm)\s*\d+(?:\.\d+)?)?[\*_`$]{0,2}(?:\s+[A-Za-zµμ%°/]{1,12})?\s+$",
                before,
            )
            if m_prev and endpoints[0] <= float(m_prev.group(1).replace(",", "")) <= endpoints[1]:
                pre_num = before[:m_prev.start()]
                if re.search(
                    r"(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:median|mean|average|IQR|CI|CIs|PI|CrI|HDI|HPD)[\*_]{0,2}(?:\s*\([^)\n]{1,20}\))?(?:\s+[A-Za-z\-]+){0,3}\s*(?:[=:,~]\s*)?$",
                    pre_num,
                    re.IGNORECASE,
                ):
                    return None
    return expanded


def _strip_citations_preserving_intervals(text: str) -> str:
    """Strip numeric citation brackets `[1]`, `[1, 2]`, `[3–5]` without stripping inline code, math brackets, `[0, 1]`, `[1,005]`, `[41,198]`, `[1,200, 1,450]`, `[001]`, `[1–100]`, `[2020–2024]`, `CI/PI/CrI: [12, 18]`, `Median 45 ms [32, 58]`, or padded `[ 1 ]`."""
    protected_spans = sorted(_code_and_math_spans(text))
    span_starts = [s for s, _ in protected_spans]

    def repl(m: re.Match) -> str:
        pos = m.start()
        idx = bisect_right(span_starts, pos) - 1
        if idx >= 0 and pos < protected_spans[idx][1]:
            return m.group(0)
        before = text[max(0, m.start() - 60):m.start()]
        after = text[m.end():m.end() + 2]
        return "" if _parse_valid_cite_group(m.group(1), before, after) is not None else m.group(0)
    return CITE_GROUP_RE.sub(repl, text)


def split_sentences(line: str) -> list[str]:
    clean = _strip_citations_preserving_intervals(line)
    sent_text = re.sub(
        r"\b(Fig|Figs|Supplementary|Supp|Extended|vs|Dr|Prof|No|Eq|Ref|Refs|ref|refs|Tab|Sec|vol|sp|spp|subsp|var|cf|ca|approx|min|max|p|pp|ed|eds|St)\.",
        r"\1<DOT>",
        clean,
    )
    # Protect `et al.` unless followed by a capitalized new sentence (keeping mid-sentence
    # italic species like `*E. coli*` and hyphenated/CamelCase terms like `Hi-C`, `PhageScope`)
    sent_text = re.sub(
        r"\bal\.(?=\s*(?:\[|\(|\d|,|;|:|[a-z]|\*[A-Z]\.|[A-Z][a-z]*-[A-Z]|[A-Z][a-z]+[A-Z]))",
        "al<DOT>",
        sent_text,
    )
    sent_text = re.sub(r"\b(i\.e|e\.g|s\.d|s\.e\.m|s\.e|n\.s|U\.S|U\.K)\.", lambda m: m.group(0).replace(".", "<DOT>"), sent_text, flags=re.IGNORECASE)
    sent_text = re.sub(r"([\*_][A-Z])\.([\*_]?\s+[\*_]?[a-z])", r"\1<DOT>\2", sent_text)
    sent_text = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", sent_text)
    raw = [
        s.strip()
        for s in re.split(r"(?:(?<=[.!?])|(?<=[.!?]\))|(?<=[.!?][\"”])|(?<=[.!?]\*\*)|(?<=[a-z][.!?]\*)|(?<=[.!?]__)|(?<=[a-z][.!?]_))\s+(?=[A-Z0-9`*_(\"“α-ωΑ-Ω$]|[a-z]{1,3}[A-Z])", sent_text)
        if s.strip()
    ]
    return [s.replace("<DOT>", ".") for s in raw]


_STRUCTURAL_ACR_RE = re.compile(
    r"^(?:`[A-Za-z0-9_+\-.]{1,18}`"
    r"|(?=[A-Za-z0-9\-+]*[A-Z][A-Za-z0-9\-+]*[A-Z])[A-Za-z][A-Za-z0-9\-+]{1,14}"
    r"|[A-Za-z]{1,3}\d[A-Za-z0-9\-+]{0,6}"
    r"|\d+-?[A-Z][A-Za-z0-9\-+]{0,8}"
    r"|aa|bp|nt|kb|Mb|Gb|pp|s\.d\.|s\.e\.|s\.e\.m\.)$"
)
_XREF_ID_ITEM = r"(?:S?\d+(?:\.\d+)?[a-z]?(?![a-z])|[a-z](?![a-z]))"
_XREF_HEAD_ITEM = r"S?\d+(?:\.\d+)?[a-z]?(?![a-z])"
_XREF_ID_LIST = (
    rf"{_XREF_HEAD_ITEM}(?:\s*[–\-]\s*{_XREF_ID_ITEM})?"
    rf"(?:(?:,\s*(?:and\s+)?|\s+and\s+){_XREF_ID_ITEM}(?:\s*[–\-]\s*{_XREF_ID_ITEM})?)*"
)
_STRUCTURAL_XREF_PART = (
    r"(?:see\s+)?(?:"
    rf"(?:Extended\s+Data\s+|Supplementary\s+|Supp\.?\s*)?"
    rf"(?:Figs?\.?|Figures?|Tables?|Notes?|Data|Methods|Section|Refs?\.?)\s+{_XREF_ID_LIST}"
    r"|(?:(?:Online|Supplementary|Supp\.?)\s+)?Methods\b"
    r")"
)
_STRUCTURAL_XREF_RE = re.compile(
    rf"^{_STRUCTURAL_XREF_PART}(?:(?:[,;]\s*(?:and\s+)?|\s+and\s+){_STRUCTURAL_XREF_PART})*$",
    re.IGNORECASE,
)


def is_structural_paren(inner: str) -> bool:
    """Return True for pure acronym/symbol definitions `(RBS)`/`(`dLL`)` or pure Fig/Table/Note pointers `(Fig. 1a)`."""
    s = inner.strip()
    if not s or not re.search(r"[A-Za-z]", s):
        return False
    return bool(_STRUCTURAL_ACR_RE.match(s) or _STRUCTURAL_XREF_RE.match(s))


_INLINE_ASCII_SUB_BEFORE_SUP_RE = re.compile(
    r"(?:(?<=[A-Za-zα-ωΑ-Ω\*])|(?<=[A-Za-z]\}))_(?:\{(?:[^{}\n]|\{[^{}\n]*\})+\}|[A-Za-z0-9]+)(?=\^)"
)
_INLINE_SYMBOL_SUP_RE = re.compile(r"(?:(?<=[A-Za-zα-ωΑ-Ω\*])|(?<=[A-Za-z][\}_])|(?<=[A-Za-z]__))\^(?:\{(?:[−\-–+]?\d+|\d+[−\-–+])\}|\d+[−\-–+]|[−\-–+]?\d+)")
_HTML_TEN_SUP_RE = re.compile(r"(?:(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)|(?<=\d[×xX]))10<sup>\s*([−\-–+]?\d+)\s*</sup>", re.IGNORECASE)
_HTML_SYMBOL_SUP_RE = re.compile(
    r"((?:[A-Za-zα-ωΑ-Ω\*]|[A-Za-z]_{1,2}|</(?:i|em|b|strong)>))<sup>\s*(?:[−\-–+]?\d+|\d+[−\-–+])\s*</sup>",
    re.IGNORECASE,
)
_HTML_SUB_SPAN_RE = re.compile(r"<sub>(?:(?!</?sub\b)[^\n])*?</sub>", re.IGNORECASE)
_INLINE_INT_PART = r"(?:[1-9]\d{0,2}(?:,\d{3}){1,6}(?!,\d{3}(?!\d))|0\d+(?!,\d{3}(?!\d))|0|\d{4,}|[1-9]\d{0,2}(?!,\d{3}(?!\d)))"
_INLINE_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9.])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)(?:"
    r"10(?:\^\{?[−\-–+]?\d+\}?|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+)"
    rf"|(?:{_INLINE_INT_PART}(?:\.\d+)?|\.\d+)"
    r"(?:(?:\s*(?:[×xX]|\\times)\s*10(?:\^\{?[−\-–+]?\d+\}?|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+))|[eE][−\-–+]?\d+)?"
    r")(?!(?:\d|\.\d|\^\{?[−\-–+]?\d|[eE][−\-–+]?\d|\s*(?:[×xX]|\\times)\s*10(?:\^\{?[−\-–+]?\d|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹])|\}_{1,2}[A-Za-z0-9]|(?i:st|nd|rd|th)\b|(?<![A-Za-z])_{1,2}[A-Za-z0-9]))"
)
_INLINE_AUX_XREF_RE = re.compile(
    r"\b(?:(?:Supplementary|Supp\.?)\s+Data|Sections?|Sec\.|Refs?\.|Eqs?\.)\s+S?\d+(?:\.\d+)?(?:\s*[–\-]\s*S?\d+(?:\.\d+)?)?(?![0-9A-Za-z%×]|\.\d)"
)
_DISPLAY_HEADING_RE = re.compile(
    r"^(?:Extended\s+Data\s+|Supplementary\s+|Supp\.?\s*)?(?:Table|Fig\.?|Figure)\s+S?\d+\b",
    re.IGNORECASE,
)


def _count_inline_numbers(s: str) -> int:
    """Count inline numeric tokens in a sentence (excluding inline code, structural xrefs, symbol superscripts/subscripts, and HTML tags)."""
    plain = _mask_inline_code(s, " ")
    plain = _HTML_TEN_SUP_RE.sub(r"10^\1", plain)
    plain = _HTML_SUB_SPAN_RE.sub("", plain)
    plain = _HTML_SYMBOL_SUP_RE.sub(r"\1", plain)
    plain = HTML_INLINE_TAG_RE.sub("", plain)
    plain = XREF_PLURAL_RE.sub(" ", plain)
    plain = XREF_SINGULAR_RE.sub(" ", plain)
    plain = _INLINE_AUX_XREF_RE.sub(" ", plain)
    plain = _INLINE_ASCII_SUB_BEFORE_SUP_RE.sub("", plain)
    plain = _INLINE_SYMBOL_SUP_RE.sub("", plain)
    return len(_INLINE_NUM_RE.findall(plain))


def _heading_map(text: str) -> list[tuple[int, str]]:
    """Return sorted (1-based line, heading_title) pairs for H1-H3 section headings outside code fences."""
    clean = strip_yaml_frontmatter(text)
    out: list[tuple[int, str]] = []
    fence_char: str | None = None
    for idx, ln in enumerate(clean.splitlines(), 1):
        is_fence, fence_char = _fence_toggle(ln.strip(), fence_char)
        if is_fence or fence_char is not None:
            continue
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
        if m:
            title = _clean_heading_text(m.group(2))
            if not _DISPLAY_HEADING_RE.match(title):
                out.append((idx, title))
    return out


def compute_density(text: str) -> dict:
    lines = body_lines_with_numbers(text)
    headings = _heading_map(text)
    total_words = 0
    total_sents = 0
    total_nums = 0
    total_parens = 0
    content_parens = 0
    max_len = 0
    max_pvals = 0
    gt60 = []
    dense_sents = []
    sents_3plus_parens = 0
    sents_4plus_parens = 0
    sents_3plus_pvals = 0
    sec_stats: dict[tuple[int, str], dict] = {}
    h_idx = 0

    for line_no, ln in lines:
        while h_idx + 1 < len(headings) and headings[h_idx + 1][0] <= line_no:
            h_idx += 1
        sec_key = headings[h_idx] if (headings and headings[h_idx][0] <= line_no) else (1, "(preamble)")
        st = sec_stats.setdefault(sec_key, {"words": 0, "sents": 0, "nums": 0, "parens": 0})
        clean_ln = BARE_URL_RE.sub(" ", MD_LINK_TEXT_RE.sub(r"\1", ln))
        for s in split_sentences(clean_ln):
            w = count_words(s)
            if w == 0:
                continue
            total_sents += 1
            n_cnt = _count_inline_numbers(s)
            all_p = re.findall(r"\(([^)]*)\)", s)
            p_all = len(all_p)
            p_cnt = sum(1 for inner in all_p if not is_structural_paren(inner))
            pv_cnt = len(PVAL_RE.findall(s))
            total_words += w
            total_nums += n_cnt
            total_parens += p_all
            content_parens += p_cnt
            st["words"] += w
            st["sents"] += 1
            st["nums"] += n_cnt
            st["parens"] += p_cnt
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
                    "total_parens": p_all,
                    "pvals": pv_cnt,
                    "preview": s[:95] + ("..." if len(s) > 95 else ""),
                })

    mean_w = round(total_words / max(total_sents, 1), 1)
    parens_per_s = round(content_parens / max(total_sents, 1), 2)
    nums_per_s = round(total_nums / max(total_sents, 1), 2)
    crowded_sections = []
    for (s_line, s_title), st in sorted(sec_stats.items()):
        if st["sents"] >= 5 and not re.match(r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:abstract|summary)\b", s_title, re.IGNORECASE):
            nps = round(st["nums"] / st["sents"], 2)
            pps = round(st["parens"] / st["sents"], 2)
            if nps > 4.5:
                crowded_sections.append({
                    "line": s_line,
                    "heading": s_title,
                    "words": st["words"],
                    "sentences": st["sents"],
                    "numbers": st["nums"],
                    "numbers_per_sentence": nps,
                    "parens_per_sentence": pps,
                })
    return {
        "body_words": total_words,
        "body_sentences": total_sents,
        "body_numbers": total_nums,
        "numbers_per_sentence": nums_per_s,
        "mean_sentence_words": mean_w,
        "body_max_sentence_words": max_len,
        "body_sentences_gt_60w": gt60,
        "total_parens": total_parens,
        "content_parens": content_parens,
        "parens_per_sentence": parens_per_s,
        "sents_3plus_parens": sents_3plus_parens,
        "sents_4plus_parens": sents_4plus_parens,
        "sents_3plus_pvals": sents_3plus_pvals,
        "max_pvals_in_sentence": max_pvals,
        "dense_trigger_sentences": dense_sents,
        "crowded_sections": crowded_sections,
    }


def parse_citations(text: str) -> list[int]:
    # Discover Markdown reference-link definitions `[N]: <url>` across the whole file
    # (including under ## References) before masking embedded ## References prose.
    full_no_code = CODE_FENCE_RE.sub(" ", strip_yaml_frontmatter(text))
    defined_ref_links = set(MD_REF_DEF_RE.findall(full_no_code))
    body_text = strip_references_section(strip_yaml_frontmatter(text))
    raw_clean = strip_non_prose(body_text)
    cm_spans = _code_and_math_spans(raw_clean)
    if cm_spans:
        buf = list(raw_clean)
        for cs, ce in cm_spans:
            for k in range(cs, ce):
                if buf[k] in "[]":
                    buf[k] = " "
        clean = "".join(buf)
    else:
        clean = raw_clean
    if defined_ref_links:
        clean = MD_REF_DEF_RE.sub(" ", clean)
        clean = MD_REF_LINK_RE.sub(
            lambda m: " " if m.group(1) in defined_ref_links else m.group(0),
            clean,
        )
    out: list[int] = []
    for m in CITE_GROUP_RE.finditer(clean):
        before = clean[max(0, m.start() - 60):m.start()]
        after = clean[m.end():m.end() + 2]
        expanded = _parse_valid_cite_group(m.group(1), before, after)
        if expanded is not None:
            out.extend(expanded)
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
                rid_s = m.group(1) or m.group(2)
                if len(rid_s) <= 4:
                    rid = int(rid_s)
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


def _expand_xref_spec_ordered(prefix: str, nums_spec: str) -> list[tuple[str, int]]:
    def norm_pair(pref: str, s_flag: str, num: int) -> tuple[str, int]:
        if s_flag:
            if pref == "Table":
                pref = "Supplementary Table"
            elif pref == "Fig.":
                pref = "Supplementary Fig."
        return pref, num

    items: list[tuple[str, int]] = []
    sticky_s = ""
    for part in re.split(r"\s*(?:,\s*and\b|,|\band\b)\s*", nums_spec):
        part = part.strip()
        if not part:
            continue
        rng = re.split(r"\s*[–\-]\s*(?=S?\d)", part)
        if len(rng) == 2:
            a_m = re.match(r"^(S?)(\d+)", rng[0])
            b_m = re.match(r"^(S?)(\d+)", rng[1])
            if a_m and b_m and len(a_m.group(2)) <= 9 and len(b_m.group(2)) <= 9:
                s_flag = a_m.group(1) or b_m.group(1) or sticky_s
                if a_m.group(1) or b_m.group(1):
                    sticky_s = "S"
                a, b = int(a_m.group(2)), int(b_m.group(2))
                if 0 < a <= b:
                    if (b - a) <= 50:
                        for k in range(a, b + 1):
                            items.append(norm_pair(prefix, s_flag, k))
                    else:
                        items.append(norm_pair(prefix, s_flag, a))
                        items.append(norm_pair(prefix, s_flag, b))
                    continue
        num_m = re.match(r"^(S?)(\d+)", part)
        if num_m and len(num_m.group(2)) <= 9:
            s_flag = num_m.group(1) or sticky_s
            if num_m.group(1):
                sticky_s = "S"
            items.append(norm_pair(prefix, s_flag, int(num_m.group(2))))
    return items


def _add_xref_spec(bases: set[str], prefix: str, nums_spec: str) -> None:
    for pref, num in _expand_xref_spec_ordered(prefix, nums_spec):
        bases.add(f"{pref} {num}")


def _xref_match_parts(m: re.Match) -> tuple[str, str]:
    """Return (prefix, spec) for either XREF_PLURAL_RE or the 2-branch XREF_SINGULAR_RE."""
    if m.group(1) is not None:
        return m.group(1), m.group(2)
    return m.group(3), m.group(4)


def _extract_ordered_xrefs_from_text(clean_text: str) -> dict[str, list[int]]:
    clean = _mask_inline_code(BARE_URL_RE.sub(" ", MD_LINK_TEXT_RE.sub(r"\1", clean_text)), " ")
    matches: list[tuple[int, str, str]] = []
    occupied: list[tuple[int, int]] = []
    for m in XREF_PLURAL_RE.finditer(clean):
        occupied.append((m.start(), m.end()))
        pref, spec = _xref_match_parts(m)
        matches.append((m.start(), canonical_xref_prefix(pref), spec))
    occ_starts = [s for s, _ in occupied]
    for m in XREF_SINGULAR_RE.finditer(clean):
        idx = bisect_right(occ_starts, m.start()) - 1
        if idx >= 0 and m.start() < occupied[idx][1]:
            continue
        pref, spec = _xref_match_parts(m)
        matches.append((m.start(), canonical_xref_prefix(pref), spec))
    matches.sort(key=lambda x: x[0])
    by_prefix: dict[str, list[int]] = {}
    for _, pref, spec in matches:
        for norm_pref, num in _expand_xref_spec_ordered(pref, spec):
            by_prefix.setdefault(norm_pref, []).append(num)
    return by_prefix


def _narrative_paragraphs_text(text: str) -> str:
    """Return narrative + Methods paragraphs via `iter_paragraphs` (excluding Legends, back-matter, tables, and code)."""
    return "\n\n".join(p for _, p in iter_paragraphs(text, body_only=True, skip_heading_re=_POST_METHODS_NON_NARRATIVE_RE))


def extract_ordered_xrefs(text: str) -> dict[str, list[int]]:
    """Extract ordered display-item numbers per prefix across narrative prose + Methods (excluding legends/back-matter)."""
    return _extract_ordered_xrefs_from_text(_narrative_paragraphs_text(text))


_RESULTS_HEADING_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?results\b", re.IGNORECASE)


def find_out_of_order_xrefs(text: str) -> dict[str, list[dict]]:
    paras = iter_paragraphs(text, body_only=True, skip_heading_re=_POST_METHODS_NON_NARRATIVE_RE)
    full_ordered = _extract_ordered_xrefs_from_text("\n\n".join(p for _, p in paras))
    out: dict[str, list[dict]] = {}
    for pref, nums in sorted(full_ordered.items()):
        ooo = first_appearance_out_of_order(nums)
        if ooo:
            out[pref] = ooo

    # If Abstract/Introduction gives an overview range (`Figs. 1–3`, `Tables 1, S1, and S2`),
    # mask only those plural overview spans (keeping standalone Intro citations like `Fig. 1`)
    # so overview ranges don't mask real Results reorderings (`Fig. 1 -> Fig. 3 -> Fig. 2`).
    headings = _heading_map(text)
    res_line = next((ln for ln, title in headings if _RESULTS_HEADING_RE.match(title)), None)
    if res_line is not None:
        pre_res = "\n\n".join(p for ln, p in paras if ln < res_line)
        post_res = "\n\n".join(p for ln, p in paras if ln >= res_line)
        pre_clean = _mask_inline_code(BARE_URL_RE.sub(" ", MD_LINK_TEXT_RE.sub(r"\1", pre_res)), " ")
        pre_chars = list(pre_clean)
        overview_prefixes: set[str] = set()
        for m in XREF_PLURAL_RE.finditer(pre_clean):
            items = _expand_xref_spec_ordered(canonical_xref_prefix(m.group(1)), m.group(2))
            if len(items) >= 3:
                overview_prefixes.update(p for p, _ in items)
                for k in range(m.start(), m.end()):
                    if pre_chars[k] != "\n":
                        pre_chars[k] = " "
        if overview_prefixes:
            combined_ordered = _extract_ordered_xrefs_from_text("".join(pre_chars) + "\n\n" + post_res)
            for pref in sorted(overview_prefixes):
                if pref not in out and pref in combined_ordered:
                    seq = combined_ordered[pref]
                    first_order = list(dict.fromkeys(seq))
                    if 1 in first_order:
                        post_ooo = first_appearance_out_of_order(seq)
                    else:
                        post_ooo = []
                        max_so_far = 0
                        for idx, n in enumerate(first_order):
                            if n < max_so_far:
                                post_ooo.append({"position": idx + 1, "cited": n, "expected": max_so_far + 1})
                            else:
                                max_so_far = n
                    if post_ooo:
                        out[pref] = post_ooo
    return out


def _split_heading_isolated_chunks(text: str) -> list[str]:
    """Keep `#` heading lines isolated from adjacent lines so multi-line xref regexes never jump from a heading into body prose."""
    chunks: list[str] = []
    buf: list[str] = []
    for ln in text.splitlines(keepends=True):
        if ln.lstrip().startswith("#"):
            if buf:
                chunks.append("".join(buf))
                buf = []
            chunks.append(ln)
        else:
            buf.append(ln)
    if buf:
        chunks.append("".join(buf))
    return chunks


def extract_xref_bases(text: str, strip_inline_code: bool = True) -> set[str]:
    """Extract canonical base targets (ignoring YAML/HTML comments/code fences/## References, keeping link labels)."""
    no_refs = strip_references_section(strip_yaml_frontmatter(text))
    clean = BARE_URL_RE.sub(" ", MD_LINK_TEXT_RE.sub(r"\1", CODE_FENCE_RE.sub(" ", no_refs)))
    if strip_inline_code:
        clean = _mask_inline_code(clean, " ")
    bases: set[str] = set()
    # Match plural multi-number specs first, masking them so singular regex doesn't re-match inside them
    for chunk in _split_heading_isolated_chunks(clean):
        occupied: list[tuple[int, int]] = []
        for m in XREF_PLURAL_RE.finditer(chunk):
            occupied.append((m.start(), m.end()))
            pref, spec = _xref_match_parts(m)
            _add_xref_spec(bases, canonical_xref_prefix(pref), spec)
        occ_starts = [s for s, _ in occupied]
        for m in XREF_SINGULAR_RE.finditer(chunk):
            idx = bisect_right(occ_starts, m.start()) - 1
            if idx >= 0 and m.start() < occupied[idx][1]:
                continue
            pref, spec = _xref_match_parts(m)
            _add_xref_spec(bases, canonical_xref_prefix(pref), spec)
    return bases


def _extract_leading_xrefs(lead: str, require_delim: bool = False) -> set[str]:
    """Extract canonical xref bases anchored at the start of a heading or caption lead-in (committing only on a valid terminal delimiter when `require_delim=True`)."""
    out: set[str] = set()
    terminated = not require_delim
    pos = 0
    while pos < len(lead):
        sub = lead[pos:]
        m = XREF_PLURAL_RE.match(sub) or XREF_SINGULAR_RE.match(sub)
        if not m:
            break
        after = sub[m.end():]
        pref, spec = _xref_match_parts(m)
        if require_delim:
            is_term = bool(
                re.match(
                    r"^(?:\*{1,3}|_{1,3})?(?:\s*[.:|—–\-]|\s*\([^)\n]{1,60}\)(?:\*{1,3}|_{1,3})?\s*(?:[.:|—–\-]|$)|$)",
                    after,
                )
            )
            is_cont = bool(
                re.match(
                    r"^(?:\*{1,3}|_{1,3})?\s*(?:,\s*and|\band|,|;)\s+(?:\*{1,3}|_{1,3})?(?:Supplementary|Supp\.?|Table|Fig\.?|Figure|Note)\b",
                    after,
                )
            )
            if not (is_term or is_cont):
                return set()
            _add_xref_spec(out, canonical_xref_prefix(pref), spec)
            if is_term:
                terminated = True
        else:
            _add_xref_spec(out, canonical_xref_prefix(pref), spec)
        pos += m.end()
        m_sep = re.match(r"^(?:\*{1,3}|_{1,3})?\s*(?:,\s*and|\band|,|;)\s+(?:\*{1,3}|_{1,3})?", lead[pos:])
        if not m_sep:
            break
        if require_delim:
            terminated = False
        pos += m_sep.end()
    return out if terminated else set()


def _extract_defined_supp_targets(supp_text: str) -> set[str]:
    """
    Extract Supplement targets actually defined by section headings (`#`–`######`) or
    emphasis caption lead-ins (`**Supplementary Table 1.**`, `***Figure S1.***`, `_Table S1._`,
    `___Table S1.___`, `[**Table S1**](#t1).`, `> **Supplementary Table 1.**`), ignoring prose
    overviews, `*`/`-` TOC bullets, code fences, tables, and embedded References. Falls back to
    plain-text caption lead-ins (`Supplementary Table 1: ...`) ONLY when no `##`–`######`
    subheadings or emphasis/heading targets exist.
    """
    clean = strip_references_section(strip_yaml_frontmatter(supp_text))
    defined: set[str] = set()
    plain_defined: set[str] = set()
    has_sub_heading = False
    fence_char: str | None = None
    for ln in clean.splitlines():
        s = ln.strip()
        is_fence, fence_char = _fence_toggle(s, fence_char)
        if is_fence or fence_char is not None or not s:
            continue
        mh = re.match(r"^(#{1,6})\s+(.+?)\s*$", s)
        if mh:
            if len(mh.group(1)) >= 2:
                has_sub_heading = True
            hdr = MD_LINK_TEXT_RE.sub(r"\1", mh.group(2))
            lead = re.sub(r"^[/*_\s]+", "", hdr)
            lead = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", lead)
            lead = re.sub(r"^[*_\s]+", "", lead)
            defined.update(_extract_leading_xrefs(lead, require_delim=False))
            continue
        s_unq = re.sub(r"^(?:>\s*)+", "", s)
        if not s_unq or s_unq.startswith("|") or LIST_ITEM_RE.match(ln) or LIST_ITEM_RE.match(s_unq):
            continue
        if re.match(r"^\[(?:\*{1,3}|_{1,3})(?!\s)", s_unq):
            s_unq = MD_LINK_TEXT_RE.sub(r"\1", s_unq)
        mb = re.match(r"^(?:\*{1,3}|_{1,3})(?!\s)(.+)$", s_unq)
        if mb:
            cap = MD_LINK_TEXT_RE.sub(r"\1", mb.group(1))
            defined.update(_extract_leading_xrefs(cap, require_delim=True))
            continue
        if not has_sub_heading:
            plain_defined.update(_extract_leading_xrefs(s_unq, require_delim=True))
    return defined if (defined or has_sub_heading) else plain_defined


def _extract_defined_supp_targets_from_source(supp: list[tuple[str, str]] | str) -> set[str]:
    if isinstance(supp, str):
        return _extract_defined_supp_targets(supp)
    defined: set[str] = set()
    for _, txt in supp:
        defined.update(_extract_defined_supp_targets(txt))
    return defined


def find_missing_supp_targets(
    bases: set[str],
    supp_text: list[tuple[str, str]] | str | None,
    require_figs: bool = False,
) -> list[str]:
    if supp_text is None:
        return []
    defined = _extract_defined_supp_targets_from_source(supp_text)
    supp_has_figs = require_figs or any(lbl.startswith("Supplementary Fig.") for lbl in defined)
    missing = []
    for lbl in sorted(bases):
        is_supp_target = (
            lbl.startswith("Supplementary Table")
            or lbl.startswith("Supplementary Note")
            or (supp_has_figs and lbl.startswith("Supplementary Fig."))
        )
        if is_supp_target and lbl not in defined:
            missing.append(lbl)
    return missing


def check_xrefs(
    old_text: str,
    new_text: str,
    supp_text: list[tuple[str, str]] | str | None,
    old_supp_text: list[tuple[str, str]] | str | None = None,
    old_supp_is_new: bool = False,
) -> dict:
    old_bases = extract_xref_bases(old_text)
    new_bases = extract_xref_bases(new_text)
    old_body_bases = extract_xref_bases("\n\n".join(p for _, p in body_lines_with_numbers(old_text)))
    new_body_bases = extract_xref_bases("\n\n".join(p for _, p in body_lines_with_numbers(new_text)))
    old_narr_bases = extract_xref_bases(_narrative_paragraphs_text(old_text))
    new_narr_bases = extract_xref_bases(_narrative_paragraphs_text(new_text))

    # Catch body-only drops masked by Methods/Legends, narrative+Methods drops masked by Legends, and full-file drops
    dropped_bases = sorted(
        (old_body_bases - new_body_bases)
        | (old_narr_bases - new_narr_bases)
        | (old_bases - new_bases)
    )
    if old_supp_is_new:
        old_missing = find_missing_supp_targets(old_bases, supp_text)
        old_had_figs = False
    else:
        old_supp_ref = old_supp_text if old_supp_text is not None else supp_text
        old_missing = find_missing_supp_targets(old_bases, old_supp_ref)
        old_had_figs = (
            any(lbl.startswith("Supplementary Fig.") for lbl in _extract_defined_supp_targets_from_source(old_supp_ref))
            if old_supp_ref is not None
            else False
        )
    new_missing = find_missing_supp_targets(new_bases, supp_text, require_figs=old_had_figs)
    old_ooo_xrefs = find_out_of_order_xrefs(old_text)
    new_ooo_xrefs = find_out_of_order_xrefs(new_text)

    return {
        "old_refs": len(old_bases),
        "new_refs": len(new_bases),
        "dropped_figure_or_supp_refs": dropped_bases,
        "old_missing_supp_targets": old_missing,
        "missing_supp_targets": new_missing,
        "old_out_of_order_xrefs": old_ooo_xrefs,
        "out_of_order_xrefs": new_ooo_xrefs,
    }


def _clean_for_acronyms(text: str) -> str:
    """Strip YAML/comments/code fences/## References and mask images & inline code preserving offsets and line numbers."""
    t = strip_references_section(strip_yaml_frontmatter(text))
    t = CODE_FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t)
    t = MD_IMAGE_RE.sub(lambda m: " " * len(m.group(0)), t)
    t = MD_LINK_TEXT_RE.sub(r"\1", t)
    return _mask_inline_code(t, " ", preserve_len=True)


_ACR_STOPWORDS = frozenset({
    "a", "an", "the", "of", "in", "on", "to", "for", "by", "with", "from", "at",
    "as", "and", "or", "is", "are", "was", "were", "be", "this", "that", "these",
    "those", "its", "their", "our", "each", "all", "into", "over", "via", "per",
    "we", "they", "it",
})


def _matches_expansion(prev_words: list[str], base: str) -> bool:
    """Lightweight advisory check that `base` plausibly abbreviates the preceding phrase."""
    content = [w for w in prev_words if w not in _ACR_STOPWORDS]
    if not content:
        return False
    local = content[-6:]
    parts = [p.lower() for p in re.split(r"[-/]", base) if len(p) >= 2]
    if base.lower() in local or any(len(p) >= 4 and any(w.startswith(p) for w in local) for p in parts):
        return True
    base_letters = re.sub(r"([A-Z]{2,4})/\1$", r"\1", base)
    letters = [ch.lower() for ch in base_letters if ch.isalpha()]
    if not letters:
        return False
    span = max(len(letters) + 4, 8)
    for start_wi, sw in enumerate(prev_words):
        if len(prev_words) - start_wi > span or not sw.startswith(letters[0]):
            continue
        if sw in _ACR_STOPWORDS:
            is_the = sw == "the" and len(letters) >= 4
            is_latin_in = sw == "in" and start_wi + 1 < len(prev_words) and prev_words[start_wi + 1] in ("situ", "vitro", "vivo", "silico")
            if not (is_the or is_latin_in):
                continue
        # Simple greedy left-to-right scan preferring word initials over internal letters
        wi, ci, c_inits, last_wi = start_wi, 0, 0, start_wi
        matched = True
        for li, ch in enumerate(letters):
            found = False
            # Prefer matching as the initial of the current or a later word first
            for wj in range(wi + (1 if ci > 0 else 0), len(prev_words)):
                if prev_words[wj][0] == ch:
                    if prev_words[wj] not in _ACR_STOPWORDS:
                        c_inits += 1
                    wi, ci, last_wi, found = wj, 1, wj, True
                    break
            if not found and li > 0 and not (base.isupper() and len(letters) <= 3):
                pos = prev_words[wi].find(ch, ci)
                if pos != -1:
                    ci, last_wi, found = pos + 1, wi, True
            if not found:
                matched = False
                break
        if matched and c_inits >= min(len(letters), 2) and last_wi >= len(prev_words) - 2:
            return True
    return False


def extract_defined_acronyms(text: str) -> dict[str, int]:
    """Return acronym -> earliest character offset for advisory acronym checks."""
    clean = _clean_for_acronyms(text)
    defs: dict[str, int] = {}
    for m in ACR_DEF_RE.finditer(clean):
        acr = m.group(1)
        if len(acr) < 2:
            continue
        if sum(1 for c in acr if c.isupper()) < 2 and not re.search(r"[a-z]-?[A-Z]", acr):
            continue
        prefix = re.split(r"[.!?;\)\]]|\n[ \t]*\n", clean[max(0, m.start() - 130):m.start()])[-1]
        if not re.search(r"[A-Za-z]+(?:[\s\-]+\d+)?[*_\"'”’]*\s*$", prefix):
            continue
        if len(acr) >= 4:
            base = re.sub(r"(?:ases|s)$", "", acr)
        elif len(acr) == 3 and acr.endswith("s") and acr[-2].isupper():
            base = acr[:-1]
        else:
            base = acr
        prev_words = [
            part.lower()
            for tok in re.findall(r"[A-Za-z]+", prefix)
            for part in re.split(r"(?<=[a-z])(?=[A-Z])", tok)
            if part
        ][-12:]
        if prev_words and _matches_expansion(prev_words, base):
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
    in_para = False
    in_blockquote = False
    for ln in clean.splitlines(keepends=True):
        s = ln.strip()
        if not in_fenced_div and FENCED_DIV_OPEN_RE.match(s):
            in_fenced_div = True
            in_inline_non_body = False
            in_para = False
            in_blockquote = False
            masked_lines.append(" " * len(ln))
            continue
        if in_fenced_div:
            if FENCED_DIV_CLOSE_RE.match(s):
                in_fenced_div = False
            masked_lines.append(" " * len(ln))
            continue
        if not s or ln.lstrip().startswith("#") or ln.lstrip().startswith("|") or _HR_RE.match(s) or MD_REF_DEF_RE.match(ln):
            in_inline_non_body = False
            in_para = False
            in_blockquote = False
            masked_lines.append(ln if not s else " " * len(ln))
            continue
        if s.startswith(">"):
            if not in_blockquote:
                in_inline_non_body = False
                in_para = False
                in_blockquote = True
        elif in_blockquote:
            in_inline_non_body = False
            in_para = False
            in_blockquote = False
        if LIST_ITEM_RE.match(ln):
            in_inline_non_body = False
            in_para = False
        s_unquoted = re.sub(r"^>\s?", "", s)
        if not in_para and INLINE_NON_BODY_PARA_RE.match(s_unquoted):
            in_inline_non_body = True
            in_para = True
            masked_lines.append(" " * len(ln))
            continue
        if in_inline_non_body:
            masked_lines.append(" " * len(ln))
            continue
        in_para = True
        masked_lines.append(_mask_inline_code(ln, " ", preserve_len=True))
    masked = "".join(masked_lines)

    skip_short = {
        "OR", "ID", "NO", "IN", "AT", "US", "AM", "PM", "IS", "IT", "AS", "TO",
        "OF", "ON", "BY", "AI", "ML", "DNA", "RNA", "GC", "TM", "3D", "SE", "SD", "CI",
    }
    list_def_cue_re = re.compile(r"\b(?:denotes?|stands?\s+for|abbreviates?|subscripts?|acronyms?|abbreviations?)\b", re.IGNORECASE)
    issues = []
    for acr, def_pos in sorted(defs.items()):
        if any(v in skip_short for v in acr_variants(acr)):
            continue
        def_pos = min(defs[v] for v in acr_usage_variants(acr) if v in defs)
        pat_parts = [re.escape(v) for v in acr_usage_variants(acr)]
        pat = re.compile(rf"(?<![A-Za-z0-9_])(?:{'|'.join(pat_parts)})(?![A-Za-z0-9_])")
        for m in pat.finditer(masked):
            # Ignore acronym suffixes embedded inside capitalized proper tool names (e.g. `ToolX-MSA`)
            if m.start() > 0 and masked[m.start() - 1] == "-":
                if re.search(r"[A-Z][A-Za-z0-9]*-$", masked[max(0, m.start() - 30):m.start()]):
                    continue
            if m.start() + 5 < def_pos:
                # Ignore self-referencing expansion phrases immediately preceding `(ACR)`, e.g.
                # `the WASP2 allele-specific pipeline (WASP2)` (<=45 chars), or explicit list definitions
                # `Subscripts hf, CR1, ... denote cluster-robust (CR1)` (<=95 chars, same sentence only)
                between = clean[m.end():def_pos]
                span_len = def_pos - m.start()
                if not re.search(r"[.!?;:]|\n[ \t]*\n", between):
                    if span_len <= 45:
                        continue
                    pre_win = clean[max(0, m.start() - 30):m.start()]
                    sent_start_part = re.split(r"[.!?;:]|\n[ \t]*\n", pre_win)[-1]
                    sent_prefix = sent_start_part + clean[m.start():def_pos]
                    if span_len <= 95 and list_def_cue_re.search(sent_prefix):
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

    old_used_before = find_used_before_defined(old_text, old_defs)
    used_before = find_used_before_defined(new_text, new_defs)

    return {
        "old_defined_count": len(old_defs),
        "new_defined_count": len(new_defs),
        "lost_definitions_still_used": lost_definitions,
        "old_used_before_defined": old_used_before,
        "used_before_defined": used_before,
    }


def _strip_commonmark_code_spans(para: str) -> tuple[str, bool]:
    """Strip CommonMark inline code spans (supporting escaped `\\`` / `\\\\` and multi-backtick spans) in strict O(N) time; returns (stripped, has_unclosed)."""
    if "`" not in para:
        return para, False
    n = len(para)
    # Pre-index maximal backtick runs by length (closing runs inside code spans are never backslash-escaped per CommonMark §6.1).
    runs_by_len: dict[int, list[tuple[int, int]]] = {}
    k = 0
    while k < n:
        if para[k] == "`":
            k2 = k
            while k2 < n and para[k2] == "`":
                k2 += 1
            runs_by_len.setdefault(k2 - k, []).append((k, k2))
            k = k2
        else:
            k += 1
    pos_idx: dict[int, int] = {}
    out: list[str] = []
    i = 0
    unclosed = False
    while i < n:
        if para[i] == "\\" and i + 1 < n and para[i + 1] in ("\\", "`"):
            out.append(para[i:i + 2] if para[i + 1] == "\\" else "c")
            i += 2
            continue
        if para[i] == "`":
            j = i
            while j < n and para[j] == "`":
                j += 1
            tlen = j - i
            lst = runs_by_len.get(tlen)
            found = -1
            if lst:
                p = pos_idx.get(tlen, 0)
                while p < len(lst) and lst[p][0] < j:
                    p += 1
                pos_idx[tlen] = p
                if p < len(lst):
                    found = lst[p][1]
                    pos_idx[tlen] = p + 1
            if found != -1:
                out.append("c\x00")
                i = found
            else:
                unclosed = True
                out.append(para[i:j])
                i = j
        else:
            out.append(para[i])
            i += 1
    return "".join(out), unclosed


_NON_MARKUP_STAR_RE = re.compile(
    r"(?:"
    r"(?:(?<=[¹²³⁴⁵⁶⁷⁸⁹%✓✗✔✘†‡])(\*{1,3})|(?<=\x00)(\*)|(?<!\*)\b(?:[A-Za-z]{1,2}\d+|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(\*{1,3})|(?<![\w*])[A-Za-z](\*))(?=[\s,.;:)\]/=\-]|$)"
    r"|(?<=[A-Z0-9])(\*)(?=\d+(?![0-9*]))"
    r"|(?<![\w*])[A-Za-z](\*)(?=[A-Za-z][A-Za-z0-9]*(?=[\s);:\]]|$|\.(?!\w)))"
    r"|(?:^|(?<=[\(\s,;]))(\*{1,3})(?=[\)\s,;:]|$)"
    r")"
)


def _strip_non_markup_stars(text_s: str) -> str:
    """
    Linear-time parity-aware exemption for scientific stars (`Jones²*`, `0.42*`, `P < 0.01**`,
    `0.001***`, `1.2e5***`, `d2*`, `T2*`, `| *** |`, `0.0001 ***`, `x*`, `x*/y*`, `x*=0.5`,
    `HLA-B*27`, `CYP2D6*4`, `O(n*log n)`, `N*k`): strips a candidate star run ONLY when
    preceding bold/italic counts are even, so closing markup like `*Figure 1*`, `*P < 0.05*`,
    `**20%**`, `*R²*`, `**P < 0.01**`, `d*N/dS*`, `p*K_a*`, `K*d,app*`, `P*adj-BH*`, `n*log*`,
    and `A*27*` stays balanced.
    """
    out_parts: list[str] = []
    last = 0
    prior_bold = 0
    prior_italic = 0
    for m in _NON_MARKUP_STAR_RE.finditer(text_s):
        grp_idx = next(i for i in range(1, 8) if m.group(i) is not None)
        star_start, star_end = m.start(grp_idx), m.end(grp_idx)
        seg = text_s[last:star_start]
        for r in re.finditer(r"\*+", seg):
            rl = r.end() - r.start()
            prior_bold += rl // 2
            prior_italic += rl % 2
        k = star_end - star_start
        bold_add, italic_add = k // 2, k % 2
        if grp_idx == 7:
            ok = prior_bold % 2 == 0 and prior_italic % 2 == 0
        else:
            ok = (bold_add == 0 or prior_bold % 2 == 0) and (italic_add == 0 or prior_italic % 2 == 0)
        out_parts.append(seg)
        if not ok:
            out_parts.append(text_s[star_start:star_end])
            prior_bold += bold_add
            prior_italic += italic_add
        last = star_end
    out_parts.append(text_s[last:])
    return "".join(out_parts)


_CURRENCY_AT_RE = re.compile(
    r"\$(?:[1-9]\d{0,2}(?:,\d{3}){1,6}|\d+)(?:\.\d+)?(?!(?:\.\d|,\d{3}|\d))(?:[kKMBT])?"
    r"(?=[\s,.;:)\]\–\-—/\*+?!\"”'’]|$)"
)
_CURRENCY_PREV_OK_RE = re.compile(r"(?:^|[\s(\[—–\-+/≈~\"“'‘\*:<>≤≥]|(?:US|USD|CA|CAD|AU|AUD|NZ|HK|SG))$")
_MATH_BARE_FUNCS = frozenset({
    "sqrt", "log", "ln", "exp", "sin", "cos", "tan", "csc", "sec", "cot",
    "sinh", "cosh", "tanh", "asin", "acos", "atan", "atan2", "min", "max", "abs",
    "sign", "sgn", "norm", "rank", "mean", "var", "cov", "std", "corr", "prob",
    "logit", "expit", "argmax", "argmin", "softmax", "sigmoid", "inf", "sup", "lim",
    "mod", "det", "dim", "deg", "gcd", "arg", "tr",
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota",
    "kappa", "lambda", "mu", "nu", "xi", "pi", "rho", "sigma", "tau", "phi", "chi", "psi", "omega",
})
_UNESCAPED_DOLLAR2_RE = re.compile(r"(?<!\\)(?:\\\\)*\$\$")
_DISPLAY_MATH_SPAN_RE = re.compile(r"(?<!\\)(?:\\\\)*\$\$[\s\S]+?(?<!\\)(?:\\\\)*\$\$")


def _inline_code_spans(text: str) -> list[tuple[int, int]]:
    """Return non-overlapping (start, end) spans of single-line CommonMark inline code spans in strict O(N) time."""
    if "`" not in text:
        return []
    spans: list[tuple[int, int]] = []
    runs_by_len: dict[int, list[tuple[int, int]]] = {}
    all_runs: list[tuple[int, int, int, bool]] = []

    def _flush_line() -> None:
        if not all_runs:
            return
        pos_idx: dict[int, int] = {k: 0 for k in runs_by_len}
        cursor = -1
        for rs, _, rlen, escaped in all_runs:
            if rs < cursor or escaped:
                continue
            lst = runs_by_len.get(rlen)
            if not lst:
                continue
            p = pos_idx.get(rlen, 0)
            while p < len(lst) and lst[p][0] <= rs:
                p += 1
            pos_idx[rlen] = p
            if p < len(lst):
                _, ce = lst[p]
                spans.append((rs, ce))
                cursor = ce
                pos_idx[rlen] = p + 1
        runs_by_len.clear()
        all_runs.clear()

    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            _flush_line()
            i += 1
            continue
        if ch == "`":
            bs = 0
            b = i - 1
            while b >= 0 and text[b] == "\\":
                bs += 1
                b -= 1
            escaped = (bs % 2 == 1)
            j = i
            while j < n and text[j] == "`":
                j += 1
            rlen = j - i
            runs_by_len.setdefault(rlen, []).append((i, j))
            if escaped and rlen >= 2:
                all_runs.append((i + 1, j, rlen - 1, False))
            else:
                all_runs.append((i, j, rlen, escaped))
            i = j
            continue
        i += 1
    _flush_line()
    return spans


def _mask_inline_code(text: str, repl: str = " ", preserve_len: bool = False) -> str:
    """Replace CommonMark inline code spans (single- and multi-backtick, honoring escaped `\\``) using O(N) `_inline_code_spans`."""
    spans = _inline_code_spans(text)
    if not spans:
        return text
    out: list[str] = []
    last = 0
    for cs, ce in spans:
        out.append(text[last:cs])
        out.append((repl * (ce - cs)) if preserve_len else repl)
        last = ce
    out.append(text[last:])
    return "".join(out)


def _count_display_math_delims(s: str) -> int:
    """Count unescaped `$$` display-math delimiters on one line outside inline code spans."""
    if "$$" not in s:
        return 0
    spans = _inline_code_spans(s)
    if spans:
        buf = list(s)
        for cs, ce in spans:
            for k in range(cs, ce):
                buf[k] = " "
        s = "".join(buf)
    return len(_UNESCAPED_DOLLAR2_RE.findall(s))


def _math_delims_balanced(inner: str) -> bool:
    """Return True if `()`/`[]` nesting in `inner` closes cleanly (allowing half-open math intervals `[0, 1)`)."""
    depth = 0
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def _looks_like_currency_prose(inner: str) -> bool:
    """Return True if a digit-starting `$inner$` contains non-math prose words (`$50–100 per genome ... 12.4$`)."""
    stripped = re.sub(r"\\[A-Za-z]+", " ", inner)
    for _ in range(2):
        stripped = re.sub(r"\{[^{}]*\}", " ", stripped)
    words = [w for w in re.findall(r"(?<![A-Za-z])[a-z]{2,}(?![A-Za-z])", stripped) if w not in _MATH_BARE_FUNCS]
    return len(words) >= 2 or any(len(w) >= 4 for w in words)


def _code_and_math_spans(text: str) -> list[tuple[int, int]]:
    """Return non-overlapping (start, end) spans for inline code, display `$$...$$`, and inline `$...$` math (ignoring currency)."""
    spans: list[tuple[int, int]] = _inline_code_spans(text)
    buf = list(text)
    for cs, ce in spans:
        for k in range(cs, ce):
            if buf[k] != "\n":
                buf[k] = " "
    masked = "".join(buf)
    for dm in _DISPLAY_MATH_SPAN_RE.finditer(masked):
        spans.append((dm.start(), dm.end()))
        for k in range(dm.start(), dm.end()):
            if buf[k] != "\n":
                buf[k] = " "
    s = "".join(buf)
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "$":
            j = i + 1
            while j < n and s[j] != "\n":
                if s[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if s[j] == "$":
                    break
                j += 1
            if j < n and s[j] == "$" and j > i + 1:
                inner = s[i + 1:j]
                starts_digit = inner[0].isdigit()
                next_is_digit = j + 1 < n and s[j + 1].isdigit()
                if (
                    not inner[0].isspace()
                    and not inner[-1].isspace()
                    and _math_delims_balanced(inner)
                    and not (starts_digit and next_is_digit)
                    and not (starts_digit and inner[-1] in "—–,;:/|-*+")
                    and not (starts_digit and _looks_like_currency_prose(inner))
                ):
                    spans.append((i, j + 1))
                    i = j + 1
                    continue
            m_curr = _CURRENCY_AT_RE.match(s, i)
            if m_curr and _CURRENCY_PREV_OK_RE.search(s[max(0, i - 4):i]):
                i = m_curr.end()
                continue
        i += 1
    merged: list[tuple[int, int]] = []
    for s0, e0 in sorted(spans):
        if merged and s0 <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e0))
        else:
            merged.append((s0, e0))
    return merged


def _strip_inline_math_and_currency(s: str) -> str:
    """Linear O(N) scanner replacing inline LaTeX `$...$` with `math` and currency literals with `curr`."""
    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            out.append(s[i:i + 2])
            i += 2
            continue
        if ch == "$":
            # Scan to next unescaped `$` on the same line
            j = i + 1
            while j < n and s[j] != "\n":
                if s[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if s[j] == "$":
                    break
                j += 1
            if j < n and s[j] == "$" and j > i + 1:
                inner = s[i + 1:j]
                starts_digit = inner[0].isdigit()
                next_is_digit = j + 1 < n and s[j + 1].isdigit()
                is_math = (
                    not inner[0].isspace()
                    and not inner[-1].isspace()
                    and _math_delims_balanced(inner)
                    and not (starts_digit and next_is_digit)
                    and not (starts_digit and inner[-1] in "—–,;:/|-*+")
                    and not (starts_digit and _looks_like_currency_prose(inner))
                )
                if is_math:
                    out.append("math")
                    i = j + 1
                    continue
            # Not valid inline math — check if it is a standalone currency literal
            m_curr = _CURRENCY_AT_RE.match(s, i)
            if m_curr and _CURRENCY_PREV_OK_RE.search(s[max(0, i - 4):i]):
                out.append("curr")
                i = m_curr.end()
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _check_markup_issues_in_span(span: str) -> list[str]:
    """Return list of unbalanced markup issue strings for a prose paragraph or Markdown table cell."""
    found: list[str] = []
    no_code, bad_ticks = _strip_commonmark_code_spans(span)
    if bad_ticks:
        found.append("odd_backticks")
    clean_p = MD_LINK_RE.sub("link", no_code)
    no_math = _DISPLAY_MATH_SPAN_RE.sub("math", clean_p)
    if _UNESCAPED_DOLLAR2_RE.search(no_math):
        found.append("unbalanced_display_math")
    no_math = _strip_inline_math_and_currency(no_math)
    no_math_iv = _HTML_TEN_SUP_RE.sub(lambda m: "10^" + m.group(1).replace("–", "-"), no_math)
    _ep_unit = (
        r"(?:%|°[CF]|\s?(?:%|pp|PFU|CFU|rpm|IU|min|hrs?|days?|wks?|yrs?|k?Da|[kMG]?Hz|[kMG]?Pa"
        r"|kb|Mb|Gb|bp|nt|aa|[kcdmunpfµμ]?mol|[kcdmunpfµμ][gLlmMsV]|[kMGT]B|[gLmMsVhKd]|°[CF]|[kKMB])"
        r"(?:/[A-Za-zµμ]{1,5})?)"
    )
    _ep_num = (
        r"(?:10(?:\^\{?[-+−–]?\d+\}?|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+)"
        r"|(?:\d+(?:,\d{3}){0,6}(?:\.\d+)?|\.\d+)(?:\s*[×xX]\s*10(?:\^\{?[-+−–]?\d+\}?|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+)|[eE][-+]?\d+)?)"
        rf"{_ep_unit}?"
    )
    _ep = rf"(?:[-+−–]?{_ep_num}|[-+−–]?math{_ep_unit}?|[-+−–]?(?:∞|inf|Inf|INF))"
    no_intervals = re.sub(rf"\[{_ep},\s*{_ep}\)", " ", no_math_iv)
    no_intervals = re.sub(rf"\({_ep},\s*{_ep}\]", " ", no_intervals)
    if no_intervals.count("(") != no_intervals.count(")"):
        found.append(f"unbalanced_parens ({no_intervals.count('(')} vs {no_intervals.count(')')})")
    if no_intervals.count("[") != no_intervals.count("]"):
        found.append(f"unbalanced_brackets ({no_intervals.count('[')} vs {no_intervals.count(']')})")
    no_bullet = re.sub(r"^\s*\*\s+", "", no_math)
    no_esc = no_bullet.replace("\\\\", "bs").replace(r"\*", "")
    no_sig = re.sub(r"(?<=/)\*(?=\.[A-Za-z0-9]+|/|\s|$)|(?<=\s)\*(?=/)", "", no_esc)
    no_sig = _strip_non_markup_stars(no_sig)
    runs = [len(m.group(0)) for m in re.finditer(r"\*+", no_sig)]
    bold_cnt = sum(k // 2 for k in runs)
    italic_cnt = sum(k % 2 for k in runs)
    if bold_cnt % 2 != 0:
        found.append(f"odd_bold_markers ({bold_cnt})")
    if italic_cnt % 2 != 0:
        found.append(f"odd_italic_markers ({italic_cnt})")
    return found


def _is_emphasis_markup_issue(item: dict) -> bool:
    iss = item.get("issue", "")
    return "odd_bold_markers" in iss or "odd_italic_markers" in iss


_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)(?:\\\\)*\|")
_ENDS_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)(?:\\\\)*\|$")
_GFM_SEP_RE = re.compile(r"^\|(?:\s*:?-{1,}:?\s*\|)*\s*:?-{1,}:?\s*\|?\s*$")


def _count_unescaped_pipes(s: str) -> int:
    return len(_UNESCAPED_PIPE_RE.findall(s))


def _split_unescaped_pipes(s: str) -> list[str]:
    """Split a Markdown table row into cell strings on unescaped `|` delimiters (preserving truncated trailing cells)."""
    positions = [m.end() - 1 for m in _UNESCAPED_PIPE_RE.finditer(s)]
    if not positions:
        return []
    cells = [s[positions[i] + 1:positions[i + 1]] for i in range(len(positions) - 1)]
    if not _ENDS_UNESCAPED_PIPE_RE.search(s):
        tail = s[positions[-1] + 1:]
        if tail.strip():
            cells.append(tail)
    return cells


def _iter_gfm_tables(text: str) -> list[tuple[tuple[int, str], tuple[int, str], list[tuple[int, str]]]]:
    """Return confirmed GFM pipe tables outside code fences & $$ math as (header, sep, body_rows)."""
    tables: list[tuple[tuple[int, str], tuple[int, str], list[tuple[int, str]]]] = []
    clean = strip_yaml_frontmatter(text)
    fence_char: str | None = None
    in_display_math = False
    pending_header: tuple[int, str] | None = None
    cur_header: tuple[int, str] | None = None
    cur_sep: tuple[int, str] | None = None
    cur_body: list[tuple[int, str]] = []

    def flush_tbl() -> None:
        nonlocal cur_header, cur_sep, cur_body
        if cur_header is not None and cur_sep is not None:
            tables.append((cur_header, cur_sep, cur_body))
        cur_header, cur_sep, cur_body = None, None, []

    for idx, ln in enumerate(clean.splitlines(), 1):
        s = ln.strip()
        is_fence, fence_char = _fence_toggle(s, fence_char)
        if is_fence or fence_char is not None:
            flush_tbl()
            pending_header = None
            continue
        if not s:
            in_display_math = False
            flush_tbl()
            pending_header = None
            continue
        dd_count = _count_display_math_delims(s)
        if in_display_math:
            if dd_count % 2 == 1:
                in_display_math = False
            continue
        if dd_count % 2 == 1 and not s.startswith("|"):
            in_display_math = True
            flush_tbl()
            pending_header = None
            continue
        if cur_header is None:
            if pending_header is not None and _GFM_SEP_RE.match(s):
                cur_header = pending_header
                cur_sep = (idx, s)
                cur_body = []
                pending_header = None
            elif s.startswith("|") and not _GFM_SEP_RE.match(s):
                pending_header = (idx, s)
            else:
                pending_header = None
        else:
            if s.startswith("|"):
                cur_body.append((idx, s))
            else:
                flush_tbl()
                pending_header = None
    flush_tbl()
    return tables


def _find_unbalanced_markup_with_fp(
    text: str,
    file_label: str | None = None,
    check_table_cells: bool = False,
) -> list[tuple[dict, tuple[str, str]]]:
    """Check balanced backticks, parens, brackets, bold `**`, and italic `*` per paragraph (and optionally confirmed GFM table cells)."""
    unbalanced: list[tuple[dict, tuple[str, str]]] = []
    for line_no, para in iter_paragraphs(text, body_only=False):
        fp_prefix = para[:60]
        for issue in _check_markup_issues_in_span(para):
            item: dict = {"line": line_no, "issue": issue}
            if file_label is not None:
                item["file"] = file_label
            unbalanced.append((item, (issue, fp_prefix)))

    if check_table_cells:
        for (hdr_idx, hdr_s), _sep, body_rows in _iter_gfm_tables(text):
            for idx, row_s in [(hdr_idx, hdr_s), *body_rows]:
                for cell in _split_unescaped_pipes(row_s):
                    c_s = cell.strip()
                    if not c_s:
                        continue
                    for issue in _check_markup_issues_in_span(c_s):
                        item = {"line": idx, "issue": f"table_cell:{issue}"}
                        if file_label is not None:
                            item["file"] = file_label
                        unbalanced.append((item, (f"table_cell:{issue}", c_s[:60])))
    return unbalanced


def find_unbalanced_markup(text: str) -> list[dict]:
    """Check balanced backticks, parens, brackets, bold `**`, and italic `*` per paragraph."""
    return [item for item, _ in _find_unbalanced_markup_with_fp(text)]


def _find_malformed_md_tables_with_fp(
    text: str,
    file_label: str | None = None,
) -> list[tuple[dict, tuple[str, str]]]:
    """Check GFM Markdown pipe tables (confirmed by separator row, outside code fences & $$ math) for column/truncation errors."""
    issues: list[tuple[dict, tuple[str, str]]] = []

    def add_tbl_issue(line_no: int, msg: str, row_s: str) -> None:
        item: dict = {"line": line_no, "issue": msg}
        if file_label is not None:
            item["file"] = file_label
        issues.append((item, (msg, row_s[:60])))

    for (hdr_idx, hdr_s), (sep_idx, sep_s), body_rows in _iter_gfm_tables(text):
        hdr_trailing = bool(_ENDS_UNESCAPED_PIPE_RE.search(hdr_s))
        sep_trailing = bool(_ENDS_UNESCAPED_PIPE_RE.search(sep_s))
        hdr_cols = _count_unescaped_pipes(hdr_s) - (1 if hdr_trailing else 0)
        sep_cols = _count_unescaped_pipes(sep_s) - (1 if sep_trailing else 0)
        if not hdr_trailing:
            add_tbl_issue(hdr_idx, "malformed_md_table (missing trailing |)", hdr_s)
        if not sep_trailing:
            add_tbl_issue(sep_idx, "malformed_md_table (missing trailing |)", sep_s)
        if hdr_trailing and sep_trailing:
            exp_cols = hdr_cols
            if sep_cols != exp_cols:
                add_tbl_issue(sep_idx, f"malformed_md_table ({sep_cols} cols vs {exp_cols})", sep_s)
        elif not hdr_trailing and sep_trailing:
            exp_cols = sep_cols
        elif hdr_trailing and not sep_trailing:
            exp_cols = hdr_cols
        else:
            exp_cols = max(hdr_cols, sep_cols)
        for idx, row_s in body_rows:
            if not _ENDS_UNESCAPED_PIPE_RE.search(row_s):
                add_tbl_issue(idx, "malformed_md_table (missing trailing |)", row_s)
            else:
                cols = _count_unescaped_pipes(row_s) - 1
                if cols != exp_cols:
                    add_tbl_issue(idx, f"malformed_md_table ({cols} cols vs {exp_cols})", row_s)
    return issues


def _diff_new_by_fp(
    old_pairs: list[tuple[dict, tuple[str, str]]],
    new_pairs: list[tuple[dict, tuple[str, str]]],
) -> list[dict]:
    """Return items in `new_pairs` whose fingerprint multiplicity exceeds `old_pairs`."""
    rem = Counter(fp for _, fp in old_pairs)
    newly: list[dict] = []
    for item, fp in new_pairs:
        if rem[fp] > 0:
            rem[fp] -= 1
        else:
            newly.append(item)
    return newly


def check_supp_integrity(
    old_supp: list[tuple[str, str]] | str | None,
    supp: list[tuple[str, str]] | str,
) -> dict:
    """Audit companion supplementary file(s) individually for unbalanced markup (incl. table cells) and malformed Markdown tables."""
    supp_files: list[tuple[str | None, str]] = (
        [(None, supp)] if isinstance(supp, str) else [(name, txt) for name, txt in supp]
    )
    if not supp_files or all(not txt for _, txt in supp_files):
        return {
            "markup_unbalanced": [],
            "new_markup_unbalanced": [],
            "malformed_tables": [],
            "new_malformed_tables": [],
        }
    multi = len(supp_files) > 1
    new_unbal_pairs: list[tuple[dict, tuple[str, str]]] = []
    new_tbl_pairs: list[tuple[dict, tuple[str, str]]] = []
    for name, txt in supp_files:
        lbl = name if (multi and name) else None
        new_unbal_pairs.extend(_find_unbalanced_markup_with_fp(txt, file_label=lbl, check_table_cells=True))
        new_tbl_pairs.extend(_find_malformed_md_tables_with_fp(txt, file_label=lbl))

    if old_supp is not None:
        old_files: list[tuple[str | None, str]] = (
            [(None, old_supp)] if isinstance(old_supp, str) else [(name, txt) for name, txt in old_supp]
        )
        old_unbal_pairs: list[tuple[dict, tuple[str, str]]] = []
        old_tbl_pairs: list[tuple[dict, tuple[str, str]]] = []
        for _, txt in old_files:
            old_unbal_pairs.extend(_find_unbalanced_markup_with_fp(txt, check_table_cells=True))
            old_tbl_pairs.extend(_find_malformed_md_tables_with_fp(txt))
        newly_unbal = _diff_new_by_fp(old_unbal_pairs, new_unbal_pairs)
        newly_tbl = _diff_new_by_fp(old_tbl_pairs, new_tbl_pairs)
    else:
        newly_unbal = []
        newly_tbl = []
    return {
        "markup_unbalanced": [item for item, _ in new_unbal_pairs],
        "new_markup_unbalanced": newly_unbal,
        "malformed_tables": [item for item, _ in new_tbl_pairs],
        "new_malformed_tables": newly_tbl,
    }


def count_prose_spelling(word: str, prose: str) -> int:
    """Count word occurrences while skipping Title-Case proper nouns/surnames (`National Center`, `Anti-Defense`, `Gray et al.`)."""
    count = 0
    for m in re.finditer(rf"\b{word}\b", prose, re.IGNORECASE):
        tok = m.group(0)
        if tok[0].isupper():
            before = prose[max(0, m.start() - 40):m.start()]
            after = prose[m.end():m.end() + 18]
            if re.search(r"\b(?:[A-Z]|[a-z]{1,3}[A-Z])[A-Za-z0-9\-]*[ \t]+$", before):
                continue
            if re.search(r"\b[A-Z][A-Za-z0-9]*-$", before):
                continue
            # Surname citations like `Gray et al.`, `Gray (2024)`, and `Gray[1]` / `(Gray, 2024)`
            if re.match(r"(?:['’]s)?[ \t]*(?:et\s+al\.|\(\d{4}[a-z]?\))", after):
                continue
            if word.lower() in {"gray", "grey"} and (
                re.match(r"(?:['’]s)?[ \t]*\[\d", after)
                or (before.rstrip().endswith("(") and re.match(r",\s*\d{4}[a-z]?\)", after))
            ):
                continue
            # Mid-sentence proper institution like `the Center for Genomics` (not sentence-initial `Modeling of ...`)
            if before.strip() and not re.search(r"[.!?]\s*$", before) and re.match(r"[ \t]+(?:of|for)\b", after):
                continue
        count += 1
    return count


def count_em_dashes_prose(text: str, body_only: bool = False) -> tuple[int, list[int]]:
    clean = strip_references_section(strip_yaml_frontmatter(text))
    total = 0
    lines = []
    fence_char: str | None = None
    skip_level: int | None = None
    in_fenced_div = False
    in_inline_non_body = False
    in_para = False
    in_blockquote = False
    for i, ln in enumerate(clean.splitlines(), 1):
        s_strip = ln.strip()
        s = ln.lstrip()
        is_fence, fence_char = _fence_toggle(s_strip, fence_char)
        if is_fence:
            in_inline_non_body = False
            in_para = False
            in_blockquote = False
            continue
        if fence_char is not None:
            continue
        if s.startswith("|"):
            in_inline_non_body = False
            in_para = False
            in_blockquote = False
            continue
        if body_only:
            if not in_fenced_div and FENCED_DIV_OPEN_RE.match(s_strip):
                in_fenced_div = True
                in_inline_non_body = False
                in_para = False
                in_blockquote = False
                continue
            if in_fenced_div:
                if FENCED_DIV_CLOSE_RE.match(s_strip):
                    in_fenced_div = False
                continue
            mh = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
            if mh:
                in_inline_non_body = False
                in_para = False
                in_blockquote = False
                lvl = len(mh.group(1))
                sec = _clean_heading_text(mh.group(2))
                if skip_level is not None and lvl > skip_level:
                    continue
                if (lvl >= 2 and NON_BODY_HEADING_RE.match(sec)) or (lvl == 1 and REFERENCES_HEADING_RE.match(sec)):
                    skip_level = lvl
                    continue
                if skip_level is not None and lvl <= skip_level:
                    skip_level = None
                continue
            if s_strip.startswith("#"):
                in_inline_non_body = False
                in_para = False
                in_blockquote = False
                continue
            if skip_level is not None:
                continue
            if not s_strip or _HR_RE.match(s_strip) or MD_REF_DEF_RE.match(ln) or s_strip.startswith("!["):
                in_inline_non_body = False
                in_para = False
                in_blockquote = False
                continue
            if s_strip.startswith(">"):
                if not in_blockquote:
                    in_inline_non_body = False
                    in_para = False
                    in_blockquote = True
            elif in_blockquote:
                in_inline_non_body = False
                in_para = False
                in_blockquote = False
            if LIST_ITEM_RE.match(ln):
                in_inline_non_body = False
                in_para = False
            s_unquoted = re.sub(r"^>\s?", "", s_strip)
            if not in_para and INLINE_NON_BODY_PARA_RE.match(s_unquoted):
                in_inline_non_body = True
                in_para = True
                continue
            if in_inline_non_body:
                continue
            in_para = True
        c = _mask_inline_code(ln, "").count("—")
        if c:
            total += c
            lines.append(i)
    return total, lines


def check_hygiene(old_text: str, new_text: str, is_preflight: bool = False) -> dict:
    old_em, _ = count_em_dashes_prose(old_text, body_only=False)
    new_em, new_em_lines = count_em_dashes_prose(new_text, body_only=False)
    old_body_em, _ = count_em_dashes_prose(old_text, body_only=True)
    new_body_em, new_body_em_lines = count_em_dashes_prose(new_text, body_only=True)

    density = compute_density(new_text)
    old_density = density if is_preflight else compute_density(old_text)

    prose_only = BARE_URL_RE.sub(" ", _mask_inline_code(strip_non_prose(strip_references_section(strip_yaml_frontmatter(new_text))), " "))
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
        clean_p = _mask_inline_code(MD_LINK_RE.sub(" ", para), " ")
        for kind, pat in AI_TELL_PATTERNS:
            for m in pat.finditer(clean_p):
                ai_hits.append({"line": line_no, "kind": kind, "match": m.group(0)[:60]})
    ai_hits.sort(key=lambda x: x["line"])

    old_unbal_pairs = _find_unbalanced_markup_with_fp(old_text, check_table_cells=True)
    new_unbal_pairs = _find_unbalanced_markup_with_fp(new_text, check_table_cells=True)
    new_unbal = [item for item, _ in new_unbal_pairs]
    newly_unbal = _diff_new_by_fp(old_unbal_pairs, new_unbal_pairs)

    old_tbl_pairs = _find_malformed_md_tables_with_fp(old_text)
    new_tbl_pairs = _find_malformed_md_tables_with_fp(new_text)
    new_tbl = [item for item, _ in new_tbl_pairs]
    newly_tbl = _diff_new_by_fp(old_tbl_pairs, new_tbl_pairs)

    spaced_en_cnt = 0
    spaced_en_lines: list[int] = []
    for line_no, para in iter_paragraphs(new_text, body_only=True):
        c_en = _mask_inline_code(para, "code").count(" – ")
        if c_en:
            spaced_en_cnt += c_en
            spaced_en_lines.append(line_no)

    return {
        "em_dashes_old": old_em,
        "em_dashes_new": new_em,
        "em_dash_lines": new_em_lines,
        "em_dashes_body_old": old_body_em,
        "em_dashes_body_new": new_body_em,
        "em_dash_body_lines": new_body_em_lines,
        "spaced_en_dashes_body": spaced_en_cnt,
        "spaced_en_dash_body_lines": spaced_en_lines,
        "old_density": old_density,
        "density": density,
        "body_max_sentence_words": density["body_max_sentence_words"],
        "body_sentences_gt_60w": density["body_sentences_gt_60w"],
        "mixed_uk_us_spelling": mixed_spelling,
        "ai_tell_hits": ai_hits,
        "old_markup_unbalanced_count": len(old_unbal_pairs),
        "markup_unbalanced": new_unbal,
        "new_markup_unbalanced": newly_unbal,
        "malformed_tables": new_tbl,
        "new_malformed_tables": newly_tbl,
    }


def preflight_recommendations(hyg: dict, has_supp: bool) -> dict:
    d = hyg["density"]
    n_gt60 = len(d["body_sentences_gt_60w"])
    n_trig = len(d["dense_trigger_sentences"])
    needs_full_p1 = (
        d["parens_per_sentence"] > 1.50
        or d["mean_sentence_words"] > 36.0
        or d["sents_4plus_parens"] >= 12
        or d["sents_3plus_pvals"] >= 12
        or n_gt60 >= 3
    )

    if needs_full_p1:
        supp_note = "" if has_supp else " — create companion SUPPLEMENTARY.md (or SKIP only if standalone)"
        p1 = f"FULL (mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} content parens/sent, {n_trig} dense sentences{supp_note})"
    elif n_trig > 0:
        supp_note = "" if has_supp else "; no supplement"
        p1 = f"TARGETED_OR_SKIP (already lean: mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} content parens/sent; inspect only {n_trig} dense sentence(s) if Rule-2 bloat exists{supp_note})"
    else:
        supp_note = "" if has_supp else "; no supplement"
        p1 = f"SKIP (already lean: mean {d['mean_sentence_words']}w, {d['parens_per_sentence']} content parens/sent, 0 triggers{supp_note})"

    if d["mean_sentence_words"] > 36.0 or n_gt60 >= 3:
        p2 = "FULL (clarity or >60w sentences detected)"
    elif hyg["mixed_uk_us_spelling"]:
        p2 = f"SURGICAL (mechanically lean; fix {len(hyg['mixed_uk_us_spelling'])} mixed UK/US spelling pair(s) & concrete defects; zero lateral rewrites)"
    else:
        p2 = "SURGICAL (draft appears mechanically clean; fix only concrete defects & cross-doc consistency; zero lateral rewrites)"

    body_em = hyg.get("em_dashes_body_new", hyg["em_dashes_new"])
    body_spaced_en = hyg.get("spaced_en_dashes_body", 0)
    if body_em > 0 or body_spaced_en >= 3 or len(hyg["ai_tell_hits"]) >= 3:
        en_note = f", {body_spaced_en} spaced en-dashes" if body_spaced_en > 0 else ""
        p3 = f"FULL ({body_em} body em-dashes{en_note}, {len(hyg['ai_tell_hits'])} AI-tell hits)"
    elif body_spaced_en > 0 or len(hyg["ai_tell_hits"]) > 0:
        parts = []
        if body_spaced_en > 0:
            parts.append(f"{body_spaced_en} spaced en-dash(es)")
        if hyg["ai_tell_hits"]:
            parts.append(f"{len(hyg['ai_tell_hits'])} AI-tell hit(s)")
        p3 = f"SURGICAL ({', '.join(parts)}; scan body for structural tells on first polish, or flagged lines + Pass 1–2 touched paragraphs on repeat runs)"
    else:
        non_body_em = hyg["em_dashes_new"] - body_em
        nb_note = f"; {non_body_em} in Methods/Legends" if non_body_em > 0 else ""
        p3 = f"SURGICAL_OR_SKIP (0 body em/spaced-en dashes{nb_note}, 0 regex AI-tell hits; scan body for structural tells on first polish, or touched paragraphs only on repeat runs)"

    crowded = d.get("crowded_sections", [])
    if d.get("numbers_per_sentence", 0.0) > 4.5 or crowded:
        supp_note = "" if has_supp else " — create companion SUPPLEMENTARY.md if needed"
        focus_adv = (
            f"CONSIDER focus mode ({d['numbers_per_sentence']} nums/sent overall; "
            f"{len(crowded)} crowded section(s) >4.5 nums/sent — anchor each subsection on "
            f"1-2 core results and move supporting analyses to Supplement{supp_note})"
        )
    else:
        focus_adv = None

    return {
        "pass1_scidedense": p1,
        "pass2_sciwrite": p2,
        "pass3_humanizer": p3,
        "focus_mode_advisory": focus_adv,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Pre-flight readiness & Layer-A integrity checker for paper-polish.")
    ap.add_argument("--preflight", action="store_true", help="Pre-flight readiness mode (no --old required)")
    ap.add_argument("--old", default=None, help="Baseline file path or git:<rev>:<path> (required unless --preflight)")
    ap.add_argument("--new", required=True, help="Draft file path or git:<rev>:<path>")
    ap.add_argument("--supp", action="append", default=[], help="Companion supplementary file(s)")
    ap.add_argument("--old-supp", action="append", default=[], help="Optional baseline supplementary file(s) to detect new markup/table regressions in --supp")
    ap.add_argument("--refs", default=None, help="Optional REFERENCES.md file")
    ap.add_argument("--show-all", action="store_true", help="Print all dense trigger sentences and warnings without truncation")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    if not args.preflight and not args.old:
        ap.error("--old is required unless --preflight is set")

    new_text = load_text(args.new)
    old_text = new_text if args.preflight else load_text(args.old)
    supp_files = [(Path(p).name if not p.startswith("git:") else p.split(":", 2)[-1], load_text(p)) for p in args.supp]
    old_supp_files = (
        None
        if (args.preflight or not args.old_supp)
        else [(Path(p).name if not p.startswith("git:") else p.split(":", 2)[-1], load_text(p)) for p in args.old_supp]
    )
    supp_source = supp_files if args.supp else None
    is_brand_new_supp = bool(args.old_supp) and all(p in ("/dev/null", os.devnull) for p in args.old_supp)
    old_supp_source = None if (old_supp_files is None or is_brand_new_supp) else old_supp_files
    refs_text = load_text(args.refs) if args.refs else None

    cites = check_citations(old_text, new_text, refs_text)
    xrefs = check_xrefs(old_text, new_text, supp_source, old_supp_text=old_supp_source, old_supp_is_new=is_brand_new_supp)
    acros = check_acronyms(old_text, new_text)
    hyg = check_hygiene(old_text, new_text, is_preflight=args.preflight)
    supp_chk = check_supp_integrity(old_supp_files, supp_files)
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
            warnings.append(f"Out-of-order first-appearance citations (pre-existing): {ooo_slice}")
        else:
            ooo_slice = new_ooo_only if args.show_all else new_ooo_only[:5]
            warnings.append(f"Out-of-order first-appearance citations (advisory — verify in Layer B): {ooo_slice}")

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

    if xrefs["out_of_order_xrefs"]:
        old_ooo_map = {k: {x["cited"] for x in v} for k, v in xrefs["old_out_of_order_xrefs"].items()}
        new_ooo_xrefs = {
            k: [x for x in v if x["cited"] not in old_ooo_map.get(k, set())]
            for k, v in xrefs["out_of_order_xrefs"].items()
        }
        new_ooo_xrefs = {k: v for k, v in new_ooo_xrefs.items() if v}
        if args.preflight or not new_ooo_xrefs:
            warnings.append(f"Out-of-order display-item first appearances (pre-existing): {xrefs['out_of_order_xrefs']}")
        else:
            warnings.append(f"Out-of-order display-item first appearances (advisory — verify in Layer B): {new_ooo_xrefs}")

    struct_unbal = [x for x in hyg["markup_unbalanced"] if not _is_emphasis_markup_issue(x)]
    new_struct_unbal = [x for x in hyg["new_markup_unbalanced"] if not _is_emphasis_markup_issue(x)]
    emph_unbal = [x for x in hyg["markup_unbalanced"] if _is_emphasis_markup_issue(x)]
    new_emph_unbal = [x for x in hyg["new_markup_unbalanced"] if _is_emphasis_markup_issue(x)]
    if struct_unbal:
        if args.preflight or not new_struct_unbal:
            preexisting.append(f"Unbalanced structural delimiters (pre-existing): {struct_unbal}")
        else:
            blockers.append(f"Unbalanced structural delimiters on lines: {new_struct_unbal}")
    if emph_unbal:
        if args.preflight or not new_emph_unbal:
            warnings.append(f"Potential unbalanced emphasis markers (* / **, pre-existing): {emph_unbal}")
        else:
            warnings.append(f"Potential unbalanced emphasis markers (* / **; advisory — verify in Layer B): {new_emph_unbal}")

    if hyg["malformed_tables"]:
        newly_tbl = hyg["new_malformed_tables"]
        if args.preflight or not newly_tbl:
            preexisting.append(f"Malformed Markdown table rows (pre-existing): {hyg['malformed_tables']}")
        else:
            blockers.append(f"Malformed Markdown table rows on lines: {newly_tbl}")

    supp_struct_unbal = [x for x in supp_chk["markup_unbalanced"] if not _is_emphasis_markup_issue(x)]
    supp_new_struct_unbal = [x for x in supp_chk["new_markup_unbalanced"] if not _is_emphasis_markup_issue(x)]
    supp_emph_unbal = [x for x in supp_chk["markup_unbalanced"] if _is_emphasis_markup_issue(x)]
    supp_new_emph_unbal = [x for x in supp_chk["new_markup_unbalanced"] if _is_emphasis_markup_issue(x)]
    if supp_struct_unbal:
        if not args.preflight and supp_new_struct_unbal:
            blockers.append(f"New unbalanced structural delimiters in --supp: {supp_new_struct_unbal}")
        else:
            preexisting.append(f"Unbalanced structural delimiters in --supp (pre-existing): {supp_struct_unbal}")
    if supp_emph_unbal:
        if not args.preflight and supp_new_emph_unbal:
            warnings.append(f"Potential unbalanced emphasis markers in --supp (* / **; advisory — verify in Layer B): {supp_new_emph_unbal}")
        else:
            warnings.append(f"Potential unbalanced emphasis markers in --supp (* / **, pre-existing): {supp_emph_unbal}")

    if supp_chk["malformed_tables"]:
        if not args.preflight and supp_chk["new_malformed_tables"]:
            blockers.append(f"New malformed Markdown table rows in --supp: {supp_chk['new_malformed_tables']}")
        else:
            preexisting.append(f"Malformed Markdown table rows in --supp (pre-existing): {supp_chk['malformed_tables']}")

    if acros["lost_definitions_still_used"]:
        warnings.append(f"Acronyms defined in baseline but possibly undefined in final (advisory — verify in Layer B): {acros['lost_definitions_still_used']}")

    if acros["used_before_defined"]:
        old_ubd_acrs = {x["acronym"] for x in acros.get("old_used_before_defined", [])}
        new_ubd_only = [x for x in acros["used_before_defined"] if x["acronym"] not in old_ubd_acrs]
        if args.preflight or not new_ubd_only:
            ubd = acros["used_before_defined"] if args.show_all else acros["used_before_defined"][:8]
            tag = " (pre-existing)" if not args.preflight else ""
            warnings.append(f"Acronyms used bare before earliest definition{tag}: {ubd}")
        else:
            ubd = new_ubd_only if args.show_all else new_ubd_only[:8]
            warnings.append(f"Acronyms used bare before earliest definition (advisory — verify in Layer B): {ubd}")
    if hyg["em_dashes_new"] > 0:
        non_body_em = hyg["em_dashes_new"] - hyg["em_dashes_body_new"]
        em_detail = f"{hyg['em_dashes_new']} total; {hyg['em_dashes_body_new']} body, {non_body_em} Methods/Legends" if non_body_em > 0 else f"{hyg['em_dashes_new']}"
        warnings.append(f"Em-dashes remaining ({em_detail}) on lines: {hyg['em_dash_lines']}")
    if hyg["spaced_en_dashes_body"] > 0:
        warnings.append(f"Spaced en-dashes (' – ') in body prose ({hyg['spaced_en_dashes_body']}) on lines: {hyg['spaced_en_dash_body_lines']}")
    if hyg["body_sentences_gt_60w"]:
        gt60_locs = [f"L{x['line']}({x['words']}w)" for x in hyg["body_sentences_gt_60w"]]
        gt60_slice = gt60_locs if args.show_all else gt60_locs[:10]
        suffix = "" if len(gt60_slice) == len(gt60_locs) else ", ..."
        warnings.append(
            f"Body sentences >60 words ({len(gt60_locs)}; max {hyg['body_max_sentence_words']}w): "
            f"{', '.join(gt60_slice)}{suffix}"
        )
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
        "supp_integrity": supp_chk,
    }

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        d = hyg["density"]
        od = hyg["old_density"]
        hdr = "Pre-Flight Readiness" if args.preflight else f"Layer-A Integrity Verdict: {verdict}"
        print(f"=== {hdr} ===")
        if args.preflight:
            print(f"Density:    {d['body_words']:,} body words | {d['body_sentences']} sents (mean {d['mean_sentence_words']}w, max {d['body_max_sentence_words']}w, >60w: {len(d['body_sentences_gt_60w'])}) | {d['body_numbers']} nums ({d['numbers_per_sentence']}/sent; >4.5 secs: {len(d['crowded_sections'])})")
            print(f"            {d['content_parens']} content parens ({d['parens_per_sentence']}/sent; >=3: {d['sents_3plus_parens']}, >=4: {d['sents_4plus_parens']}; {d['total_parens']} total) | >=3 P-vals: {d['sents_3plus_pvals']} (max {d['max_pvals_in_sentence']})")
        else:
            print(
                f"Density:    {od['body_words']:,} -> {d['body_words']:,} body words ({d['body_words'] - od['body_words']:+,}) | "
                f"{od['body_sentences']} -> {d['body_sentences']} sents (mean {od['mean_sentence_words']}w -> {d['mean_sentence_words']}w, max {od['body_max_sentence_words']}w -> {d['body_max_sentence_words']}w, >60w: {len(od['body_sentences_gt_60w'])} -> {len(d['body_sentences_gt_60w'])})"
            )
            print(
                f"            nums/sent {od['numbers_per_sentence']} -> {d['numbers_per_sentence']} (>4.5 secs: {len(od['crowded_sections'])} -> {len(d['crowded_sections'])}) | "
                f"content parens {od['content_parens']} ({od['parens_per_sentence']}/sent) -> {d['content_parens']} ({d['parens_per_sentence']}/sent; >=4: {d['sents_4plus_parens']}) | >=3 P-vals: {d['sents_3plus_pvals']}"
            )
        print(f"Citations:  {cites['old_unique']} -> {cites['new_unique']} unique ({cites['new_total_mentions']} mentions)"
              + (f" | refs={cites['refs_total']}" if cites["refs_total"] is not None else ""))
        print(f"Cross-refs: {xrefs['old_refs']} -> {xrefs['new_refs']} unique Fig/Supp targets")
        if not args.preflight:
            print(f"Acronyms:   {acros['old_defined_count']} -> {acros['new_defined_count']} defined"
                  f" | lost={acros['lost_definitions_still_used']}"
                  f" | used_before_def={len(acros['used_before_defined'])}")
        else:
            print(f"Acronyms:   {acros['new_defined_count']} defined | used_before_def={len(acros['used_before_defined'])}")
        em_body_note = (
            f" (body {hyg['em_dashes_body_old']} -> {hyg['em_dashes_body_new']})"
            if (hyg["em_dashes_body_old"] != hyg["em_dashes_old"] or hyg["em_dashes_body_new"] != hyg["em_dashes_new"])
            else ""
        )
        spaced_en_note = f" | spaced en-dashes={hyg['spaced_en_dashes_body']}" if hyg["spaced_en_dashes_body"] > 0 else ""
        print(f"Hygiene:    em-dashes {hyg['em_dashes_old']} -> {hyg['em_dashes_new']}{em_body_note}"
              f"{spaced_en_note}"
              f" | mixed UK/US={len(hyg['mixed_uk_us_spelling'])}"
              f" | AI tells={len(hyg['ai_tell_hits'])}"
              f" | unbalanced={len(hyg['markup_unbalanced'])}")
        if args.preflight:
            print("\nRecommended Pass Scope:")
            print(f"  Pass 1 (scidedense): {recs['pass1_scidedense']}")
            print(f"  Pass 2 (sciwrite):   {recs['pass2_sciwrite']}")
            print(f"  Pass 3 (humanizer):  {recs['pass3_humanizer']}")
            if recs.get("focus_mode_advisory"):
                print(f"  Focus mode:          {recs['focus_mode_advisory']}")
            if d.get("crowded_sections"):
                print(f"\nHigh Numeric-Density Sections (>4.5 nums/sent; {len(d['crowded_sections'])} total):")
                for sec in d["crowded_sections"]:
                    print(
                        f"  - L{sec['line']:3d} {sec['heading'][:55]}: "
                        f"{sec['words']}w, {sec['sentences']} sents, {sec['numbers']} nums "
                        f"({sec['numbers_per_sentence']}/sent), {sec['parens_per_sentence']} parens/sent"
                    )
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
        if not args.preflight and d.get("crowded_sections"):
            print(f"\nRemaining High Numeric-Density Sections (>4.5 nums/sent; {len(d['crowded_sections'])} total):")
            for sec in d["crowded_sections"]:
                print(
                    f"  - L{sec['line']:3d} {sec['heading'][:55]}: "
                    f"{sec['words']}w, {sec['sentences']} sents, {sec['numbers']} nums "
                    f"({sec['numbers_per_sentence']}/sent), {sec['parens_per_sentence']} parens/sent"
                )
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
