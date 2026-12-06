#!/usr/bin/env python3
"""
Programmatic density & lossless numeric conservation audit for the `scidedense` skill.

Compares a before (`--old`) and after (`--new`) scientific manuscript alongside
one or more companion supplementary files (`--supp`), reporting:
  - Word count, parenthetical block count, sentence-length stats (>60w check)
  - Numeric token counts before vs after
  - Exact numeric conservation: tokens removed from Main Text that are present
    in `--supp` vs tokens unaccounted for (with source-line snippets from `--old`)
  - Added/mutated numeric tokens (`new - old`), preserving sign and unit class
    (`%`, fold `×`, `k`/`M`/`B`/`kb`/`Mb`/`bp`/`aa`, or scalar), normalizing
    decimal <-> scientific notation (`0.0054` == `5.4 × 10⁻³`), handling bare
    powers of 10 (`10⁻⁸⁵` == `10^-85` == `10^{-85}` == `1e-85`), and ignoring
    non-data symbol superscripts (`R²`, `χ²`, `σ⁷⁰`).

Usage:
  python3 audit_numbers.py --old git:HEAD:draft.md --new draft.md --supp SUPPLEMENTARY.md
  python3 audit_numbers.py --strict-no-add --old /tmp/pass1.md --new draft.md
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
import difflib
import json
import re
import subprocess
import sys
from collections import Counter
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
from pathlib import Path

SUP_EXP_TRANS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
MINUS_TRANS = str.maketrans({"−": "-", "—": " ", "μ": "µ"})

# Strip non-data superscripts/subscripts on statistical/biological symbols (e.g. *R*², R^2, s^{-1}, *R*<sup>2</sup>, *t*<sub>1/2</sub>)
SYMBOL_SUP_UNICODE_RE = re.compile(r"(?<=[A-Za-zα-ωΑ-Ω\*_])[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
_ASCII_SUB_BEFORE_SUP_RE = re.compile(
    r"(?:(?<=[A-Za-zα-ωΑ-Ω\*])|(?<=[A-Za-z]\}))_(?:\{(?:[^{}\n]|\{[^{}\n]*\})+\}|[A-Za-z0-9]+)(?=\^)"
)
SYMBOL_SUP_ASCII_RE = re.compile(r"(?:(?<=[A-Za-zα-ωΑ-Ω\*])|(?<=[A-Za-z][\}_])|(?<=[A-Za-z]__))\^(?:\{(?:[-+–]?\d+|\d+[-+–])\}|\d+[-+–]|[-+–]?\d+)")
_HTML_TEN_SUP_RE = re.compile(r"(?:(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)|(?<=\d[×xX]))10<sup>\s*([-+–]?\d+)\s*</sup>", re.IGNORECASE)
_HTML_SYMBOL_SUP_RE = re.compile(
    r"((?:[A-Za-zα-ωΑ-Ω\*]|[A-Za-z]_{1,2}|</(?:i|em|b|strong)>))<sup>\s*(?:[-+–]?\d+|\d+[-+–])\s*</sup>",
    re.IGNORECASE,
)
_HTML_SUB_SPAN_RE = re.compile(r"<sub>(?:(?!</?sub\b)[^\n])*?</sub>", re.IGNORECASE)

# Normalize Unicode superscript exponents & LaTeX braces on base 10
# (e.g. 10⁻⁸⁵ -> 10^-85, 10^{-85} -> 10^-85, 2x10⁻⁵ -> 2x10^-5, 2X10^{-5} -> 2X10^-5, 2\times10^{-5} -> 2×10^-5)
LATEX_TIMES_RE = re.compile(r"\\times(?![A-Za-z])")
LATEX_TEN_EXP_RE = re.compile(r"(?:(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)|(?<=\d[×xX]))10\^\{([-+]?\d+)\}")
TEN_UNICODE_EXP_RE = re.compile(r"(?:(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)|(?<=\d[×xX]))10([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)")

# Unit suffixes (longest first; supports SI & microbiology/lab units including Nature-style `ml`/`µl`/`dl`, `kDa`/`Da`, `PFU`/`CFU`, `rpm`, `Pa`, `IU`, `mol`, `hr`/`hrs`, and slash denominators)
_SIMPLE_UNIT = r"(?:%|pp|PFU|CFU|rpm|IU|min|hrs?|k?Da|[kMG]?Hz|[kMG]?Pa|kb|Mb|Gb|bp|nt|aa|[munpfµ]?mol|[kcdmunpfµ][gLlmMsV]|[kMGT]B|[gLmMsVhK]|[×xXkMB])"
_DENOM_UNIT = r"(?:[kcdmunpfµ][gLlmMsV]|[gLlmMsVhK]|k?Da|mol|min|hrs?|day|wk|yr|bp|kb|Mb|Gb)"
_UNIT_ALT = rf"(?:{_SIMPLE_UNIT}(?:/{_DENOM_UNIT})?)"

# Matches standalone numeric literals including bare 10^b, a×10^b, aeb, leading-dot decimals (.05, -.12),
# percentages, fold-changes, and SI/magnitude/bio unit suffixes (302k, 3.49M, 10kb, 50kDa, 10.5mM, 100ng/mL, 10ng/ml, 10µl, 24.9pp, 25X, 10^8PFU/mL, 10,000rpm).
# Lookahead prevents decimal/comma/exponent truncation on unlisted units while allowing `10.` at sentence end.
_SCI_INT_PART = r"(?:[1-9]\d{0,2}(?:,\d{3}){1,6}(?!,\d{3}(?!\d))|0\d+(?!,\d{3}(?!\d))|0|\d{4,}|[1-9]\d{0,2}(?!,\d{3}(?!\d)))"
SCI_RE = re.compile(
    r"(?<![A-Za-z0-9.])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)"
    r"(?:"
    rf"(?:[-+])?10\^[-+]?\d+{_UNIT_ALT}?"
    rf"|(?:[-+])?(?:{_SCI_INT_PART}(?:\.\d+)?|\.\d+)(?:\s*[×xX]\s*10\^[-+]?\d+|[eE][-+]?\d+)?{_UNIT_ALT}?"
    r")"
    r"(?!(?:[A-Za-z0-9µ]|\.\d|\^[-+]?\d|\s*[×xX]\s*10\^[-+]?\d|_{1,2}[A-Za-z0-9]))"
)

UNIT_SUFFIX_RE = re.compile(
    rf"((?:%|pp|PFU|CFU|rpm|IU|min|hrs?|k?Da|[kMG]?Hz|[kMG]?Pa|kb|Mb|Gb|bp|nt|aa|[munpfµ]?mol|[kcdmunpfµ][gLlmMsV]|[kMGT]B|[gLmMsVhK]|[xkMB])(?:/{_DENOM_UNIT})?)$"
)

CITATION_BRACKET_RE = re.compile(r"\[(\s*\d+(?:\s*[,–\-]\s*\d+)*\s*)\](?!\()")
LATEX_CITE_RE = re.compile(r"\\cite[a-z]*\{[^}]*\}")
CODE_FENCE_RE = re.compile(
    r"^[ \t]*(`{3,})[^`\n]*\r?\n.*?(?:^[ \t]*\1`*[ \t]*\r?$|\Z)|^[ \t]*(~{3,})[^\n]*\r?\n.*?(?:^[ \t]*\2~*[ \t]*\r?$|\Z)",
    re.DOTALL | re.MULTILINE,
)
YAML_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
MD_LINK_TARGET_RE = re.compile(r"\[([^\[\]\n]+)\]\((?:[^()\n]|\([^()\n]*\))*\)")
MD_REF_DEF_RE = re.compile(
    r"(?m)^[ \t]*\[(\d+)\]:[ \t]*(?:<[^>\n]+>|(?:https?://|mailto:|/|#|\./|\.\./)\S+|\S+\.[A-Za-z]{2,}\S*)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\)))?[ \t]*\r?$"
)
_ANY_MD_REF_DEF_RE = re.compile(
    r"(?m)^[ \t]*\[[^\]\n]+\]:[ \t]*(?:<[^>\n]+>|(?:https?://|mailto:|/|#|\./|\.\./)\S+|\S+\.[A-Za-z]{2,}\S*)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\)))?[ \t]*\r?$"
)
BARE_URL_RE = re.compile(r"https?://[^\s<>)\]]+")
_HR_RE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")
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

NON_BODY_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(?:"
    r"(?:online\s+|star\s*[★*]?\s*|materials\s+and\s+|experimental\s+)?methods\b"
    r"|(?:main\s+)?figure\s+legends?\b"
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
    r")",
    re.IGNORECASE,
)
REFERENCES_HEADING_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:references|bibliography)\b", re.IGNORECASE)
_XWS = r"(?:[ \t]+|[ \t]*\r?\n(?![ \t]*(?:\r?\n|#))[ \t]*)"
_XWS_OPT = r"(?:[ \t]*|[ \t]*\r?\n(?![ \t]*(?:\r?\n|#))[ \t]*)"
_SUBPANEL_SEP = (
    r"(?:[–\-][A-Za-z]|(?:,\s*and\s+|\s+and\s+|,\s*)[b-zB-Z]"
    r"(?![A-Za-z0-9_^⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉\*]|</?(?:sup|sub)\b|\s*[=<>≤≥≈~]))"
)
_PANEL_TOK = rf"S?\d+[A-Za-z](?:{_SUBPANEL_SEP}+)?(?![0-9A-Za-z%×]|_{{1,3}}[A-Za-z0-9]|\.\d|,\d{{3}}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
_PANEL_ITEM = rf"{_PANEL_TOK}(?:[ \t]*[–\-][ \t]*{_PANEL_TOK}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_PANEL_TOK_UNAMBIG = (
    rf"(?:S\d+[A-Za-z]|\d+[a-fA-FijlnopqrtuvwyzIJNOQRTUWYZ])"
    rf"(?:{_SUBPANEL_SEP}+)?(?![0-9A-Za-z%×]|_{{1,3}}[A-Za-z0-9]|\.\d|,\d{{3}}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
)
_PANEL_ITEM_UNAMBIG = rf"{_PANEL_TOK_UNAMBIG}(?:[ \t]*[–\-][ \t]*{_PANEL_TOK}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_PLAIN_XREF_TOK = r"S?\d+(?![0-9A-Za-z%×]|_{1,3}[A-Za-z0-9]|\.\d|,\d{3}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
_ANY_XREF_TOK = rf"(?:{_PANEL_TOK}|{_PLAIN_XREF_TOK})"
_ANY_XREF_ITEM = rf"{_ANY_XREF_TOK}(?:[ \t]*[–\-][ \t]*{_ANY_XREF_TOK}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_ANY_XREF_UNAMBIG = (
    rf"(?:S\d+(?:[A-Za-z](?:{_SUBPANEL_SEP}+)?)?|\d+[a-fA-FijlnopqrtuvwyzIJNOQRTUWYZ](?:{_SUBPANEL_SEP}+)?)"
    r"(?![0-9A-Za-z%×]|_{1,3}[A-Za-z0-9]|\.\d|,\d{3}(?!\d)|/\d|-(?!S\d)[A-Za-z])"
)
_ANY_XREF_ITEM_UNAMBIG = rf"{_ANY_XREF_UNAMBIG}(?:[ \t]*[–\-][ \t]*{_ANY_XREF_TOK}|(?![ \t]*[–\-][ \t]*(?:S?\d|[−\-+]?(?:\d|\.\d))))"
_XREF_COMMA_FOLLOW = (
    r"(?=[ \t]*(?:[,.;:\)\]\[\*_—–\"”'’?!]|$"
    r"|\r?\n(?=[ \t]*(?:\r?\n|$|[,.;:\)\]\[\*_—–\"”'’?!]|\band\b|\bor\b))"
    r"|\((?![\d±−\-+]|n\s*=)"
    r"|\band\b|\bor\b"
    r"|\bfor\b(?=\s+(?:details|comparison|summary|overview|full|extended|additional|complete|all)\b)"
    r"|\bin\b(?=\s+(?:the\s+(?:Supplement|Supplementary|Appendix|Methods|main)|Supplement|Methods)\b)))"
)
_XREF_AND_VERBS = (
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
_XREF_AND_PARTICIPLES = (
    r"showing|confirming|revealing|demonstrating|indicating|suggesting|illustrating|summarizing|summarising"
    r"|comparing|providing|presenting|containing|including|capturing|depicting|quantifying|listing|reporting"
    r"|describing|spanning|covering|stratifying|detailing|highlighting|plotting|mapping|ranking|testing"
    r"|tabulating|documenting|combining|integrating|separating|distinguishing|evaluating|assessing|examining"
    r"|exploring|supporting|matching|linking|outlining|using|regarding|concerning"
)
_XREF_AND_OBJ_DET = r"(?:the|a|an|this|these|that|those|our|its|their|each|all|both|how|whether|why|what|when|where)\b"
_XREF_AND_TRANS_VERB = (
    r"(?!(?:of|out|in|for|per|by|at|on|to|with|from|mg|ng|ug|pg|kg|ml|ul|dl|mm|nm|um|cm|km|hz|ms|min|hr|bp|kb|mb|gb|aa|nt|pp"
    r"|thousand|million|billion|mice|rats|taxa|loci|foci|bacteria|fungi|archaea|criteria|phenomena|spectra|data|people|children|women|men|percent)\b)"
    rf"(?:[a-z]{{3,}}(?<!s)|details|covers|features|measures|estimates|uses)(?=\s+{_XREF_AND_OBJ_DET})"
)
_XREF_AND_LY_ADV = (
    rf"[a-z]{{3,}}ly(?=\s+(?:{_XREF_AND_VERBS}|is|are|was|were|have|has|had|do|does|did|can|could|may|might|will|would|should|must|not|only)\b)"
)
_XREF_AND_FOLLOW_WORD = (
    rf"(?:{_XREF_AND_VERBS}|{_XREF_AND_PARTICIPLES}"
    r"|and|or|is|are|was|were|have|has|had|do|does|did|can|could|may|might|will|would|should|must"
    r"|that|which|where|when|while|whereas|each|not|only|respectively|separately|jointly|together|alone|also|still|further|specifically|collectively"
    r"|across|below|above|before|after|via|as|both|versus|vs|throughout|beyond|without"
    r"|in(?=\s+(?:the\s+(?:Supplement|Supplementary|Appendix|Methods|main|text|paper|manuscript|study)|Supplement|Supplementary|Appendix|Methods)\b)"
    r"|for(?=\s+(?:details|comparison|summary|overview|full|extended|additional|complete|all|each|both|the)\b)"
    r"|of(?=\s+(?:our|this|these|the\s+(?:study|paper|manuscript|text|article|work|supplement|supplementary|appendix|main|present|current))\b)"
    r"|from(?=\s+(?:our|this|the)\b))\b"
)
_XREF_AND_UNIT_GUARDED_VERB = (
    rf"(?<!\d[kMBghdmsLVKxX])(?:[ \t]+|[ \t]*\r?\n[ \t]*)(?:{_XREF_AND_TRANS_VERB}|{_XREF_AND_LY_ADV})\b"
)
_XREF_AND_UNIT_GUARDED_PREP = (
    r"(?<!\d[kMBghdmsLVKxX])[ \t]+(?:with|by|at|on|under|within|between|among|to|during)\b"
)
_XREF_AND_TITLE_WORD = (
    r"(?<!\d[kMBghdmsLVKxX])[ \t]+(?:Overview|Summary|Comparison|Analysis|Details|Legends?|Captions?|Results|Methods|Data|Notes?|Tables?|Figs?\.?|Figures?|Supplementary|Extended)\b"
)
_XREF_AND_PUNCT = r"(?:[,.;:\)\]\[\*_—–\"”'’?!]|$|\((?!\d+(?:\.\d+)?%\)))"
_XREF_AND_PUNCT_STRICT = r"(?:[,.;:\)\]\[\*_—–\"”'’?!]|$|\((?![\d±−\-+]|n\s*=))"
_XREF_AND_FOLLOW = (
    rf"(?=[ \t]*{_XREF_AND_PUNCT}"
    rf"|[ \t]*\r?\n(?=[ \t]*(?:\r?\n|$|{_XREF_AND_PUNCT}|{_XREF_AND_FOLLOW_WORD}))"
    rf"|[ \t]+{_XREF_AND_FOLLOW_WORD}"
    rf"|{_XREF_AND_UNIT_GUARDED_VERB}"
    rf"|{_XREF_AND_UNIT_GUARDED_PREP}"
    rf"|{_XREF_AND_TITLE_WORD})"
)
_XREF_AND_PUNCT_ONLY = (
    rf"(?=[ \t]*{_XREF_AND_PUNCT_STRICT}"
    rf"|[ \t]*\r?\n(?=[ \t]*(?:\r?\n|$|{_XREF_AND_PUNCT_STRICT})))"
)
_XREF_PLURAL_TAIL = (
    rf"(?:(?:{_XWS_OPT},{_XWS_OPT}{_ANY_XREF_ITEM}{_XREF_COMMA_FOLLOW})+"
    rf"(?:{_XWS_OPT}(?:,{_XWS_OPT}and\b|\band\b){_XWS}(?:{_ANY_XREF_ITEM_UNAMBIG}|{_ANY_XREF_ITEM}{_XREF_AND_FOLLOW}))?"
    rf"|{_XWS_OPT}\band\b{_XWS}(?:{_ANY_XREF_ITEM_UNAMBIG}|{_ANY_XREF_ITEM}{_XREF_AND_FOLLOW})"
    rf"|{_XWS_OPT},{_XWS_OPT}and\b{_XWS}(?:{_ANY_XREF_ITEM_UNAMBIG}|{_ANY_XREF_ITEM}{_XREF_AND_PUNCT_ONLY}))?"
)
_XREF_SINGULAR_FIG_TAIL = (
    rf"(?:(?:{_XWS_OPT},{_XWS_OPT}{_PANEL_ITEM}{_XREF_COMMA_FOLLOW})+"
    rf"(?:{_XWS_OPT}(?:,{_XWS_OPT}and\b|\band\b){_XWS}(?:{_PANEL_ITEM_UNAMBIG}|{_PANEL_ITEM}{_XREF_AND_FOLLOW}))?"
    rf"|{_XWS_OPT}\band\b{_XWS}(?:{_PANEL_ITEM_UNAMBIG}|{_PANEL_ITEM}{_XREF_AND_FOLLOW})"
    rf"|{_XWS_OPT},{_XWS_OPT}and\b{_XWS}(?:{_PANEL_ITEM_UNAMBIG}|{_PANEL_ITEM}{_XREF_AND_PUNCT_ONLY}))?"
)
_XREF_LEAD = r"(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)(?<![A-Za-z0-9]___)"
_XREF_PLURAL_RE = re.compile(
    rf"{_XREF_LEAD}(?:"
    rf"Extended{_XWS}Data{_XWS}(?:Figs\.?|Figures|Tables)"
    rf"|Supplementary{_XWS}(?:Figs\.?|Figures|Tables|Notes)"
    rf"|Supp\.?{_XWS_OPT}(?:Figs\.?|Figures|Tables|Notes)"
    r"|Figs\.?|Figures|Tables"
    rf"){_XWS_OPT}"
    rf"{_ANY_XREF_ITEM}{_XREF_PLURAL_TAIL}"
)
_XREF_SINGULAR_RE = re.compile(
    rf"{_XREF_LEAD}(?:"
    r"(?:"
    rf"Extended{_XWS}Data{_XWS}(?:Fig\.?|Figure)"
    rf"|Supplementary{_XWS}(?:Fig\.?|Figure)"
    rf"|Supp\.?{_XWS_OPT}(?:Fig\.?|Figure)"
    r"|Fig\.?|Figure"
    rf"){_XWS_OPT}"
    rf"{_ANY_XREF_ITEM}{_XREF_SINGULAR_FIG_TAIL}"
    r"|(?:"
    rf"Extended{_XWS}Data{_XWS}Table"
    rf"|Supplementary{_XWS}(?:Table|Note)"
    rf"|Supp\.?{_XWS_OPT}(?:Table|Note)"
    r"|Table"
    rf"){_XWS_OPT}"
    rf"{_ANY_XREF_ITEM}"
    r")"
)
DECADE_AGE_RE = re.compile(
    r"\b(?:1[5-9]\d0|20[0-3]0)s\b|\b(?:their|his|her|early|mid|late)[-\s]+(?:[2-9]0\s*[–\-]\s*)?(?:[2-9]0)s\b",
    re.IGNORECASE,
)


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


def strip_yaml_and_comments(text: str) -> str:
    t = YAML_FRONTMATTER_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text, count=1)
    return HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t)


def strip_urls_and_links(text: str) -> str:
    t = MD_LINK_TARGET_RE.sub(r"\1", text)
    return BARE_URL_RE.sub(" ", t)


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


def _strip_citations_preserving_intervals(text: str) -> str:
    """Strip numeric citation brackets `[1]`, `[1, 2]`, `[3–5]` without stripping inline code, math brackets, `[0, 1]`, `[1,005]`, `[41,198]`, `[1,200, 1,450]`, `[001]`, `[1–100]`, `[2020–2024]`, `CI/PI/CrI: [12, 18]`, `Median 45 ms [32, 58]`, or padded `[ 1 ]`."""
    protected_spans = sorted(_code_and_math_spans(text))
    span_starts = [s for s, _ in protected_spans]

    def repl(m: re.Match) -> str:
        pos = m.start()
        idx = bisect_right(span_starts, pos) - 1
        if idx >= 0 and pos < protected_spans[idx][1]:
            return m.group(0)
        grp = m.group(1)
        if not grp or grp[0].isspace() or grp[-1].isspace():
            return m.group(0)
        if re.fullmatch(r"[1-9]\d{0,2}(?:,\d{3}){1,6}", grp) or (
            re.search(r"(?<!\d)[1-9]\d{0,2}(?:,\d{3}){1,6}(?!\d)", grp) and re.search(r",\s+|[–\-]", grp)
        ):
            return m.group(0)
        parts = re.split(r"\s*,\s*", grp.strip())
        nums: list[int] = []
        for part in parts:
            rng = re.split(r"\s*[–\-]\s*", part)
            if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit():
                if len(rng[0]) > 4 or len(rng[1]) > 4 or (len(rng[0]) > 1 and rng[0].startswith("0")) or (len(rng[1]) > 1 and rng[1].startswith("0")):
                    return m.group(0)
                a, b = int(rng[0]), int(rng[1])
                if not (0 < a <= b <= 500 and (b - a) <= 50):
                    return m.group(0)
                nums.extend([a, b])
            elif len(rng) == 1 and rng[0].isdigit():
                if len(rng[0]) > 4 or (len(rng[0]) > 1 and rng[0].startswith("0")):
                    return m.group(0)
                n = int(rng[0])
                if not (0 < n <= 500):
                    return m.group(0)
                nums.append(n)
            else:
                return m.group(0)
        before = text[max(0, m.start() - 60):m.start()]
        after = text[m.end():m.end() + 2]
        if re.search(r"(?:\\in|∈|∉|⊂|⊆|\\times|[=≈~×+])\s*\$?\s*$", before) or (
            before.endswith("$") and after.startswith("$")
        ):
            return m.group(0)
        if "," in grp or "–" in grp or "-" in grp:
            if len(nums) == 2 and nums[0] <= nums[1]:
                if re.search(
                    r"(?:(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:CI|CIs|IQR|PI|CrI|HDI|HPD)[\*_]{0,2}\s*[:=,]?"
                    r"|(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:confidence|credible|prediction|posterior|tolerance|uncertainty|bootstrap|reference)\s+interval[\*_]{0,2}\s*[:=,]?"
                    r"|(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}interquartile\s+range[\*_]{0,2}\s*[:=,]?"
                    r"|(?:^|[(\[,;:]\s*)[\*_]{0,2}(?:interval|range)[\*_]{0,2}\s*[:=,]?"
                    r"|(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:interval|range)[\*_]{0,2}\s*[:=])\s*$",
                    before,
                    re.IGNORECASE,
                ):
                    return m.group(0)
                m_prev = re.search(
                    r"(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_`$]{0,2}(-?(?:[1-9]\d{0,2}(?:,\d{3}){1,6}|\d+)(?:\.\d+)?)(?:[A-Za-zµμ%°/]{1,6})?[\*_`$]{0,2}(?:\s*(?:±|\\pm)\s*\d+(?:\.\d+)?)?[\*_`$]{0,2}(?:\s+[A-Za-zµμ%°/]{1,12})?\s+$",
                    before,
                )
                if m_prev and nums[0] <= float(m_prev.group(1).replace(",", "")) <= nums[1]:
                    pre_num = before[:m_prev.start()]
                    if re.search(
                        r"(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)[\*_]{0,2}(?:median|mean|average|IQR|CI|CIs|PI|CrI|HDI|HPD)[\*_]{0,2}(?:\s*\([^)\n]{1,20}\))?(?:\s+[A-Za-z\-]+){0,3}\s*(?:[=:,~]\s*)?$",
                        pre_num,
                        re.IGNORECASE,
                    ):
                        return m.group(0)
        return ""
    return CITATION_BRACKET_RE.sub(repl, text)


def _normalize_dashes_for_numbers(text: str) -> str:
    """Convert Unicode minus to `-`, Greek `μ` to `µ`, em-dashes to space, and en/ASCII range dashes cleanly."""
    t = text.translate(MINUS_TRANS)
    # En-dash inside scientific exponent (`1e–5`) -> `-`
    t = re.sub(r"(?<=[eE])–(?=\d)", "-", t)
    # Range en-dash after digit, Unicode letter/unit (`Å`, `Ω`, `°`, `′`, `″`, `'`), or closing bracket/paren/brace -> space
    t = re.sub(r"(?<=[^\W_])–|(?<=[%×°′″'\)\]}])–", " ", t)
    # Range en-dash / ASCII hyphen after closing inline markup (`**10**–20`, `_10 kb_–_20 kb_`, `` `10kb`–20kb ``, `<b>10</b>–20`, `$10^{-5}$–10^{-3}`) -> space
    t = re.sub(r"(?:(?<=[^\W_])|(?<=[%×°′″'ÅΩ\)\}]))(\*{1,3}|_{1,3}|`|\$)[–\-](?=\d|\.\d|\$|[\*_`])", r"\1 ", t)
    t = re.sub(r"(</(?:b|strong|i|em|code|span)>)[–\-](?=\d|\.\d)", r"\1 ", t, flags=re.IGNORECASE)
    # ASCII hyphen range after `%`, `×`, `°`, primes, `Å`, `Ω`, or closing paren/bracket/brace (`10%-20%`, `$10\text{ kb}-20\text{ kb}$`) -> space
    t = re.sub(r"(?<=[%×°′″'ÅΩ\)\]}])-(?=\d|\.\d)", " ", t)
    # Remaining en-dash immediately before a number (e.g. `(–0.05)`, `**–0.05**`, `= –0.05`) -> unary minus
    t = re.sub(r"–(?=\d|\.\d)", "-", t)
    return t.replace("–", " ")


def _mask_display_xrefs(text: str) -> str:
    """Mask singular and plural Figure/Table/Note/Extended Data cross-references without crossing heading/blank boundaries or collapsing newlines."""
    def _preserve_nl(m: re.Match) -> str:
        nl = m.group(0).count("\n")
        return "\n" * nl if nl else " "

    out: list[str] = []
    buf: list[str] = []

    def _flush() -> None:
        if buf:
            chunk = "".join(buf)
            chunk = _XREF_PLURAL_RE.sub(_preserve_nl, chunk)
            chunk = _XREF_SINGULAR_RE.sub(_preserve_nl, chunk)
            out.append(chunk)
            buf.clear()

    for ln in text.splitlines(keepends=True):
        if ln.lstrip().startswith("#"):
            _flush()
            out.append(ln)
        else:
            buf.append(ln)
    _flush()
    return "".join(out)


_UNSIGNED_NUM = r"(?:(?:[1-9]\d{0,2}(?:,\d{3}){1,6}|\d+)(?:\.\d+)?|\.\d+)"
_SCI_NUM_UNSIGNED = rf"(?:10\^[-+]?\d+|{_UNSIGNED_NUM}(?:\s*[×xX]\s*10\^[-+]?\d+|[eE][-+]?\d+)?)"
_SCI_NUM_SIGNED = rf"(?:[-+])?{_SCI_NUM_UNSIGNED}"
_DIST_FOLD_CHAIN_RE = re.compile(
    rf"(?<![A-Za-z0-9.\^])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)"
    rf"{_SCI_NUM_SIGNED}-(?:,\s*{_SCI_NUM_SIGNED}-){{0,12}}(?:,\s*|\s+)(?:and|or|to)\s+{_SCI_NUM_SIGNED}-fold"
    r"(?![A-Za-z0-9]|_{1,2}[A-Za-z0-9]|-[A-Za-z])",
    re.IGNORECASE,
)
_DIST_FOLD_ITEM_RE = re.compile(rf"({_SCI_NUM_SIGNED})-(?=(?:,|\s+(?:and|or|to)\b))", re.IGNORECASE)
# Unspaced ASCII hyphen ranges propagate unambiguous units (avoiding algebraic `1-2x`, `10-3m`).
_HYPHEN_SAFE_SIMPLE_UNIT = (
    r"(?:%|pp|PFU|CFU|rpm|IU|min|hrs?|k?Da|[kMG]?Hz|[kMG]?Pa|kb|Mb|Gb|bp|nt|aa|[munpfµ]?mol|[kcdmunpfµ][gLlmMsV]|[kMGT]B|×)"
)
_HYPHEN_SAFE_UNIT_ALT = rf"(?:{_HYPHEN_SAFE_SIMPLE_UNIT}(?:/{_DENOM_UNIT})?|{_SIMPLE_UNIT}/{_DENOM_UNIT})"

_RANGE_FOLD_ENDASH_RE = re.compile(
    rf"(?<![A-Za-z0-9.\^])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)({_SCI_NUM_SIGNED})\s*–\s*({_SCI_NUM_SIGNED})-fold(?![A-Za-z0-9]|_{1,2}[A-Za-z0-9]|-[A-Za-z])",
    re.IGNORECASE,
)
_RANGE_FOLD_HYPHEN_RE = re.compile(
    rf"(?<![A-Za-z0-9.\^])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)({_SCI_NUM_SIGNED})-({_SCI_NUM_SIGNED})-fold(?![A-Za-z0-9]|_{1,2}[A-Za-z0-9]|-[A-Za-z])",
    re.IGNORECASE,
)
_RANGE_UNIT_ENDASH_RE = re.compile(
    rf"(?<![A-Za-z0-9.\^])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)({_SCI_NUM_SIGNED})\s*–\s*({_SCI_NUM_SIGNED})({_UNIT_ALT})(?!(?:\s*10\^|\d|[A-Za-z0-9µ]|\.\d|_{1,2}[A-Za-z0-9]))"
)
_RANGE_UNIT_HYPHEN_RE = re.compile(
    rf"(?<![A-Za-z0-9.\^])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)({_SCI_NUM_SIGNED})-({_SCI_NUM_SIGNED})({_HYPHEN_SAFE_UNIT_ALT})(?!(?:\s*10\^|\d|[A-Za-z0-9µ]|\.\d|_{1,2}[A-Za-z0-9]))"
)
_HYPHEN_ID_PREFIX_RE = re.compile(r"[A-Za-z0-9_]-$")


def _propagate_range_units(text: str) -> str:
    """Propagate shared trailing `-fold` or attached units (`%`, `×`, `kb`, `µm`) across range dashes (`3.4–8.6-fold`, `13.6–37.5%`)."""
    def _sub_fold(m: re.Match) -> str:
        if _HYPHEN_ID_PREFIX_RE.search(m.string[max(0, m.start() - 2):m.start()]):
            return m.group(0)
        return f"{m.group(1)}× {m.group(2)}×"

    def _sub_unit(m: re.Match) -> str:
        if _HYPHEN_ID_PREFIX_RE.search(m.string[max(0, m.start() - 2):m.start()]):
            return m.group(0)
        return f"{m.group(1)}{m.group(3)} {m.group(2)}{m.group(3)}"

    # Convert ASCII double-hyphen en-dash ranges between positive numbers (`10--20%`, `10%--20%`, `10^-5--10^-3`, `.1--.5%`, `**10**--20`)
    # without touching negative-to-negative ranges (`-10.0--2.5%`, `-5--2`).
    t = re.sub(
        rf"(?<![-\d.A-Za-z])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)({_SCI_NUM_UNSIGNED}{_UNIT_ALT}?(?:\*{{1,3}}|_{{1,3}}|`|\$)?)--(?=\d|\.\d)",
        r"\1–",
        text,
    )
    t = _RANGE_FOLD_ENDASH_RE.sub(_sub_fold, t)
    t = _RANGE_FOLD_HYPHEN_RE.sub(_sub_fold, t)
    t = _RANGE_UNIT_ENDASH_RE.sub(_sub_unit, t)
    t = _RANGE_UNIT_HYPHEN_RE.sub(_sub_unit, t)
    return t


def preprocess_for_numbers(text: str) -> str:
    """Strip YAML frontmatter, HTML comments, ## References, code fences, URLs, citations, panel IDs, and symbol-superscripts."""
    t = strip_yaml_and_comments(text)
    t = strip_references_section(t)
    t = CODE_FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t)
    t = _ANY_MD_REF_DEF_RE.sub("", t)
    t = strip_urls_and_links(t)
    t = _strip_citations_preserving_intervals(t)
    t = LATEX_CITE_RE.sub("", t)
    t = _mask_display_xrefs(t)
    t = DECADE_AGE_RE.sub(" ", t)
    t = t.replace(r"\%", "%")
    t = LATEX_TIMES_RE.sub("×", t)
    # Normalize Unicode minus, Greek micro, exponent en-dashes, and HTML sub/sup BEFORE symbol-superscript
    # stripping and range-unit propagation so `s^{−1}`, `R<sub>adj</sub><sup>2</sup>`, `Ca<sup>2+</sup>`, `10<sup>-5</sup>`, and `10^–5–10^–3%` parse cleanly
    t = t.translate(MINUS_TRANS)
    t = re.sub(r"(?<=[eE\^])–(?=\d)|(?<=\^\{)–(?=\d)", "-", t)
    t = _HTML_TEN_SUP_RE.sub(lambda m: "10^" + m.group(1).replace("–", "-"), t)
    t = _HTML_SUB_SPAN_RE.sub("", t)
    t = _HTML_SYMBOL_SUP_RE.sub(r"\1", t)
    t = SYMBOL_SUP_UNICODE_RE.sub("", t)
    t = _ASCII_SUB_BEFORE_SUP_RE.sub("", t)
    t = SYMBOL_SUP_ASCII_RE.sub("", t)
    t = LATEX_TEN_EXP_RE.sub(r"10^\1", t)
    t = TEN_UNICODE_EXP_RE.sub(lambda m: "10^" + m.group(1).translate(SUP_EXP_TRANS), t)
    # Keep `%` attached to numerals when placed immediately outside closing math/emphasis (`$45.2$%`, `**45.2**%`, `$10–20$%`, `*10*–*20*%`)
    t = re.sub(r"(?<=\d)(\$|\*{1,3}|_{1,3}|</(?:b|strong|i|em)>)%", r"%\1", t)
    t = re.sub(
        rf"(?<![A-Za-z0-9.\^])(?<![A-Za-z0-9]_)(?<![A-Za-z0-9]__)({_SCI_NUM_SIGNED})(\$|\*{{1,3}}|_{{1,3}})\s*[–\-]\s*\2({_SCI_NUM_SIGNED})%",
        r"\1%\2–\2\3%",
        t,
    )
    t = _propagate_range_units(t)
    # Normalize hyphenated `-fold` (including 2- and 3+-element distributed `2.3-, 3.4-, and 4.5-fold`, `10³- and 10⁴-fold`, and `3.4-fold-8.6-fold`)
    # BEFORE dash splitting while leaving spaced `10 fold-dark` untouched (single bounded match to prevent O(N²) lookahead backtracking).
    t = _DIST_FOLD_CHAIN_RE.sub(lambda m: _DIST_FOLD_ITEM_RE.sub(r"\1×", m.group(0)), t)
    t = re.sub(r"(?<=\d)-fold(?![A-Za-z0-9]|_{1,2}[A-Za-z0-9]|-[A-Za-z])", "×", t, flags=re.IGNORECASE)
    t = _normalize_dashes_for_numbers(t)
    # Split grid dimensions like `3x3`, `3.5x3.5`, `3X3`, `10×10` without splitting scientific notation `5.4×10^-3`
    t = re.sub(r"(?<=\d)[×xX](?=(?!10\^)\d)", " ", t)
    return t


