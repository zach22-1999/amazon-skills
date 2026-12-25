"""Pure SQP focus engine & offline HTML packer acceptance tests."""
from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import analyze_sqp_focus as sqp  # noqa: E402
import pack_html  # noqa: E402

EN_HEADERS = [
    "Search Query", "Search Query Volume",
    "Impressions: Total Count", "Impressions: ASIN Count", "Impressions: ASIN Share %",
    "Clicks: Total Count", "Clicks: ASIN Count", "Clicks: ASIN Share %",
    "Cart Adds: Total Count", "Cart Adds: ASIN Count", "Cart Adds: ASIN Share %",
    "Purchases: Total Count", "Purchases: ASIN Count", "Purchases: ASIN Share %",
]

ZH_HEADERS = [
    "搜索查询", "搜索查询量",
    "曝光量：总数", "曝光量：品牌计数",
    "点击量：总数", "点击量：品牌计数",
    "购物车添加：总数", "购物车添加：品牌计数",
    "购买量：总数", "购买量：品牌计数",
]


def write_csv(folder: Path, name: str, meta: str | None, headers: list[str], rows: list[list]) -> str:
    p = folder / name
    with p.open("w", encoding="utf-8-sig", newline="") as fh:
        if meta:
            fh.write(meta + "\n")
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)
    return str(p)


