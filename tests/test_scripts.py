#!/usr/bin/env python3
"""Zero-dependency regression suite for audit_numbers.py and check_integrity.py."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT_SCRIPT = ROOT / "skills/scidedense/scripts/audit_numbers.py"
INTEG_SCRIPT = ROOT / "skills/paper-polish/scripts/check_integrity.py"

sys.path.insert(0, str(AUDIT_SCRIPT.parent))
sys.path.insert(0, str(INTEG_SCRIPT.parent))

import audit_numbers as an  # noqa: E402
import check_integrity as ci  # noqa: E402


class TestAuditNumbers(unittest.TestCase):
    def test_scientific_notation_and_symbol_superscripts(self):
        s = (
            r"Metric (+0.422 s.d., *P* < 10⁻⁸⁵, *P* < 10⁻³⁰⁰, *P* < 10⁻⁴⁰⁰, "
            r"10^{-85}, 2.31 \times 10^{-7}, *R*² = 0.505, χ² = 9.1, σ⁷⁰ −35)."
        )
        got = set(an.extract_numbers_with_context(s).keys())
        self.assertEqual(
            got,
            {"0.422", "1e-85", "1e-300", "1e-400", "2.31e-7", "0.505", "9.1", "-35"},
        )
        self.assertEqual(an.relaxed_key("0.0054"), an.relaxed_key("5.4 × 10⁻³"))
        self.assertEqual(an.relaxed_key("1e-85"), an.relaxed_key("10^-85"))
        self.assertNotEqual(an.relaxed_key("1e-400"), an.relaxed_key("0"))

    def test_magnitude_suffixes_and_leading_dot_decimals(self):
        s = "Across 302k samples and 542k-item panels (3.49M total, 10kb, p < .05, r = -.12, v2.05, ...05)."
        got = set(an.extract_numbers_with_context(s).keys())
        self.assertEqual(got, {"302k", "542k", "3.49M", "10kb", "0.05", "-0.12"})
        self.assertNotEqual(an.relaxed_key("302k"), an.relaxed_key("302"))

    def test_sign_unit_and_mutation_detection(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = td / "old.md"
            new_bad = td / "bad.md"
            new_ok = td / "ok.md"
            supp = td / "supp.md"

            old.write_text("Gain was +0.115 (5.2%, R^2 = 0.442, 100.0%, 2.44×, P = 1.2 × 10⁻⁹).\n")
            supp.write_text("Archived: R^2 = 0.442.\n")
            new_bad.write_text("Gain was -0.115 (5.2x, R^2 = 0.424, 100%, 2.44x, P = 1.2e-9).\n")
            new_ok.write_text("Gain was 0.115 (5.2%, R^2 = 0.442, 100%, 2.44x, P = 1.2e-9).\n")

            r_bad = subprocess.run(
                ["python3", str(AUDIT_SCRIPT), "--strict-no-add", "--json", "--old", str(old), "--new", str(new_bad), "--supp", str(supp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_bad.returncode, 1)
            rep_bad = json.loads(r_bad.stdout)
            added = {x["token"] for x in rep_bad["conservation"]["added_or_mutated"]}
            self.assertEqual(added, {"-0.115", "0.424", "5.2x"})

            r_ok = subprocess.run(
                ["python3", str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(old), "--new", str(new_ok), "--supp", str(supp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_ok.returncode, 0)

    def test_yaml_html_comments_and_urls_stripped(self):
        doc = (
            "---\ntitle: Test\ndate: 2026-12-03\n---\n\n"
            "<!-- TODO: check 999 -->\n\n"
            "## Abstract\n\n"
            "See [dataset](https://example.org/v2/item(1)) and https://doi.org/10.1038/s41586-024-07123-4 for 5.2%.\n"
        )
        self.assertEqual(list(an.extract_numbers_with_context(doc).keys()), ["5.2%"])

    def test_higher_precision_supp_rounding_and_strict_safety(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = td / "old.md"
            new = td / "new.md"
            supp = td / "supp.md"

            old.write_text(
                "Effect was -0.0089 (65.4%, P = 0.0054, alt P = 2.3 × 10⁻⁵) across 10 cohorts (Supplementary Table 1).\n"
            )
            new.write_text("Effect persisted across 10 cohorts (Supplementary Table 1).\n")
            supp.write_text(
                "Table 1: beta = -0.00891, rate = 65.42%, P = 5.41e-3, alt P = 2.34e-5.\n"
            )

            r = subprocess.run(
                ["python3", str(AUDIT_SCRIPT), "--strict-no-add", "--json", "--old", str(old), "--new", str(new), "--supp", str(supp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            c = json.loads(r.stdout)["conservation"]
            self.assertEqual(c["unaccounted_count"], 0)
            self.assertEqual(c["archived_in_supp_rounded_count"], 4)

            # Reject sign flip, unit strip, same-precision mutation, bare integer, and bare 10^x
            old_unsafe = td / "old_u.md"
            new_unsafe = td / "new_u.md"
            supp_unsafe = td / "supp_u.md"
            old_unsafe.write_text("Stats: +0.0089, 65.4%, -10.80, 19 sites, P < 10⁻⁵.\n")
            new_unsafe.write_text("Stats archived.\n")
            supp_unsafe.write_text("Table: -0.00891, 65.42, -10.79, 19.1, 1.04e-5.\n")

            r_u = subprocess.run(
                ["python3", str(AUDIT_SCRIPT), "--strict-no-add", "--json", "--old", str(old_unsafe), "--new", str(new_unsafe), "--supp", str(supp_unsafe)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_u.returncode, 1)
            cu = json.loads(r_u.stdout)["conservation"]
            self.assertEqual(cu["archived_in_supp_rounded_count"], 0)
            self.assertEqual(
                {x["token"] for x in cu["unaccounted"]},
                {"0.0089", "65.4%", "-10.80", "19", "1e-5"},
            )

    def test_partial_count_drops_catches_silent_repeated_numeral_loss(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = td / "old.md"
            new = td / "new.md"
            old_supp = td / "old_supp.md"
            new_supp = td / "new_supp.md"

            old.write_text(
                "We profiled 19 clades and 103 isolates.\n\n"
                "Dataset B spanned 19 groups and 103 sites.\n"
            )
            new.write_text(
                "We profiled 19 clades and 103 isolates.\n\n"
                "Dataset B spanned multiple groups and sites.\n"
            )
            old_supp.write_text("Existing table: 19 rows, 103 columns.\n")
            new_supp.write_text("Existing table: 19 rows, 103 columns.\nArchived: 19 groups.\n")

            r = subprocess.run(
                [
                    "python3", str(AUDIT_SCRIPT), "--json",
                    "--old", str(old), "--new", str(new),
                    "--old-supp", str(old_supp), "--supp", str(new_supp),
                ],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0)
            drops = json.loads(r.stdout)["conservation"]["partial_count_drops"]
            # `19` was offset by +1 in new_supp; `103` had 0 offset and must be caught at L3
            self.assertEqual([d["token"] for d in drops], ["103"])
            self.assertEqual(drops[0]["line"], 3)
            self.assertIn("103 sites", drops[0]["context"])

    def test_code_fence_line_numbers_format_only_drops_and_closest_rounding(self):
        # 1. Code fences preserve line numbers in partial count drops
        old_cf = (
            "## Results\n\n"
            "```python\n"
            "a = 1\nb = 2\nc = 3\n"
            "```\n\n"
            "Group A had 19 clades and 19 isolates.\n"
        )
        new_cf = old_cf.replace(" and 19 isolates", "")
        drops = an.find_partial_count_drops(
            old_cf, new_cf,
            an.extract_numbers_with_context(old_cf),
            an.extract_numbers_with_context(new_cf),
            {}, None,
        )
        self.assertEqual([(d["token"], d["line"]) for d in drops], [("19", 9)])

        # 2. Format-only rewrite (0.0054 -> 5.4e-3) does not trigger a partial drop
        old_fmt = "First P = 0.0054 and second P = 0.0054.\n"
        new_fmt = "First P = 0.0054 and second P = 5.4 × 10⁻³.\n"
        drops_fmt = an.find_partial_count_drops(
            old_fmt, new_fmt,
            an.extract_numbers_with_context(old_fmt),
            an.extract_numbers_with_context(new_fmt),
            {}, None,
        )
        self.assertEqual(drops_fmt, [])

        # 3. Closest higher-precision candidate wins tie-break
        idx = an.build_supp_rounding_index({"-0.0225", "-0.0232", "1.054e-305"})
        self.assertEqual(an.find_higher_precision_supp_match("-0.023", idx), "-0.0232")
        self.assertEqual(an.find_higher_precision_supp_match("1.05e-305", idx), "1.054e-305")

    def test_dash_ranges_si_units_grids_and_decimal_truncation(self):
        # H2: range en-dashes and prose em-dashes must not fabricate negative numbers
        s_dash = "Values ranged from 15%–20% (1.5×–3.0×) across cohorts (n = 10)—50% improved, offset (–0.05)."
        got_dash = set(an.extract_numbers_with_context(s_dash).keys())
        self.assertEqual(got_dash, {"15%", "20%", "1.5x", "3.0x", "10", "50%", "-0.05"})

        # H3: SI/domain units, 10^x%, grid dims, and no decimal truncation on unknown units
        s_units = (
            "Buffer: 10mM Tris, 10.5mM NaCl, 50mg, -0.5mg, 200ms, 0.5s, 5h, 300K, 50GB, 10MB, "
            "25X coverage, 24.9pp gain, 1.5e-5mM, P < 10^-5%, 3x3 grid, 3.5x3.5 box, 10×10 panel, "
            "unknown 10.5foo, and sentence end 10."
        )
        got_units = set(an.extract_numbers_with_context(s_units).keys())
        self.assertEqual(
            got_units,
            {
                "10mM", "10.5mM", "50mg", "-0.5mg", "200ms", "0.5s", "5h", "300K",
                "50GB", "10MB", "25x", "24.9pp", "1.5e-5mM", "1e-5%", "3", "3.5", "10",
            },
        )

    def test_intervals_exact_decimal_keys_format_equiv_drops_and_strict_counts(self):
        # H5.1: numeric intervals and CIs must NOT be stripped as citations
        s_ci = "Scores lie in [0, 1] with 95% CI [12–18]. Median 45 [32, 58] (IQR [10; 25]) [1, 2]."
        got_ci = set(an.extract_numbers_with_context(s_ci).keys())
        self.assertEqual(got_ci, {"0", "1", "95%", "12", "18", "45", "32", "58", "10", "25"})

        # H5.3: 7th+ sig-fig precision preserved (no :.6g collision) and extreme exponents normalize cleanly
        self.assertNotEqual(an.relaxed_key("1,000,001"), an.relaxed_key("1,000,004"))
        self.assertNotEqual(an.relaxed_key("0.1234561"), an.relaxed_key("0.1234564"))
        self.assertNotEqual(an.relaxed_key("1.2341e-350"), an.relaxed_key("1.2344e-350"))
        self.assertEqual(an.relaxed_key("1e-400"), an.relaxed_key("0.1e-399"))

        # M5: reject loose 1-sig-digit / zero fuzzy rounding matches
        idx_loose = an.build_supp_rounding_index({"0.46", "0.049"})
        self.assertIsNone(an.find_higher_precision_supp_match("0.5", idx_loose))
        self.assertIsNone(an.find_higher_precision_supp_match("0.0", idx_loose))
        self.assertIsNone(an.find_higher_precision_supp_match("0.05", idx_loose))

        # H5.2 & H5.4: format-equivalent duplicate deletion caught & exits 1 under --strict-no-add without --supp
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = td / "old.md"
            new = td / "new.md"
            old.write_text("Cohort A hit 100.0% and Cohort B hit 100% (n = 20 in A, n = 20 in B).\n")
            new.write_text("Cohort B hit 100% (n = 20 in B).\n")
            r = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--json", "--old", str(old), "--new", str(new)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 1)
            drops = {d["token"] for d in json.loads(r.stdout)["conservation"]["partial_count_drops"]}
            self.assertEqual(drops, {"100.0%", "20"})

    def test_html_comment_methods_and_inline_legends_parity(self):
        # H1 & M4: H1 title with "methods", Results subheading with "methods", HTML-commented ## Methods,
        # Pandoc :::figure divs, and inline legends must stay aligned across scripts
        doc = (
            "# Scalable methods for genome assembly\n\n"
            "**Alice Smith**¹ & **Bob Jones**²*\n\n"
            "¹Department of Genetics, Institute.\n\n"
            "*e-mail: alice@example.org\n\n"
            "## Results\n\n"
            "<!--\n## Methods\n-->\n\n"
            "### Comparison with existing methods\n\n"
            "Cohort A rose by 12.5% across 40 donors.\n\n"
            ":::figure {#fig1 src=\"f1.png\" alt=\"Long alt text with 99 words\"}\n"
            "**Figure 1 | Long legend.** Details with *P* = 0.01, *P* = 0.02, *P* = 0.03.\n"
            ":::\n\n"
            "![Fig 2](f2.png)\n\n"
            "**Fig. 2a.** Multi-line caption\n"
            "continuing on line two with 88 samples.\n\n"
            "*Abbreviations: ABC, always be checking.*\n\n"
            "## Online Methods\n\n"
            "Methods text excluded.\n"
        )
        m_an = an.prose_metrics(an.strip_methods_and_legends(doc))
        d_ci = ci.compute_density(doc)
        self.assertGreater(d_ci["body_words"], 0)
        self.assertEqual(m_an["words"], d_ci["body_words"])
        self.assertEqual(m_an["sentences"], d_ci["body_sentences"])
        self.assertEqual(d_ci["body_sentences"], 1)


class TestCheckIntegrity(unittest.TestCase):
    def test_hard_wrapped_markdown_and_tables(self):
        wrapped = (
            "---\ntitle: Demo — Draft\n---\n\n"
            "<!-- See Fig. 99 and Strikingly, -->\n\n"
            "## Results\n\n"
            "We analysed 1,671 samples (498 group A across 15 sites and 1,173\n"
            "group B across 28 sites) using **Method\n"
            "3.0** and *tool* across every single cohort in our global dataset while\n"
            "controlling for sample size, batch effects, site fixed effects, and\n"
            "coverage completeness across all 43 sites, showing that group A\n"
            "elevated signal over group B (*P* = 0.0072,\n"
            "Extended Data Table 1, Table 1, Supplementary\n"
            "Tables 1, 2, and 3) and not only in summer\n"
            "but also in winter, see [source](https://example.org/a*b/c).\n\n"
            "## Methods\n\n"
            "### Main analysis pipeline\n\n"
            "This methods text must not leak into body counts even with 999 words.\n\n"
            "```\n# code fence with — em-dash and (unbalanced paren\n```\n"
        )
        d = ci.compute_density(wrapped)
        h = ci.check_hygiene(wrapped, wrapped)
        xr = ci.extract_xref_bases(wrapped)

        self.assertEqual(d["body_sentences"], 1)
        self.assertGreater(d["body_max_sentence_words"], 60)
        self.assertEqual(len(d["body_sentences_gt_60w"]), 1)
        self.assertEqual(h["markup_unbalanced"], [])
        self.assertEqual(h["em_dashes_new"], 0)
        self.assertEqual(len(h["ai_tell_hits"]), 1)
        self.assertEqual(h["ai_tell_hits"][0]["kind"], "not_x_but_y")
        self.assertEqual(
            xr,
            {"Extended Data Table 1", "Table 1", "Supplementary Table 1", "Supplementary Table 2", "Supplementary Table 3"},
        )
        # Verify cross-script parity
        m_an = an.prose_metrics(an.strip_methods_and_legends(wrapped))
        self.assertEqual(m_an["words"], d["body_words"])
        self.assertEqual(m_an["sentences"], d["body_sentences"])

    def test_citations_intervals_footnotes_ref_links_and_bracketed_acronyms(self):
        txt = (
            "Values lie in [0, 1] and [0, 100]; note[^1], [see paper][9], adjacent[1][2], "
            "real[3–5], and (area under the curve [AUC][6] 0.561).\n\n"
            "[9]: https://example.org/paper\n"
            "\"Quoted line on next line with [7] inside.\"\n"
        )
        self.assertEqual(ci.parse_citations(txt), [1, 2, 3, 4, 5, 6, 7])

    def test_missing_supp_target_word_boundary_and_code_fence_lines(self):
        # Supplementary Table 1 must still be flagged missing when only Table 10 exists
        self.assertEqual(
            ci.find_missing_supp_targets({"Supplementary Table 1"}, "## Supplementary Table 10\nData.\n"),
            ["Supplementary Table 1"],
        )
        # Multi-line code fence preserves exact line numbers in used_before_defined
        doc = (
            "## Results\n\n"
            "```bash\n"
            "echo 1\necho 2\necho 3\n"
            "```\n\n"
            "We used CR1 on line 9.\n\n"
            "Later we define cluster-robust (CR1) on line 11.\n"
        )
        ubd = ci.check_acronyms(doc, doc)["used_before_defined"]
        self.assertEqual(ubd, [{"acronym": "CR1", "first_used_line": 9, "defined_line": 11}])

    def test_sentence_splitting_abbreviations_and_parenthetical_sentences(self):
        s1 = "As shown in Ref. 26 and Refs. 1–3, values matched Supp. Table 1."
        s2 = "Cohort A rose (*P* = 0.01). (See Supplementary Note 1.) Cohort B fell."
        self.assertEqual(ci.split_sentences(s1), [s1])
        self.assertEqual(an.split_sentences(s1), [s1])
        self.assertEqual(
            ci.split_sentences(s2),
            ["Cohort A rose (*P* = 0.01).", "(See Supplementary Note 1.)", "Cohort B fell."],
        )
        self.assertEqual(an.split_sentences(s2), ci.split_sentences(s2))

    def test_proper_noun_uk_us_and_set_diff_preexisting_regressions(self):
        # Proper noun `National Center` alongside British `centre` must not trigger mixed spelling
        doc_ok = "Data from the National Center for Research lay at the centre.\n"
        self.assertEqual(ci.check_hygiene(doc_ok, doc_ok)["mixed_uk_us_spelling"], [])
        doc_mix = "Centre values differed from center values.\n"
        self.assertEqual(len(ci.check_hygiene(doc_mix, doc_mix)["mixed_uk_us_spelling"]), 1)

        # Fixing one pre-existing unbalanced paragraph while breaking a different one must be a BLOCKER
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = td / "old.md"
            new = td / "new.md"
            old.write_text("## Results\n\nPara one has broken *italic.\n\nPara two is clean[1][3].\n")
            new.write_text("## Results\n\nPara one is fixed *italic*.\n\nPara two broke (paren[1][2][4].\n")
            r = subprocess.run(
                ["python3", str(INTEG_SCRIPT), "--json", "--old", str(old), "--new", str(new)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 1)
            rep = json.loads(r.stdout)
            self.assertEqual(rep["verdict"], "FAIL")
            joined = " ".join(rep["blockers"])
            self.assertIn("Unbalanced", joined)
            self.assertIn("Out-of-order", joined)

    def test_used_before_defined_ignores_proper_tool_hyphen_compounds(self):
        txt = (
            "## Results\n\n"
            "Structures were folded with ToolX-MSA while non-PLM and CR1 controls ran first.\n\n"
            "## Methods\n\n"
            "Multiple sequence alignments (MSAs), protein language models (PLMs), and cluster-robust (CR1) tests.\n"
        )
        acros = ci.check_acronyms(txt, txt)
        ubd = {item["acronym"] for item in acros["used_before_defined"]}
        self.assertNotIn("MSAs", ubd)
        self.assertIn("PLMs", ubd)
        self.assertIn("CR1", ubd)

    def test_show_all_and_normal_audit_prints_dense_trigger_lines(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            draft = td / "draft.md"
            draft.write_text(
                "## Results\n\n"
                "Dense stats (a) (b) (c) (d) (*P* = 0.01, *P* = 0.02, *P* = 0.03).\n"
            )
            r = subprocess.run(
                ["python3", str(INTEG_SCRIPT), "--show-all", "--old", str(draft), "--new", str(draft)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0)
            self.assertIn("Dense Trigger Sentences", r.stdout)
            self.assertIn("L  3", r.stdout)
            self.assertIn("5 parens, 3 P", r.stdout)

    def test_unbalanced_markup_catches_broken_bold_italics_brackets_and_links(self):
        self.assertEqual(len(ci.find_unbalanced_markup("Broken (*P = 0.01).\n")), 1)
        self.assertEqual(len(ci.find_unbalanced_markup("Broken **bold and [13.\n")), 2)
        self.assertEqual(len(ci.find_unbalanced_markup("See [broken](https://example.org/foo.\n")), 1)
        # Valid nested bold+italic, significance asterisks, and display math must not false-flag
        self.assertEqual(ci.find_unbalanced_markup("Mixed **bold *italic*** and ***all*** text.\n"), [])
        self.assertEqual(ci.find_unbalanced_markup("Significance (*, *P* < 0.05; **, *P* < 0.01; ***, *P* < 0.001).\n"), [])
        self.assertEqual(ci.find_unbalanced_markup("Math $$\na * b = c\n$$ here.\n"), [])

    def test_end_to_end_polish_and_repeat_run_idempotency(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            draft = td / "draft.md"
            supp = td / "SUPPLEMENTARY.md"
            refs = td / "REFERENCES.md"

            draft.write_text(
                "## Abstract\n\n"
                "We studied 1,000 samples[1] across 10 sites (50.0% A, 30.0% B, 20.0% C, *P* = 1.2 × 10⁻⁵, *P* = 0.003, *P* = 0.041).\n\n"
                "## Results\n\n"
                "Area under the curve (AUC; +0.250, *P* = 1.2 × 10⁻⁵) rose across 25 cohorts "
                "(0.750 versus 0.650, *P* = 2.0 × 10⁻⁴; replicate 0.710, *P* = 0.012; Fig. 1a, Supplementary Note 1). "
                "Strikingly, AUC held — everywhere[2].\n"
            )
            supp.write_text("# Supplementary\n\n## Supplementary Note 1: Extended Statistics\n\n- Init.\n")
            refs.write_text("1. Author A. 2024.\n2. Author B. 2025.\n")

            base = td / "baseline_draft.md"
            shutil.copy(draft, base)

            # Apply clean Pass 1 + 2 + 3 edits
            draft.write_text(
                "## Abstract\n\n"
                "We studied 1,000 samples[1] across 10 sites (*P* = 1.2 × 10⁻⁵; Supplementary Note 1).\n\n"
                "## Results\n\n"
                "Area under the curve (AUC; +0.250, *P* = 1.2 × 10⁻⁵) rose across 25 cohorts "
                "(0.750 versus 0.650, *P* = 2.0 × 10⁻⁴; Fig. 1a, Supplementary Note 1). "
                "AUC held everywhere[2].\n"
            )
            supp.write_text(
                "# Supplementary\n\n## Supplementary Note 1: Extended Statistics\n\n"
                "- Sites: 50% A, 30% B, 20% C (*P* = 0.003, *P* = 0.041).\n"
                "- Replicate: 0.710 (*P* = 0.012).\n"
            )

            r_num = subprocess.run(
                ["python3", str(AUDIT_SCRIPT), "--json", "--old", str(base), "--new", str(draft), "--supp", str(supp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_num.returncode, 0)
            c = json.loads(r_num.stdout)["conservation"]
            self.assertEqual(c["unaccounted_count"], 0)
            self.assertEqual(c["added_or_mutated_count"], 0)

            r_int = subprocess.run(
                ["python3", str(INTEG_SCRIPT), "--old", str(base), "--new", str(draft), "--supp", str(supp), "--refs", str(refs)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_int.returncode, 0)
            self.assertIn("Verdict: PASS", r_int.stdout)

            r_pre = subprocess.run(
                ["python3", str(INTEG_SCRIPT), "--preflight", "--new", str(draft), "--supp", str(supp), "--refs", str(refs)],
                text=True, capture_output=True,
            )
            self.assertIn("Pass 1 (scidedense): SKIP", r_pre.stdout)
            self.assertIn("Pass 2 (sciwrite):   SURGICAL", r_pre.stdout)
            self.assertIn("Pass 3 (humanizer):  SURGICAL_OR_SKIP", r_pre.stdout)

    def test_xrefs_singular_guard_s_prefix_ranges_and_supp_figs(self):
        # H4: singular refs must not greedily capture following numbers; S-prefix, ranges >20, and Supp Figs work
        txt = (
            "As shown in Supplementary Note 1, 42 samples failed (Supplementary Table 2, 30–35% higher). "
            "See Table S1, Fig. S2, Supplementary Table S3, Supplementary Fig. 9, and Supplementary Tables 1–25."
        )
        bases = ci.extract_xref_bases(txt)
        self.assertNotIn("Supplementary Note 42", bases)
        self.assertNotIn("Supplementary Table 30", bases)
        self.assertIn("Supplementary Table S1", bases)
        self.assertIn("Supplementary Fig. S2", bases)
        self.assertIn("Supplementary Table S3", bases)
        self.assertIn("Supplementary Fig. 9", bases)
        self.assertIn("Supplementary Table 25", bases)

        supp_with_figs = "## Supplementary Note 1\n## Supplementary Tables 1–25\n## Table S1\n## Supplementary Table S3\n## Supplementary Fig. 1\n"
        missing = ci.find_missing_supp_targets(bases, supp_with_figs)
        self.assertEqual(missing, ["Supplementary Fig. 9", "Supplementary Fig. S2"])

    def test_embedded_references_inline_code_and_table_em_dashes(self):
        # H6 & M3: embedded ## References must not hide dropped citations or trigger UK/US spelling;
        # inline code `arr[3]` is not a citation; table `| — |` is not a prose em-dash.
        old = (
            "## Results\n\n"
            "We analysed behaviour[1][2] using `arr[3]` and 95% CI [12–18].\n\n"
            "| Model | Score |\n|---|---|\n| A | — |\n\n"
            "## References\n\n"
            "1. Smith. Analyzed behavior in mice (2024).\n"
            "2. Jones. Tumor center study — review (2025).\n"
        )
        new = old.replace("[1][2]", "[1]")
        c = ci.check_citations(old, new, None)
        self.assertEqual(c["dropped_from_old"], [2])
        self.assertNotIn(3, ci.parse_citations(new))
        self.assertNotIn(12, ci.parse_citations(new))

        h = ci.check_hygiene(old, new)
        self.assertEqual(h["mixed_uk_us_spelling"], [])
        self.assertEqual(h["em_dashes_new"], 0)

    def test_scientific_markup_blockquotes_pvals_and_sentence_edge_cases(self):
        # H7: half-open intervals, math, correspondence/sig/optimal stars, double backticks, multi-line blockquotes, globs
        ok_doc = (
            "## Results\n\n"
            "Bob Jones²* found x* in [0, 1) and $[0, 1)$ (+18.4 pp [+13.5, +23.4]) with ``code ` span``, 0.42*, *P* < 0.001***, "
            "scripts/foo/*.py, 1/*k* weights, and *J. R. Stat. Soc. B* **82**.\n\n"
            "> **Bold text spanning\n"
            "> two blockquote lines.**\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(ok_doc), [])
        self.assertEqual(len(ci.find_unbalanced_markup("Broken *italic here.\n")), 1)

        # M1: PVAL_RE handles lowercase *p* and ignores prose *P*-values
        self.assertEqual(len(ci.PVAL_RE.findall("*p* = 0.001, $P_{adj} < 0.01$, *P*<sub>Holm</sub> = 0.02")), 3)
        self.assertEqual(ci.PVAL_RE.findall("Raw *P*-values and permutation *P*-values differed."), [])

        # M7: sentence splitting on et al., lowercase bio starters, approx., U.S., p. 12
        s_bio = "This matched Smith et al. Next, we tested Cohort B. mRNA levels rose. qPCR confirmed it. α-synuclein fell."
        self.assertEqual(len(ci.split_sentences(s_bio)), 5)
        self.assertEqual(an.split_sentences(s_bio), ci.split_sentences(s_bio))
        s_abbr = "The cohort had approx. 50 patients (p. 12) from U.S. National Institutes."
        self.assertEqual(ci.split_sentences(s_abbr), [s_abbr])
        self.assertEqual(an.split_sentences(s_abbr), [s_abbr])

    def test_acronyms_syllabic_hyphenated_non_defining_and_same_line_ubd(self):
        # M2: syllabic (snATAC, SuRE, BRCA), hyphenated (RNA-seq, CRISPR-Cas9), markdown link before def,
        # reject non-defining `(BLAST)`, catch same-line used-before-defined, ignore multi-line legends
        txt = (
            "## Results\n\n"
            "**Figure 1.** Legend line one.\n"
            "Panel b shows snATAC before text definition.\n\n"
            "We ran the aligner (BLAST) and BLAST matched hits. "
            "In [Genome Aggregation Database](https://gnomad.org) (gnomAD), single-nucleus ATAC (snATAC; 39 donors), "
            "Survey of Regulatory Elements (SuRE; Note 1), breast invasive carcinoma (BRCA; *P* = 0.02), "
            "RNA sequencing (RNA-seq), and CRISPR-associated 9 (CRISPR-Cas9) were profiled. "
            "AUC reached 0.95; specifically, area under the curve (AUC) rose.\n"
        )
        defs = ci.extract_defined_acronyms(txt)
        for expected in ("gnomAD", "snATAC", "SuRE", "BRCA", "RNA-seq", "CRISPR-Cas9", "AUC"):
            self.assertIn(expected, defs)
        self.assertNotIn("BLAST", defs)

        ubd = {x["acronym"]: x for x in ci.find_used_before_defined(txt, defs)}
        self.assertIn("AUC", ubd)
        self.assertNotIn("snATAC", ubd)

    def test_spelling_proper_nouns_analyses_and_preflight_preexisting_header(self):
        # Round 1 & M6: eQTL Catalogue, Center for Genomics, analyses/analyzes, harmonized, and preflight header
        doc = (
            "## Results\n\n"
            "The eQTL Catalogue and the Center for Genomics published harmonized analyses; "
            "our pipeline analyzes each catalog cleanly.\n"
        )
        h = ci.check_hygiene(doc, doc)
        self.assertEqual(h["mixed_uk_us_spelling"], [])
        self.assertEqual(h["ai_tell_hits"], [])

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            draft = td / "draft.md"
            draft.write_text("## Results\n\nBroken *italic on baseline.\n")
            r = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--preflight", "--new", str(draft)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0)
            self.assertIn("PRE-EXISTING BASELINE ISSUES", r.stdout)
            self.assertNotIn("BLOCKERS (NEW REGRESSIONS)", r.stdout)


if __name__ == "__main__":
    unittest.main()