def normalize_token(tok: str) -> str:
    t = _normalize_dashes_for_numbers(tok).replace(",", "").strip()
    t = LATEX_TEN_EXP_RE.sub(r"10^\1", t)
    t = TEN_UNICODE_EXP_RE.sub(lambda m: "10^" + m.group(1).translate(SUP_EXP_TRANS), t)
    t = re.sub(r"(?<=\d)-fold$", "x", t, flags=re.IGNORECASE)
    if t.startswith("+"):
        t = t[1:]
    if t.startswith("."):
        t = "0" + t
    elif t.startswith("-."):
        t = "-0." + t[2:]
    m_bare = re.fullmatch(rf"(-?)10\^([-+]?\d+)({_UNIT_ALT}?)", t)
    if m_bare:
        if len(m_bare.group(2)) > 10:
            return t
        sign, exp, unit = m_bare.group(1), int(m_bare.group(2)), m_bare.group(3)
        unit = re.sub(r"^[×X](?=/|$)", "x", unit)
        return f"{sign}1e{exp}{unit}"
    t = re.sub(r"\s*[×xX]\s*10\^", "e", t)
    t = re.sub(r"[eE]\+?", "e", t)
    t = re.sub(r"(?<=\d)[×X](?=/|$)", "x", t)
    return t