class TestSqpFocus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _en_row(self, q, vol, mi, oi, mc, oc, ma, oa, mp, op):
        def pct(a, b):
            return f"{a / b * 100:.2f}" if b else "0.00"
        return [q, vol, mi, oi, pct(oi, mi), mc, oc, pct(oc, mc), ma, oa, pct(oa, ma), mp, op, pct(op, mp)]

    def test_single_period_rules_and_pools(self):
        f = write_csv(
            self.dir, "w1.csv",
            'ASIN=["B0SYNTH1"],Reporting Range=["Weekly"],Select week=["Week 49 | 2026-11-29 - 2026-12-05 2026"]',
            EN_HEADERS,
            [
                # better: clicks 100, purchases 20 (buy rate 0.20 vs market 0.10 -> idx 2.0)
                self._en_row("good speaker", 10000, 10000, 1000, 1000, 100, 200, 40, 100, 20),
                # weaker with 0 purchases: clicks 40, purchases 0 -> MUST enter weaker pool
                self._en_row("zero buy speaker", 8000, 8000, 500, 800, 40, 160, 4, 80, 0),
                # low ctr (S3) & weak purchase (S4)
                self._en_row("weak ctr speaker", 9000, 9000, 1000, 900, 50, 180, 5, 90, 2),
                # thin sample: clicks 10 < 30 -> observe only
                self._en_row("thin speaker", 2000, 2000, 80, 200, 10, 40, 1, 20, 0),
            ],
        )
        res = sqp.analyze([{"file": f}], {"brand_aliases": ["abc"]})
        by_q = {r["query"]: r for r in res["board"]}

        # Single period -> S1 & S2 must be 数据不够
        for r in by_q.values():
            c = {x["rule"]: x for x in r["cells"]}
            self.assertEqual(c["S1"]["state"], sqp.THIN)
            self.assertEqual(c["S2"]["state"], sqp.THIN)

        self.assertEqual([r["query"] for r in res["better_keywords"]], ["good speaker"])
        self.assertEqual(by_q["good speaker"]["pool_tag"], "单期优势")
        self.assertIn("zero buy speaker", [r["query"] for r in res["weaker_keywords"]])
        self.assertIn("weak ctr speaker", [r["query"] for r in res["weaker_keywords"]])
        self.assertEqual(by_q["thin speaker"]["pool"], "观察")

        c_weak = {x["rule"]: x for x in by_q["weak ctr speaker"]["cells"]}
        self.assertEqual(c_weak["S3"]["state"], sqp.ACT)
        self.assertEqual(c_weak["S4"]["state"], sqp.ACT)
        self.assertIn("点击→加购", c_weak["S4"]["note"])

        # Export CSVs and check files exist
        out = self.dir / "out"
        sqp.export_outputs(res, out)
        for name in ("focus_summary.json", "比市场好的词.csv", "比市场弱的词.csv", "本周操作单.csv", "SQP诊断明细.csv"):
            self.assertTrue((out / name).exists())

    def test_two_periods_s1_s2_and_persistence(self):
        m1 = 'ASIN=["B0SYNTH1"],Reporting Range=["Weekly"],Select week=["Week 48 | 2026-11-22 - 2026-11-28 2026"]'
        m2 = 'ASIN=["B0SYNTH1"],Reporting Range=["Weekly"],Select week=["Week 49 | 2026-11-29 - 2026-12-05 2026"]'
        f1 = write_csv(self.dir, "w1.csv", m1, EN_HEADERS, [
            self._en_row("steady good", 10000, 10000, 1000, 1000, 100, 200, 40, 100, 20),
            self._en_row("demand surge", 10000, 10000, 1000, 1000, 100, 200, 20, 100, 10),
            self._en_row("squeezed term", 10000, 10000, 1000, 1000, 100, 200, 20, 100, 10),
        ])
        f2 = write_csv(self.dir, "w2.csv", m2, EN_HEADERS, [
            self._en_row("steady good", 10200, 10000, 1000, 1000, 100, 200, 40, 100, 20),
            self._en_row("demand surge", 13000, 13000, 1300, 1300, 130, 260, 26, 130, 13),  # +30% vol, same 10% share -> S1
            self._en_row("squeezed term", 10200, 10000, 750, 1000, 75, 200, 15, 100, 8),    # -25% imp share -> S2
        ])
        res = sqp.analyze([{"file": f1}, {"file": f2}], {})
        by_q = {r["query"]: r for r in res["board"]}
        self.assertTrue(by_q["steady good"]["persistent"])
        self.assertEqual(by_q["steady good"]["pool_tag"], "连续两期优势")

        c_surge = {x["rule"]: x for x in by_q["demand surge"]["cells"]}
        self.assertEqual(c_surge["S1"]["state"], sqp.ACT)
        self.assertEqual(c_surge["S2"]["state"], sqp.PASS)

        c_sqz = {x["rule"]: x for x in by_q["squeezed term"]["cells"]}
        self.assertEqual(c_sqz["S2"]["state"], sqp.ACT)
        self.assertEqual(c_sqz["S1"]["state"], sqp.PASS)

    def test_chinese_headers_brand_view_and_zero_denominator_safety(self):
        f = write_csv(self.dir, "zh.csv", None, ZH_HEADERS, [
            ["abc speaker", 5000, 5000, 1000, 0, 0, 0, 0, 0, 0],
        ])
        res = sqp.analyze(
            [{"file": f, "start_date": "2026-11-29", "end_date": "2026-12-05", "view_type": "brand", "view_id": "ABC"}],
            {"brand_aliases": ["abc"]},
        )
        r = res["board"][0]
        self.assertEqual(r["kind"], "品牌词")
        self.assertIsNone(r["stage_index"]["purchases_per_clicks"])
        c = {x["rule"]: x for x in r["cells"]}
        self.assertEqual(c["S4"]["state"], sqp.THIN)

    def test_rejects_mixed_granularity_and_conflict_duplicates(self):
        m1 = 'ASIN=["B0A"],Reporting Range=["Weekly"],Select week=["Week 49 | 2026-11-29 - 2026-12-05 2026"]'
        m2 = 'ASIN=["B0B"],Reporting Range=["Weekly"],Select week=["Week 49 | 2026-11-29 - 2026-12-05 2026"]'
        f1 = write_csv(self.dir, "a.csv", m1, EN_HEADERS, [self._en_row("speaker", 1000, 1000, 100, 100, 10, 20, 2, 10, 1)])
        f2 = write_csv(self.dir, "b.csv", m2, EN_HEADERS, [self._en_row("speaker", 1000, 1000, 100, 100, 10, 20, 2, 10, 1)])
        with self.assertRaises(sqp.InputError):
            sqp.analyze([{"file": f1}, {"file": f2}], {})

        fdup = write_csv(self.dir, "dup.csv", m1, EN_HEADERS, [
            self._en_row("speaker", 1000, 1000, 100, 100, 10, 20, 2, 10, 1),
            self._en_row("speaker", 1000, 1000, 200, 100, 20, 20, 4, 10, 2),
        ])
        with self.assertRaises(sqp.InputError):
            sqp.analyze([{"file": fdup}], {})

    def test_small_percent_share_column_no_false_conflict(self):
        # "0.59" in Clicks: ASIN Share % means 0.59%, not 59%
        f = write_csv(
            self.dir, "small_pct.csv",
            'ASIN=["B0SYNTH1"],Reporting Range=["Weekly"],Select week=["Week 49 | 2026-11-29 - 2026-12-05 2026"]',
            EN_HEADERS,
            [[
                "bike speaker", 10000, 10000, 1000, "10.00",
                3070, 18, "0.59", 552, 4, "0.72", 154, 1, "0.65",
            ]],
        )
        res = sqp.analyze([{"file": f}], {})
        self.assertEqual(res["board"][0]["quality_issues"], [])

    def test_formula_injection_guard(self):
        self.assertEqual(sqp.csv_safe("=SUM(A1)"), "'=SUM(A1)")
        self.assertEqual(sqp.csv_safe("-5"), "-5")
        self.assertEqual(sqp.csv_safe(-0.25), -0.25)

    def test_pack_html_bundles_and_escapes(self):
        draft = (
            '<html><head><link rel="stylesheet" href="../assets/rk-ui.css"></head>'
            '<body class="rk-page"><p>ok</p><script type="application/json" id="rk-data"></script>'
            '<script src="../assets/rk-ui.js"></script></body></html>'
        )
        out = pack_html.bundle(draft, {"k": "</script>"})
        self.assertIn(".rk-card{", out)
        self.assertIn("global.RK", out)
        self.assertIn(r'{"k": "<\/script>"}', out)
        self.assertEqual(pack_html.problems(out), [])


if __name__ == "__main__":
    unittest.main()
