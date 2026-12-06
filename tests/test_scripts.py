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
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--json", "--old", str(old), "--new", str(new_bad), "--supp", str(supp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_bad.returncode, 1)
            rep_bad = json.loads(r_bad.stdout)
            added = {x["token"] for x in rep_bad["conservation"]["added_or_mutated"]}
            self.assertEqual(added, {"-0.115", "0.424", "5.2x"})

            r_ok = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(old), "--new", str(new_ok), "--supp", str(supp)],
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
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--json", "--old", str(old), "--new", str(new), "--supp", str(supp)],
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
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--json", "--old", str(old_unsafe), "--new", str(new_unsafe), "--supp", str(supp_unsafe)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_u.returncode, 1)
            cu = json.loads(r_u.stdout)["conservation"]
            self.assertEqual(cu["archived_in_supp_rounded_count"], 0)
            self.assertEqual(
                {x["token"] for x in cu["unaccounted"]},
                {"0.0089", "65.4%", "-10.80", "19", "1e-5"},
            )

            # Multiple higher-precision Supplement candidates are all surfaced (avoiding single-collision hiding)
            old_m = td / "old_m.md"
            new_m = td / "new_m.md"
            supp_m = td / "supp_m.md"
            old_m.write_text("Gain was +17.6 pp and +15.4 pp; cohort B also showed +15.4 pp.\n")
            new_m.write_text("Gain persisted (Supplementary Note 2); cohort B also showed +15.4 pp.\n")
            supp_m.write_text(
                "Note 2: pooled gain +15.44 pp and n-weighted gain +17.56 pp.\n"
                "Note 4: unrelated lymphoid panel +17.59 pp and +15.38 pp.\n"
            )
            r_m = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--show-all", "--old", str(old_m), "--new", str(new_m), "--supp", str(supp_m)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_m.returncode, 0, r_m.stdout + r_m.stderr)
            self.assertIn("17.59", r_m.stdout)
            self.assertIn("17.56", r_m.stdout)
            self.assertIn("in supp (higher: 15.38, 15.44)", r_m.stdout)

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
                    sys.executable, str(AUDIT_SCRIPT), "--json",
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

            r_txt = subprocess.run(
                [
                    sys.executable, str(AUDIT_SCRIPT),
                    "--old", str(old), "--new", str(new),
                    "--old-supp", str(old_supp), "--supp", str(new_supp),
                ],
                text=True, capture_output=True,
            )
            self.assertIn("in supp, supp +0", r_txt.stdout)

            # Higher-precision matches in partial_count_drops & supp context snippets in archived_in_supp_rounded
            old_hp = td / "old_hp.md"
            new_hp = td / "new_hp.md"
            supp_hp = td / "supp_hp.md"
            old_hp.write_text("Cohort A hit 14.0% and Cohort B hit 14.0% (delta -19.2 pp, n = 77 and 77).\n")
            new_hp.write_text("Cohort A hit 14.0% (n = 77).\n")
            supp_hp.write_text("Supplementary Note 9: Cohort B rate 14.01%, delta -19.17 pp.\n")
            r_hp = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--show-all", "--old", str(old_hp), "--new", str(new_hp), "--supp", str(supp_hp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_hp.returncode, 0)
            self.assertIn("-> -19.17 | supp: ...", r_hp.stdout)
            self.assertIn("Cohort B rate 14.01%, delta -19.17 pp", r_hp.stdout)
            self.assertIn("in supp (higher: 14.01%)", r_hp.stdout)
            # True `NOT in supp` drop (`77`) must sort ahead of `in supp (higher: 14.01%)`
            self.assertLess(r_hp.stdout.index("NOT in supp"), r_hp.stdout.index("in supp (higher: 14.01%)"))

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

    def test_v111_citations_panels_decades_sci_notation_and_body_safety(self):
        # H3: real citations after numbers & "in [1, 2]" stripped; CI:/IQR = intervals preserved
        s_cite = (
            "Values increased by 20% [12, 13]. Published in 2024 [3–5]. Accuracy reached 0.85 [1, 2]. "
            "As shown in [6, 7], 95% CI: [12, 18] and IQR = [4, 9] held."
        )
        got_cite = set(an.extract_numbers_with_context(s_cite).keys())
        self.assertEqual(got_cite, {"20%", "2024", "0.85", "95%", "12", "18", "4", "9"})

        # H4: panel letters (Fig. 3B/3g/3h/3m/3s) and decades/ages (1990s, their 50s) are not quantities
        s_panel = "Fig. 3A vs Fig. 3B vs Fig. 3b vs Fig. 3g vs Fig. 3G vs Fig. 3h vs Fig. 3m vs Fig. 3s in the 1990s and patients in their 50s (10s pulse)."
        self.assertEqual(set(an.extract_numbers_with_context(s_panel).keys()), {"10s"})

        # M1: scientific notation variants, Greek mu, ASCII hyphen %-range, 3X3 grid, compound unit ng/mL
        s_sci = r"2x10⁵, 2x10⁻⁵, 2x10^{-5}, 10^{−6}, 2\times10^{-7}, 1e–5, 10%-20%, 5µg vs 5μg, 3X3 grid, 100ng/mL."
        got_sci = set(an.extract_numbers_with_context(s_sci).keys())
        self.assertEqual(got_sci, {"2e5", "2e-5", "1e-6", "2e-7", "1e-5", "10%", "20%", "5µg", "3", "100ng/mL"})

        # H7 & M3: real body paragraphs must NOT be dropped, back-matter headings stripped, ## References excluded from numbers
        doc_body = (
            "## Results\n\n"
            "**R**² = 0.85 across 12 cohorts.\n\n"
            "¹³C-labeled glucose tracing revealed 44% flux.\n\n"
            "*Note that all 12 cohorts showed concordant effects.*\n\n"
            "**Figure 1** summarizes the workflow.\n\n"
            "**Figure 1.** Caption line.\n"
            "- Body bullet after caption.\n\n"
            "## STAR★Methods\n\nMethods 999.\n\n"
            "## Supporting Information\n\nSupp 888.\n\n"
            "## **Methods**\n\nFormatted methods 777.\n\n"
            "# References\n\n1. Author (2024) Vol 55.\n"
        )
        m_an = an.prose_metrics(an.strip_methods_and_legends(doc_body))
        d_ci = ci.compute_density(doc_body)
        self.assertEqual(d_ci["body_sentences"], 5)
        self.assertEqual(m_an["words"], d_ci["body_words"])
        self.assertEqual(m_an["sentences"], d_ci["body_sentences"])
        self.assertNotIn("55", an.extract_numbers_with_context(doc_body))
        self.assertNotIn("2024", an.extract_numbers_with_context(doc_body))

    def test_v112_slash_prose_entity_cites_plural_panels_si_units_and_decades(self):
        # H1: compound slash units stay restricted to SI/rate denominators; prose after `/` stays split; ×/X normalize before /
        for s, expected in [
            ("50%/control", {"50%"}),
            ("100%/donor", {"100%"}),
            ("10bp/peak", {"10bp"}),
            ("50%/non-responders", {"50%"}),
            ("10kb/cis-element", {"10kb"}),
            ("2×/week", {"2x"}),
            ("2X/day vs 2×/day vs 2x/day", {"2x/day"}),
            ("100ng/mL and 5mg/kg", {"100ng/mL", "5mg/kg"}),
        ]:
            self.assertEqual(set(an.extract_numbers_with_context(s).keys()), expected, msg=s)
        self.assertEqual(an.split_unit("2x/day"), ("2", "x/day"))

        # H2 & M3: citations after digit-suffixed genes/tools/entity labels stripped; year ranges [2020–2024] preserved
        for s in ["BRCA2 [1–4]", "AlphaFold2 [1–5]", "H3K4me3 [1–5]", "hg38 [20–45]", "WASP2 [1–3]", "Phase 2 [1–3]"]:
            got = set(an.extract_numbers_with_context(s).keys())
            self.assertNotIn("1", got, msg=s)
            self.assertNotIn("4", got, msg=s)
            self.assertNotIn("20", got, msg=s)
        self.assertEqual(set(an.extract_numbers_with_context("Data from [2020–2024] and [2020].").keys()), {"2020", "2024"})

        # M1: plural & range panel cross-refs do not emit phantom negative units or trailing panel letters
        for s in ["Figs. 1g–2h", "Fig. 2a–2g", "Figs. 2g, 3h, and 4k", "Extended Data Figs. 1a and 2g", "Tables 1B and 2M"]:
            self.assertEqual(set(an.extract_numbers_with_context(s).keys()), set(), msg=s)

        # M4 & M7: attached SI units (kg, km, cm, kHz, MHz, dL), 2X10^-5, PCR durations (`the 30s denaturation`), and 2030s
        s_si = "10kg, 10km, 10cm, 10kHz, 10MHz, 10dL, 2X10^-5, during the 30s denaturation and the 60s extension in the 2030s."
        self.assertEqual(
            set(an.extract_numbers_with_context(s_si).keys()),
            {"10kg", "10km", "10cm", "10kHz", "10MHz", "10dL", "2e-5", "30s", "60s"},
        )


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

        # Fixing one pre-existing unbalanced paragraph while breaking a different one must be a BLOCKER,
        # whereas out-of-order citation order reports as an advisory WARNING for Layer B.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = td / "old.md"
            new = td / "new.md"
            old.write_text("## Results\n\nPara one has broken *italic.\n\nPara two is clean[1][3].\n")
            new.write_text("## Results\n\nPara one is fixed *italic*.\n\nPara two broke (paren[1][2][4].\n")
            r = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(old), "--new", str(new)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 1)
            rep = json.loads(r.stdout)
            self.assertEqual(rep["verdict"], "FAIL")
            joined_blockers = " ".join(rep["blockers"])
            joined_warnings = " ".join(rep["warnings"])
            self.assertIn("Unbalanced", joined_blockers)
            self.assertIn("Dropped citations", joined_blockers)
            self.assertNotIn("Out-of-order", joined_blockers)
            self.assertIn("Out-of-order", joined_warnings)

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
                [sys.executable, str(INTEG_SCRIPT), "--show-all", "--old", str(draft), "--new", str(draft)],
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
                [sys.executable, str(AUDIT_SCRIPT), "--json", "--old", str(base), "--new", str(draft), "--supp", str(supp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_num.returncode, 0)
            c = json.loads(r_num.stdout)["conservation"]
            self.assertEqual(c["unaccounted_count"], 0)
            self.assertEqual(c["added_or_mutated_count"], 0)

            r_int = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--old", str(base), "--new", str(draft), "--supp", str(supp), "--refs", str(refs)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_int.returncode, 0)
            self.assertIn("Verdict: PASS", r_int.stdout)

            r_pre = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--preflight", "--new", str(draft), "--supp", str(supp), "--refs", str(refs)],
                text=True, capture_output=True,
            )
            self.assertIn("Pass 1 (scidedense): SKIP", r_pre.stdout)
            self.assertIn("Pass 2 (sciwrite):   SURGICAL", r_pre.stdout)
            self.assertIn("Pass 3 (humanizer):  SURGICAL_OR_SKIP", r_pre.stdout)

    def test_xrefs_singular_guard_s_prefix_ranges_and_supp_figs(self):
        # H2 & H4 & M5: no digit backtracking, no greedy clause capture, cross-style Table S1 == Supplementary Table 1,
        # ranges >20, inline code & ## References excluded, and supp_has_figs requires actual figure headings/captions
        txt = (
            "As shown in Supplementary Note 1, 42 samples failed (Supplementary Table 2, 30–35% higher). "
            "Figs. 1 and 50% of cells expressed it; Figs. 1, 24.5-fold gain; Fig. 1-20% drop. "
            "See Supplementary Tables 1 and 20 cohorts were analyzed; Extended Data Figs. 1–3, and 50 samples were sequenced. "
            "See Table S1, Fig. S2, Supplementary Table S3, Supplementary Fig. 9, `Table 99`, and Supplementary Tables 1–25.\n\n"
            "## References\n\n1. Author. Supplementary Table 88 (2024).\n"
        )
        bases = ci.extract_xref_bases(txt)
        for bad in ("Supplementary Note 42", "Supplementary Table 30", "Fig. 5", "Fig. 2", "Extended Data Fig. 50", "Table 99", "Supplementary Table 88"):
            self.assertNotIn(bad, bases)
        self.assertNotIn("Supplementary Table 20", ci.extract_xref_bases("See Supplementary Tables 1 and 20 cohorts were analyzed."))
        # Cross-style canonicalization: Table S1 == Supplementary Table 1; Fig. S2 == Supplementary Fig. 2
        self.assertEqual(ci.extract_xref_bases("See Table S1 and Fig. S2."), {"Supplementary Table 1", "Supplementary Fig. 2"})
        self.assertEqual(ci.extract_xref_bases("See Supplementary Table 1 and Supplementary Figure 2."), {"Supplementary Table 1", "Supplementary Fig. 2"})
        self.assertIn("Supplementary Table 25", bases)

        # Incidental prose mention of Supplementary Fig. 1 must NOT trigger missing_supp_targets for separate-PDF figures
        supp_prose_only = "## Supplementary Note 1\n## Supplementary Tables 1–25\nAs shown in Supplementary Fig. 1 (separate PDF).\n"
        self.assertEqual(ci.find_missing_supp_targets(bases, supp_prose_only), [])

        # Actual figure heading DOES activate Supplementary Fig. verification
        supp_with_fig_hdr = "## Supplementary Note 1\n## Supplementary Tables 1–25\n## Supplementary Fig. 1\nCaption.\n"
        missing = ci.find_missing_supp_targets(bases, supp_with_fig_hdr)
        self.assertEqual(missing, ["Supplementary Fig. 2", "Supplementary Fig. 9"])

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
            draft.write_text("## Results\n\nBroken (paren on baseline.\n")
            r = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--preflight", "--new", str(draft)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0)
            self.assertIn("PRE-EXISTING BASELINE ISSUES", r.stdout)
            self.assertNotIn("BLOCKERS (NEW REGRESSIONS)", r.stdout)

    def test_v111_markup_parity_currency_citations_acronyms_pvals_and_spelling(self):
        # H1, H6, M6: valid italic/bold ending in digits/%, superscripts, currency $5/$10, \$, escaped \`, [0%, 100%), x*/y*
        ok_markup = (
            "## Results\n\n"
            "We analyzed *Figure 1*, *P < 0.05*, (*n = 100*), **Method 3.0**, *Method 3.0*, **20%**, *95%*, "
            "*R²*, **R²**, **P < 0.01**, and (***P* < 0.05**). "
            "The assay costs $5 (or $10 with QC) and \\$5 (or \\$10 with QC). "
            "Literal escaped backtick \\` with [0%, 100%), ratio x*/y*, and threshold x*=0.5.\n\n"
            "## Methods\n\n---\n\n---\n\n---\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(ok_markup), [])
        # Horizontal rules inside Methods must not trigger body AI tells
        self.assertEqual(ci.check_hygiene(ok_markup, ok_markup)["ai_tell_hits"], [])

        # H3 & LOW: "in [1, 2]" kept as citation; CI:/IQR = excluded; ref-link def under ## References recognized
        cite_doc = (
            "## Results\n\n"
            "As shown in [1, 2] and reviewed in [3–5], 95% CI: [12, 18] and IQR = [4, 9] held ([our tool][9]).\n\n"
            "## References\n\n"
            "[9]: https://example.org/tool\n"
            "1. Ref one.\n"
        )
        self.assertEqual(ci.parse_citations(cite_doc), [1, 2, 3, 4, 5])

        # Hard-wrapped 80-col acronyms, 3-char plural TFs -> TF, common bio/stats acronyms,
        # self-referencing expansion (WASP2), and ignoring ## References / inline code
        acr_doc = (
            "## Results\n\n"
            "We measured area under the receiver operating characteristic curve\n"
            "(AUROC), expression quantitative trait\n"
            "loci (eQTLs), and transcription\n"
            "factors (TFs). Also chromatin immunoprecipitation sequencing (ChIP-seq), "
            "loss of function (LoF), cytosine-phosphate-guanine (CpG), "
            "RNA interference (RNAi), RNA polymerase II (RNAPII), "
            "false discovery rate (FDR: 5%), and the WASP2 allele-specific pipeline (WASP2). "
            "Code `false discovery rate (QVAL)` is ignored.\n\n"
            "## References\n\n"
            "1. Smith. Genome-wide association study (GWAS) in blood (2024).\n"
        )
        defs = ci.extract_defined_acronyms(acr_doc)
        for k in ("AUROC", "eQTLs", "TFs", "ChIP-seq", "LoF", "CpG", "RNAi", "RNAPII", "FDR", "WASP2"):
            self.assertIn(k, defs)
        self.assertNotIn("QVAL", defs)
        self.assertNotIn("GWAS", defs)
        self.assertEqual(ci.find_used_before_defined(acr_doc, defs), [])
        # Changing (TFs) -> (TF) must NOT flag TFs as lost_definitions_still_used
        acr_tf_old = "We studied transcription factors (TFs). Many TFs bind.\n"
        acr_tf_new = "We studied transcription factor (TF). Many TFs bind.\n"
        self.assertEqual(ci.check_acronyms(acr_tf_old, acr_tf_new)["lost_definitions_still_used"], [])

        # M4: HTML tags P<sub>1</sub> / P<sup>+</sup> must NOT count as stacked P-values
        self.assertEqual(ci.PVAL_RE.findall("Promoter P<sub>1</sub>, P<sub>2</sub>, P<sup>+</sup>, and P<sup>2+</sup>."), [])

        # LOW: sentence-initial `Modeling of` vs `modelling` caught as mixed UK/US spelling
        mix_doc = "Modeling of gene expression showed improved modelling.\n"
        self.assertEqual(len(ci.check_hygiene(mix_doc, mix_doc)["mixed_uk_us_spelling"]), 1)

    def test_v112_entity_cites_acronyms_xrefs_stars_and_body_parity(self):
        # H2 & M3: citations after digit-suffixed genes/tools/entity labels kept; [2020–2024] not a citation
        for s, exp in [
            ("BRCA2 [1–4]", [1, 2, 3, 4]),
            ("AlphaFold2 [1–5]", [1, 2, 3, 4, 5]),
            ("H3K4me3 [1–5]", [1, 2, 3, 4, 5]),
            ("hg38 [20–45]", list(range(20, 46))),
            ("WASP2 [1–3]", [1, 2, 3]),
            ("Table 2 [1–4]", [1, 2, 3, 4]),
            ("Phase 2 [1–3]", [1, 2, 3]),
            ("Data from [2020–2024] were analyzed.", []),
        ]:
            self.assertEqual(ci.parse_citations(s), exp, msg=s)

        # H3: non-defining parentheticals rejected cleanly (0 false positives)
        for s in [
            "We searched sequences by the sequence aligner (BLAST).",
            "We ran a standard statistical test (ANOVA).",
            "We downloaded public consortium data (ENCODE).",
            "We analyzed data from the cancer cohort (TCGA).",
            "We applied a linear method to each cohort (PCA).",
            "We evaluated on an unseen cohort (AUC).",
            "We filtered peaks from a standard threshold (FDR).",
            "We scored states with the standard model (HMM).",
        ]:
            self.assertEqual(ci.extract_defined_acronyms(s), {}, msg=s)
        # M7.1: single-newline wrap inside self-referencing expansion does not trigger used_before_defined
        wrap_self = "We ran the WASP2 allele-specific\npipeline (WASP2) on all samples.\n"
        self.assertEqual(ci.find_used_before_defined(wrap_self, ci.extract_defined_acronyms(wrap_self)), [])

        # H4 & M2: plural panel lists, bold/paren/verb endings, uppercase panels, Note heading with fig mention, dotless Fig 1
        for s, exp in [
            ("Figs. 1a–c and 2", {"Fig. 1", "Fig. 2"}),
            ("Extended Data Figs. 1a,b and 2a", {"Extended Data Fig. 1", "Extended Data Fig. 2"}),
            ("Supplementary Figs. S1a–c and S2", {"Supplementary Fig. 1", "Supplementary Fig. 2"}),
            ("**Supplementary Tables 1 and 2**", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("**Figs. 1, 2, and 3**", {"Fig. 1", "Fig. 2", "Fig. 3"}),
            ("Figs. 1 and 2 (top panels)", {"Fig. 1", "Fig. 2"}),
            ("Supplementary Tables 1 and 2 include all cohorts.", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("Supplementary Notes 1 and 2 describe the model.", {"Supplementary Note 1", "Supplementary Note 2"}),
            ("Fig. 1A and Figure 2B and Table S1A", {"Fig. 1", "Fig. 2", "Supplementary Table 1"}),
        ]:
            self.assertEqual(ci.extract_xref_bases(s), exp, msg=s)
        # Note heading mentioning (Supplementary Fig. 2) must NOT activate missing-figure blocker
        self.assertEqual(
            ci.find_missing_supp_targets(
                ci.extract_xref_bases("See Supplementary Figs. 1 and 2 and Supplementary Note 1."),
                "## Supplementary Note 1: Robustness checks (Supplementary Fig. 2)\nDetails.\n",
            ),
            [],
        )
        # Dotless `## Supplementary Fig 1` registers in supp_bases (no self-contradiction)
        self.assertEqual(
            ci.find_missing_supp_targets(
                ci.extract_xref_bases("See Supplementary Fig. 1."),
                "## Supplementary Fig 1\nCaption.\n",
            ),
            [],
        )

        # M5: paragraph-initial significance footnotes and hyphenated F*-statistic
        for s in [
            "*, *P* < 0.05; **, *P* < 0.01; ***, *P* < 0.001.",
            "*, P < 0.05; **, P < 0.01; ***, P < 0.001.",
            "We computed the F*-statistic.",
        ]:
            self.assertEqual(ci.find_unbalanced_markup(s), [], msg=s)

        # M6: `**Figure 1**.` / `> **Figure 2.**` / wrapped `Note:` parity between check_integrity and audit_numbers
        doc_m6 = (
            "**Figure 1**. Overview of AUC.\n\n"
            "> **Figure 2.** Quoted legend.\n\n"
            "Wrapped body line and\n"
            "Note: continuation.\n\n"
            "We define area under the curve (AUC).\n"
        )
        ci_paras = [p for _, p in ci.iter_paragraphs(doc_m6, body_only=True)]
        an_paras = an.iter_paragraphs(an.strip_methods_and_legends(doc_m6))
        self.assertEqual(ci_paras, an_paras)
        self.assertEqual(len(ci_paras), 2)
        self.assertEqual(ci.find_used_before_defined(doc_m6, ci.extract_defined_acronyms(doc_m6)), [])

    def test_v113_acronyms_stopword_parity_false_positives_and_refs_strip(self):
        # Bug 1a: plain `(ACR)` definitions with stopwords must match value-bearing `(ACR = ...)`
        # so lifting stats out of `(LOD = 5 ng/mL)` -> `(LOD)` or `(TCGA, n = 500)` -> `(TCGA)` never false-blocks
        old_lift = (
            "## Results\n\n"
            "The limit of detection (LOD = 5 ng/mL) and The Cancer Genome Atlas (TCGA, n = 500) matched.\n"
            "Both LOD and TCGA held across cohorts.\n"
        )
        new_lift = (
            "## Results\n\n"
            "The limit of detection (LOD) and The Cancer Genome Atlas (TCGA) matched.\n"
            "Both LOD and TCGA held across cohorts.\n"
        )
        acr_lift = ci.check_acronyms(old_lift, new_lift)
        self.assertEqual(acr_lift["lost_definitions_still_used"], [])
        self.assertEqual(acr_lift["used_before_defined"], [])

        # Plain stopword-containing & newly supported bio/stats acronyms
        pos_cases = [
            ("limit of detection (LOD)", "LOD"),
            ("limit of quantification (LOQ)", "LOQ"),
            ("The Cancer Genome Atlas (TCGA)", "TCGA"),
            ("identity by descent (IBD)", "IBD"),
            ("identity by state (IBS)", "IBS"),
            ("in situ hybridization (ISH)", "ISH"),
            ("in vitro fertilization (IVF)", "IVF"),
            ("gain of function (GoF)", "GoF"),
            ("gain of function (GOF)", "GOF"),
            ("loss of function (LOF)", "LOF"),
            ("quality of life (QOL)", "QOL"),
            ("standard of care (SOC)", "SOC"),
            ("degrees of freedom (DOF)", "DOF"),
            ("time of flight (TOF)", "TOF"),
            ("mechanism of action (MOA)", "MOA"),
            ("multiplicity of infection (MOI)", "MOI"),
            ("center of mass (COM)", "COM"),
            ("analysis of variance (ANOVA)", "ANOVA"),
            ("t-distributed stochastic neighbor embedding (t-SNE)", "t-SNE"),
            ("Genotype-Tissue Expression (GTEx)", "GTEx"),
            ("principal coordinates analysis (PCoA)", "PCoA"),
            ("CRISPR activation (CRISPRa)", "CRISPRa"),
        ]
        for phrase, expected in pos_cases:
            defs = ci.extract_defined_acronyms(f"We evaluated {phrase} across cohorts.\n")
            self.assertIn(expected, defs, msg=phrase)

        # Bug 1b: non-defining parentheticals must NOT produce false acronym definitions
        neg_cases = [
            "We evaluated on public consortium data (ENCODE) across cell lines.",
            "We ran standard statistical tests (TSS) on peaks.",
            "We used deep learning methods (LLM) for prediction.",
            "We evaluated on an unseen cohort (AUC).",
            "We evaluated on an unseen cohort (AUC = 0.85).",
            "We ran a standard statistical test (ANOVA).",
            "We analyzed data from the cancer cohort (TCGA).",
            "We filtered peaks from a standard threshold (FDR).",
            "We ran a test on human tissues (HTS).",
        ]
        for s in neg_cases:
            self.assertEqual(ci.extract_defined_acronyms(s), {}, msg=s)

        # Bug 5: check_acronyms must strip ## References so removed body acronyms in paper titles do not false-block
        old_ref = (
            "## Results\n\n"
            "Genome-wide association study (GWAS) scores were computed.\n\n"
            "## References\n\n"
            "1. Smith. GWAS of human height (2024).\n"
        )
        new_ref = (
            "## Results\n\n"
            "Association scores were computed.\n\n"
            "## References\n\n"
            "1. Smith. GWAS of human height (2024).\n"
        )
        self.assertEqual(ci.check_acronyms(old_ref, new_ref)["lost_definitions_still_used"], [])

    def test_v113_spaced_subpanels_units_uppercase_X_and_xref_guards(self):
        # Bug 2a: Nature-style spaced comma subpanel lists keep all figure numbers in check_integrity
        for s, exp in [
            ("Figs. 1a, b and 2a", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1a, b, and 2c", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1a–c, e and 2a–d", {"Fig. 1", "Fig. 2"}),
            ("Extended Data Figs. 1a, b and 2c", {"Extended Data Fig. 1", "Extended Data Fig. 2"}),
            ("Supplementary Figs. S1a, b and S2c", {"Supplementary Fig. 1", "Supplementary Fig. 2"}),
        ]:
            self.assertEqual(ci.extract_xref_bases(s), exp, msg=s)

        # Bug 2b: audit_numbers masks subpanel lists and letterless-first plurals without leaking 2g/2h/2B or real measurements
        def toks(s: str) -> list:
            return [t for t, occs in an.extract_numbers_with_context(s).items() for _ in occs]

        self.assertEqual(toks("See Figs. 1a, b and 2g."), [])
        self.assertEqual(toks("See Figs. 1a,b and 2h."), [])
        self.assertEqual(toks("See Figs. 1a–c, e and 2a–d."), [])
        self.assertEqual(toks("See Extended Data Figs. 1a, b and 2g."), [])
        self.assertEqual(toks("See Figs. 1 and 2g."), [])
        self.assertEqual(toks("See Fig. 1 and Fig. 2g."), [])
        self.assertEqual(toks("See Tables 1 and 2B."), [])
        self.assertEqual(toks("See Figs. 1g-2."), [])
        self.assertEqual(toks("See Figs. 1-2h."), [])
        # Real gram measurements after a comma must NOT be masked as display-item refs
        self.assertEqual(toks("As shown in Fig. 1, 20g of sample was weighed."), ["20g"])
        self.assertEqual(toks("As shown in Figs. 1–3, 20g of protein was purified."), ["20g"])

        # Bug 3: Nature-style lowercase liter units (`ml`, `ul`, `µl`, `ng/ml`, `mg/dl`) + µ lookahead
        self.assertEqual(
            toks("Added 10ml, 10ul, 10µl, 10μl, 10ng/ml, and 50mg/dl."),
            ["10ml", "10ul", "10µl", "10µl", "10ng/ml", "50mg/dl"],
        )
        self.assertEqual(toks("Unlisted 10µCi must not strip unit."), [])
        self.assertEqual(an.split_unit("10ng/ml"), ("10", "ng/ml"))
        self.assertEqual(an.split_unit("50mg/dl"), ("50", "mg/dl"))
        self.assertEqual(an.split_unit("10µl"), ("10", "µl"))

        # Bug 4: uppercase `X` in LaTeX / Unicode scientific notation
        self.assertEqual(toks("P = 2X10^{-5} and 2X10⁻⁵."), ["2e-5", "2e-5"])

        # Bug 6a: `## Figure S1` / `**Figure S1.**` sets supp_has_figs = True
        supp_fig_s = "## Figure S1\nCaption.\n"
        self.assertEqual(
            ci.find_missing_supp_targets(ci.extract_xref_bases("See Figs. S1 and S2."), supp_fig_s),
            ["Supplementary Fig. 2"],
        )
        supp_fig_s_bold = "**Figure S1.** Caption.\n"
        self.assertEqual(
            ci.find_missing_supp_targets(ci.extract_xref_bases("See Fig. S1 and Fig. S2."), supp_fig_s_bold),
            ["Supplementary Fig. 2"],
        )

        # Bug 6b: count-modifying adjectives & coverage/rate nouns blocked in plural xref continuation
        self.assertEqual(
            ci.extract_xref_bases("See Supplementary Tables 1–3 and 20 independent cohorts."),
            {"Supplementary Table 1", "Supplementary Table 2", "Supplementary Table 3"},
        )
        self.assertEqual(
            ci.extract_xref_bases("See Figs. 1–3 and 20x coverage."),
            {"Fig. 1", "Fig. 2", "Fig. 3"},
        )
        self.assertEqual(
            ci.extract_xref_bases("See Supplementary Tables 1 and 2 include all cohorts."),
            {"Supplementary Table 1", "Supplementary Table 2"},
        )

    def test_v114_unified_acronyms_plurals_bold_expansions_and_long_forms(self):
        # H1: value-bearing `(ACR = ...)` matches identically to plain `(ACR)` — real defs kept, non-defining rejected
        vb_pos = [
            ("95% confidence interval (CI: 0.1–0.5)", "CI"),
            ("standard deviation (SD = 1.2)", "SD"),
            ("hazard ratio (HR = 1.5)", "HR"),
            ("observed-to-expected (O/E = 0.42)", "O/E"),
            ("differential expression (DE; 412 genes)", "DE"),
            ("mass spectrometry (MS; 100 ppm)", "MS"),
            ("principal component (PC; 45%)", "PC"),
            ("likelihood ratio (LR = 0.85)", "LR"),
            ("artificial intelligence (AI; 95%)", "AI"),
            ("relative risk (RR = 1.4)", "RR"),
        ]
        for phrase, expected in vb_pos:
            self.assertIn(expected, ci.extract_defined_acronyms(f"We observed {phrase} in mice.\n"), msg=phrase)

        # H1: lifting value out of non-defining `(AUC = 0.91)` -> `(AUC)` or editing `(FDR < 0.05)` must NOT false-block
        old_auc = "The model achieved strong accuracy on independent cohorts (AUC = 0.91).\nOverall AUC exceeded baseline.\n"
        new_auc = "The model achieved strong accuracy on independent cohorts (AUC).\nOverall AUC exceeded baseline.\n"
        self.assertEqual(ci.extract_defined_acronyms(old_auc), {})
        self.assertEqual(ci.check_acronyms(old_auc, new_auc)["lost_definitions_still_used"], [])
        old_fdr = "We filtered variants using a standard threshold (FDR < 0.05).\nAll hits passed FDR.\n"
        new_fdr = "Variants passing the standard cutoff (FDR < 0.05) were retained.\nAll hits passed FDR.\n"
        self.assertEqual(ci.extract_defined_acronyms(old_fdr), {})
        self.assertEqual(ci.check_acronyms(old_fdr, new_fdr)["lost_definitions_still_used"], [])
        # Ontology CURIEs and earlier closed parentheticals must NOT bleed into acronym definitions
        self.assertEqual(
            ci.extract_defined_acronyms("Hits in Hepatocyte (UBERON:0002107) and B0 (28 EUR, 38 AFR), 1-Mb caps (EUR 26/79).\n"),
            {},
        )

        # M1: singular-defined acronym used only in plural (`SNP` -> `SNPs`) caught in both lost & used_before_defined
        old_snp = "We mapped each single-nucleotide polymorphism (SNP) across chromosomes.\nSignificant SNPs clustered.\n"
        new_snp = "We mapped each single-nucleotide polymorphism across chromosomes.\nSignificant SNPs clustered.\n"
        self.assertEqual(ci.check_acronyms(old_snp, new_snp)["lost_definitions_still_used"], ["SNP"])
        ubd_snp = "These SNPs enriched in enhancers.\nLater we define single-nucleotide polymorphism (SNP) formally.\n"
        self.assertEqual(ci.check_acronyms(ubd_snp, ubd_snp)["used_before_defined"],
                         [{"acronym": "SNP", "first_used_line": 1, "defined_line": 2}])

        # M2: bold, italic, and quoted expansions recognized cleanly
        for s, exp in [
            ("We controlled the **false discovery rate** (FDR) at 5%.\n", "FDR"),
            ("We measured *area under the curve* (AUC) across cohorts.\n", "AUC"),
            ('We controlled the "false discovery rate" (FDR) at 5%.\n', "FDR"),
            ("We controlled the “false discovery rate” (FDR) at 5%.\n", "FDR"),
        ]:
            self.assertIn(exp, ci.extract_defined_acronyms(s), msg=s)

        # L2: complex hyphenated, slash-tandem, internal-digit, camelCase, numbered, and 11-word acronyms
        l2_cases = [
            ("reverse transcription quantitative polymerase chain reaction (RT-qPCR)", "RT-qPCR"),
            ("DNase I hypersensitive sites sequencing (DNase-seq)", "DNase-seq"),
            ("severe acute respiratory syndrome coronavirus 2 (SARS-CoV-2)", "SARS-CoV-2"),
            ("tandem mass spectrometry (MS/MS)", "MS/MS"),
            ("liquid chromatography-tandem mass spectrometry (LC-MS/MS)", "LC-MS/MS"),
            ("type 2 diabetes mellitus (T2DM)", "T2DM"),
            ("microRNA (miRNA)", "miRNA"),
            ("single-nucleus assay for transposase-accessible chromatin with high-throughput sequencing (snATAC-seq)", "snATAC-seq"),
        ]
        for phrase, expected in l2_cases:
            self.assertIn(expected, ci.extract_defined_acronyms(f"We profiled {phrase} in blood.\n"), msg=phrase)

    def test_v114_xref_grammar_ranges_units_markup_parity_refs_and_hygiene(self):
        def toks(s: str) -> list:
            return [t for t, occs in an.extract_numbers_with_context(s).items() for _ in occs]

        # H2: plural xrefs do NOT chain `, <num>` after `and`; comma-unit measurements stay intact in both scripts
        self.assertEqual(toks("As summarized in Tables 1–2, 10g was administered."), ["10g"])
        self.assertEqual(toks("As shown in Figs. 1 and 2, 24h post-treatment survival fell."), ["24h"])
        for unit_s, exp_tok in [
            ("Tables 1–2, 5M was observed.", "5M"),
            ("Tables 1–2, 100k total reads.", "100k"),
            ("Tables 1–2, 5s elapsed.", "5s"),
            ("Tables 1–2, 10K temperature.", "10K"),
            ("Tables 1–2, 10B parameters.", "10B"),
            ("Tables 1–2, 50V applied.", "50V"),
            ("Tables 1–2, 10x enrichment.", "10x"),
            ("Tables 1–2, 10X coverage.", "10x"),
            ("Figs. 1a–c, 10g was added.", "10g"),
        ]:
            self.assertIn(exp_tok, toks(unit_s), msg=unit_s)

        self.assertEqual(
            ci.extract_xref_bases("We inspected Figs. 1 and 2, 3 of which showed strong enrichment."),
            {"Fig. 1", "Fig. 2"},
        )
        self.assertEqual(
            ci.extract_xref_bases("As shown in Figs. 1 and 2 of our study, scores rose."),
            {"Fig. 1", "Fig. 2"},
        )
        for s, exp in [
            ("Tables 1–2, 10 folds differed.", {"Table 1", "Table 2"}),
            ("Figs. 1–2, 10 mg/mL was used.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1–2, 50 ng DNA was loaded.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1–2, 37 °C incubation held.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1–2, 4 out of 5 passed.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1–2, 5-year survival rose.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1–2, 12 pathways enriched.", {"Fig. 1", "Fig. 2"}),
            ("Tables 1–2, 10g was administered.", {"Table 1", "Table 2"}),
        ]:
            self.assertEqual(ci.extract_xref_bases(s), exp, msg=s)

        # M3: subpanel lists & cross-figure subpanel ranges in both scripts
        self.assertEqual(toks("See Fig. 1a and 1g for details."), [])
        self.assertEqual(toks("See Fig. 1a, 1g for details."), [])
        self.assertEqual(toks("See Fig. 1g and 2h for details."), [])
        self.assertEqual(toks("See Fig. 1–2g for details."), [])
        self.assertEqual(toks("See Figs. 1a and b, and 2g."), [])
        self.assertEqual(toks("See Figs. 1a, b, and c and 2g."), [])
        self.assertEqual(ci.extract_xref_bases("See Figs. 1a and b, and 2g."), {"Fig. 1", "Fig. 2"})
        self.assertEqual(ci.extract_xref_bases("See Figs. 1a–c–2a–d."), {"Fig. 1", "Fig. 2"})
        self.assertEqual(
            ci.extract_xref_bases("See Supplementary Figs. S1a–c–S3a–d."),
            {"Supplementary Fig. 1", "Supplementary Fig. 2", "Supplementary Fig. 3"},
        )

        # H3: non-ASCII unit, prime, and inline-formatted ranges do NOT flip signs
        for s, exp in [
            ("Resolution spanned 10 Å–20 Å.", ["10", "20"]),
            ("Resolution spanned 10 Å-20 Å.", ["10", "20"]),
            ("Angles spanned 10°–20° and 10°-20°.", ["10", "20", "10", "20"]),
            ("Resistance was 10 Ω–20 Ω.", ["10", "20"]),
            ("Orientation 5′–3′, 5'-3', and 5'–3'.", ["5", "3", "5", "3", "5", "3"]),
            ("Effect (5%)-10% held.", ["5%", "10%"]),
            ("Range **10**–20, *10*–20, and `10`–20.", ["10", "20", "10", "20", "10", "20"]),
            ("Thresholds $10^{-5}$–10^{-3} matched.", ["1e-5", "1e-3"]),
            ("Negative **–0.05** and $–0.05$ stayed negative.", ["-0.05", "-0.05"]),
        ]:
            self.assertEqual(sorted(toks(s)), sorted(exp), msg=s)

        # M4: unspaced kDa, Da, mol, hr, hrs extracted cleanly
        self.assertEqual(
            toks("Mass was 50kDa (50Da), 10mol over 24hr (48hrs)."),
            ["50kDa", "50Da", "10mol", "24hr", "48hrs"],
        )

        # H4: currency + inline math & star-alleles / unspaced multiplication do NOT false-block
        ok_h4 = (
            "## Results\n\n"
            "Sequencing cost was $500 per sample ($P < 0.01$) and $1,200.50 total ($n = 20$).\n\n"
            "Carriers of HLA-B*27, HLA-A*02:01, and CYP2D6*4 ran in O(n*log n) with N*k memory and 2*pq* heterozygosity.\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(ok_h4), [])

        # M5 + L5b: blockquote single-pass parity, tilde fences, and 4-char HRs
        doc_m5 = (
            "## Results\n\n"
            "Normal body sentence here.\n\n"
            "> # Quoted heading inside callout\n"
            "> More quoted text in the same callout.\n\n"
            "> ---\n"
            "> Quoted text after rule.\n\n"
            "~~~python\n"
            "x = 1 + 2 # ignored fence prose (abc)\n"
            "~~~\n\n"
            "----\n"
        )
        d_ci = ci.compute_density(doc_m5)
        d_an = an.prose_metrics(doc_m5, body_only=True)
        self.assertEqual(d_an["words"], d_ci["body_words"])
        self.assertEqual(d_an["sentences"], d_ci["body_sentences"])
        self.assertEqual(d_an["parentheticals"], d_ci["total_parens"])
        self.assertEqual(d_ci["body_words"], 19)
        self.assertEqual(len(ci.check_hygiene(doc_m5, doc_m5)["ai_tell_hits"]), 1)

        # M6: HTML <p> / </p> tags are NOT P-values
        self.assertEqual(ci.PVAL_RE.findall("<p>HTML tag</p>"), [])

        # M7: --refs parser skips years >500 and handles [1]., 1\., 1)
        refs_txt = "1. Smith, J. et al.\n2024. A great paper.\n[2]. Jones, A.\n3\\. Lee, B.\n4) Kim, C.\n"
        c_refs = ci.check_citations("See [1–4].", "See [1–4].", refs_txt)
        self.assertEqual(c_refs["refs_total"], 4)
        self.assertEqual(c_refs["uncited_refs"], [])
        self.assertEqual(c_refs["unresolved_cites"], [])

        # L1: lowercase `(ref. 4)` / `(refs. 4–6)` not split in either script
        s_ref = "See Table S1 (ref. 4) and Data (refs. 5–6). Next."
        self.assertEqual(ci.split_sentences(s_ref), ["See Table S1 (ref. 4) and Data (refs. 5–6).", "Next."])
        self.assertEqual(an.split_sentences(s_ref), ci.split_sentences(s_ref))

        # L3: cross-inflection UK/US mixes caught
        for s in [
            "Primary tumour tissue and metastatic tumors were profiled.\n",
            "The data were modelled before modeling covariates.\n",
            "We analyse cohorts that were analyzed earlier.\n",
        ]:
            self.assertEqual(len(ci.check_hygiene(s, s)["mixed_uk_us_spelling"]), 1, msg=s)

        # L4: no quadratic backtracking on pathological unclosed `[`
        import time
        patho = "[1, " * 12000 + "2]"
        t0 = time.monotonic()
        ci.parse_citations(patho)
        an.extract_numbers_with_context(patho)
        self.assertLess(time.monotonic() - t0, 1.0)

        # L5a/c/d/e: numbered/subpanel supp fig headings, `[ 1 ]` parity, CRLF ref-link defs, `--preflight` ignores `--old`
        self.assertEqual(
            ci.find_missing_supp_targets(
                ci.extract_xref_bases("See Supplementary Figs. 1 and 2."),
                "## 1. Supplementary Figure 1a\nCaption.\n",
            ),
            ["Supplementary Fig. 2"],
        )
        self.assertEqual(ci.parse_citations("Value [ 1 ] held."), [])
        self.assertEqual(toks("Value [ 1 ] held."), ["1"])
        self.assertEqual(ci.parse_citations("See [tool][1].\r\n\r\n[1]: https://example.org/tool\r\n"), [])

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            f_old = td / "old.md"
            f_new = td / "new.md"
            f_old.write_text("## Results\n\nSee [1][2] and Fig. 1.\n")
            f_new.write_text("## Results\n\nSee [1].\n")
            r = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--preflight", "--json", "--old", str(f_old), "--new", str(f_new)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0)
            rep = json.loads(r.stdout)
            self.assertEqual(rep["blockers"], [])
            self.assertNotEqual(rep["verdict"], "FAIL")

    def test_v120_blocker_vs_warning_contract_and_field_general_xrefs(self):
        # Advisory NLP/prose heuristics (lost acronym defs, citation order, mixed spelling, AI tells)
        # must NEVER return exit 1 / BLOCKER; they emit WARNINGs for Layer B review.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = td / "old.md"
            new = td / "new.md"
            refs = td / "refs.md"
            supp = td / "supp.md"

            refs.write_text("1. Ref A.\n2. Ref B.\n")
            supp.write_text("## Supplementary Table 1\nData.\n")
            old.write_text(
                "## Results\n\n"
                "We measured area under the curve (AUC)[1] across groups (Supplementary Table 1). "
                "AUC held across all cohorts[2].\n"
            )
            # Drop acronym expansion, flip citation order [2] before [1], add mixed spelling + AI tell
            new.write_text(
                "## Results\n\n"
                "Strikingly, we analysed AUC[2] and analyzed cohorts (Supplementary Table 1). "
                "AUC held everywhere[1].\n"
            )
            r_warn = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(old), "--new", str(new), "--supp", str(supp), "--refs", str(refs)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_warn.returncode, 0, r_warn.stdout + r_warn.stderr)
            rep = json.loads(r_warn.stdout)
            self.assertEqual(rep["verdict"], "PASS_WITH_WARNINGS")
            self.assertEqual(rep["blockers"], [])
            w_text = " ".join(rep["warnings"])
            self.assertIn("Acronyms defined in baseline", w_text)
            self.assertIn("Out-of-order", w_text)
            self.assertIn("Mixed UK/US", w_text)
            self.assertIn("AI tells", w_text)
            # Isolated mixed spelling on a lean draft should keep Pass 2 in SURGICAL mode
            self.assertTrue(rep["preflight_recommendations"]["pass2_sciwrite"].startswith("SURGICAL"))

            # Mechanical regressions (dropped ref, missing supp target, unresolved cite, structural delimiter) -> BLOCKER
            new_bad = td / "bad.md"
            new_bad.write_text(
                "## Results\n\n"
                "We saw (broken paren[1][99] (Supplementary Table 2).\n"
            )
            r_bad = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(old), "--new", str(new_bad), "--supp", str(supp), "--refs", str(refs)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_bad.returncode, 1)
            rep_bad = json.loads(r_bad.stdout)
            self.assertEqual(rep_bad["verdict"], "FAIL")
            b_text = " ".join(rep_bad["blockers"])
            self.assertIn("Dropped citations", b_text)
            self.assertIn("Unresolved citation", b_text)
            self.assertIn("Dropped Figure/Supplementary", b_text)
            self.assertIn("missing from --supp", b_text)
            self.assertIn("Unbalanced", b_text)

        # Field-general plural xref continuation rejects quantifiers while preserving citations, active/UK verbs, and headings
        for s, exp in [
            ("See Figs. 1–3 and 20 galaxies were observed.", {"Fig. 1", "Fig. 2", "Fig. 3"}),
            ("See Tables 1–2, 15 catalysts were synthesized.", {"Table 1", "Table 2"}),
            ("See Figs. 1 and 2, 12 countries participated.", {"Fig. 1", "Fig. 2"}),
            ("As shown in Figs. 1–3, 20g of protein was purified.", {"Fig. 1", "Fig. 2", "Fig. 3"}),
            ("## Supplementary Tables 1 and 2\n\nWe profiled all cohorts.\n", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("## Supplementary Tables 1 and 2 Overview\n\nData.\n", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("See Figs. 1 and 2[5].", {"Fig. 1", "Fig. 2"}),
            ("Supplementary Tables 1 and 2 summarise and tabulate all cohorts.", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("Supplementary Tables 1 and 2\ntabulate all cohorts.", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("Figs. 1a and 2g validate the model.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1a and 2g of our study held.", {"Fig. 1", "Fig. 2"}),
            ('See "Figs. 1 and 2" — details follow.', {"Fig. 1", "Fig. 2"}),
        ]:
            self.assertEqual(ci.extract_xref_bases(s), exp, msg=s)
        # Cross-script panel masking parity on active verbs and `of our`
        for panel_s in ("Figs. 1a and 2g validate the model.", "Figs. 1a and 2g of our study held."):
            self.assertEqual(set(an.extract_numbers_with_context(panel_s).keys()), set(), msg=panel_s)

        # Multi-line $$ display math with - / | / > lines balances cleanly; unclosed $$ still caught
        multiline_math = (
            "## Results\n\n"
            "$$\nL(\\theta) = \\sum_i x_i\n- \\lambda \\|\\theta\\|^2\n|x - y| < \\epsilon\n> 0\n$$\n\n"
            "Mean was 12.4$\\pm$0.3 ($P < 0.01$), $<$0.05 ($n = 20$), $\\sim$5-fold ($P < 0.01$), "
            "costing $500/genome ($n = 20$) and $50M/yr ($P < 0.01$).\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(multiline_math), [])
        self.assertEqual(len(ci.find_unbalanced_markup("Broken display math $$x + y here.\n")), 1)
        self.assertEqual(ci.extract_defined_acronyms("Results in our cohort (IOC) held.\n"), {})

        # body_only=False fenced-div parity and direct split_sentences parity
        fdiv = ':::figure {#fig1 src="f1.png"}\nBroken *caption.\n:::\n'
        self.assertEqual(ci.find_unbalanced_markup(fdiv), [{"line": 2, "issue": "odd_italic_markers (1)"}])
        self.assertEqual(an.split_sentences("Finding held.[1] Next sentence."), ci.split_sentences("Finding held.[1] Next sentence."))

        # >60w warning includes exact line numbers and word counts
        with tempfile.TemporaryDirectory() as td:
            long_f = Path(td) / "long.md"
            long_f.write_text("## Results\n\n" + " ".join(["word"] * 65) + ".\n")
            r_long = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--preflight", "--show-all", "--new", str(long_f)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_long.returncode, 0)
            self.assertIn("Body sentences >60 words (1; max 65w): L3(65w)", r_long.stdout)

    def test_v121_et_al_proper_terms_word_count_and_bold_code_spans(self):
        # 1. `et al.` before hyphenated/CamelCase assay terms (`Hi-C`, `PhageScope`), italic species (`*E. coli*`),
        #    plus `spp.` and `s.e.` must NOT split mid-sentence, while genuine new sentences still split.
        for one_sent in [
            "Zero switches appeared in Bignaud et al.[20] Hi-C (0/47) or isolates.",
            "Comparison used Gaborieau et al.[1] *E. coli* isolates and Smith et al. PhageScope bins.",
            "Multiple *Vibrio* spp. (n = 12) showed 0.398 ± 0.134 s.e. (Fig. 2) across cohorts.",
        ]:
            self.assertEqual(len(ci.split_sentences(one_sent)), 1, msg=one_sent)
            self.assertEqual(an.split_sentences(one_sent), ci.split_sentences(one_sent), msg=one_sent)
        two_sent = "This matched Smith et al.[20] Next, we tested Cohort B."
        self.assertEqual(len(ci.split_sentences(two_sent)), 2)
        self.assertEqual(an.split_sentences(two_sent), ci.split_sentences(two_sent))

        # 2. Word counting does not inflate on HTML tags (<sub>), decimals, slashes, en-dash ranges, or operators,
        #    still splits unspaced em-dashes, and preserves exact parity between check_integrity and audit_numbers.
        stat_doc = (
            "## Results\n\n"
            "Isolates (*n* = 1,923) suppressed shifts 10.9-fold "
            "(RR = 0.092, *P*<sub>hf</sub> = 8.76 × 10⁻⁸, CI 0.017–0.740, 0/47)—confirming a<b and c>d.\n"
        )
        d_ci = ci.compute_density(stat_doc)
        d_an = an.prose_metrics(stat_doc, body_only=True)
        self.assertEqual(d_ci["body_sentences"], 1)
        self.assertEqual(d_ci["body_words"], 18)
        self.assertEqual(d_an["words"], d_ci["body_words"])
        self.assertEqual(d_an["sentences"], d_ci["body_sentences"])

        # 3. Bold/italic wrapping inline code, links, math, or currency must not trip `odd_bold_markers`
        bold_doc = (
            "## Results\n\n"
            "Auditing revealed that **967 came from `AVrC`** alongside **see [Table 1](https://example.org)**, "
            "**effect $P < 0.01$**, and **$500** versus $600.\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(bold_doc), [])

    def test_v122_structural_parens_fold_units_and_supp_collision_snippets(self):
        # 1. Pure acronym/symbol definitions and pure Fig/Table/Note pointers do NOT trigger dense paren bloat,
        #    while statistical/content parens DO, with exact cross-script parity.
        intro_doc = (
            "## Introduction\n\n"
            "Barriers include ribosome-binding-site (RBS), transfer RNA (tRNA), restriction–modification (RM), "
            "single-pass transmembrane (1-TM), log-likelihood gain (`dLL`), and monoderm–diderm "
            "(Gram-positive versus Gram-negative) lysis (Extended Data Fig. 1, Supplementary Table 1).\n\n"
            "Dense stats (*n* = 30) rose (15.9%) across clades (0/47) with enrichment (4.6×; Fig. 1b).\n"
        )
        d_ci = ci.compute_density(intro_doc)
        d_an = an.prose_metrics(intro_doc, body_only=True)
        self.assertEqual(d_ci["total_parens"], 11)
        self.assertEqual(d_ci["content_parens"], 5)  # 1 in S1 + 4 in S2
        self.assertEqual(d_an["parentheticals"], d_ci["total_parens"])
        self.assertEqual(d_an["content_parentheticals"], d_ci["content_parens"])
        self.assertEqual(len(d_ci["dense_trigger_sentences"]), 1)
        self.assertEqual(d_ci["dense_trigger_sentences"][0]["parens"], 4)

        # 2. Hyphenated `-fold`, distributed `11.9- and 10.1-fold`, and ranged `6.4–6.5-fold` normalize to `x` unit,
        #    while spaced `10 fold-dark` remains scalar `10`.
        fold_s = "Shifts fell 11.9- and 10.1-fold (6.4–6.5-fold, 10³-fold) across 10 fold-dark rods."
        self.assertEqual(
            set(an.extract_numbers_with_context(fold_s).keys()),
            {"11.9x", "10.1x", "6.4x", "6.5x", "1e3x", "10"},
        )
        self.assertEqual(an.relaxed_key("11.9-fold"), an.relaxed_key("11.9×"))
        self.assertEqual(an.relaxed_key("6.5-fold"), an.relaxed_key("6.5×"))

        # 3. `--show-all` surfaces Supplement context snippets for preexisting `in supp, supp +0`
        #    decimal drops (both partial and exact) so cross-section collisions are caught in Layer A.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old_f = td / "old.md"
            new_f = td / "new.md"
            supp_f = td / "supp.md"
            old_f.write_text(
                "## Results\n\n"
                "Code 15 was null (*P* = 0.982). Chimallin interaction was null (*P* = 0.982; alt *P* = 0.298).\n"
            )
            new_f.write_text(
                "## Results\n\n"
                "Code 15 was null (*P* = 0.982). Chimallin interaction was null.\n"
            )
            supp_f.write_text(
                "## Supplementary Note 1\n\n"
                "Code 15 collapsed (*P* = 0.982). Four-bp purging was null (*P* = 0.298).\n"
            )
            r = subprocess.run(
                [
                    sys.executable, str(AUDIT_SCRIPT), "--show-all",
                    "--old", str(old_f), "--new", str(new_f),
                    "--old-supp", str(supp_f), "--supp", str(supp_f),
                ],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0)
            self.assertIn("= 0.298", r.stdout)
            self.assertIn("Four-bp purging was null", r.stdout)
            self.assertIn("~ 0.982", r.stdout)
            self.assertIn("supp: ...Code 15 collapsed", r.stdout)

    def test_v123_structural_paren_strictness_linear_time_and_json_delta(self):
        import time

        # 1. Pure xrefs (including `and` joins, multi-panel lists, and bare Methods) stay structural,
        #    while mixed xref+stat parens, plain Title-Case words, and multi-word backtick strings stay content.
        for structural in [
            "Fig. 1a",
            "Fig. 2c,d; Supplementary Tables 10, 17; Supplementary Note 2",
            "Fig. 2c and Supplementary Table 4",
            "Fig. 4c, Supplementary Table 12, and Supplementary Note 8",
            "Extended Data Fig. 6a–d; Supplementary Note 9",
            "Online Methods",
            "Methods",
            "RBS",
            "caQTLs",
            "1-TM",
            "B0",
            "`dLL`",
        ]:
            self.assertTrue(ci.is_structural_paren(structural), msg=structural)
            self.assertTrue(an.is_structural_paren(structural), msg=structural)

        for content in [
            "Fig. 1a, 450 samples across 12 cohorts",
            "Table 1, B0 0.760 vs ChromBPNet 0.664",
            "Extended Data Fig. 1a, 19,128 rows, 137 positives",
            "Supplementary Table 21, 96.5 pct concordance, 799 clean peaks",
            "European",
            "Unmatched",
            "Borzoi-4",
            "`500 samples`",
        ]:
            self.assertFalse(ci.is_structural_paren(content), msg=content)
            self.assertFalse(an.is_structural_paren(content), msg=content)

        # 2. Linear-time guard: repeated `, Fig. N` ending in a non-xref stat must NOT backtrack exponentially.
        for adv in [
            ", ".join(f"Fig. {i}" for i in range(1, 51)) + "; P = 0.05",
            "Fig. 1" + ", a" * 50 + "; P = 0.05",
        ]:
            t0 = time.perf_counter()
            self.assertFalse(ci.is_structural_paren(adv))
            self.assertFalse(an.is_structural_paren(adv))
            self.assertLess(time.perf_counter() - t0, 0.2, msg=adv[:40])

        # 3. `audit_numbers.py --json` includes `content_parentheticals` and `body_content_parentheticals` in `delta`.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old_f = td / "old.md"
            new_f = td / "new.md"
            old_f.write_text("## Results\n\nRate rose (RBS) across cohorts (15.9%; Fig. 1a).\n")
            new_f.write_text("## Results\n\nRate rose (RBS) across cohorts (Fig. 1a).\n")
            r = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--json", "--old", str(old_f), "--new", str(new_f)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            delta = json.loads(r.stdout)["delta"]
            self.assertEqual(delta["content_parentheticals"], -1)
            self.assertEqual(delta["body_content_parentheticals"], -1)
            self.assertEqual(delta["body_parentheticals"], 0)

    def test_v130_numeric_density_and_focus_mode_advisory(self):
        # 1. Lean prose (~1-2 nums/sent) produces zero crowded sections and no focus_mode_advisory
        lean = (
            "## Results\n\n"
            "### Core assay\n\n"
            "Treatment raised survival across cohorts (Fig. 1a).\n"
            "Median response improved from 41% to 68% (*P* = 0.002).\n"
            "Independent validation reproduced the same direction across sites.\n"
            "Controls stayed flat across batches (Supplementary Note 1).\n"
            "Sensitivity checks left conclusions unchanged.\n"
        )
        hyg_lean = ci.check_hygiene(lean, lean)
        recs_lean = ci.preflight_recommendations(hyg_lean, has_supp=True)
        self.assertLessEqual(hyg_lean["density"]["numbers_per_sentence"], 2.0)
        self.assertEqual(hyg_lean["density"]["crowded_sections"], [])
        self.assertIsNone(recs_lean["focus_mode_advisory"])

        # 2. Short sentences (<60w, <=2 parens/sent, <=2 P-vals/sent) packed with >4.5 nums/sent
        #    keep standard Pass 1 as SKIP yet surface crowded_sections + focus_mode_advisory
        crowded = (
            "## Results\n\n"
            "### Dense multi-analysis section\n\n"
            "Across 12 cohorts (5,426 rows), transfer reached 35.5% versus 24.8% (+10.6 pp, *P* = 0.0015).\n"
            "Subgroups gave 17.4%, 19.2%, 21.5%, and 24.7% across 4, 8, and 12 bins (Fig. 2a).\n"
            "Controls shifted 34.4% to 20.1% with 15.5 pp, 10.0 pp, and 6.4 pp gains (*P* = 0.0085).\n"
            "Holdout splits scored 29.5% vs 29.8% across 5,000 draws and 14 folds (2.5 × 10⁻⁴).\n"
            "Pairs hit 68.9%, 64.2%, 61.6%, and 111 of 123 signs across 19 sources (Supplementary Table 2).\n"
        )
        hyg_crowd = ci.check_hygiene(crowded, crowded)
        recs_crowd = ci.preflight_recommendations(hyg_crowd, has_supp=True)
        self.assertTrue(recs_crowd["pass1_scidedense"].startswith("SKIP"))
        self.assertGreater(hyg_crowd["density"]["numbers_per_sentence"], 4.5)
        self.assertEqual(len(hyg_crowd["density"]["crowded_sections"]), 1)
        self.assertEqual(hyg_crowd["density"]["crowded_sections"][0]["heading"], "Dense multi-analysis section")
        self.assertIsNotNone(recs_crowd["focus_mode_advisory"])
        self.assertIn("focus mode", recs_crowd["focus_mode_advisory"])

    def test_v132_inline_num_counting_table_heading_supp_advisory_and_promotion(self):
        # 1. Bare powers of 10, braced scientific notation, symbol superscripts (R^2), and inline code
        self.assertEqual(ci._count_inline_numbers("Significance reached *P* < 10^{-5} and 2 × 10^{-6}."), 2)
        self.assertEqual(ci._count_inline_numbers(r"Decay scaled at 2 \times 10^{-5} with 10^-4 and 10⁻³."), 3)
        self.assertEqual(ci._count_inline_numbers("Fit yielded R^2 = 0.85 across 1.2e-5 sites (`chr7:100-200`)."), 2)

        # 2. Inline `### Table 1 | ...` headings must not hijack section attribution in crowded_sections,
        #    `## Summary` / `## 1. Abstract` are excluded from crowded_sections,
        #    and `has_supp=False` must surface companion SUPPLEMENTARY.md guidance in focus_mode_advisory.
        with_table_heading = (
            "## Summary\n\n"
            "Across 12 cohorts (5,426 rows), transfer reached 35.5% versus 24.8% (+10.6 pp, *P* = 0.0015).\n"
            "Subgroups gave 17.4%, 19.2%, 21.5%, and 24.7% across 4, 8, and 12 bins.\n"
            "Controls shifted 34.4% to 20.1% with 15.5 pp, 10.0 pp, and 6.4 pp gains (*P* = 0.0085).\n"
            "Holdout splits scored 29.5% vs 29.8% across 5,000 draws and 14 folds (2.5 × 10^{-4}).\n"
            "Pairs hit 68.9%, 64.2%, 61.6%, and 111 of 123 signs across 19 sources.\n\n"
            "## Results\n\n"
            "### Cohort overview\n\n"
            "### Table 1 | Summary of cohorts\n\n"
            "| Cohort | N |\n|---|---|\n| A | 10 |\n\n"
            "Across 12 cohorts (5,426 rows), transfer reached 35.5% versus 24.8% (+10.6 pp, *P* = 0.0015).\n"
            "Subgroups gave 17.4%, 19.2%, 21.5%, and 24.7% across 4, 8, and 12 bins (Fig. 2a).\n"
            "Controls shifted 34.4% to 20.1% with 15.5 pp, 10.0 pp, and 6.4 pp gains (*P* = 0.0085).\n"
            "Holdout splits scored 29.5% vs 29.8% across 5,000 draws and 14 folds (2.5 × 10^{-4}).\n"
            "Pairs hit 68.9%, 64.2%, 61.6%, and 111 of 123 signs across 19 sources.\n"
        )
        hyg = ci.check_hygiene(with_table_heading, with_table_heading)
        self.assertEqual(len(hyg["density"]["crowded_sections"]), 1)
        self.assertEqual(hyg["density"]["crowded_sections"][0]["heading"], "Cohort overview")
        recs_nosupp = ci.preflight_recommendations(hyg, has_supp=False)
        self.assertIn("SUPPLEMENTARY.md", recs_nosupp["focus_mode_advisory"])

        # 3. Supplement-promoted numbers in `added_or_mutated` are tagged `in_supp=True` / `[in supp]`,
        #    while unverified additions stay `in_supp=False` and `--strict-no-add` still fails.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old_f = td / "old.md"
            new_f = td / "new.md"
            supp_f = td / "supp.md"
            old_f.write_text("## Results\n\nPrimary assay reached 42.1% (*P* = 0.003).\n")
            supp_f.write_text("## Supplementary Note 1\n\nExternal validation reached 77.4% and 68.42% (*P* = 0.0002).\n")
            new_f.write_text(
                "## Results\n\nPrimary assay reached 42.1% (*P* = 0.003); "
                "external validation reached 77.4% and 68.4% alongside a typo 99.9%.\n"
            )
            r_json = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--json", "--old", str(old_f), "--new", str(new_f), "--supp", str(supp_f)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_json.returncode, 0, r_json.stderr)
            added = {item["token"]: item for item in json.loads(r_json.stdout)["conservation"]["added_or_mutated"]}
            self.assertTrue(added["77.4%"]["in_supp"])
            self.assertTrue(added["77.4%"].get("supp_contexts"))
            self.assertTrue(added["68.4%"]["in_supp"])
            self.assertEqual(added["68.4%"]["supp_higher_match"], "68.42%")
            self.assertFalse(added["99.9%"]["in_supp"])

            r_txt = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--old", str(old_f), "--new", str(new_f), "--supp", str(supp_f)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_txt.returncode, 0)
            self.assertIn("77.4%", r_txt.stdout)
            self.assertIn("[in supp]", r_txt.stdout)
            self.assertIn("[in supp (higher: 68.42%)]", r_txt.stdout)
            self.assertNotIn("99.9%         [in supp", r_txt.stdout)

            r_strict = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(old_f), "--new", str(new_f)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_strict.returncode, 1)

            # 4. Cut-and-promote from `--old-supp` (removed from new `--supp`) is tagged `[from old supp]`
            new_supp_f = td / "new_supp.md"
            new_supp_f.write_text("## Supplementary Note 1\n\nSummary pointer only.\n")
            r_cut = subprocess.run(
                [
                    sys.executable, str(AUDIT_SCRIPT), "--json",
                    "--old", str(old_f), "--new", str(new_f),
                    "--old-supp", str(supp_f), "--supp", str(new_supp_f),
                ],
                text=True, capture_output=True,
            )
            self.assertEqual(r_cut.returncode, 0, r_cut.stderr)
            cut_added = {item["token"]: item for item in json.loads(r_cut.stdout)["conservation"]["added_or_mutated"]}
            self.assertTrue(cut_added["77.4%"]["in_supp"])
            self.assertTrue(cut_added["77.4%"]["from_old_supp"])
            self.assertTrue(cut_added["68.4%"]["in_supp"])
            self.assertTrue(cut_added["68.4%"]["from_old_supp"])
            self.assertEqual(cut_added["68.4%"]["supp_higher_match"], "68.42%")
            self.assertFalse(cut_added["99.9%"]["in_supp"])

            r_cut_txt = subprocess.run(
                [
                    sys.executable, str(AUDIT_SCRIPT),
                    "--old", str(old_f), "--new", str(new_f),
                    "--old-supp", str(supp_f), "--supp", str(new_supp_f),
                ],
                text=True, capture_output=True,
            )
            self.assertEqual(r_cut_txt.returncode, 0)
            self.assertIn("[from old supp]", r_cut_txt.stdout)
            self.assertIn("[from old supp (higher: 68.42%)]", r_cut_txt.stdout)

    def test_v140_backmatter_range_units_intervals_display_order_and_supp_tables(self):
        # 1. Nature/Science/Cell back-matter headings excluded with exact cross-script parity
        bm_doc = (
            "## Results\n\n"
            "Primary cohort rose 12.5% (*P* = 0.01).\n\n"
            "## Additional information\n\n"
            "Responsible research statement spanning over sixty words should never leak into body prose.\n\n"
            "## Peer review information\n\nPeer review note.\n\n"
            "## Publisher's note\n\nSpringer Nature remains neutral.\n\n"
            "## Inclusion and ethics\n\nEthics details.\n\n"
            "## Conflicts of interest\n\nNone.\n\n"
            "## Data, materials, and software availability\n\nZenodo DOI.\n\n"
            "## Tables\n\nTable footnotes.\n"
        )
        d_ci = ci.compute_density(bm_doc)
        d_an = an.prose_metrics(bm_doc, body_only=True)
        self.assertEqual(d_ci["body_sentences"], 1)
        self.assertEqual(d_ci["body_words"], d_an["words"])
        self.assertEqual(d_ci["body_sentences"], d_an["sentences"])

        # 2. Bracketed numeric intervals preserved during split_sentences; semver & ordinals excluded from inline count
        interval_s = "Range was [0, 1] and CI [12, 18] in [2020–2024] [1,2]. Median 45 [32, 58] held across *S.* Typhimurium."
        self.assertEqual(ci.split_sentences(interval_s), an.split_sentences(interval_s))
        s0, s1 = ci.split_sentences(interval_s)
        self.assertIn("[0, 1]", s0)
        self.assertIn("[12, 18]", s0)
        self.assertIn("[2020–2024]", s0)
        self.assertNotIn("[1,2]", s0)
        self.assertIn("[32, 58]", s1)
        self.assertEqual(ci._count_inline_numbers(s0), 6)
        self.assertEqual(ci._count_inline_numbers(s1), 3)
        self.assertEqual(
            ci._count_inline_numbers("Tool 3.0.0 and v1.2.5 at the 95th and 1,000th percentile (1st, 2nd, 3rd; CI [12, 18], [0,100])."),
            4,
        )

        # 3. Range-left unit propagation (`-fold`, `%`, `×`, attached SI units) without corrupting sci-not/grids/identifiers
        self.assertEqual(
            set(an.extract_numbers_with_context("0.34–0.49-fold, 13.6–37.5%, −10.0–−2.5%, 10–20×, 200-350kb, 10–20µm").keys()),
            {"0.34x", "0.49x", "13.6%", "37.5%", "-10.0%", "-2.5%", "10x", "20x", "200kb", "350kb", "10µm", "20µm"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context("P = 1–2×10⁻⁵, 3×3 grid, 10–20×30, E1-600M, SARS-CoV-2-10%").keys()),
            {"1", "2e-5", "3", "10", "20", "30", "600M", "2", "10%"},
        )
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            p1, p2 = td / "p1.md", td / "p2.md"
            p1.write_text("## Results\n\nEnriched from 53.7% to 87.8% (3.4-fold to 8.6-fold).\n")
            p2.write_text("## Results\n\nEnriched across 53.7–87.8% (3.4–8.6-fold).\n")
            r_fmt = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(p1), "--new", str(p2)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_fmt.returncode, 0, r_fmt.stdout + r_fmt.stderr)

        # 4. Display-item first-appearance ordering warning & --old-supp markup/table BLOCKERs
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            od, nd = td / "old.md", td / "new.md"
            osupp, nsupp = td / "old_supp.md", td / "new_supp.md"
            od.write_text("## Results\n\nFirst (Fig. 1a; Supplementary Note 1). Second (Fig. 2a; Supplementary Note 2).\n")
            nd.write_text("## Results\n\nFirst (Fig. 2a; Supplementary Note 2). Second (Fig. 1a; Supplementary Note 1).\n")
            osupp.write_text("## Supplementary Note 1\n\nClean.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n## Supplementary Note 2\n\nClean.\n")
            nsupp.write_text("## Supplementary Note 1\n\nBroken (paren.\n\n| A | B |\n|---|---|\n| 1 | 2 | 3 |\n\n## Supplementary Note 2\n\nClean.\n")
            r_int = subprocess.run(
                [
                    sys.executable, str(INTEG_SCRIPT), "--json",
                    "--old", str(od), "--new", str(nd),
                    "--old-supp", str(osupp), "--supp", str(nsupp),
                ],
                text=True, capture_output=True,
            )
            self.assertEqual(r_int.returncode, 1)
            rep = json.loads(r_int.stdout)
            self.assertTrue(any("Out-of-order display-item" in w for w in rep["warnings"]))
            self.assertTrue(any("unbalanced" in b.lower() and "--supp" in b for b in rep["blockers"]))
            self.assertTrue(any("malformed Markdown table" in b for b in rep["blockers"]))

        # 5. Hyphenated proper-noun UK/US exemption (`Anti-Defense`) & same-sentence self-referencing acronym window
        self.assertEqual(ci.check_hygiene("Anti-Defense islands and host defence.\n", "Anti-Defense islands and host defence.\n")["mixed_uk_us_spelling"], [])
        self_ref = "## Methods\n\nSubscripts hf, CR1, HC3, 2way, boot and MC denote host-family cluster-robust (CR1) tests.\n"
        self.assertEqual(ci.check_acronyms(self_ref, self_ref)["used_before_defined"], [])

    def test_v150_audit_blockers_majors_and_minors(self):
        # A-B1: En-dash inside braced LaTeX exponents (`10^{–5}`) parses identically to `10^-5`
        self.assertEqual(set(an.extract_numbers_with_context(r"P = 2 \times 10^{–5} and P < 10^{–85}").keys()), {"2e-5", "1e-85"})

        # A-B4 & B-B5: `--strict-no-add` catches `NOT in supp` partial drops even with `--supp`;
        # `--strict-conservation` exits 1 on unaccounted; `--show-all` prints `supp:` context on `added_or_mutated`
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old_f, new_f, supp_f = td / "old.md", td / "new.md", td / "supp.md"
            old_f.write_text("Cohort A had 19 clades and 103 sites.\n\nCohort B had 19 clades and 103 sites.\n")
            new_f.write_text("Cohort A had 19 clades and 103 sites.\n")
            supp_f.write_text("## Supplementary Note 1\n\nUnrelated text with 42 samples and 77.4% rate.\n")
            r_strict = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(old_f), "--new", str(new_f), "--supp", str(supp_f)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_strict.returncode, 1)

            new_drop = td / "new_drop.md"
            new_drop.write_text("Cohort A had 19 clades; promoted 77.4% rate.\n")
            r_cons = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--show-all", "--strict-conservation", "--old", str(old_f), "--new", str(new_drop), "--supp", str(supp_f)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_cons.returncode, 1)
            self.assertIn("Unrelated text with 42 samples and 77.4% rate", r_cons.stdout)

        # B-B1: Embedded Figure Legends must NOT mask dropped Main-Text Fig/Supp citations
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            od, nd, sf = td / "old.md", td / "new.md", td / "supp.md"
            legend = "\n\n## Main Figure Legends\n\n**Fig. 1 | Overview.** Shows Fig. 1 and Supplementary Table 1.\n"
            od.write_text("## Results\n\nPrimary finding (Fig. 1a; Supplementary Table 1)." + legend)
            nd.write_text("## Results\n\nPrimary finding." + legend)
            sf.write_text("## Supplementary Table 1\n\nData.\n")
            r = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(od), "--new", str(nd), "--old-supp", str(sf), "--supp", str(sf)],
                text=True, capture_output=True,
            )
            self.assertEqual(r.returncode, 1)
            rep = json.loads(r.stdout)
            self.assertEqual(rep["cross_references"]["dropped_figure_or_supp_refs"], ["Fig. 1", "Supplementary Table 1"])

        # B-B2 & A-B2: Deleted Supplement heading triggers BLOCKER vs --old-supp; pre-existing supp defect stays in preexisting (not PASS)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            d_f, osf, nsf_del, nsf_pre = td / "d.md", td / "os.md", td / "ns_del.md", td / "ns_pre.md"
            d_f.write_text("## Results\n\nSee Supplementary Note 1 and Supplementary Note 2.\n")
            osf.write_text("## Supplementary Note 1\n\nBroken (paren.\n\n## Supplementary Note 2\n\nValid.\n")
            nsf_del.write_text("## Supplementary Note 1\n\nBroken (paren.\n")
            nsf_pre.write_text("## Supplementary Note 1\n\nBroken (paren.\n\n## Supplementary Note 2\n\nValid.\n")
            r_del = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(d_f), "--new", str(d_f), "--old-supp", str(osf), "--supp", str(nsf_del)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_del.returncode, 1)
            self.assertIn("Supplementary Note 2", " ".join(json.loads(r_del.stdout)["blockers"]))

            r_pre = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(d_f), "--new", str(d_f), "--old-supp", str(osf), "--supp", str(nsf_pre)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_pre.returncode, 0)
            rep_pre = json.loads(r_pre.stdout)
            self.assertEqual(rep_pre["verdict"], "PASS_WITH_WARNINGS")
            self.assertTrue(rep_pre["preexisting"])

            # Brand-new Supplement audited with `--old-supp /dev/null` catches new broken table/markup as BLOCKER
            new_bad_supp = td / "brand_new.md"
            new_bad_supp.write_text("## Supplementary Note 1\n\n| A | B |\n|---|---|\n| 1 | 2\n| 3 | 4 | 5 |\n")
            r_new = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(d_f), "--new", str(d_f), "--old-supp", "/dev/null", "--supp", str(new_bad_supp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_new.returncode, 1)
            rep_new = json.loads(r_new.stdout)
            self.assertEqual(len(rep_new["supp_integrity"]["new_malformed_tables"]), 2)

        # A-B3: GFM table checker ignores `$$` math norms and `\\|`, catches missing trailing `|` and table-cell unbalanced markup
        ok_tbl = "$$\n|a| + |b|\n|c|\n$$\n\n| A | B |\n|---|---|\n| foo\\\\| `100–150 kb`* |\n| ✓* | bar |\n"
        self.assertEqual(ci._find_malformed_md_tables_with_fp(ok_tbl), [])
        self.assertEqual(ci.check_supp_integrity("", ok_tbl)["markup_unbalanced"], [])
        bad_cell = "| A | B |\n|---|---|\n| **unclosed bold | (unclosed paren |\n"
        self.assertEqual(len(ci.check_supp_integrity("", bad_cell)["markup_unbalanced"]), 2)

        # A-M1: Range-unit hardening (hyphenated IDs, sci-not ranges, signed ASCII, 3.4-fold-8.6-fold, age ranges, algebra)
        self.assertEqual(set(an.extract_numbers_with_context("SARS-CoV-2–10%, IL-6–10%, code-15–20-fold").keys()), {"2", "10%", "6", "15", "20x"})
        self.assertEqual(
            set(an.extract_numbers_with_context("1.5e5–3.0%, 10⁻⁵–10⁻³%, 10³–10⁴-fold, 1.5e-3–2.5e-3mM").keys()),
            {"1.5e5%", "3.0%", "1e-5%", "1e-3%", "1e3x", "1e4x", "1.5e-3mM", "2.5e-3mM"},
        )
        self.assertEqual(set(an.extract_numbers_with_context("(-10.0--2.5%) and (-10.0-2.5%) and 3.4-fold-8.6-fold").keys()), {"-10.0%", "-2.5%", "2.5%", "3.4x", "8.6x"})
        self.assertEqual(set(an.extract_numbers_with_context("in their 20–30s; f(x) = 1-2x + 3; y = 10-3m").keys()), {"1", "2x", "3", "10", "3m"})
        self.assertEqual(
            set(an.extract_numbers_with_context("f(x) = 1-2x + 3").keys()),
            set(an.extract_numbers_with_context("f(x) = 1 - 2x + 3").keys()),
        )

        # A-M2: Interval/citation parity (`[1–100]`, `[12-05-24]`, `[10–5]`, PI/CrI, Median 45 ms) & ref-link no phantom sentence
        int_s = "Lay in [1–100], [12-05-24], [10–5], 95% PI [12, 18], 95% CrI [4, 9], Median 45 ms [32, 58], Median **45** [32, 58]."
        self.assertEqual(ci.parse_citations(int_s), [])
        for tok in ("1", "100", "12", "18", "4", "9", "45", "32", "58"):
            self.assertIn(tok, an.extract_numbers_with_context(int_s))
        ref_def_doc = "## Results\n\nSee [paper][9] for 12% gain.\n\n[9]: https://example.org/paper\n"
        self.assertEqual(ci.compute_density(ref_def_doc)["body_sentences"], 1)
        self.assertEqual(an.prose_metrics(ref_def_doc, body_only=True)["sentences"], 1)

        # A-M3: Leading-dot decimals & HTML `<sub>`/`<sup>` in `_count_inline_numbers`
        self.assertEqual(ci._count_inline_numbers("p < .05 and r = -.12"), 2)
        self.assertEqual(ci._count_inline_numbers("10<sup>−5</sup> and 2 × 10<sup>-6</sup> and *R*<sup>2</sup> = 0.85"), 3)
        self.assertEqual(ci._count_inline_numbers("Half-life *t*<sub>1/2</sub> = 0.183 (*P*<sub>2way</sub> < 10^–5, 1ST trial)."), 2)

        # A-M4 & A-m2: Blockquoted legends, H4 display headings, `Tables S1, 2, and 3`, Intro overview range, `_XCOMMA_FOLLOW` `for`
        tricky_ooo = (
            "## Introduction\n\nOverview across Figs. 1–3 and Tables S1, 2, and 3.\n\n"
            "> **Figure 2.** Blockquoted legend.\n\n"
            "#### Table 2 | Inline H4 heading\n\n"
            "| Fig. 2 | Details |\n|---|---|\n| x | y |\n\n"
            "## Results\n\nFirst Fig. 1a, then Fig. 3a, finally Fig. 2a (Supplementary Tables 1, 2 for details).\n"
        )
        self.assertIn("Fig.", ci.find_out_of_order_xrefs(tricky_ooo))
        bases_s = ci.extract_xref_bases("See Tables S1, 2, and 3 and Supplementary Tables 1, 2 for details.")
        self.assertEqual(bases_s, {"Supplementary Table 1", "Supplementary Table 2", "Supplementary Table 3"})

        # A-M5: `### Correspondence between ...` stays body prose; `Data and materials availability` & `Declaration of competing interest` excluded
        h_doc = (
            "## Results\n\n### Correspondence between codon usage and host envelope\n\nReal result held (10%).\n\n"
            "## Data and materials availability\n\nDeposited.\n\n"
            "## Declaration of competing interest\n\nNone.\n\n"
            "## Materials and correspondence\n\nContact author.\n"
        )
        self.assertEqual(ci.compute_density(h_doc)["body_sentences"], 1)
        self.assertEqual(an.prose_metrics(h_doc, body_only=True)["sentences"], 1)

        # A-M6: Multi-file `--supp` isolates YAML frontmatter & reports per-file line numbers
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            s1, s2 = td / "s1.md", td / "s2.md"
            s1.write_text("---\ndate: 2026-12-01\n---\n\nNote 1: 11.1%.\n")
            s2.write_text("---\ndate: 2026-12-02\n---\n\nNote 2: 22.2%.\n\n| A | B |\n|---|---|\n| 1 | 2 | 3 |\n")
            nums_m = an.extract_numbers_from_files([s1.read_text(), s2.read_text()])
            self.assertEqual(set(nums_m.keys()), {"11.1%", "22.2%", "1", "2", "3"})
            chk_m = ci.check_supp_integrity([], [("s1.md", s1.read_text()), ("s2.md", s2.read_text())])
            self.assertEqual(chk_m["malformed_tables"][0]["file"], "s2.md")
            self.assertEqual(chk_m["malformed_tables"][0]["line"], 9)

        # A-m1 & B-m1: Bare URLs, `Gray et al.`, plural `defenceomes`, blockquoted legend acronym, non-list same-sentence UBD, body vs Methods em-dash
        url_doc = "We analysed host defenceomes (https://github.com/lab/phage-defense-atlas) following Gray et al.[1] with grey bars.\n"
        self.assertEqual(ci.check_hygiene(url_doc, url_doc)["mixed_uk_us_spelling"], [])
        mix_def = "Host defenceomes differed from bacterial defenseomes.\n"
        self.assertEqual(len(ci.check_hygiene(mix_def, mix_def)["mixed_uk_us_spelling"]), 1)
        bq_acr = "> **Figure 1.** Overview of AUC.\n\nWe measured area under the curve (AUC) and observed high RBP diversity before defining receptor-binding protein (RBP) classes.\n"
        ubd_names = {x["acronym"] for x in ci.check_acronyms(bq_acr, bq_acr)["used_before_defined"]}
        self.assertNotIn("AUC", ubd_names)
        self.assertIn("RBP", ubd_names)
        meth_em = "## Results\n\nClean body prose.\n\n## Methods\n\nMethod step — details.\n"
        hyg_em = ci.check_hygiene(meth_em, meth_em)
        self.assertEqual(hyg_em["em_dashes_body_new"], 0)
        self.assertEqual(hyg_em["em_dashes_new"], 1)
        self.assertTrue(ci.preflight_recommendations(hyg_em, has_supp=True)["pass3_humanizer"].startswith("SURGICAL_OR_SKIP"))

    def test_v160_audit_blockers_majors_and_minors(self):
        # A-BLOCKER-1: Standalone/trailing significance stars in confirmed table cells pass; unclosed bold/italic still caught
        sig_tbl = (
            "| Metric | P | Sig |\n|---|---|---|\n"
            "| A | 0.0001 *** | *** |\n"
            "| B | `100` *** | ** |\n"
            "| C | (*P* < 0.001, ***) | * |\n"
            "| D | **0.0001** * | *P* < 0.01 *** |\n"
        )
        self.assertEqual(ci.check_supp_integrity("", sig_tbl)["markup_unbalanced"], [])
        bad_sig_tbl = "| A | B |\n|---|---|\n| **unclosed bold * | *unclosed italic ** |\n"
        bad_sig_issues = [x["issue"] for x in ci.check_supp_integrity("", bad_sig_tbl)["markup_unbalanced"]]
        self.assertEqual(len(bad_sig_issues), 4)
        self.assertIn("table_cell:odd_bold_markers (1)", bad_sig_issues)
        self.assertIn("table_cell:odd_italic_markers (1)", bad_sig_issues)

        # A-BLOCKER-2: TOC/overview mention does NOT mask deleted Supplement sections; emptied --supp & brand-new /dev/null caught
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            draft = td / "draft.md"
            osupp = td / "old_supp.md"
            nsupp_del1 = td / "ns_del1.md"
            nsupp_delall = td / "ns_delall.md"
            nsupp_empty = td / "ns_empty.md"
            nsupp_brandnew = td / "ns_brandnew.md"

            draft.write_text("## Results\n\nSee Supplementary Tables 1–2 and Supplementary Note 1.\n")
            overview = (
                "# Supplementary Information\n\n"
                "This document collects Supplementary Tables 1–2 and Supplementary Note 1.\n"
                "- Supplementary Table 2: Overview entry\n\n"
                "| Target | Title |\n|---|---|\n| Supplementary Table 2 | Summary |\n\n"
            )
            osupp.write_text(overview + "## Supplementary Table 1 | First\n\nData.\n\n## Supplementary Table 2 | Second\n\nData.\n\n## Supplementary Note 1 | Notes\n\nText.\n")
            nsupp_del1.write_text(overview + "## Supplementary Table 1 | First\n\nData.\n\n## Supplementary Note 1 | Notes\n\nText.\n")
            nsupp_delall.write_text(overview)
            nsupp_empty.write_text("")
            nsupp_brandnew.write_text("## Supplementary Table 1 | First\n\nData.\n")

            r_ok = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(draft), "--new", str(draft), "--old-supp", str(osupp), "--supp", str(osupp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            self.assertEqual(json.loads(r_ok.stdout)["cross_references"]["missing_supp_targets"], [])

            r_del1 = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(draft), "--new", str(draft), "--old-supp", str(osupp), "--supp", str(nsupp_del1)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_del1.returncode, 1)
            self.assertEqual(json.loads(r_del1.stdout)["cross_references"]["missing_supp_targets"], ["Supplementary Table 2"])

            r_delall = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(draft), "--new", str(draft), "--old-supp", str(osupp), "--supp", str(nsupp_delall)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_delall.returncode, 1)
            self.assertEqual(
                json.loads(r_delall.stdout)["cross_references"]["missing_supp_targets"],
                ["Supplementary Note 1", "Supplementary Table 1", "Supplementary Table 2"],
            )

            r_empty = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(draft), "--new", str(draft), "--old-supp", str(osupp), "--supp", str(nsupp_empty)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_empty.returncode, 1)
            self.assertEqual(
                json.loads(r_empty.stdout)["cross_references"]["missing_supp_targets"],
                ["Supplementary Note 1", "Supplementary Table 1", "Supplementary Table 2"],
            )

            draft_base = td / "draft_base.md"
            draft_base.write_text("## Results\n\nSee Supplementary Table 1.\n")
            r_new = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(draft_base), "--new", str(draft), "--old-supp", "/dev/null", "--supp", str(nsupp_brandnew)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_new.returncode, 1)
            self.assertIn("Supplementary Table 2", " ".join(json.loads(r_new.stdout)["blockers"]))

            # Plain-text headingless Supplement fallback works for caption lead-ins, rejects prose overview
            self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1"}, "Supplementary Table 1: Data.\n"), [])
            self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1"}, "See Supplementary Table 1.\n"), ["Supplementary Table 1"])
            self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1"}, None), [])

        # A-MAJOR-1 & A-MAJOR-2 & A-MINOR-2: Truncated header/separator, gated table-cell check, trailing-cell markup, Counter multiset diff, main-draft table BLOCKER
        trunc_hdr = "| A | B\n|---|---|\n| 1 | 2 |\n| 3 | 4 | 5 |\n"
        self.assertEqual(len(ci._find_malformed_md_tables_with_fp(trunc_hdr)), 2)
        trunc_sep = "| A | B |\n|---|---\n| 1 | 2 |\n| 3 | 4 | 5 |\n"
        self.assertEqual(len(ci._find_malformed_md_tables_with_fp(trunc_sep)), 2)
        math_norm = "## Results\n\n|f(a | b)| < 0.05 held across cohorts.\n"
        self.assertEqual(ci._find_unbalanced_markup_with_fp(math_norm, check_table_cells=True), [])
        trunc_bad_cell = "| A | B |\n|---|---|\n| ok | **broken bold\n"
        self.assertEqual(len(ci._find_unbalanced_markup_with_fp(trunc_bad_cell, check_table_cells=True)), 1)
        dup_old = "| A | B |\n|---|---|\n| 1 | 2 | 3 |\n"
        dup_new = "| A | B |\n|---|---|\n| 1 | 2 | 3 |\n| 1 | 2 | 3 |\n"
        self.assertEqual(len(ci.check_supp_integrity(dup_old, dup_new)["new_malformed_tables"]), 1)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            d_old, d_new = td / "old.md", td / "new.md"
            d_old.write_text("## Results\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
            d_new.write_text("## Results\n\n| A | B |\n|---|---|\n| 1 | 2 | 3 |\n")
            r_mt = subprocess.run([sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(d_old), "--new", str(d_new)], text=True, capture_output=True)
            self.assertEqual(r_mt.returncode, 1)
            self.assertTrue(json.loads(r_mt.stdout)["hygiene"]["new_malformed_tables"])

        # A-MAJOR-3: Display math `$$ ... $$` inside ## Methods excluded from body_only=True in both scripts
        meth_math = "## Results\n\nBody sentence (10%).\n\n## Methods\n\n$$\nx = 1 + 2\n$$\n"
        self.assertEqual(ci.compute_density(meth_math)["body_sentences"], 1)
        self.assertEqual(an.prose_metrics(meth_math, body_only=True)["sentences"], 1)
        self.assertEqual(ci.compute_density(meth_math)["body_words"], an.prose_metrics(meth_math, body_only=True)["words"])

        # A-MAJOR-4: Extreme exponents never raise DecimalException or underflow to "0"
        self.assertEqual(an.relaxed_key("1e9999999999"), "1e9999999999")
        self.assertEqual(an.relaxed_key("1e-9999999999"), "1e-9999999999")
        self.assertNotEqual(an.relaxed_key("1e-9999999999"), an.relaxed_key("0"))
        ext_idx = an.build_supp_rounding_index(["1.23e-9999999999", "1.23e999999999", "0.00"])
        self.assertEqual(an.find_higher_precision_supp_matches("1.2e-9999999999", ext_idx), [])
        self.assertEqual(an.find_higher_precision_supp_matches("1.2e999999999", ext_idx), [])

        # A-MAJOR-5: Unicode minus before SYMBOL_SUP_ASCII_RE, HTML <sup>/<sub>, 2×10⁻⁵–3×10⁻⁵%, distributed -fold
        self.assertEqual(set(an.extract_numbers_with_context("Rate was 12 s^{−1} and range 10^–5–10^–3%.").keys()), {"12", "1e-5%", "1e-3%"})
        self.assertEqual(
            set(an.extract_numbers_with_context("2×10<sup>−5</sup> and <i>R</i><sup>2</sup> = 0.85 and *t*<sub>1/2</sub> = 0.183.").keys()),
            {"2e-5", "0.85", "0.183"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context("2×10⁻⁵–3×10⁻⁵% and 2×10⁻⁵–3×10⁻⁵-fold and 10³- and 10⁴-fold and -3.4- and -8.6-fold.").keys()),
            {"2e-5%", "3e-5%", "2e-5x", "3e-5x", "1e3x", "1e4x", "-3.4x", "-8.6x"},
        )

        # A-MAJOR-6: Intro overview ranges + standalone Fig. 1 + mixed-prefix Tables 1, S1, and S2
        ok_intro_fig1 = "## Introduction\n\nOverview (Figs. 1–5). Fig. 1 outlines the design.\n\n## Results\n\nFig. 2, Fig. 3, Fig. 4, Fig. 5.\n"
        self.assertEqual(ci.find_out_of_order_xrefs(ok_intro_fig1), {})
        ok_intro_only = "## Introduction\n\nOverview (Figs. 1–5).\n\n## Results\n\nFig. 2, Fig. 3, Fig. 4, Fig. 5.\n"
        self.assertEqual(ci.find_out_of_order_xrefs(ok_intro_only), {})
        bad_intro_mono = "## Introduction\n\nOverview (Figs. 1–5).\n\n## Results\n\nFig. 3 then Fig. 2.\n"
        self.assertIn("Fig.", ci.find_out_of_order_xrefs(bad_intro_mono))
        mixed_intro_ooo = "## Introduction\n\nSee Tables 1, S1, and S2.\n\n## Results\n\nTable 1, then Table S2, then Table S1.\n"
        self.assertIn("Supplementary Table", ci.find_out_of_order_xrefs(mixed_intro_ooo))

        # A-MAJOR-7: count_em_dashes_prose(body_only=True), image alt acronym masking, UBD sentence boundary & list reset
        em_edge = (
            "## Results\n\n"
            "#### Table 2 — H4 heading em-dash\n\n"
            "![Overview — alt text](fig1.png)\n"
            "Real prose — right after image.\n\n"
            "Wrapped paragraph starts here\n"
            "Notes: still body — prose.\n\n"
            "> **Figure 1.** Blockquoted — legend.\n"
            "Real prose — right after blockquote.\n"
        )
        cnt_em, lines_em = ci.count_em_dashes_prose(em_edge, body_only=True)
        self.assertEqual(cnt_em, 3)
        self.assertEqual(lines_em, [6, 9, 12])

        img_acr = "## Results\n\n![Overview of AUC](fig1.png)\n\nWe measured area under the curve (AUC).\n"
        self.assertEqual(ci.check_acronyms(img_acr, img_acr)["used_before_defined"], [])
        cross_sent_ubd = "## Results\n\nSee abbreviations below. CR1 outperformed standard error in cluster-robust (CR1) models.\n"
        self.assertEqual([x["acronym"] for x in ci.check_acronyms(cross_sent_ubd, cross_sent_ubd)["used_before_defined"]], ["CR1"])
        list_after_legend = "## Results\n\n**Figure 1.** Legend.\n- RBP was used early.\n\nLater we define receptor-binding protein (RBP).\n"
        self.assertEqual([x["acronym"] for x in ci.check_acronyms(list_after_legend, list_after_legend)["used_before_defined"]], ["RBP"])

        # A-MINOR-1, A-MINOR-4, A-MINOR-5, A-MINOR-6, A-MINOR-7
        self.assertEqual(ci.find_unbalanced_markup("Valid n*log*, A*27*, HLA-B*27, and O(n*log n).\n"), [])
        self.assertEqual(ci._count_inline_numbers("2×10<sup>−5</sup> and <i>R</i><sup>2</sup> = 0.85"), 2)
        self.assertEqual(ci._count_inline_numbers("See Fig. 1, 45% of data 12% held."), 2)
        self.assertEqual(
            ci.find_unbalanced_markup("Costs <$5, >$10, ≤$100; $<$0.05 ($n = 20$); \\\\`code` and \\\\*italic* on [–1, 0), [.05, .10), [1,000, 2,000).\n"),
            [],
        )
        self.assertEqual(len(ci.check_hygiene("Modeling[1] beat modelling.\n", "Modeling[1] beat modelling.\n")["mixed_uk_us_spelling"]), 1)
        self.assertEqual(ci.check_hygiene("Gray[1] and (Gray, 2024) used grey bars.\n", "Gray[1] and (Gray, 2024) used grey bars.\n")["mixed_uk_us_spelling"], [])
        with self.assertRaises(ValueError):
            ci.load_text("git:--all:draft.md")
        with self.assertRaises(ValueError):
            an.load_text("git:--all:draft.md")
        fmt_int = "The **95% CI** [12, 18] and Median `45` [32, 58] held."
        self.assertEqual(ci.parse_citations(fmt_int), [])
        for tok in ("12", "18", "32", "58"):
            self.assertIn(tok, an.extract_numbers_with_context(fmt_int))

    def test_v170_audit_blockers_majors_and_minors(self):
        # B-B1: audit_numbers masks ALL Figure/Table/Note/Extended Data cross-refs (no Check-2 deadlock on pointer dedup or panel refinement)
        self.assertEqual(
            set(an.extract_numbers_with_context("Accuracy was 82.4% (Supplementary Note 1; Supplementary Table 8; Extended Data Fig. 2).").keys()),
            {"82.4%"},
        )
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            p1, fin = td / "pass1.md", td / "final.md"
            p1.write_text("## Results\n\nEffect was 82.4% (Extended Data Fig. 2, Supplementary Table 8). Details (Supplementary Table 8).\n")
            fin.write_text("## Results\n\nEffect was 82.4% (Extended Data Fig. 2a, Supplementary Table 8). Details.\n")
            r_lock = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(p1), "--new", str(fin)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_lock.returncode, 0, r_lock.stdout + r_lock.stderr)

        # B-M1: Body-only xref drop check catches dropping an entire Main Figure even when untouched ## Methods cites it
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old_d, new_d = td / "old.md", td / "new.md"
            meth = "\n\n## Methods\n\nWe evaluated Fig. 5a across cohorts.\n"
            old_d.write_text("## Results\n\nPrimary finding (Fig. 5a).\n" + meth)
            new_d.write_text("## Results\n\nPrimary finding.\n" + meth)
            r_f5 = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(old_d), "--new", str(new_d)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_f5.returncode, 1)
            self.assertEqual(json.loads(r_f5.stdout)["cross_references"]["dropped_figure_or_supp_refs"], ["Fig. 5"])

        # A-B1, A-B2, A-B3, A-M2: `*` TOC bullets ignored, deleted all-figs caught via old_supp, multi-file # References isolated, caption variants accepted
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            draft = td / "draft.md"
            osupp, nsupp = td / "old_supp.md", td / "new_supp.md"
            # A-B1a: `*` TOC bullet must NOT mask deleted section
            draft.write_text("## Results\n\nSee Supplementary Tables 1–2.\n")
            toc = "# Supplementary Information\n\n* Supplementary Table 1: First\n* Supplementary Table 2: Second\n\n"
            osupp.write_text(toc + "## Supplementary Table 1\nData.\n\n## Supplementary Table 2\nData.\n")
            nsupp.write_text(toc + "## Supplementary Table 1\nData.\n")
            r_toc = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(draft), "--new", str(draft), "--old-supp", str(osupp), "--supp", str(nsupp)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_toc.returncode, 1)
            self.assertEqual(json.loads(r_toc.stdout)["cross_references"]["missing_supp_targets"], ["Supplementary Table 2"])

            # A-B1b: `* Supplementary Fig. 1: Separate PDF` must NOT activate missing-figure BLOCKER
            d_f1, d_f12, s_sep = td / "f1.md", td / "f12.md", td / "s_sep.md"
            d_f1.write_text("## Results\n\nSee Supplementary Fig. 1.\n")
            d_f12.write_text("## Results\n\nSee Supplementary Figs. 1 and 2.\n")
            s_sep.write_text("# Supplementary Information\n\n* Supplementary Fig. 1: Separate PDF\n\n## Supplementary Table 1\nData.\n")
            r_sep = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(d_f1), "--new", str(d_f12), "--old-supp", str(s_sep), "--supp", str(s_sep)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_sep.returncode, 0, r_sep.stdout + r_sep.stderr)

            # A-B2: Deleting ALL Supplementary Fig. sections from --supp must still trigger BLOCKER vs --old-supp
            os_figs, ns_nofigs = td / "os_figs.md", td / "ns_nofigs.md"
            os_figs.write_text("## Supplementary Fig. 1\nCaption 1.\n\n## Supplementary Fig. 2\nCaption 2.\n")
            ns_nofigs.write_text("## Supplementary Table 1\nData.\n")
            r_delfig = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(d_f12), "--new", str(d_f12), "--old-supp", str(os_figs), "--supp", str(ns_nofigs)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_delfig.returncode, 1)
            self.assertEqual(json.loads(r_delfig.stdout)["cross_references"]["missing_supp_targets"], ["Supplementary Fig. 1", "Supplementary Fig. 2"])

            # A-B3: Multi-file --supp isolates `# References` across files
            d_m1, d_m2 = td / "m1.md", td / "m2.md"
            s1, s2 = td / "ms1.md", td / "ms2.md"
            d_m1.write_text("## Results\n\nSee Supplementary Note 1.\n")
            d_m2.write_text("## Results\n\nSee Supplementary Note 1 and Supplementary Table 1.\n")
            s1.write_text("# Supplementary Notes\n\n## Supplementary Note 1\nDetails.\n\n# References\n\n1. Ref A.\n")
            s2.write_text("## Supplementary Table 1\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
            r_multi = subprocess.run(
                [
                    sys.executable, str(INTEG_SCRIPT), "--json",
                    "--old", str(d_m1), "--new", str(d_m2),
                    "--old-supp", str(s1), "--old-supp", str(s2),
                    "--supp", str(s1), "--supp", str(s2),
                ],
                text=True, capture_output=True,
            )
            self.assertEqual(r_multi.returncode, 0, r_multi.stdout + r_multi.stderr)

        # A-M2: Valid heading & caption variants
        for supp_s in (
            "**Supplementary Table 1 (summary).** Cohorts.\n",
            "***Supplementary Table 1.*** Cohorts.\n",
            "_Supplementary Table 1._ Cohorts.\n",
            "> **Supplementary Table 1.** Cohorts.\n",
            "##### Supplementary Table 1: Cohorts\n",
            "## [Supplementary Table 1](#st1): Cohorts\n",
            "# Supplementary Information\n\nSupplementary Table 1: Cohorts.\n",
        ):
            self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1"}, supp_s), [], msg=supp_s)

        # A-B4 & A-M3: Inline digit-starting LaTeX math + currency variants + scientific half-open intervals
        math_curr_doc = (
            "## Results\n\n"
            "Residual variance was $1 - R^2$, $1 - \\alpha$, $1 + \\epsilon$, $1/2$, $1:1$, and $0, 1$. Significance held ($P < 0.01$). "
            "Sequencing cost was $50K ($n = 20$), $10-$20 ($n = 50$), -$50 ($P < 0.01$), and US$500 ($n = 10$). "
            "Bins spanned [0, Inf), (10, Inf], [10⁻⁴, 10⁻³), [10^-4, 10^-3), and [0, 100 kb).\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(math_curr_doc), [])

        # A-B5: 3rd-person singular `-s` verbs after `and <N>` keep final display item
        self.assertEqual(
            ci.extract_xref_bases("Analysis of Supplementary Tables 1 and 2 confirms and Figs. 1 and 2 reveals high accuracy."),
            {"Supplementary Table 1", "Supplementary Table 2", "Fig. 1", "Fig. 2"},
        )
        self.assertEqual(ci.extract_xref_bases("See Supplementary Tables 1 and 20 cohorts were analyzed."), {"Supplementary Table 1"})

        # A-B6, A-M4, A-m1 & Option 2: balanced partial-word italics, alphanumeric star-symbols, O(N) speed, code+`**`, emphasis as WARNING (not exit-1 BLOCKER)
        self.assertEqual(
            ci.find_unbalanced_markup("We measured d*N/dS*, p*K_a*, K*d,app*, P*adj-BH*, d2*, T2*-weighted MRI, and 1.2e5***.\n"),
            [],
        )
        self.assertEqual(len(ci.find_unbalanced_markup("The metric `foo`** is high.\n")), 1)
        import time
        t0 = time.monotonic()
        ci._strip_non_markup_stars("0.01* " * 15000)
        self.assertLess(time.monotonic() - t0, 1.0)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            od, nd = td / "o.md", td / "n.md"
            od.write_text("## Results\n\nClean sentence.\n")
            nd.write_text("## Results\n\nClean sentence with *dangling italic and spaced – dash.\n")
            r_emp = subprocess.run([sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(od), "--new", str(nd)], text=True, capture_output=True)
            self.assertEqual(r_emp.returncode, 0)
            rep_emp = json.loads(r_emp.stdout)
            self.assertEqual(rep_emp["blockers"], [])
            w_emp = " ".join(rep_emp["warnings"])
            self.assertIn("emphasis markers", w_emp)
            self.assertIn("Spaced en-dashes", w_emp)

        # A-B7: HTML-commented `## References` does not wipe subsequent citations, acronyms, or spelling
        cmt_refs = (
            "## Results\n\nFinding A[1].\n\n"
            "<!--\n## References\n1. Old ref\n-->\n\n"
            "Finding B[2] analysed behavior with area under the curve (AUC).\n"
        )
        self.assertEqual(ci.parse_citations(cmt_refs), [1, 2])
        self.assertIn("AUC", ci.extract_defined_acronyms(cmt_refs))
        self.assertEqual(len(ci.check_hygiene(cmt_refs, cmt_refs)["mixed_uk_us_spelling"]), 0)
        cmt_mix = cmt_refs + "We also analyzed behaviour.\n"
        self.assertEqual(len(ci.check_hygiene(cmt_mix, cmt_mix)["mixed_uk_us_spelling"]), 2)

        # A-B8, A-M1, A-m2: unspaced intervals `[0,100)` / `[1000,200]`, HTML `<sub>` before `<sup>`, ion charges, 3+-element `-fold`
        self.assertEqual(set(an.extract_numbers_with_context("Scores lay in [0,100) and [1000,200].").keys()), {"0", "100", "1000", "200"})
        self.assertEqual(set(an.extract_numbers_with_context("Fit gave R<sub>adj</sub><sup>2</sup> = 0.85, *R*<sub>adj</sub><sup>2</sup> = 0.90, Ca<sup>2+</sup>, and SO<sub>4</sub><sup>2−</sup>.").keys()), {"0.85", "0.90"})
        self.assertEqual(ci._count_inline_numbers("*R*<sub>adj</sub><sup>2</sup> = 0.85 and Ca<sup>2+</sup>"), 1)
        self.assertEqual(set(an.extract_numbers_with_context("Gains were 2.3-, 3.4-, and 4.5-fold.").keys()), {"2.3x", "3.4x", "4.5x"})

    def test_v172_audit_blockers_majors_and_minors(self):
        # A-B1: plain inline LaTeX decimals (`$0.05$`), parenthesized digit-starting formulas (`$1 - (1 - p)^n$`),
        # and currency-with-comma prose (`$1,000 for [cohort A, 12.4$\pm$0.3]`) never corrupt paren/bracket balance or mask broken `(`
        ok_latex = (
            "## Results\n\n"
            "At threshold $0.05$, significance held ($P < 0.01$). "
            "We measured $1 - (1 - p)^n$, $1 - F(t)$, $1 - \\Pr(X > x)$, and $0.5 / (1 + x)$, confirming ($P < 0.05$). "
            "Threshold ($0.05$) gave mean 12.4$\\pm$0.3. "
            "Budget was $1,000 for [cohort A, 12.4$\\pm$0.3] and $50 per genome-wide assay (12.4$\\pm$0.3).\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(ok_latex), [])
        broken_latex = "## Results\n\nThreshold ($0.05$) with broken (paren and ($P < 0.01$).\n"
        self.assertEqual(len(ci.find_unbalanced_markup(broken_latex)), 1)
        self.assertIn("unbalanced_parens", ci.find_unbalanced_markup(broken_latex)[0]["issue"])

        # A-B2: xref regexes never cross `\n\n` or `#` heading boundaries, and `_mask_display_xrefs` preserves newlines
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old_d, new_d, supp_d = td / "old.md", td / "new.md", td / "supp.md"
            old_d.write_text("## Results\n\nEffect was 53.7% across 18 cohorts (P = 2.3e-5).\n")
            new_d.write_text("## Results\n\nEffect held (see Supplementary Notes).\n")
            supp_d.write_text("## Supplementary Notes\n\n1. Effect was 53.7% across 18 cohorts (P = 2.3e-5).\n")
            r_cons = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-conservation", "--old", str(old_d), "--new", str(new_d), "--supp", str(supp_d)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_cons.returncode, 0, r_cons.stdout + r_cons.stderr)

            # Even without blank line after heading, heading does NOT swallow next line's numbers
            no_blank = "## Extended Data Figures\n120 cohorts showed 45.2% gain.\n"
            self.assertEqual(set(an.extract_numbers_with_context(no_blank).keys()), {"120", "45.2%"})
            self.assertEqual(ci.extract_xref_bases("## Supplementary Tables\n\n120 cohorts are summarized below.\n"), set())
            # Hard-wrapped xref preserves exact 1-based line numbers
            wrapped = "## Results\n\nSee Supplementary\nTables 1 and 2.\n\nValue 99% here.\n"
            self.assertEqual(len(an.preprocess_for_numbers(wrapped).splitlines()), 6)
            self.assertIn("99%", an.preprocess_for_numbers(wrapped).splitlines()[5])

        # A-B3: thousands-grouped numbers after plural xrefs are NOT truncated into fake display IDs
        self.assertEqual(
            ci.extract_xref_bases("In Supplementary Tables 1–2, 5,426 rows and in Figs. 1–2, 1,000,000 reads mapped."),
            {"Supplementary Table 1", "Supplementary Table 2", "Fig. 1", "Fig. 2"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context("In Supplementary Tables 1–2, 5,426 rows and in Figs. 1–2, 1,671 samples.").keys()),
            {"5426", "1671"},
        )

        # A-M1: 1-digit `5x coverage`, bio units (`aa`, `nt`, `million`), domain adjectives, and unlisted `-s` verbs (`yields`, `reports`, `spans`)
        self.assertEqual(
            ci.extract_xref_bases("Comparison of Figs. 1 and 2 yields higher accuracy; Tables 1 and 2 reports and spans cohorts."),
            {"Fig. 1", "Fig. 2", "Table 1", "Table 2"},
        )
        self.assertEqual(
            ci.extract_xref_bases("See Figs. 1 and 5x coverage; Supplementary Tables 1 and 50 aa sequences; Supplementary Tables 1 and 20 bacterial isolates."),
            {"Fig. 1", "Supplementary Table 1"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context("See Figs. 1 and 5x coverage; Supplementary Tables 1 and 50 aa sequences; Supplementary Tables 1 and 20 bacterial isolates.").keys()),
            {"5x", "50", "20"},
        )

        # A-m1..m5: code-span ranges not flagged as spaced en-dashes; μ/µL/ng/mL/a×10^b intervals; Fig. 1a and 2b parity;
        # paired/linked emphasis captions vs prose (*Fig. 1* (separate PDF) shows...); LaTeX R_{adj}^2 & nested HTML <sub>
        code_rng = "## Results\n\nMutants spanned `L2`–`L5` and `10×`–`18×`.\n"
        self.assertEqual(ci.check_hygiene(code_rng, code_rng)["spaced_en_dashes_body"], 0)
        self.assertEqual(
            ci.find_unbalanced_markup("Bins were [0, 100 μm), [0, 100 µL), [0, 100 ng/mL), and [1.5 × 10⁻⁴, 2.5 × 10⁻³).\n"),
            [],
        )
        self.assertEqual(ci.extract_xref_bases("See Fig. 1a and 2b."), {"Fig. 1", "Fig. 2"})
        self.assertEqual(ci._count_inline_numbers("See Fig. 1a and 2b."), 0)
        self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1", "Supplementary Table 2"}, "**Supplementary Table 1** and **Supplementary Table 2.** Cohorts.\n"), [])
        self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1"}, "**[Supplementary Table 1](#st1).** Cohorts.\n"), [])
        self.assertEqual(
            ci.find_missing_supp_targets({"Supplementary Fig. 1", "Supplementary Fig. 2"}, "*Supplementary Fig. 1* (separate PDF) shows profiles.\n## Supplementary Table 1\nData.\n"),
            [],
        )
        self.assertEqual(
            set(an.extract_numbers_with_context("Fit gave R_{adj}^2 = 0.85, SO_4^{2-}, and <i>R</i><sub><i>adj</i></sub><sup>2</sup> = 0.90.").keys()),
            {"0.85", "0.90"},
        )
        self.assertEqual(ci._count_inline_numbers("R_{adj}^2 = 0.85 and <i>R</i><sub><i>adj</i></sub><sup>2</sup> = 0.90"), 2)

    def test_v180_audit_blockers_majors_and_minors(self):
        import time

        # B1: Strictly linear O(N) `$` math/currency scanner — zero exponential ReDoS on long digit-starting formulas
        redos_math = "## Results\n\nModel: $1 + " + " + ".join(f"\\beta_{{{i}}}" for i in range(30)) + " + \\mathbb{I}[x > 0]$.\n"
        redos_curr = "## Results\n\nCost $50–100 " + "\\alpha " * 30 + "$200.\n"
        t0 = time.monotonic()
        self.assertEqual(ci.find_unbalanced_markup(redos_math), [])
        self.assertEqual(ci.find_unbalanced_markup(redos_curr), [])
        self.assertLess(time.monotonic() - t0, 0.5)

        # B2: Spaced currency, spaced-unit LaTeX, compound/punctuated currency, and silent broken-`(` detection
        b2_ok = (
            "## Results\n\n"
            "Cost was $10 – $20 ($P < 0.01$), $100 / sample ($n = 20$), $50–100 per genome ($P < 0.05$), "
            "$10-million grant ($n = 5$), —$500K— ($P < 0.01$), \"$50\" ($n = 8$), $100+ ($n = 9$), "
            "Cost:$100 ($n = 10$), USD$500 ($n = 11$), and $50—$x = (1)$.\n\n"
            "Duration was ($10 s$) with formula $2 (n - 1)$ and ($P < 0.01$).\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(b2_ok), [])
        b2_broken = "## Results\n\nDuration was ($10 s$) with broken (paren and ($P < 0.01$).\n"
        b2_issues = ci.find_unbalanced_markup(b2_broken)
        self.assertEqual(len(b2_issues), 1)
        self.assertIn("unbalanced_parens", b2_issues[0]["issue"])

        # B3: Half-open intervals with inline-LaTeX endpoints (`[0, $10^{-3}$)`, `[0, $\infty$)`, `[$0$, $1$)`)
        b3_ok = "## Results\n\nBins spanned [0, $10^{-3}$), [0, $\\infty$), [$0$, $1$), and ($-\\infty$, $0$].\n"
        self.assertEqual(ci.find_unbalanced_markup(b3_ok), [])

        # B4: Single-letter attached SI/magnitude units (`10k`, `5M`, `2B`, `2h`, `5g`, `10g`) never swallowed by Table/Fig xrefs
        b4_text = (
            "See Supplementary Table 1 and 10k reads; Table 1 and 5M NaCl; Table 1 and 2B tokens; "
            "Table 1 and 2h post-infection; Supplementary Table 1, 5g, and 10g doses; "
            "Figs. 1–2 and 10k reads; Fig. 1 and 5M NaCl."
        )
        self.assertEqual(
            ci.extract_xref_bases(b4_text),
            {"Supplementary Table 1", "Table 1", "Fig. 1", "Fig. 2"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context(b4_text).keys()),
            {"10k", "5M", "2B", "2h", "5g", "10g"},
        )

        # B5: Tight `_XCOMMA_FOLLOW` rejects newline-wrapped prose nouns, numeric parens, and bare `for`/`in` clauses
        b5_text = (
            "In Tables 1–2, 120\ncohorts were tested. "
            "In Tables 1–2, 18 (45.0%) passed and 25 (n = 30) failed. "
            "In Tables 1–2, 120 in the held-out set and 80 for validation survived. "
            "See Supplementary Tables 1, 2 for details and Tables 1, 2 in the Supplement."
        )
        self.assertEqual(
            ci.extract_xref_bases(b5_text),
            {"Table 1", "Table 2", "Supplementary Table 1", "Supplementary Table 2"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context(b5_text).keys()),
            {"120", "18", "45.0%", "25", "30", "80"},
        )

        # B6: Leading-zero thousands/codes, unspaced thousands `[41,198]`, math brackets, and `$$...$$` display math (immune to code-fence `$$`)
        b6_text = (
            "## Results\n\n"
            "Real citation[1], group [2, 3], spaced [41, 198], and currency $100 [5, 6] $200. "
            "Counts were [1,005], [41,198], [001], and [01–05].\n"
            "Domain $x \\in [1, 10]$, $y = [1, 2]$, x ∈ [1, 10], and $[1, 2] \\times [3, 4]$.\n\n"
            "```text\n$$\n```\n\n"
            "$$\nA = [1, 2]\n$$\n\n"
            "Final citation[4].\n"
        )
        self.assertEqual(ci.parse_citations(b6_text), [1, 2, 3, 41, 198, 5, 6, 4])
        b6_nums = an.extract_numbers_with_context(b6_text)
        for tok in ("1005", "41198", "001", "01", "05", "1", "10", "2", "3", "4"):
            self.assertIn(tok, b6_nums)

        # M1: LaTeX escaped `\%` normalized to `%` before unit extraction and range-unit propagation
        self.assertEqual(
            set(an.extract_numbers_with_context(r"Accuracy was $65.4\%$ across $13.6–37.5\%$.").keys()),
            {"65.4%", "13.6%", "37.5%"},
        )
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            od, nd, sf = td / "o.md", td / "n.md", td / "s.md"
            od.write_text(r"## Results\n\nAccuracy reached $65.4\%$ across $13.6–37.5\%$." + "\n")
            nd.write_text("## Results\n\nAccuracy held (Supplementary Table 1).\n")
            sf.write_text("## Supplementary Table 1\n\n| Metric | Value |\n|---|---|\n| Acc | 65.4% |\n| Range | 13.6%–37.5% |\n")
            r_pct = subprocess.run(
                [sys.executable, str(AUDIT_SCRIPT), "--strict-conservation", "--old", str(od), "--new", str(nd), "--supp", str(sf)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_pct.returncode, 0, r_pct.stdout + r_pct.stderr)

        # M2: `_extract_leading_xrefs` buffers until terminal caption delimiter (no half-commit on prose `*Supp Fig 1* and *Supp Fig 2* are...`)
        self.assertEqual(
            ci.find_missing_supp_targets(
                {"Supplementary Fig. 1", "Supplementary Fig. 2"},
                "*Supplementary Fig. 1* and *Supplementary Fig. 2* are provided as separate PDFs.\n## Supplementary Table 1\nData.\n",
            ),
            [],
        )

        # M3: Irregular plurals (`mice`), stacked adjectives (`independent clinical cohorts`), and new `-s` verbs (`highlights`)
        self.assertEqual(
            ci.extract_xref_bases(
                "Analysis of Supplementary Tables 1 and 2 highlights robustness; "
                "see Tables 1 and 12 mice and Tables 1 and 20 independent clinical cohorts."
            ),
            {"Supplementary Table 1", "Supplementary Table 2", "Table 1"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context("See Tables 1 and 12 mice and Tables 1 and 20 independent clinical cohorts.").keys()),
            {"12", "20"},
        )

        # A-m1..m4: Nested-brace LaTeX subscripts (`R_{\text{adj}}^2`, `\mathrm{SO}_4^{2-}`), non-standalone `$$\begin{aligned}`,
        # linear `INLINE_NON_BODY_PARA_RE`, multi-panel range `Fig. 1a, 2a–2b, and 3c`, `[**Supp Table 1**](#st1).`, `___Supp Table 1.___`
        self.assertEqual(
            set(an.extract_numbers_with_context(r"Fit gave $R_{\text{adj}}^2 = 0.85$ and $\mathrm{SO}_4^{2-}$.").keys()),
            {"0.85"},
        )
        self.assertEqual(ci._count_inline_numbers(r"Fit gave $R_{\text{adj}}^2 = 0.85$ and $\mathrm{SO}_4^{2-}$."), 1)

        aligned_doc = (
            "## Results\n\n"
            "$$\\begin{aligned}\n"
            "|y| &= a + b \\\\\n"
            "  - c - d\n"
            "\\end{aligned}$$\n"
        )
        self.assertEqual(len(ci.iter_paragraphs(aligned_doc)), 1)
        self.assertEqual(len(an.iter_paragraphs(aligned_doc)), 1)
        self.assertEqual(ci._find_malformed_md_tables_with_fp(aligned_doc), [])
        self.assertEqual(ci.find_unbalanced_markup(aligned_doc), [])

        t_re = time.monotonic()
        adv_author = "**" + " ".join(["A"] * 45) + "**"
        self.assertIsNone(ci.INLINE_NON_BODY_PARA_RE.match(adv_author))
        self.assertIsNone(an.INLINE_NON_BODY_PARA_RE.match(adv_author))
        self.assertLess(time.monotonic() - t_re, 0.2)

        self.assertEqual(ci.extract_xref_bases("See Fig. 1a, 2a–2b, and 3c."), {"Fig. 1", "Fig. 2", "Fig. 3"})
        self.assertEqual(ci._count_inline_numbers("See Fig. 1a, 2a–2b, and 3c."), 0)
        self.assertEqual(an.extract_numbers_with_context("See Fig. 1a, 2a–2b, and 3c."), {})
        self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1"}, "[**Supplementary Table 1**](#st1). Cohorts.\n"), [])
        self.assertEqual(ci.find_missing_supp_targets({"Supplementary Table 1"}, "___Supplementary Table 1.___ Cohorts.\n"), [])

    def test_v190_structural_replacements_and_round6_fixes(self):
        import time

        # A-B1: Punctuated / mid-line `$$` display math never blinds `_iter_gfm_tables` or swallows headings in `iter_paragraphs`
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old1, new1 = td / "old1.md", td / "new1.md"
            old1.write_text(
                "## Results\n\n"
                "$$\\begin{aligned}\ny &= a + b\n\\end{aligned}$$.\n"
                "## Next\n\n"
                "We define $$\nx = 1\n$$,\n\n"
                "| M | V |\n|---|---|\n| M1 | 10 |\n| M2 | 20 |\n"
            )
            new1.write_text(
                "## Results\n\n"
                "$$\\begin{aligned}\ny &= a + b\n\\end{aligned}$$.\n"
                "## Next\n\n"
                "We define $$\nx = 1\n$$,\n\n"
                "| M | V |\n|---|---|\n| M1 | 10 |\n| M2 | (unclosed paren | EXTRA |\n"
            )
            r1 = subprocess.run([sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(old1), "--new", str(new1)], text=True, capture_output=True)
            self.assertEqual(r1.returncode, 1)
            rep1 = json.loads(r1.stdout)
            self.assertTrue(rep1["hygiene"]["new_malformed_tables"])
            self.assertTrue(rep1["hygiene"]["new_markup_unbalanced"])
            self.assertEqual(len(ci.iter_paragraphs(old1.read_text())), len(an.iter_paragraphs(old1.read_text())))

            # Table header/body row with unclosed `$$` stays inside table and is caught as a BLOCKER
            bad_tbl_math = "| A | $$x |\n|---|---|\n| 1 | 2 |\n"
            self.assertTrue(ci._find_unbalanced_markup_with_fp(bad_tbl_math, check_table_cells=True))

        # A-B2, A-B3, A-B6: Strict allowlist for xref `and`-chaining, atomic ranges, `/\d` exclusion, and subpanel math guard
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            o2, n2, s2 = td / "o2.md", td / "n2.md", td / "s2.md"
            o2.write_text(
                "## Results\n\n"
                "In Supplementary Tables 1–2, 5–10% of reads mapped. In Figs. 1–2 and 3–5 cohorts were tested. "
                "In Fig. 1a, R^2 = 0.85 and R<sup>2</sup> = 0.90 across hosts.\n"
            )
            n2.write_text(
                "## Results\n\n"
                "Across samples, 5–10% of reads mapped (Supplementary Tables 1–2). Overall, 3–5 cohorts were tested (Figs. 1–2). "
                "Across hosts, R^2 = 0.85 and R<sup>2</sup> = 0.90 (Fig. 1a).\n"
            )
            s2.write_text("## Supplementary Table 1\nData.\n\n## Supplementary Table 2\nData.\n")
            r2_i = subprocess.run([sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(o2), "--new", str(n2), "--supp", str(s2)], text=True, capture_output=True)
            self.assertEqual(r2_i.returncode, 0, r2_i.stdout + r2_i.stderr)
            r2_a = subprocess.run([sys.executable, str(AUDIT_SCRIPT), "--strict-conservation", "--old", str(o2), "--new", str(n2)], text=True, capture_output=True)
            self.assertEqual(r2_a.returncode, 0, r2_a.stdout + r2_a.stderr)
            self.assertEqual(ci._count_inline_numbers("In Fig. 1a, R^2 = 0.85 across all hosts."), 1)
            self.assertEqual(ci._count_inline_numbers("In Fig. 1a, n = 20 and P < 0.01 held."), 2)

            # Coordinate clauses & arbitrary unlisted nouns/fractions/prepositions are never hallucinated or deleted
            b6_s = (
                "Results are summarized in Supplementary Tables 1–2, and 3 negative controls were excluded. "
                "Trends appear in Figs. 1–2, and 5/12 samples failed QC. "
                "See Tables 1–2, and 12 of the 20 patients; Figs. 1–2, and 24h at 37°C; "
                "Tables 1–2, and 20g of buffer; Tables 1–2, and 3 unblinded raters were trained; "
                "Tables 1–2, and 4 were excluded."
            )
            self.assertEqual(
                ci.extract_xref_bases(b6_s),
                {"Supplementary Table 1", "Supplementary Table 2", "Fig. 1", "Fig. 2", "Table 1", "Table 2"},
            )
            b6_nums = an.extract_numbers_with_context(b6_s)
            for tok in ("3", "5", "12", "20", "24h", "37", "20g", "4"):
                self.assertIn(tok, b6_nums)

        # A-B4: Inline code spans (single and multi-backtick) protected in `_strip_citations_preserving_intervals` in strict O(N) time
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            o4, n4 = td / "o4.md", td / "n4.md"
            o4.write_text("## Results\n\nEach block maps a `[64, 256]` feature tensor via `weights[10, 20]` and ``arr[3, 4]`` [1].\n")
            n4.write_text("## Results\n\nEach block maps a `[32, 128]` feature tensor via `weights[5, 8]` and ``arr[3, 4]`` [1].\n")
            r4 = subprocess.run([sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(o4), "--new", str(n4)], text=True, capture_output=True)
            self.assertEqual(r4.returncode, 1)
            self.assertEqual(ci.parse_citations(o4.read_text()), [1])
            t0 = time.monotonic()
            _ = an._inline_code_spans(" ".join("`" * k for k in range(1, 200)))
            self.assertLess(time.monotonic() - t0, 0.2)

        # A-B5: Real citations after decimals/percentages (`3.5% [2, 5]`, `Python 3.10 [1, 4]`, `12.4% [8–15]`) are NOT swallowed;
        # explicit summary-stat cues with intervening words (`Median survival was 45 ms [32, 58]`) ARE preserved as intervals
        self.assertEqual(ci.parse_citations("Accuracy improved by 3.5% [2, 5]. Pipeline used Python 3.10 [1, 4] and 12.4% [8–15]."), [2, 5, 1, 4] + list(range(8, 16)))
        self.assertEqual(ci.parse_citations("Median survival was 45 ms [32, 58]. Mean accuracy was 68.5% [50, 80]."), [])
        self.assertEqual(set(an.extract_numbers_with_context("Accuracy improved by 3.5% [2, 5].").keys()), {"3.5%"})
        self.assertEqual(set(an.extract_numbers_with_context("Median survival was 45 ms [32, 58].").keys()), {"45", "32", "58"})

        # A-B7: Brand-new Notes-only `--old-supp /dev/null` keeps pre-existing external Supplementary Tables PRE-EXISTING
        # while still hard-blocking newly added missing pointers and missing targets within defined families
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            ht_old, ht_new_ok, ht_new_bad, s_notes = td / "ht_old.md", td / "ht_ok.md", td / "ht_bad.md", td / "SUPP.md"
            ht_old.write_text("## Results\n\nSee Supplementary Tables 1–3 for data.\n")
            ht_new_ok.write_text("## Results\n\nSee Supplementary Tables 1–3 and Supplementary Note 1.\n")
            ht_new_bad.write_text("## Results\n\nSee Supplementary Tables 1–3 and Supplementary Notes 1 and 2.\n")
            s_notes.write_text("## Supplementary Note 1\n\nArchived details.\n")
            r_ok = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(ht_old), "--new", str(ht_new_ok), "--old-supp", "/dev/null", "--supp", str(s_notes)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            self.assertTrue(json.loads(r_ok.stdout)["preexisting"])
            r_bad = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(ht_old), "--new", str(ht_new_bad), "--old-supp", "/dev/null", "--supp", str(s_notes)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_bad.returncode, 1)
            self.assertIn("Supplementary Note 2", " ".join(json.loads(r_bad.stdout)["blockers"]))

        # A-M1, A-m1..m3, B-M2, B-m1: `$`-initial sentences, bare math funcs/pipes, ref-defs in audit_numbers,
        # nested-brace PVAL_RE, spaced en-dashes in preflight_recommendations, and baseline-diffed used_before_defined
        latex_sents = "First sentence held across cohorts. $R^2$ reached 0.85 across hosts. $P < 10^{-5}$ confirmed robustness."
        self.assertEqual(len(ci.split_sentences(latex_sents)), 3)
        self.assertEqual(ci.split_sentences(latex_sents), an.split_sentences(latex_sents))
        self.assertEqual(ci.find_unbalanced_markup("Formula $2 log(x) + 3 exp(y)$ and |WGS|$500|$R^2=0.9$| held.\n"), [])
        self.assertEqual(an.extract_numbers_with_context("Clean 42%.\n\n[1]: ./tables/table_2.tsv \"Dataset 2024\"\n[t2]: ./data/run_99.csv\n"), {"42%": ["Clean 42%."]})
        self.assertEqual(len(ci.PVAL_RE.findall(r"Significance held ($p_{\text{adj}} < 0.05$, $p_{\text{adj}}$ < 0.01).")), 2)

        sp_en_doc = "## Results\n\nResult – caveat – held across cohorts.\n"
        hyg_en = ci.check_hygiene(sp_en_doc, sp_en_doc)
        rec_en = ci.preflight_recommendations(hyg_en, has_supp=True)
        self.assertTrue(rec_en["pass3_humanizer"].startswith("SURGICAL (2 spaced en-dash"))

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            u_old, u_new = td / "uo.md", td / "un.md"
            u_old.write_text("## Results\n\nClean.\n\n## Methods\n\nWe fit OLS here.\n\nOrdinary least squares (OLS) details.\n")
            u_new.write_text("## Results\n\nClean prose.\n\n## Methods\n\nWe fit OLS here.\n\nOrdinary least squares (OLS) details.\n")
            r_u = subprocess.run([sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(u_old), "--new", str(u_new)], text=True, capture_output=True)
            self.assertEqual(r_u.returncode, 0)
            self.assertTrue(any("(pre-existing)" in w and "OLS" in w for w in json.loads(r_u.stdout)["warnings"]))

    def test_v191_round7_fixes_and_edge_cases(self):
        import time

        # B1: Prose nouns `range`/`interval` before citations (`phage host range [1, 2]`, `confidence interval [1, 2, 3]`)
        # stay citations, while explicit interval expressions (`range: [12, 18]`, `(range [12, 18])`, `95% CI [12, 18]`) stay intervals
        self.assertEqual(
            ci.parse_citations("Models predict phage host range [1, 2], broad host range [3–5], and confidence interval [6, 7, 8]."),
            [1, 2, 3, 4, 5, 6, 7, 8],
        )
        self.assertEqual(
            ci.parse_citations("Observed (range [12, 18]), range: [20, 30], range = [40, 50], median 45, range [32, 58], and 95% CI [10, 20]."),
            [],
        )
        self.assertEqual(set(an.extract_numbers_with_context("Models predict phage host range [1, 2].").keys()), set())

        # B2: Multi-element bracketed thousands intervals (`[1,200, 1,450]`, `[50, 1,200]`, `[1,100–110,150]`) are NOT phantom citations
        self.assertEqual(
            ci.parse_citations("Median 1,325 [1,200, 1,450] genes; counts [50, 1,200] and [1,100–110,150] [1]."),
            [1],
        )
        b2_nums = an.extract_numbers_with_context("Median 1,325 [1,200, 1,450] genes; counts [50, 1,200] and [1,100–110,150] [1].")
        for tok in ("1325", "1200", "1450", "50", "1100", "110150"):
            self.assertIn(tok, b2_nums)

        # B3: Plural cross-refs followed by prepositions, participles, `(n = ...)`, or `in Supplementary Information` keep 2nd target
        for s, exp in [
            ("Distributions appear in Figs. 1 and 2 across all 12 phyla.", {"Fig. 1", "Fig. 2"}),
            ("Metrics appear in Supplementary Tables 1 and 2 with per-strain metrics.", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("See Figs. 1 and 2 (n = 128 phages) and Figs. 3 and 4 (128 phages).", {"Fig. 1", "Fig. 2", "Fig. 3", "Fig. 4"}),
            ("See Supplementary Tables S1 and S2 showing rates.", {"Supplementary Table 1", "Supplementary Table 2"}),
            ("See Figs. 1a and 2b across cohorts and Supplementary Notes 1 and 2 below.", {"Fig. 1", "Fig. 2", "Supplementary Note 1", "Supplementary Note 2"}),
            ("See Supplementary Tables 1 and 2 in Supplementary Information and Figs. 1, 2, and 3 across all cohorts.", {"Supplementary Table 1", "Supplementary Table 2", "Fig. 1", "Fig. 2", "Fig. 3"}),
        ]:
            self.assertEqual(ci.extract_xref_bases(s), exp, msg=s)
        self.assertEqual(set(an.extract_numbers_with_context("Figs. 1 and 2 (n = 128 phages).").keys()), {"128"})

        # B4: `--old-supp /dev/null` keeps baseline external Supplementary Tables PRE-EXISTING even when new Supplement adds an overflow Table
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            b_old, b_new, s_new = td / "bo.md", td / "bn.md", td / "sn.md"
            b_old.write_text("## Results\n\nSee Supplementary Tables 1–3.\n")
            b_new.write_text("## Results\n\nSee Supplementary Tables 1–3, Supplementary Note 1, and Supplementary Table 4.\n")
            s_new.write_text("## Supplementary Note 1\n\nNotes.\n\n## Supplementary Table 4\n\nOverflow.\n")
            r_b4 = subprocess.run(
                [sys.executable, str(INTEG_SCRIPT), "--json", "--old", str(b_old), "--new", str(b_new), "--old-supp", "/dev/null", "--supp", str(s_new)],
                text=True, capture_output=True,
            )
            self.assertEqual(r_b4.returncode, 0, r_b4.stdout + r_b4.stderr)
            self.assertEqual(json.loads(r_b4.stdout)["blockers"], [])

        # B5: Styled unit-bearing & HTML-wrapped ranges never flip the 2nd endpoint's sign
        self.assertEqual(
            set(an.extract_numbers_with_context("**10 kb**–20 kb, **10mM**–20mM, `10kb`–20kb, <b>10</b>–20, <strong>0.5</strong>–0.9").keys()),
            {"10", "20", "10mM", "20mM", "10kb", "20kb", "0.5", "0.9"},
        )

        # B6: Greek `μ` (U+03BC), attached units (`45ms`), 7+ char units (`genomes`), and degenerate `[15, 15]` preserved as intervals
        b6_s = "Median 45 \u03bcm [32, 58], median 45ms [32, 58], median 45 genomes [32, 58], and median 15 [15, 15] held [1]."
        self.assertEqual(ci.parse_citations(b6_s), [1])
        for tok in ("45", "32", "58", "45ms", "15"):
            self.assertIn(tok, an.extract_numbers_with_context(b6_s))

        # M1: Escaped `\$$x$` never triggers unbalanced_display_math or wipes intervening citations
        esc_d = "## Results\n\nPara 1 costs \\$$x$ per run [1].\n\nPara 2 confirms prior work [2].\n\nPara 3 costs \\$$y$ per run [3].\n"
        self.assertEqual(ci.find_unbalanced_markup(esc_d), [])
        self.assertEqual(ci.parse_citations(esc_d), [1, 2, 3])

        # M2: `skip_short` plurals (`CIs`) and dual singular/plural acronym definitions (`AUC`/`AUCs`, `SNPs`/`SNP`) do not false-flag
        acr_m2 = (
            "## Abstract\n\n"
            "Area under the curve (AUC) and single-nucleotide polymorphisms (SNPs) had 95% CI.\n\n"
            "## Results\n\n"
            "Areas under the curve (AUCs), single-nucleotide polymorphism (SNP) calls, and confidence intervals (CIs) matched.\n"
        )
        self.assertEqual(ci.check_acronyms(acr_m2, acr_m2)["used_before_defined"], [])

        # A-m1..m5 & B-m1: MD_REF_DEF_RE parity, `$50 for *$f(x) = [a, b)$*`, bisect span lookup speed, LaTeX `\le`/`\leq` PVAL_RE,
        # `\``foo[1]` CommonMark escape, bare Greek math `$2 * alpha$`, and Pass 3 SURGICAL wording
        ref_num = "## Results\n\n[1]: 0.95 held.\n"
        self.assertEqual(ci.compute_density(ref_num)["body_sentences"], an.prose_metrics(ref_num, body_only=True)["sentences"])
        self.assertEqual(ci.find_unbalanced_markup("Cost was $50 for *$f(x) = [a, b)$* and $50-$k$ and $2 * alpha$.\n"), [])
        self.assertEqual(len(ci.PVAL_RE.findall(r"Both $P \le 0.05$ and $P_{\text{adj}} \leq 0.01$ and $P \ge 0.10$ held.")), 3)
        self.assertEqual(ci.parse_citations(r"\``foo[1]` and ``bar\`` [2]."), [2])
        self.assertIn("1", an.extract_numbers_with_context(r"\``foo[1]` and ``bar\`` [2]."))
        t0 = time.monotonic()
        many_spans = " ".join("`x`" for _ in range(5000)) + " " + " ".join("[1]" for _ in range(1000))
        _ = an._strip_citations_preserving_intervals(many_spans)
        self.assertLess(time.monotonic() - t0, 0.3)
        rec_en = ci.preflight_recommendations(ci.check_hygiene("## Results\n\nResult – caveat – held.\n", "## Results\n\nResult – caveat – held.\n"), has_supp=True)
        self.assertIn("scan body for structural tells on first polish", rec_en["pass3_humanizer"])

    def test_v192_round8_fixes_and_edge_cases(self):
        # B1: CommonMark underscore emphasis (`__84.7%__`, `_P < 0.001_`, `_0.0042_`, `_10 kb_–_20 kb_`) extracted while
        # snake_case identifiers (`step_1`, `log_2`, `v1_2`, `1_000`, `gene_10_a`, `a__10`) stay excluded
        self.assertEqual(
            set(an.extract_numbers_with_context("Accuracy reached __84.7%__ (_P < 0.001_), _0.0042_, _10 kb_–_20 kb_, __13.6–37.5%__.").keys()),
            {"84.7%", "0.001", "0.0042", "10", "20", "13.6%", "37.5%"},
        )
        self.assertEqual(
            set(an.extract_numbers_with_context("Identifiers step_1, log_2, v1_2, 1_000, gene_10_a, a__10, 10_foo, 10__foo.").keys()),
            set(),
        )
        self.assertEqual(ci._count_inline_numbers("We found _0.0042_ enrichment in _10 kb_ windows and step_1 log_2."), 2)

        # B2: Spelled-out statistical intervals (`95% confidence interval [12, 18]`, `interquartile range [12, 18]`,
        # `credible interval [12, 18]`, `prediction interval [12, 18]`) and `median (IQR) 45 [32, 58]` / `median, 45 [32, 58]`
        b2_ok = (
            "We observed 95% confidence interval [12, 18], interquartile range [14, 22], credible interval [5, 9], "
            "prediction interval [20, 30], median (IQR) 45 [32, 58], and median, 45 [32, 58] [1]."
        )
        self.assertEqual(ci.parse_citations(b2_ok), [1])
        b2_nums = an.extract_numbers_with_context(b2_ok)
        for tok in ("12", "18", "14", "22", "5", "9", "20", "30", "45", "32", "58"):
            self.assertIn(tok, b2_nums)
        # Host range stays citation
        self.assertEqual(ci.parse_citations("Phage host range [1, 2] and broad range [3, 4]."), [1, 2, 3, 4])

        # B3: LaTeX braced-unit ranges never flip the upper bound's sign to negative
        self.assertEqual(
            set(an.extract_numbers_with_context(r"$10\text{ kb}–20\text{ kb}$, $10\,\mathrm{ms}-20\,\mathrm{ms}$, $10^{\circ}\text{C}–20^{\circ}\text{C}$, $10^{3}\text{ bp}–10^{5}\text{ bp}$").keys()),
            {"10", "20", "1e3", "1e5"},
        )

        # B4: Unambiguous `S\d+` / non-unit panels (`2b`), general transitive verbs + determiners, `-ly` adverbs + verbs, `each`/`not`
        for s, exp in [
            ("Figs. 1 and 2 characterize the results.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1 and 2 clearly show the results.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1 and 2 each report accuracy.", {"Fig. 1", "Fig. 2"}),
            ("Supplementary Figs. S1 and S2 contrast the replicates.", {"Supplementary Fig. 1", "Supplementary Fig. 2"}),
            ("Fig. 1a and 2b characterize the distribution.", {"Fig. 1", "Fig. 2"}),
            ("Supplementary Tables 1–3 and 5–7 benchmark this.", {"Supplementary Table 1", "Supplementary Table 2", "Supplementary Table 3", "Supplementary Table 5", "Supplementary Table 6", "Supplementary Table 7"}),
            ("Analysis of Supplementary Tables 1 and 2 details the cohorts.", {"Supplementary Table 1", "Supplementary Table 2"}),
        ]:
            self.assertEqual(ci.extract_xref_bases(s), exp, msg=s)
            self.assertEqual(an.extract_numbers_with_context(s), {}, msg=s)
        # Ambiguous plural noun after count still rejected
        self.assertEqual(ci.extract_xref_bases("Tables 1 and 5 details were omitted; Tables 1–2, and 3 negative controls were excluded."), {"Table 1", "Table 2"})

        # B5: Nested backticks inside LaTeX math merge cleanly so `bisect_right` never strips brackets inside math
        nested_m = r"$$\text{``low'' vs ``high'' over } [1, 2]$$ and $f(\text{``a''}, \text{``b''}) [3, 4]$ [5]."
        self.assertEqual(ci.parse_citations(nested_m), [5])
        nested_nums = an.extract_numbers_with_context(nested_m)
        for tok in ("1", "2", "3", "4"):
            self.assertIn(tok, nested_nums)

        # M1: All inline-code call sites in `check_integrity.py` honor multi-backtick spans and escaped `\``
        self.assertEqual(ci.extract_xref_bases("We ran ``a`b`` in Fig. 1 and ``c`d`` in Fig. 2."), {"Fig. 1", "Fig. 2"})
        self.assertEqual(ci.extract_xref_bases(r"We escaped \` before Fig. 1 and ran `code` in Fig. 2."), {"Fig. 1", "Fig. 2"})
        self.assertEqual(ci.count_em_dashes_prose(r"We escaped \` before — and ran `code`."), (1, [1]))

        # M2: `PVAL_RE` matches `_P_ < 0.05`, `<i>P</i> = 0.001`, `<em>p</em> < 0.05`, and `*P<sub>adj</sub>* < 0.05`
        p_s = "Significance held (_P_ = 0.001, _p_ < 0.05, <i>P</i> = 0.001, <em>p</em> < 0.05, *P<sub>adj</sub>* < 0.05)."
        self.assertEqual(len(ci.PVAL_RE.findall(p_s)), 5)

        # m1..m4: Line-anchored ``` fence, bare URL / snake_case xref exclusion, bold lead-in sentence split, `` `foo\`` `` & `$50+$x$`
        mid_fence = '```python\nsep = "```"\n```\n\nReal prose 42.5% [1] (Fig. 1).\n'
        self.assertEqual(ci.parse_citations(mid_fence), [1])
        self.assertEqual(ci.extract_xref_bases(mid_fence), {"Fig. 1"})
        self.assertEqual(set(an.extract_numbers_with_context(mid_fence).keys()), {"42.5%"})
        self.assertEqual(ci.extract_xref_bases("See https://example.org/Fig1.png and Table2_summary.tsv (Fig. 3)."), {"Fig. 3"})
        bold_lead = "**Lead-in heading.** Next sentence follows cleanly."
        self.assertEqual(ci.split_sentences(bold_lead), ["**Lead-in heading.**", "Next sentence follows cleanly."])
        self.assertEqual(an.split_sentences(bold_lead), ci.split_sentences(bold_lead))
        self.assertEqual(ci._inline_code_spans(r"`foo\``"), [])
        self.assertEqual(ci.find_unbalanced_markup("Cost was $50+$x$ ($P < 0.01$).\n"), [])

    def test_v193_round9_fixes_and_edge_cases(self):
        import time

        # B1: Escaped backtick run `\`` or `\``` ` must not raise KeyError in `_inline_code_spans`
        for txt in (
            "## Results\n\nWe escaped literal \\`` quotes in the parser (42.5%) [1].\n",
            "## Results\n\nWe escaped \\``` and kept 15.2% [2].\n",
        ):
            self.assertEqual(ci._inline_code_spans(txt), [])
            self.assertEqual(an._inline_code_spans(txt), [])
            self.assertTrue(ci.parse_citations(txt))
            self.assertTrue(an.extract_numbers_with_context(txt))

        # B2: CommonMark underscore-emphasized powers of 10 (`_10⁻⁵_`, `_10^{-5}_`, `_10<sup>-5</sup>_`, `_10⁻⁵–10⁻³%_`)
        self.assertEqual(
            set(an.extract_numbers_with_context("_10⁻⁵_, _10^{-6}_, _10<sup>-7</sup>_, __10⁻⁸__, _10⁻⁵–10⁻³%_.").keys()),
            {"1e-5", "1e-6", "1e-7", "1e-8", "1e-5%", "1e-3%"},
        )
        self.assertEqual(an.extract_numbers_with_context("Identifier foo_10⁻⁵ only."), {})
        self.assertEqual(ci._count_inline_numbers("Threshold _10<sup>-5</sup>_ and _10⁻⁵_ and _10^{-5}_."), 3)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            o2, n2_mut, n2_ok = td / "o2.md", td / "n2_mut.md", td / "n2_ok.md"
            o2.write_text("## Results\n\nSignificance reached _P_ < _10⁻⁵_ and _10^{-4}_.\n")
            n2_mut.write_text("## Results\n\nSignificance reached _P_ < _10⁻⁸_ and _10^{-4}_.\n")
            n2_ok.write_text("## Results\n\nSignificance reached *P* < *10⁻⁵* and *10^{-4}*.\n")
            r_mut = subprocess.run([sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(o2), "--new", str(n2_mut)], text=True, capture_output=True)
            self.assertEqual(r_mut.returncode, 1)
            r_ok = subprocess.run([sys.executable, str(AUDIT_SCRIPT), "--strict-conservation", "--old", str(o2), "--new", str(n2_ok)], text=True, capture_output=True)
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)

        # B3: Underscore-emphasized cross-refs & Supplement headings/captions (`_Fig. 1_`, `### __Supplementary Note 1__:`, `___Table S1___:`)
        b3_prose = "See _Fig. 1_, __Fig. 2a__, _Supplementary Table 1_, and ___Supplementary Note 1___ (not my_Fig1_data or Fig3_panelA)."
        self.assertEqual(
            ci.extract_xref_bases(b3_prose),
            {"Fig. 1", "Fig. 2", "Supplementary Table 1", "Supplementary Note 1"},
        )
        self.assertEqual(an.extract_numbers_with_context(b3_prose), {})
        b3_supp = (
            "### __Supplementary Note 1__: Detailed stats\n\nBody.\n\n"
            "__Table S1__: Summary metrics.\n\n"
            "_Supplementary Table 2_: Per-host metrics.\n\n"
            "___Supplementary Table 3___: Full matrix.\n"
        )
        self.assertEqual(
            ci.find_missing_supp_targets(
                {"Supplementary Note 1", "Supplementary Table 1", "Supplementary Table 2", "Supplementary Table 3"},
                b3_supp,
            ),
            [],
        )

        # B4: Lab units (`PFU/mL`, `CFU/mL`, `rpm`, `IU/mL`, `kPa`) extracted intact; unlisted units & snake_case never backtrack-truncate
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            o4, n4 = td / "o4.md", td / "n4.md"
            o4.write_text("## Methods\n\nPhage stocks at 10⁸PFU/mL were spun at 10,000rpm (50kPa, 100IU/mL, 10⁶CFU/mL).\n")
            n4.write_text("## Methods\n\nPhage stocks at 10⁶PFU/mL were spun at 10,500rpm (50kPa, 100IU/mL, 10⁶CFU/mL).\n")
            r4 = subprocess.run([sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(o4), "--new", str(n4)], text=True, capture_output=True)
            self.assertEqual(r4.returncode, 1)
        self.assertEqual(
            an.extract_numbers_with_context("Tokens 10,000_reads, 10,000,000_reads, 10,000.5_reads, 10,000foo, 1,000th, 10^8_foo, 10^{8}_foo, 2×10^8_foo, 10^8widgets, 1e-5_foo."),
            {},
        )
        self.assertEqual(
            ci._count_inline_numbers("Tokens 10,000_reads, 10,000,000_reads, 10,000.5_reads, 1,000th, 10^8_foo, 10^{8}_foo, 2×10^8_foo, 1e-5_foo."),
            0,
        )

        # B5: Oxford-comma unambiguous targets after subpanel collapse (`Fig. 1a, b, and 2a show...`, `Figs. 1a, b, and S2 show...`)
        for s, exp in [
            ("Fig. 1a, b, and 2a show the response.", {"Fig. 1", "Fig. 2"}),
            ("Figs. 1a, b, and S2 show the response.", {"Fig. 1", "Supplementary Fig. 2"}),
            ("Supplementary Tables 1a, b, and S3 confirm this.", {"Supplementary Table 1", "Supplementary Table 3"}),
        ]:
            self.assertEqual(ci.extract_xref_bases(s), exp, msg=s)
            self.assertEqual(an.extract_numbers_with_context(s), {}, msg=s)
        self.assertEqual(ci.extract_xref_bases("Tables 1–2, and 3 negative controls were excluded."), {"Table 1", "Table 2"})

        # M1: Unit guard before whitespace stops `Figs. 1 and 5g dissolve the pellet` / `Figs. 1 and 5g rapidly confirm the hypothesis`
        m1_s = "Figs. 1 and 5g dissolve the pellet, while Figs. 1 and 5g rapidly confirm the assay."
        self.assertEqual(ci.extract_xref_bases(m1_s), {"Fig. 1"})
        self.assertIn("5g", an.extract_numbers_with_context(m1_s))
        self.assertEqual(ci.extract_xref_bases("Figs. 1a and 2g show the trend."), {"Fig. 1", "Fig. 2"})

        # m1..m4: Column-0 triple-backtick inline code, linear `_strip_commonmark_code_spans`, underscore intervals/symbols/sentences, `--` ranges
        col0_code = "```code``` runs first.\n\nReal 42.5% [1] (Fig. 1).\n"
        self.assertEqual(ci.parse_citations(col0_code), [1])
        self.assertEqual(ci.extract_xref_bases(col0_code), {"Fig. 1"})
        self.assertEqual(set(an.extract_numbers_with_context(col0_code).keys()), {"42.5%"})

        t0 = time.monotonic()
        _ = ci._strip_commonmark_code_spans(" ".join("`" * k for k in range(1, 300)))
        self.assertLess(time.monotonic() - t0, 0.2)

        m3_iv = "We saw median _15_ [12, 18], _median_ 15 [12, 18], __CI__ [12, 18], mean 15 ± 2 [12, 18], and median $15$ [12, 18] [1]."
        self.assertEqual(ci.parse_citations(m3_iv), [1])
        self.assertEqual(set(an.extract_numbers_with_context("Fit gave _R_^2 = 0.85, _R_<sup>2</sup> = 0.90, _R_² = 0.91.").keys()), {"0.85", "0.90", "0.91"})
        self.assertEqual(ci._count_inline_numbers("Fit gave _R_^2 = 0.85 and _R_<sup>2</sup> = 0.90."), 2)
        self.assertEqual(ci.split_sentences("_E. coli._ Next sentence. __Significant.__ Follows across _S._ Typhimurium."), ["_E. coli._", "Next sentence.", "__Significant.__", "Follows across _S._ Typhimurium."])
        self.assertEqual(an.split_sentences("_E. coli._ Next sentence. __Significant.__ Follows across _S._ Typhimurium."), ci.split_sentences("_E. coli._ Next sentence. __Significant.__ Follows across _S._ Typhimurium."))

        # m4: ASCII double-hyphen positive ranges (`10--20%`, `10--20`) without corrupting negative-to-negative `-10.0--2.5%`
        self.assertEqual(
            set(an.extract_numbers_with_context("Accuracy spanned 10--20% across 3--5 folds (delta -10.0--2.5%).").keys()),
            {"10%", "20%", "3", "5", "-10.0%", "-2.5%"},
        )

    def test_v194_round10_fixes_and_edge_cases(self):
        import time

        # B1: Distributed `-fold` chain stays O(N) on long adversarial failing and matching chains
        t0 = time.monotonic()
        _ = an.preprocess_for_numbers("1-, " * 4000 + "and 2-foo")
        _ = an.preprocess_for_numbers("1-, " * 4000 + "and 2-fold")
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertEqual(
            set(an.extract_numbers_with_context("Gains were 2.3-, 3.4-, and 4.5-fold (10³- to 10⁴-fold).").keys()),
            {"2.3x", "3.4x", "4.5x", "1e3x", "1e4x"},
        )

        # B2 & B3: Half-open interval regex, SCI_RE, _INLINE_NUM_RE, and _CURRENCY_RE stay O(N) on long comma chains
        t1 = time.monotonic()
        _ = ci._check_markup_issues_in_span("[1" + ",111" * 3000 + ", x)")
        _ = list(an.SCI_RE.finditer("1" + ",111" * 5000 + "a"))
        _ = list(ci._INLINE_NUM_RE.finditer("1" + ",111" * 5000 + "th"))
        _ = ci._strip_inline_math_and_currency("$1" + ",111" * 3000 + "a")
        self.assertLess(time.monotonic() - t1, 0.5)

        # B4: Valid scientific half-open intervals with SI/lab units and HTML superscripts must not hard-block
        b4_doc = (
            "## Results\n\n"
            "Bins covered [0, 24 h), [0, 100 °C), [0, 10^5 PFU/mL), [0, 100 Hz), "
            "[0, 100 kPa), [0, 1000 rpm), [0, 50 MB), [0, 7 d), and [10<sup>-6</sup>, 10<sup>-3</sup>).\n"
        )
        self.assertEqual(ci.find_unbalanced_markup(b4_doc), [])
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            o4, n4 = td / "o4.md", td / "n4.md"
            o4.write_text("## Results\n\nBins covered 0 to 24 h.\n")
            n4.write_text(b4_doc)
            r4 = subprocess.run([sys.executable, str(INTEG_SCRIPT), "--old", str(o4), "--new", str(n4)], text=True, capture_output=True)
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)

        # B5: ASCII `--` ranges with attached units, negative exponents, leading dots, and bold/math wrappers never negate right bound
        for expr, exp in [
            ("10%--20%", {"10%", "20%"}),
            ("10kb--20kb", {"10kb", "20kb"}),
            ("10^-5--10^-3", {"1e-5", "1e-3"}),
            ("1e-5--1e-3", {"1e-5", "1e-3"}),
            ("$10^{-5}--10^{-3}$", {"1e-5", "1e-3"}),
            ("1.5×10^-3--2.5×10^-3", {"1.5e-3", "2.5e-3"}),
            ("10×--20×", {"10x", "20x"}),
            (".1--.5%", {"0.1%", "0.5%"}),
            ("**10**--20%", {"10", "20%"}),
            ("-10.0--2.5%", {"-10.0%", "-2.5%"}),
            ("-5--2", {"-5", "-2"}),
        ]:
            self.assertEqual(set(an.extract_numbers_with_context(expr).keys()), exp, msg=expr)

        # M1: `%` immediately outside closing math/emphasis (`$45.2$%`, `**45.2**%`, `_45.2_%`, `$10–20$%`, `*10*–*20*%`) stays attached
        self.assertEqual(set(an.extract_numbers_with_context("$45.2$%, **31.4**%, _12.8_%, <b>9.5</b>%, $10–20$%, *30*–*40*%.").keys()), {"45.2%", "31.4%", "12.8%", "9.5%", "10%", "20%", "30%", "40%"})
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            om, nm = td / "om.md", td / "nm.md"
            om.write_text("## Results\n\nAccuracy reached $45.2$% across *10*–*20*%.\n")
            nm.write_text("## Results\n\nAccuracy reached 45.2% across 10–20%.\n")
            rm = subprocess.run([sys.executable, str(AUDIT_SCRIPT), "--strict-no-add", "--old", str(om), "--new", str(nm)], text=True, capture_output=True)
            self.assertEqual(rm.returncode, 0, rm.stdout + rm.stderr)

        # Minors #1, #2, #4, #5, #7: `[1[2]]` parity, >4300-digit int safety, `$O^{2–}$` en-dash charge, 4-backtick outer fence, bisect xref overlap
        nested_b = "## Results\n\nNested bracket [1[2]] held.\n"
        self.assertEqual(ci.compute_density(nested_b)["body_words"], an.prose_metrics(nested_b, body_only=True)["words"])

        huge_d = "9" * 5000
        huge_doc = f"## Results\n\nHuge [{huge_d}] Fig. {huge_d} 10^{huge_d}.\n"
        self.assertEqual(ci.parse_citations(huge_doc), [])
        self.assertEqual(ci.extract_xref_bases(huge_doc), set())
        _ = an.extract_numbers_with_context(huge_doc)

        self.assertEqual(set(an.extract_numbers_with_context("Ion $O^{2–}$ reached 0.85.").keys()), {"0.85"})
        self.assertEqual(an.preprocess_for_numbers("Ion $O^{2–}$ reached 0.85.").strip(), "Ion $O$ reached 0.85.")
        self.assertEqual(ci._count_inline_numbers("Ion $O^{2–}$ reached 0.85."), 1)

        fence4 = "````markdown\n```python\nx = 999\n```\n````\n\nReal 42.5% [1].\n"
        self.assertEqual(ci.parse_citations(fence4), [1])
        self.assertEqual(set(an.extract_numbers_with_context(fence4).keys()), {"42.5%"})
        self.assertEqual(len(ci.iter_paragraphs(fence4)), len(an.iter_paragraphs(fence4)))


if __name__ == "__main__":
    unittest.main()