def split_unit(tok: str) -> tuple[str, str]:
    t = normalize_token(tok)
    um = UNIT_SUFFIX_RE.search(t)
    if um:
        return t[:um.start()], um.group(1)
    return t, ""


def parse_decimal_for_rounding(tok: str) -> tuple[bool, str, Decimal, int, bool] | None:
    """Return (is_neg, unit, Decimal_val, decimal_exp, has_decimal_point) or None."""
    num_str, unit = split_unit(tok)
    if not num_str:
        return None
    is_neg = num_str.startswith("-")
    mant = num_str.split("e", 1)[0].split("E", 1)[0]
    has_dp = "." in mant
    try:
        dec = Decimal(num_str)
    except InvalidOperation:
        return None
    exp = dec.as_tuple().exponent
    if not isinstance(exp, int):
        return None
    return is_neg, unit, dec, exp, has_dp


def build_supp_rounding_index(supp_tokens: set[str]) -> dict[tuple[bool, str], list[tuple[str, Decimal, int]]]:
    idx: dict[tuple[bool, str], list[tuple[str, Decimal, int]]] = {}
    for tok in sorted(supp_tokens):
        parsed = parse_decimal_for_rounding(tok)
        if not parsed:
            continue
        is_neg, unit, dec, exp, _ = parsed
        idx.setdefault((is_neg, unit), []).append((tok, dec, exp))
    return idx


