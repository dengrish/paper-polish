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
import argparse
import difflib
import json
import re
import subprocess
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP
from pathlib import Path

SUP_EXP_TRANS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
DASH_TRANS = str.maketrans({"−": "-", "–": "-", "—": "-"})

# Strip non-data superscripts on statistical/biological symbols (e.g. *R*², R^2, χ², σ⁷⁰, s⁻¹)
SYMBOL_SUP_UNICODE_RE = re.compile(r"(?<=[A-Za-zα-ωΑ-Ω\*])[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
SYMBOL_SUP_ASCII_RE = re.compile(r"(?<=[A-Za-zα-ωΑ-Ω\*])\^\{?[-+]?\d+\}?")

# Normalize Unicode superscript exponents & LaTeX braces on base 10
# (e.g. 10⁻⁸⁵ -> 10^-85, 10^{-85} -> 10^-85, 2.31 \times 10^{-7} -> 2.31 × 10^-7)
LATEX_TIMES_RE = re.compile(r"\\times\b")
LATEX_TEN_EXP_RE = re.compile(r"(?<![A-Za-z0-9_])10\^\{([-+]?\d+)\}")
TEN_UNICODE_EXP_RE = re.compile(r"(?<![A-Za-z0-9_])10([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)")

# Matches standalone numeric literals including bare 10^b, a×10^b, aeb, leading-dot decimals (.05, -.12),
# percentages, fold-changes, and magnitude/bio unit suffixes (302k, 3.49M, 10kb, 200aa, 50bp).
SCI_RE = re.compile(
    r"(?<![A-Za-z0-9_.])"
    r"(?:"
    r"(?:[-+])?10\^[-+]?\d+"
    r"|(?:[-+])?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:\s*[×x]\s*10\^[-+]?\d+|[eE][-+]?\d+)?(?:%|kb|Mb|Gb|bp|nt|aa|[×xkMB])?"
    r")"
    r"(?![A-Za-z0-9_])"
)

UNIT_SUFFIX_RE = re.compile(r"(%|kb|Mb|Gb|bp|nt|aa|[xMBk])$")

CITATION_BRACKET_RE = re.compile(r"\[\s*\d+(?:\s*[,;\-–]\s*\d+)*\s*\](?!\()")
LATEX_CITE_RE = re.compile(r"\\cite[a-z]*\{[^}]*\}")
CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
YAML_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
MD_LINK_TARGET_RE = re.compile(r"\[([^\]]+)\]\((?:[^()\n]|\([^()\n]*\))*\)")
BARE_URL_RE = re.compile(r"https?://[^\s<>)\]]+")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")

NON_BODY_SECTIONS = (
    "methods", "online methods", "star methods",
    "figure legend", "main figure legend", "extended data",
    "references", "acknowledg", "author contribution", "competing interest",
    "data availability", "code availability",
)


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


def strip_yaml_and_comments(text: str) -> str:
    t = YAML_FRONTMATTER_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text, count=1)
    return HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t)


def strip_urls_and_links(text: str) -> str:
    t = MD_LINK_TARGET_RE.sub(r"\1", text)
    return BARE_URL_RE.sub(" ", t)


def preprocess_for_numbers(text: str) -> str:
    """Strip YAML frontmatter, HTML comments, code fences (preserving line numbers), URLs, citations, and symbol-superscripts."""
    t = strip_yaml_and_comments(text)
    t = CODE_FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t)
    t = strip_urls_and_links(t)
    t = CITATION_BRACKET_RE.sub("", t)
    t = LATEX_CITE_RE.sub("", t)
    t = LATEX_TIMES_RE.sub("×", t)
    t = SYMBOL_SUP_UNICODE_RE.sub("", t)
    t = SYMBOL_SUP_ASCII_RE.sub("", t)
    t = LATEX_TEN_EXP_RE.sub(r"10^\1", t)
    t = TEN_UNICODE_EXP_RE.sub(lambda m: "10^" + m.group(1).translate(SUP_EXP_TRANS), t)
    t = t.translate(DASH_TRANS)
    return t


