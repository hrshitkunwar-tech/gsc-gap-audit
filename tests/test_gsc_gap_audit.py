"""Tests for gsc_gap_audit. Run: python3 -m unittest discover -s tests"""

import contextlib
import csv
import gzip
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import gsc_gap_audit as g  # noqa: E402

SAMPLE = os.path.join(ROOT, "sample", "Queries.csv")
HEADER = ["Top queries", "Clicks", "Impressions", "CTR", "Position"]


class Tmp(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = self._dir.name

    def tearDown(self):
        self._dir.cleanup()

    def write(self, name, rows=None, text=None, encoding="utf-8"):
        path = os.path.join(self.dir, name)
        if text is not None:
            with open(path, "w", encoding=encoding) as f:
                f.write(text)
        else:
            with open(path, "w", newline="", encoding=encoding) as f:
                csv.writer(f).writerows(rows)
        return path

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = g.main(list(argv))
        return code, out.getvalue()


class Numbers(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(g.num("1,234"), 1234)
        self.assertEqual(g.num("3.18%"), 3.18)
        self.assertEqual(g.num("7,4"), 7.4)
        self.assertEqual(g.num("1.234,5"), 1234.5)
        self.assertEqual(g.num("1,69 %"), 1.69)
        self.assertEqual(g.num(""), 0.0)
        self.assertEqual(g.num("-"), 0.0)


class ReadQueries(Tmp):
    def test_sample_reads(self):
        rows = g.read_queries(SAMPLE)
        self.assertEqual(len(rows), 38)
        self.assertEqual(rows[0].query, "larkspur scheduling")

    def test_bom_and_comma_in_query(self):
        path = self.write("q.csv", text="Top queries,Clicks,Impressions,CTR,"
                          "Position\n\"invoice template, free\",88,5200,"
                          "1.69%,7.4\n", encoding="utf-8-sig")
        rows = g.read_queries(path)
        self.assertEqual(rows[0].query, "invoice template, free")
        self.assertEqual(rows[0].impressions, 5200)

    def test_empty_and_header_only_fail_cleanly(self):
        with self.assertRaises(SystemExit):
            g.read_queries(self.write("e.csv", text=""))
        with self.assertRaises(SystemExit):
            g.read_queries(self.write("h.csv", rows=[HEADER]))
        with self.assertRaises(SystemExit) as ctx:
            g.read_queries(os.path.join(self.dir, "missing.csv"))
        self.assertIn("does not exist", str(ctx.exception))

    def test_comparison_export_uses_current_period(self):
        path = self.write("c.csv", rows=[
            ["Top queries", "Last 28 days Clicks", "Previous 28 days Clicks",
             "Last 28 days Impressions", "Previous 28 days Impressions",
             "Last 28 days CTR", "Previous 28 days CTR",
             "Last 28 days Position", "Previous 28 days Position"],
            ["invoice template", 88, 70, 5200, 4100, "1.69%", "1.7%",
             "7.4", "9.9"]])
        warnings = []
        row = g.read_queries(path, warnings)[0]
        self.assertEqual((row.clicks, row.impressions, row.position),
                         (88, 5200, 7.4))
        self.assertTrue(any("comparison" in w for w in warnings))

    def test_decimal_comma_locale(self):
        path = self.write("de.csv", text="Häufigste Suchanfragen,Klicks,"
                          "Impressionen,CTR,Position\ninvoice template,88,"
                          "5200,\"1,69 %\",\"7,4\"\n")
        self.assertEqual(g.read_queries(path)[0].position, 7.4)

    def test_unrecognised_columns_fail_loudly(self):
        path = self.write("x.csv", rows=[["a", "b", "c", "d", "e"],
                                         ["q", 900, 5, "1%", "3"]])
        with self.assertRaises(SystemExit):
            g.read_queries(path)

    def test_ui_row_cap_warns(self):
        rows = [HEADER] + [[f"q{i} thing", 1, 10, "10%", "9"]
                           for i in range(g.UI_ROW_CAP)]
        warnings = []
        g.read_queries(self.write("cap.csv", rows=rows), warnings)
        self.assertTrue(any("caps exports" in w for w in warnings))


class Pages(Tmp):
    def test_fragments_and_duplicates_are_one_url(self):
        path = self.write("p.csv", rows=[
            ["query", "page", "clicks", "impressions", "ctr", "position"],
            ["late fee", "https://x.test/late#t", 1, 100, 0.01, 5.0],
            ["late fee", "https://x.test/late", 1, 100, 0.01, 7.0],
            ["invoice", "https://x.test/a", 1, 300, 0.01, 6.0],
            ["invoice", "https://x.test/b", 1, 200, 0.01, 9.0]])
        pages = g.read_pages(path)
        self.assertEqual(len(pages["late fee"]), 1)
        self.assertAlmostEqual(pages["late fee"][0]["position"], 6.0)
        self.assertEqual(len(pages["invoice"]), 2)

    def test_page_first_column_order(self):
        path = self.write("p.csv", rows=[
            ["page", "query", "clicks", "impressions", "ctr", "position"],
            ["https://x.test/a", "invoice", 1, 300, 0.01, 6.0],
            ["https://x.test/b", "invoice", 1, 200, 0.01, 9.0]])
        self.assertEqual(len(g.read_pages(path)["invoice"]), 2)

    def test_ui_pages_export_is_refused(self):
        path = self.write("Pages.csv", rows=[
            ["Top pages", "Clicks", "Impressions", "CTR", "Position"],
            ["https://x.test/", 5, 50, "10%", "2.0"]])
        with self.assertRaises(SystemExit):
            g.read_pages(path)


class Coverage(Tmp):
    def test_tokens_keep_non_ascii(self):
        self.assertIn("über", g.tokens("über rechnung vorlage"))
        self.assertTrue(g.tokens("請求書 テンプレート"))

    def test_one_shared_word_is_not_coverage(self):
        covered = g.path_words(["https://x.test/templates/invoice"])
        self.assertTrue(g.is_covered("free invoice template", covered))
        self.assertFalse(g.is_covered("invoice number format", covered))

    def test_words_scattered_across_urls_are_not_coverage(self):
        covered = g.path_words(["https://x.test/shift-swap",
                                "https://x.test/when-i-work-alternatives"])
        self.assertFalse(g.is_covered("how does shift bidding work", covered))

    def test_host_words_do_not_count(self):
        covered = g.path_words(["https://invoice-app.test/pricing"])
        self.assertFalse(g.is_covered("invoice", covered))

    def test_theme_key_uses_most_frequent_words(self):
        rows = [g.Row("zebra crossing apple", 0, 10, 9.0),
                g.Row("zebra crossing fines", 0, 10, 9.0),
                g.Row("zebra stripes", 0, 10, 9.0)]
        keys = {t.key for t in g.themes(rows)}
        # alphabetical keying would have produced "apple crossing"
        self.assertEqual(keys, {"crossing zebra", "stripe zebra"})

    def test_sitemap_index_and_gzip_are_followed(self):
        child = os.path.join(self.dir, "post-sitemap.xml.gz")
        with gzip.open(child, "wb") as f:
            f.write(b"<urlset><url><loc>https://x.test/blog/late-payment"
                    b"</loc></url></urlset>")
        index = self.write("sitemap.xml", text="<sitemapindex><sitemap><loc>"
                           f"{child}</loc></sitemap></sitemapindex>")
        self.assertEqual(g.sitemap_urls(index),
                         ["https://x.test/blog/late-payment"])


class EndToEnd(Tmp):
    def test_sample_text_report(self):
        code, out = self.run_cli(SAMPLE)
        self.assertEqual(code, 0)
        self.assertIn("38 queries", out)
        self.assertIn("STRIKING DISTANCE", out)
        self.assertNotIn("larkspur login", out)  # position 1.0 is not "near"

    def test_truncation_is_announced(self):
        _, out = self.run_cli(SAMPLE, "--limit", "3")
        self.assertIn("21 queries", out)
        self.assertIn("top 3 shown", out)

    def test_brand_filter(self):
        _, out = self.run_cli(SAMPLE, "--brand", "larkspur",
                              "--min-position", "0")
        self.assertNotIn("larkspur", out.split("STRIKING")[1])

    def test_json_and_csv_and_md(self):
        sitemap = self.write("s.xml", text="<urlset><url><loc>https://l.test/"
                             "employee-scheduling-software</loc></url>"
                             "</urlset>")
        _, out = self.run_cli(SAMPLE, "--sitemap", sitemap, "--format", "json")
        data = json.loads(out)
        self.assertEqual(data["summary"]["queries"], 38)
        self.assertTrue(data["uncovered"])
        themes = {t["theme"] for t in data["uncovered"]}
        self.assertNotIn("employee scheduling", themes)
        _, out = self.run_cli(SAMPLE, "--format", "csv")
        rows = list(csv.reader(io.StringIO(out)))
        self.assertEqual(rows[0][0], "section")
        self.assertTrue(all(r[0] == "striking_distance" for r in rows[1:]))
        _, out = self.run_cli(SAMPLE, "--format", "md")
        self.assertTrue(out.startswith("# Search Console gap audit"))


if __name__ == "__main__":
    unittest.main()