def find_higher_precision_supp_matches(
    tok: str,
    supp_index: dict[tuple[bool, str], list[tuple[str, Decimal, int]]],
) -> list[str]:
    """
    Match a removed decimal token against all strictly higher-precision values in `--supp`
    with identical sign and unit (e.g. `-0.0089` <-> `-0.00891`, `65.4%` <-> `65.42%`),
    ordered by numeric proximity so Layer B sees every candidate when multiple values round
    to the same display precision. Rejects bare integers, bare powers of 10, zero, and
    1-significant-digit decimals (`0.5`, `0.05`).
    """
    parsed = parse_decimal_for_rounding(tok)
    if not parsed:
        return []
    is_neg, unit, tok_dec, tok_exp, has_dp = parsed
    if not has_dp or tok_dec == 0:
        return []
    sig_digits = len(tok_dec.as_tuple().digits)
    # Count non-leading significant digits (Decimal.as_tuple().digits has no leading zeros for nonzero)
    if sig_digits < 2:
        return []
    try:
        quant = Decimal(1).scaleb(tok_exp)
    except DecimalException:
        return []
    matches: list[tuple[Decimal, str]] = []
    for cand_tok, cand_dec, cand_exp in supp_index.get((is_neg, unit), ()):
        if cand_exp >= tok_exp:
            continue
        try:
            if (
                cand_dec.quantize(quant, rounding=ROUND_HALF_UP) == tok_dec
                or cand_dec.quantize(quant, rounding=ROUND_HALF_EVEN) == tok_dec
            ):
                matches.append((abs(cand_dec - tok_dec), cand_tok))
        except DecimalException:
            continue
    matches.sort(key=lambda x: (x[0], x[1]))
    return [tok_str for _, tok_str in matches]