def normalize_token(tok: str) -> str:
    t = LATEX_TEN_EXP_RE.sub(r"10^\1", tok)
    t = TEN_UNICODE_EXP_RE.sub(lambda m: "10^" + m.group(1).translate(SUP_EXP_TRANS), t)
    t = t.translate(DASH_TRANS).replace(",", "").strip()
    if t.startswith("+"):
        t = t[1:]
    if t.startswith("."):
        t = "0" + t
    elif t.startswith("-."):
        t = "-0." + t[2:]
    m_bare = re.fullmatch(r"(-?)10\^([-+]?\d+)", t)
    if m_bare:
        sign, exp = m_bare.group(1), int(m_bare.group(2))
        return f"{sign}1e{exp}"
    t = re.sub(r"\s*[×x]\s*10\^", "e", t)
    t = re.sub(r"[eE]\+?", "e", t)
    if t.endswith("×"):
        t = t[:-1] + "x"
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


def find_higher_precision_supp_match(
    tok: str,
    supp_index: dict[tuple[bool, str], list[tuple[str, Decimal, int]]],
) -> str | None:
    """
    Match a removed decimal token against a strictly higher-precision value in `--supp`
    with identical sign and unit (e.g. `-0.0089` <-> `-0.00891`, `65.4%` <-> `65.42%`).
    Bare integers and bare powers of 10 (no decimal point) never fuzzy-match.
    """
    parsed = parse_decimal_for_rounding(tok)
    if not parsed:
        return None
    is_neg, unit, tok_dec, tok_exp, has_dp = parsed
    if not has_dp:
        return None
    quant = Decimal(1).scaleb(tok_exp)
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
        except InvalidOperation:
            continue
    if matches:
        matches.sort(key=lambda x: (x[0], x[1]))
        return matches[0][1]
    return None