def find_higher_precision_supp_match(
    tok: str,
    supp_index: dict[tuple[bool, str], list[tuple[str, Decimal, int]]],
) -> str | None:
    matches = find_higher_precision_supp_matches(tok, supp_index)
    return matches[0] if matches else None


def find_partial_count_drops(
    old_text: str,
    new_text: str,
    old_nums: dict[str, list[str]],
    new_nums: dict[str, list[str]],
    supp_nums: dict[str, list[str]],
    old_supp_nums: dict[str, list[str]] | None,
    supp_round_index: dict[tuple[bool, str], list[tuple[str, Decimal, int]]] | None = None,
) -> list[dict]:
    """
    Catch silent drops of repeated tokens (e.g. `19 phyla`, `103 phyla`) that survive
    set-based diffing because the same numeral still appears elsewhere in `--new`.
    """
    old_lines = preprocess_for_numbers(old_text).splitlines()
    new_lines = preprocess_for_numbers(new_text).splitlines()

    hunk_contexts: dict[str, list[tuple[int, str]]] = {}
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag not in ("replace", "delete"):
            continue
        old_hunk_counts: Counter[str] = Counter()
        old_hunk_locs: dict[str, list[tuple[int, str, str]]] = {}
        for offset, line in enumerate(old_lines[i1:i2]):
            if line.lstrip().startswith("#"):
                continue
            for m in SCI_RE.finditer(line):
                norm = normalize_token(m.group(0).strip())
                if not norm or norm in ("-", "+"):
                    continue
                start = max(0, m.start() - 35)
                end = min(len(line), m.end() + 35)
                win = line[max(0, m.start() - 12):min(len(line), m.end() + 12)]
                old_hunk_counts[norm] += 1
                old_hunk_locs.setdefault(norm, []).append((i1 + offset + 1, line[start:end].strip(), win))
        new_hunk_joined = "\n".join(new_lines[j1:j2])
        new_hunk_counts: Counter[str] = Counter()
        for line in new_lines[j1:j2]:
            if line.lstrip().startswith("#"):
                continue
            for m in SCI_RE.finditer(line):
                norm = normalize_token(m.group(0).strip())
                if norm and norm not in ("-", "+"):
                    new_hunk_counts[norm] += 1
        for tok, c_old in old_hunk_counts.items():
            if c_old > new_hunk_counts.get(tok, 0):
                # Prefer the specific occurrence whose local window disappeared from the new hunk
                locs = old_hunk_locs[tok]
                changed = [loc for loc in locs if loc[2] not in new_hunk_joined]
                chosen = changed if changed else locs
                hunk_contexts.setdefault(tok, []).extend((ln, ctx) for ln, ctx, _ in chosen)

    # Group total occurrences by relaxed_key so format-only rewrites (e.g. 0.0054 -> 5.4e-3)
    # do not trigger false partial drops, while format-equivalent deletions (100.0% + 100% -> 100%) DO.
    old_rk_counts: Counter[str] = Counter()
    old_rk_toks: dict[str, list[str]] = {}
    for t, ctxs in old_nums.items():
        rk = relaxed_key(t)
        old_rk_counts[rk] += len(ctxs)
        old_rk_toks.setdefault(rk, []).append(t)
    new_rk_counts: Counter[str] = Counter()
    for t, ctxs in new_nums.items():
        new_rk_counts[relaxed_key(t)] += len(ctxs)
    supp_rk_counts: Counter[str] = Counter()
    supp_rk_ctxs: dict[str, list[str]] = {}
    for t, ctxs in supp_nums.items():
        rk_s = relaxed_key(t)
        supp_rk_counts[rk_s] += len(ctxs)
        supp_rk_ctxs.setdefault(rk_s, []).extend(ctxs)
    old_supp_rk_counts: Counter[str] | None = None
    if old_supp_nums is not None:
        old_supp_rk_counts = Counter()
        for t, ctxs in old_supp_nums.items():
            old_supp_rk_counts[relaxed_key(t)] += len(ctxs)

    drops = []
    for rk in sorted(old_rk_counts):
        c_old = old_rk_counts[rk]
        c_new = new_rk_counts.get(rk, 0)
        if c_new == 0 or c_old <= c_new:
            continue
        drop_n = c_old - c_new
        supp_delta: int | None = None
        if old_supp_rk_counts is not None:
            supp_delta = supp_rk_counts[rk] - old_supp_rk_counts[rk]
            if drop_n <= max(0, supp_delta):
                continue
        # Choose a representative token (prefer one whose exact count dropped in changed hunks)
        cands = sorted(old_rk_toks[rk])
        rep_tok = next(
            (t for t in cands if len(old_nums[t]) > len(new_nums.get(t, [])) and t in hunk_contexts),
            next((t for t in cands if len(old_nums[t]) > len(new_nums.get(t, []))), cands[0]),
        )
        locs = hunk_contexts.get(rep_tok, [])
        if not locs:
            for t in cands:
                if t in hunk_contexts:
                    locs = hunk_contexts[t]
                    break
        line_no, ctx = locs[0] if locs else (0, old_nums[rep_tok][0])
        in_supp_exact = rep_tok in supp_nums or supp_rk_counts[rk] > 0
        hp_matches = [] if (in_supp_exact or not supp_round_index) else find_higher_precision_supp_matches(rep_tok, supp_round_index)
        if in_supp_exact:
            supp_ctxs = supp_rk_ctxs.get(rk, [])[:3]
        elif hp_matches:
            supp_ctxs = [supp_nums[m][0] for m in hp_matches[:3] if m in supp_nums]
        else:
            supp_ctxs = []
        drops.append({
            "token": rep_tok,
            "old_count": c_old,
            "new_count": c_new,
            "in_supp": in_supp_exact or bool(hp_matches),
            "supp_higher_match": hp_matches[0] if hp_matches else None,
            "supp_higher_matches": hp_matches,
            "supp_delta": supp_delta,
            "line": line_no,
            "context": ctx,
            "supp_contexts": supp_ctxs,
        })
    drops.sort(key=lambda d: (d["in_supp"], d["supp_higher_match"] is None, d["token"]))
    return drops


def relaxed_key(tok: str) -> str:
    """Exact format-invariant key preserving full precision, sign, extreme exponents, and unit class."""
    t, unit = split_unit(tok)
    try:
        with localcontext() as ctx:
            ctx.prec = 50
            ctx.Emin = -999999
            ctx.Emax = 999999
            dec = Decimal(t)
            if dec == 0:
                return f"0{unit}"
            norm = dec.normalize()
            if norm == 0:
                return f"{t}{unit}"
            return f"{norm}{unit}"
    except DecimalException:
        return f"{t}{unit}"


def extract_numbers_with_context(text: str) -> dict[str, list[str]]:
    clean = preprocess_for_numbers(text)
    found: dict[str, list[str]] = {}
    for line in clean.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for m in SCI_RE.finditer(line):
            raw = m.group(0).strip()
            norm = normalize_token(raw)
            if not norm or norm in ("-", "+"):
                continue
            start = max(0, m.start() - 35)
            end = min(len(line), m.end() + 35)
            snippet = line[start:end].strip()
            found.setdefault(norm, []).append(snippet)
    return found


def extract_numbers_from_files(texts: list[str]) -> dict[str, list[str]]:
    merged: dict[str, list[str]] = {}
    for text in texts:
        for tok, ctxs in extract_numbers_with_context(text).items():
            merged.setdefault(tok, []).extend(ctxs)
    return merged


def strip_methods_and_legends(text: str) -> str:
    """Strip non-body sections (anchored H2/H3 + H1 References), Pandoc figure divs, and inline figure/table legends/footnotes."""
    return "\n\n".join(iter_paragraphs(text, body_only=True))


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