def find_partial_count_drops(
    old_text: str,
    new_text: str,
    old_nums: dict[str, list[str]],
    new_nums: dict[str, list[str]],
    supp_nums: dict[str, list[str]],
    old_supp_nums: dict[str, list[str]] | None,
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
    # do not trigger false partial occurrence drops.
    old_rk_counts: Counter[str] = Counter()
    for t, ctxs in old_nums.items():
        old_rk_counts[relaxed_key(t)] += len(ctxs)
    new_rk_counts: Counter[str] = Counter()
    for t, ctxs in new_nums.items():
        new_rk_counts[relaxed_key(t)] += len(ctxs)
    supp_rk_counts: Counter[str] = Counter()
    for t, ctxs in supp_nums.items():
        supp_rk_counts[relaxed_key(t)] += len(ctxs)
    old_supp_rk_counts: Counter[str] | None = None
    if old_supp_nums is not None:
        old_supp_rk_counts = Counter()
        for t, ctxs in old_supp_nums.items():
            old_supp_rk_counts[relaxed_key(t)] += len(ctxs)

    drops = []
    for tok in sorted(set(old_nums) & set(new_nums)):
        c_old = len(old_nums[tok])
        c_new = len(new_nums[tok])
        if c_old <= c_new:
            continue
        rk = relaxed_key(tok)
        if old_rk_counts[rk] <= new_rk_counts[rk]:
            continue
        drop_n = old_rk_counts[rk] - new_rk_counts[rk]
        supp_delta: int | None = None
        if old_supp_rk_counts is not None:
            supp_delta = supp_rk_counts[rk] - old_supp_rk_counts[rk]
            if drop_n <= max(0, supp_delta):
                continue
        locs = hunk_contexts.get(tok, [])
        line_no, ctx = locs[0] if locs else (0, old_nums[tok][0])
        drops.append({
            "token": tok,
            "old_count": c_old,
            "new_count": c_new,
            "in_supp": (tok in supp_nums or supp_rk_counts[rk] > 0),
            "supp_delta": supp_delta,
            "line": line_no,
            "context": ctx,
        })
    return drops


def relaxed_key(tok: str) -> str:
    """Format-invariant key preserving sign, extreme exponents, and unit class while unifying decimal <-> sci notation."""
    t, unit = split_unit(tok)

    try:
        m_exp = re.fullmatch(r"(-?\d+(?:\.\d+)?)[eE]([-+]?\d+)", t)
        if m_exp:
            mant = float(m_exp.group(1))
            exp = int(m_exp.group(2))
            if abs(exp) >= 300:
                return f"{mant:.3f}e{exp:+d}{unit}"
        val = float(t)
        if val == 0:
            return f"0{unit}"
        return f"{val:.6g}{unit}"
    except ValueError:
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


def strip_methods_and_legends(text: str) -> str:
    """Strip non-body sections using heading-level tracking so subheadings inside Methods never leak."""
    out = []
    skip_level: int | None = None
    in_code = False
    for ln in text.splitlines():
        if ln.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", ln)
        if m:
            lvl = len(m.group(1))
            sec = m.group(2).lower()
            if skip_level is not None and lvl > skip_level:
                continue
            if any(k in sec for k in NON_BODY_SECTIONS):
                skip_level = lvl
                continue
            if skip_level is not None and lvl <= skip_level:
                skip_level = None
        if skip_level is None:
            out.append(ln)
    return "\n".join(out)


def split_sentences(text: str) -> list[str]:
    sent_text = re.sub(
        r"\b(Fig|Figs|Supplementary|Supp|Extended|al|vs|Dr|Prof|No|Eq|Ref|Refs|Tab|Sec|vol|sp|subsp|var|cf|ca)\.",
        r"\1<DOT>",
        text,
    )
    sent_text = re.sub(r"\b(i\.e|e\.g|s\.d|s\.e\.m|n\.s)\.", lambda m: m.group(0).replace(".", "<DOT>"), sent_text, flags=re.IGNORECASE)
    sent_text = re.sub(r"(\*[A-Z])\.(\*?\s+\*?[a-z])", r"\1<DOT>\2", sent_text)
    sent_text = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", sent_text)
    raw_sents = [
        s.strip()
        for s in re.split(r"(?:(?<=[.!?])|(?<=[.!?]\))|(?<=[.!?][\"”]))\s+(?=[A-Z0-9`*\(\"“])", sent_text)
        if s.strip()
    ]
    return [s.replace("<DOT>", ".") for s in raw_sents]


def iter_paragraphs(text: str) -> list[str]:
    clean = strip_yaml_and_comments(text)
    paras: list[str] = []
    buf: list[str] = []
    in_code = False

    def flush() -> None:
        nonlocal buf
        if buf:
            paras.append(" ".join(buf))
            buf = []

    for ln in clean.splitlines():
        s = ln.strip()
        if s.startswith("```"):
            flush()
            in_code = not in_code
            continue
        if in_code:
            continue
        if not s or s.startswith("#") or s.startswith("|") or s in ("---", "***", "___"):
            flush()
            continue
        if LIST_ITEM_RE.match(ln) or s.startswith(">"):
            flush()
            buf.append(s)
            continue
        buf.append(s)
    flush()
    return paras


def prose_metrics(text: str) -> dict:
    paras = iter_paragraphs(text)
    total_words = 0
    total_parens = 0
    sent_lens: list[int] = []
    for para in paras:
        clean_p = CITATION_BRACKET_RE.sub("", strip_urls_and_links(para))
        for s in split_sentences(clean_p):
            w = len(re.findall(r"\b[\w'’-]+\b", s))
            total_words += w
            total_parens += len(re.findall(r"\([^)]*\)", s))
            sent_lens.append(w)

    return {
        "words": total_words,
        "parentheticals": total_parens,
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
    ap.add_argument("--strict-no-add", action="store_true", help="Exit 1 if any unaccounted drop OR new/mutated number appears")
    ap.add_argument("--show-all", action="store_true", help="Print all higher-precision matches and partial count drops")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    old_text = load_text(args.old)
    new_text = load_text(args.new)
    supp_text = "\n\n".join(load_text(p) for p in args.supp)
    old_supp_text = "\n\n".join(load_text(p) for p in args.old_supp) if args.old_supp else None

    old_metrics = prose_metrics(old_text)
    new_metrics = prose_metrics(new_text)
    old_body_metrics = prose_metrics(strip_methods_and_legends(old_text))
    new_body_metrics = prose_metrics(strip_methods_and_legends(new_text))

    old_nums = extract_numbers_with_context(old_text)
    new_nums = extract_numbers_with_context(new_text)
    supp_nums = extract_numbers_with_context(supp_text)
    old_supp_nums = extract_numbers_with_context(old_supp_text) if old_supp_text is not None else None

    old_relaxed = {relaxed_key(k) for k in old_nums}
    new_relaxed = {relaxed_key(k) for k in new_nums}
    supp_relaxed = {relaxed_key(k) for k in supp_nums}
    supp_round_index = build_supp_rounding_index(set(supp_nums))

    removed_exact = sorted(set(old_nums) - set(new_nums))
    equivalent_in_new = []
    archived_in_supp = []
    archived_in_supp_rounded = []
    unaccounted = []

    for tok in removed_exact:
        rk = relaxed_key(tok)
        if rk in new_relaxed:
            equivalent_in_new.append(tok)
        elif tok in supp_nums or rk in supp_relaxed:
            archived_in_supp.append(tok)
        else:
            hp_match = find_higher_precision_supp_match(tok, supp_round_index)
            if hp_match is not None:
                archived_in_supp_rounded.append({"token": tok, "supp_match": hp_match})
            else:
                unaccounted.append({
                    "token": tok,
                    "context": old_nums[tok][0],
                })

    added_exact = sorted(set(new_nums) - set(old_nums))
    added_novel = []
    for tok in added_exact:
        if relaxed_key(tok) not in old_relaxed:
            added_novel.append({
                "token": tok,
                "context": new_nums[tok][0],
            })

    partial_drops = find_partial_count_drops(
        old_text, new_text, old_nums, new_nums, supp_nums, old_supp_nums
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
            "body_parentheticals": new_body_metrics["parentheticals"] - old_body_metrics["parentheticals"],
            "unique_numeric_tokens": len(new_nums) - len(old_nums),
        },
        "conservation": {
            "removed_from_main_exact": len(removed_exact),
            "present_in_main_relaxed": len(equivalent_in_new),
            "archived_in_supp": len(archived_in_supp),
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
        print(f"Body parentheticals:                {bb['parentheticals']} -> {ba['parentheticals']} ({d['body_parentheticals']:+d})")
        print(f"Body max sentence (>60w):           {bb['max_sentence_words']}w ({bb['sentences_gt_60w']}) -> {ba['max_sentence_words']}w ({ba['sentences_gt_60w']})")
        print(f"Full file words:                    {b['words']:,} -> {a['words']:,} ({d['words']:+,})")
        print(f"Unique numeric tokens:              {b['unique_numeric_tokens']} -> {a['unique_numeric_tokens']} ({d['unique_numeric_tokens']:+d})")
        print("\n=== Numeric Conservation ===")
        print(f"Removed from main (exact):   {c['removed_from_main_exact']}")
        print(f"  Format/rounding in main:   {c['present_in_main_relaxed']}")
        print(f"  Archived in supplement:    {c['archived_in_supp']}")
        print(f"  Archived in supp (higher): {c['archived_in_supp_rounded_count']}")
        if args.show_all and c["archived_in_supp_rounded"]:
            for item in c["archived_in_supp_rounded"]:
                print(f"    ~ {item['token']:14s} -> {item['supp_match']}")
        print(f"  Unaccounted (review!):     {c['unaccounted_count']}")
        for item in c["unaccounted"]:
            print(f"    - {item['token']:14s} | ...{item['context']}...")
        print(f"Added/mutated in main (new): {c['added_or_mutated_count']}")
        for item in c["added_or_mutated"]:
            print(f"    + {item['token']:14s} | ...{item['context']}...")
        if c["partial_count_drops_count"]:
            limit = None if args.show_all else 25
            shown = c["partial_count_drops"][:limit]
            suffix = "" if (args.show_all or len(shown) == c["partial_count_drops_count"]) else f", showing {len(shown)} (pass --show-all for all)"
            print(f"Partial occurrence drops (verify, {c['partial_count_drops_count']} total{suffix}):")
            for item in shown:
                supp_info = (
                    f"supp {item['supp_delta']:+d}"
                    if item["supp_delta"] is not None
                    else ("in supp" if item["in_supp"] else "NOT in supp")
                )
                loc = f"L{item['line']} " if item["line"] else ""
                print(f"    ~ {item['token']:14s} ({item['old_count']}->{item['new_count']}, {supp_info}) | {loc}...{item['context']}...")

    if args.strict_no_add and (unaccounted or added_novel):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