def split_sentences(text: str) -> list[str]:
    clean = _strip_citations_preserving_intervals(text)
    sent_text = re.sub(
        r"\b(Fig|Figs|Supplementary|Supp|Extended|vs|Dr|Prof|No|Eq|Ref|Refs|ref|refs|Tab|Sec|vol|sp|spp|subsp|var|cf|ca|approx|min|max|p|pp|ed|eds|St)\.",
        r"\1<DOT>",
        clean,
    )
    sent_text = re.sub(
        r"\bal\.(?=\s*(?:\[|\(|\d|,|;|:|[a-z]|\*[A-Z]\.|[A-Z][a-z]*-[A-Z]|[A-Z][a-z]+[A-Z]))",
        "al<DOT>",
        sent_text,
    )
    sent_text = re.sub(r"\b(i\.e|e\.g|s\.d|s\.e\.m|s\.e|n\.s|U\.S|U\.K)\.", lambda m: m.group(0).replace(".", "<DOT>"), sent_text, flags=re.IGNORECASE)
    sent_text = re.sub(r"([\*_][A-Z])\.([\*_]?\s+[\*_]?[a-z])", r"\1<DOT>\2", sent_text)
    sent_text = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", sent_text)
    raw_sents = [
        s.strip()
        for s in re.split(r"(?:(?<=[.!?])|(?<=[.!?]\))|(?<=[.!?][\"”])|(?<=[.!?]\*\*)|(?<=[a-z][.!?]\*)|(?<=[.!?]__)|(?<=[a-z][.!?]_))\s+(?=[A-Z0-9`*_(\"“α-ωΑ-Ω$]|[a-z]{1,3}[A-Z])", sent_text)
        if s.strip()
    ]
    return [s.replace("<DOT>", ".") for s in raw_sents]


def iter_paragraphs(text: str, body_only: bool = False) -> list[str]:
    """Single-pass paragraph extractor with exact parity with check_integrity.iter_paragraphs."""
    clean = strip_yaml_and_comments(text)
    paras: list[str] = []
    buf: list[str] = []
    skip_level: int | None = None
    fence_char: str | None = None
    in_fenced_div = False
    in_blockquote = False
    in_display_math = False

    def flush() -> None:
        nonlocal buf, in_blockquote, in_display_math
        if buf:
            joined = " ".join(buf)
            if not (body_only and INLINE_NON_BODY_PARA_RE.match(joined)):
                paras.append(joined)
            buf = []
        in_blockquote = False
        in_display_math = False

    for ln in clean.splitlines():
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
            buf.append(re.sub(r"^>\s?", "", s))
            continue
        if in_blockquote:
            flush()
        if LIST_ITEM_RE.match(ln):
            flush()
            buf.append(s)
            continue
        buf.append(s)
    flush()
    return paras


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


def _is_nontrivial_stat_token(tok: str) -> bool:
    """True for decimals, scientific notation, unit-bearing values, or large counts (>=100) worth collision-checking."""
    num_str, unit = split_unit(tok)
    if "." in num_str or "e" in num_str or "E" in num_str or bool(unit):
        return True
    try:
        return abs(Decimal(num_str)) >= 100
    except InvalidOperation:
        return False


def prose_metrics(text: str, body_only: bool = False) -> dict:
    paras = iter_paragraphs(text, body_only=body_only)
    total_words = 0
    total_parens = 0
    content_parens = 0
    sent_lens: list[int] = []
    for para in paras:
        clean_p = strip_urls_and_links(para)
        for s in split_sentences(clean_p):
            w = count_words(s)
            if w == 0:
                continue
            all_p = re.findall(r"\(([^)]*)\)", s)
            total_words += w
            total_parens += len(all_p)
            content_parens += sum(1 for inner in all_p if not is_structural_paren(inner))
            sent_lens.append(w)

    return {
        "words": total_words,
        "parentheticals": total_parens,
        "content_parentheticals": content_parens,
        "sentences": len(sent_lens),
        "max_sentence_words": max(sent_lens) if sent_lens else 0,
        "sentences_gt_60w": sum(1 for n in sent_lens if n > 60),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit prose density and numeric conservation.")
    ap.add_argument("--old", required=True, help="Before file path or git:<rev>:<path>")
    ap.add_argument("--new", required=True, help="After file path or git:<rev>:<path>")
    ap.add_argument("--supp", action="append", default=[], help="Companion supplementary file(s)")
    ap.add_argument("--old-supp", action="append", default=[], help="Optional baseline supplementary file(s) for multiset diffing")
    ap.add_argument(
        "--strict-conservation",
        action="store_true",
        help="Exit 1 if any removed number is unaccounted (neither in --new nor in --supp)",
    )
    ap.add_argument(
        "--strict-no-add",
        action="store_true",
        help="Exit 1 if any unaccounted drop, new/mutated number, or unarchived (NOT in supp) partial occurrence drop appears",
    )
    ap.add_argument("--show-all", action="store_true", help="Print all higher-precision matches, Supplement contexts, and partial count drops")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    old_text = load_text(args.old)
    new_text = load_text(args.new)
    supp_texts = [load_text(p) for p in args.supp]
    old_supp_texts = [load_text(p) for p in args.old_supp] if args.old_supp else None

    old_metrics = prose_metrics(old_text, body_only=False)
    new_metrics = prose_metrics(new_text, body_only=False)
    old_body_metrics = prose_metrics(old_text, body_only=True)
    new_body_metrics = prose_metrics(new_text, body_only=True)

    old_nums = extract_numbers_with_context(old_text)
    new_nums = extract_numbers_with_context(new_text)
    supp_nums = extract_numbers_from_files(supp_texts)
    old_supp_nums = extract_numbers_from_files(old_supp_texts) if old_supp_texts is not None else None

    old_relaxed = {relaxed_key(k) for k in old_nums}
    new_relaxed = {relaxed_key(k) for k in new_nums}
    supp_relaxed = {relaxed_key(k) for k in supp_nums}
    supp_rk_ctxs: dict[str, list[str]] = {}
    supp_rk_counts: Counter[str] = Counter()
    for t, ctxs in supp_nums.items():
        rk_s = relaxed_key(t)
        supp_rk_ctxs.setdefault(rk_s, []).extend(ctxs)
        supp_rk_counts[rk_s] += len(ctxs)
    old_supp_rk_counts: Counter[str] | None = None
    old_supp_rk_ctxs: dict[str, list[str]] = {}
    old_supp_round_index: dict[tuple[bool, str], list[tuple[str, Decimal, int]]] = {}
    if old_supp_nums is not None:
        old_supp_rk_counts = Counter()
        for t, ctxs in old_supp_nums.items():
            rk_o = relaxed_key(t)
            old_supp_rk_counts[rk_o] += len(ctxs)
            old_supp_rk_ctxs.setdefault(rk_o, []).extend(ctxs)
        old_supp_round_index = build_supp_rounding_index(set(old_supp_nums))
    supp_round_index = build_supp_rounding_index(set(supp_nums))

    removed_exact = sorted(set(old_nums) - set(new_nums))
    equivalent_in_new = []
    archived_in_supp = []
    archived_in_supp_details = []
    archived_in_supp_rounded = []
    unaccounted = []

    for tok in removed_exact:
        rk = relaxed_key(tok)
        if rk in new_relaxed:
            equivalent_in_new.append(tok)
        elif tok in supp_nums or rk in supp_relaxed:
            archived_in_supp.append(tok)
            s_delta = (supp_rk_counts[rk] - old_supp_rk_counts[rk]) if old_supp_rk_counts is not None else None
            archived_in_supp_details.append({
                "token": tok,
                "old_context": old_nums[tok][0],
                "supp_delta": s_delta,
                "supp_contexts": supp_rk_ctxs.get(rk, [])[:3],
            })
        else:
            hp_matches = find_higher_precision_supp_matches(tok, supp_round_index)
            if hp_matches:
                archived_in_supp_rounded.append({
                    "token": tok,
                    "supp_match": hp_matches[0],
                    "supp_matches": hp_matches,
                    "supp_context": supp_nums[hp_matches[0]][0] if hp_matches[0] in supp_nums else "",
                    "supp_contexts": [
                        {"match": m, "context": supp_nums[m][0]}
                        for m in hp_matches if m in supp_nums
                    ],
                })
            else:
                unaccounted.append({
                    "token": tok,
                    "context": old_nums[tok][0],
                })

    added_exact = sorted(set(new_nums) - set(old_nums))
    added_novel = []
    for tok in added_exact:
        rk = relaxed_key(tok)
        if rk not in old_relaxed:
            in_supp_exact = bool(supp_nums) and (tok in supp_nums or rk in supp_relaxed)
            hp_matches = [] if (in_supp_exact or not supp_round_index) else find_higher_precision_supp_matches(tok, supp_round_index)
            from_old_supp = False
            in_old_exact = False
            old_hp_matches: list[str] = []
            if not in_supp_exact and not hp_matches and old_supp_nums is not None:
                in_old_exact = tok in old_supp_nums or (old_supp_rk_counts is not None and rk in old_supp_rk_counts)
                if not in_old_exact and old_supp_round_index:
                    old_hp_matches = find_higher_precision_supp_matches(tok, old_supp_round_index)
                from_old_supp = in_old_exact or bool(old_hp_matches)
            in_supp = in_supp_exact or bool(hp_matches) or from_old_supp
            item = {
                "token": tok,
                "in_supp": in_supp,
                "context": new_nums[tok][0],
            }
            if from_old_supp:
                item["from_old_supp"] = True
            if in_supp_exact:
                item["supp_contexts"] = supp_rk_ctxs.get(rk, [])[:2]
            elif hp_matches:
                item["supp_higher_match"] = hp_matches[0]
                item["supp_higher_matches"] = hp_matches
                item["supp_contexts"] = [supp_nums[m][0] for m in hp_matches[:2] if m in supp_nums]
            elif in_old_exact:
                item["supp_contexts"] = old_supp_rk_ctxs.get(rk, [])[:2]
            elif old_hp_matches and old_supp_nums is not None:
                item["supp_higher_match"] = old_hp_matches[0]
                item["supp_higher_matches"] = old_hp_matches
                item["supp_contexts"] = [old_supp_nums[m][0] for m in old_hp_matches[:2] if m in old_supp_nums]
            added_novel.append(item)

    partial_drops = find_partial_count_drops(
        old_text, new_text, old_nums, new_nums, supp_nums, old_supp_nums, supp_round_index
    )

    report = {
        "before": {**old_metrics, "unique_numeric_tokens": len(old_nums)},
        "after": {**new_metrics, "unique_numeric_tokens": len(new_nums)},
        "body_before": old_body_metrics,
        "body_after": new_body_metrics,
        "delta": {
            "words": new_metrics["words"] - old_metrics["words"],
            "body_words": new_body_metrics["words"] - old_body_metrics["words"],
            "parentheticals": new_metrics["parentheticals"] - old_metrics["parentheticals"],
            "content_parentheticals": new_metrics["content_parentheticals"] - old_metrics["content_parentheticals"],
            "body_parentheticals": new_body_metrics["parentheticals"] - old_body_metrics["parentheticals"],
            "body_content_parentheticals": new_body_metrics["content_parentheticals"] - old_body_metrics["content_parentheticals"],
            "unique_numeric_tokens": len(new_nums) - len(old_nums),
        },
        "conservation": {
            "removed_from_main_exact": len(removed_exact),
            "present_in_main_relaxed": len(equivalent_in_new),
            "archived_in_supp": len(archived_in_supp),
            "archived_in_supp_details": archived_in_supp_details,
            "archived_in_supp_rounded_count": len(archived_in_supp_rounded),
            "archived_in_supp_rounded": archived_in_supp_rounded,
            "unaccounted_count": len(unaccounted),
            "unaccounted": unaccounted,
            "added_or_mutated_count": len(added_novel),
            "added_or_mutated": added_novel,
            "partial_count_drops_count": len(partial_drops),
            "partial_count_drops": partial_drops,
        },
    }

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        b, a, d, c = report["before"], report["after"], report["delta"], report["conservation"]
        bb, ba = report["body_before"], report["body_after"]
        print("=== Density Summary ===")
        print(f"Body words (excl. Methods/Legends): {bb['words']:,} -> {ba['words']:,} ({d['body_words']:+,})")
        print(
            f"Body parentheticals (content/tot):  "
            f"{bb['content_parentheticals']}/{bb['parentheticals']} -> "
            f"{ba['content_parentheticals']}/{ba['parentheticals']} ({d['body_content_parentheticals']:+d}/{d['body_parentheticals']:+d})"
        )
        print(f"Body max sentence (>60w):           {bb['max_sentence_words']}w ({bb['sentences_gt_60w']}) -> {ba['max_sentence_words']}w ({ba['sentences_gt_60w']})")
        print(f"Full file words:                    {b['words']:,} -> {a['words']:,} ({d['words']:+,})")
        print(f"Unique numeric tokens:              {b['unique_numeric_tokens']} -> {a['unique_numeric_tokens']} ({d['unique_numeric_tokens']:+d})")
        print("\n=== Numeric Conservation ===")
        print(f"Removed from main (exact):   {c['removed_from_main_exact']}")
        print(f"  Format/rounding in main:   {c['present_in_main_relaxed']}")
        print(f"  Archived in supplement:    {c['archived_in_supp']}")
        if args.show_all and c["archived_in_supp_details"]:
            preex = [
                item for item in c["archived_in_supp_details"]
                if (item["supp_delta"] is None or item["supp_delta"] <= 0)
                and _is_nontrivial_stat_token(item["token"])
                and item["supp_contexts"]
            ]
            for item in preex:
                print(f"    = {item['token']:14s} | old: ...{item['old_context']}...")
                for sc in item["supp_contexts"][:2]:
                    print(f"      {'':14s}   supp: ...{sc}...")
        print(f"  Archived in supp (higher): {c['archived_in_supp_rounded_count']}")
        if c["archived_in_supp_rounded"]:
            r_limit = None if args.show_all else 10
            c_limit = None if args.show_all else 3
            for item in c["archived_in_supp_rounded"][:r_limit]:
                ctxs = item.get("supp_contexts") or [{"match": item["supp_match"], "context": item.get("supp_context", "")}]
                first = ctxs[0]
                s_ctx = f" | supp: ...{first['context']}..." if first.get("context") else ""
                print(f"    ~ {item['token']:14s} -> {first['match']}{s_ctx}")
                for extra in ctxs[1:c_limit]:
                    e_ctx = f" | supp: ...{extra['context']}..." if extra.get("context") else ""
                    print(f"      {'':14s}    {extra['match']}{e_ctx}")
                if c_limit is not None and len(ctxs) > c_limit:
                    print(f"      {'':14s}    (+{len(ctxs) - c_limit} more; pass --show-all for all)")
        print(f"  Unaccounted (review!):     {c['unaccounted_count']}")
        for item in c["unaccounted"]:
            print(f"    - {item['token']:14s} | ...{item['context']}...")
        print(f"Added/mutated in main (new): {c['added_or_mutated_count']}")
        for item in c["added_or_mutated"]:
            src = "from old supp" if item.get("from_old_supp") else "in supp"
            if item.get("supp_higher_match"):
                tag = f" [{src} (higher: {item['supp_higher_match']})]"
            elif item.get("in_supp"):
                tag = f" [{src}]"
            else:
                tag = ""
            print(f"    + {item['token']:14s}{tag} | ...{item['context']}...")
            if args.show_all and item.get("supp_contexts"):
                for sc in item["supp_contexts"][:2]:
                    print(f"      {'':14s}   supp: ...{sc}...")
        if c["partial_count_drops_count"]:
            limit = None if args.show_all else 25
            shown = c["partial_count_drops"][:limit]
            suffix = "" if (args.show_all or len(shown) == c["partial_count_drops_count"]) else f", showing {len(shown)} (pass --show-all for all)"
            print(f"Partial occurrence drops (verify, {c['partial_count_drops_count']} total{suffix}):")
            for item in shown:
                hp_list = item.get("supp_higher_matches") or ([item["supp_higher_match"]] if item.get("supp_higher_match") else [])
                if hp_list:
                    shown_hp = ", ".join(hp_list if args.show_all else hp_list[:3])
                    if not args.show_all and len(hp_list) > 3:
                        shown_hp += f", +{len(hp_list) - 3} more"
                    presence = f"in supp (higher: {shown_hp})"
                else:
                    presence = "in supp" if item["in_supp"] else "NOT in supp"
                supp_info = (
                    f"{presence}, supp {item['supp_delta']:+d}"
                    if item["supp_delta"] is not None
                    else presence
                )
                loc = f"L{item['line']} " if item["line"] else ""
                print(f"    ~ {item['token']:14s} ({item['old_count']}->{item['new_count']}, {supp_info}) | {loc}...{item['context']}...")
                if (
                    args.show_all
                    and item["in_supp"]
                    and (item["supp_delta"] is None or item["supp_delta"] <= 0)
                    and _is_nontrivial_stat_token(item["token"])
                    and item.get("supp_contexts")
                ):
                    for sc in item["supp_contexts"][:2]:
                        print(f"      {'':14s}   supp: ...{sc}...")

    if args.strict_conservation and unaccounted:
        return 1
    if args.strict_no_add and (unaccounted or added_novel or any(not d["in_supp"] for d in partial_drops)):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
