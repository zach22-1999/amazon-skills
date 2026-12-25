"""Synthetic fixtures only. Test observable numeric and input-safety invariants."""
import copy
import csv
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/analyze_sqp.py"
spec = importlib.util.spec_from_file_location("sqp", SCRIPT)
sqp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sqp)
CTX = dict(marketplace="US", view_type="brand", view_id="SYNTHETIC", period="MONTH",
           start_date="2026-09-01", end_date="2026-09-30")


def raw(query="reading lamp", volume=1000, totals=(10000, 1000, 200, 100), own=(1000, 100, 20, 10)):
    result = {"query": query, "query_volume": volume}
    for stage, total, count in zip(sqp.STAGES, totals, own):
        result[f"market_{stage}"] = total
        result[f"own_{stage}"] = count
    return result


def normalized(data=None, ctx=None):
    return sqp.normalize(data or raw(), ctx or CTX, "synthetic.csv", 2, [])


class SQPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sqp-test-", dir=os.environ.get("TMPDIR"))
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def manifest(self, rows=None, item=None, name="input.csv", prefix=False):
        rows = rows or [raw()]
        path = self.base / name
        if name.endswith(".json"):
            path.write_text(json.dumps(rows))
        else:
            with path.open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t" if name.endswith(".tsv") else ",")
                if prefix:
                    f.write("Synthetic test data only\n")
                w.writeheader()
                w.writerows(rows)
        entry = {**CTX, "path": name, **(item or {})}
        config = {"tenant": "公司", "data_label": "synthetic_test", "files": [entry]}
        manifest = self.base / "inputs.json"
        manifest.write_text(json.dumps(config))
        return manifest

    def test_weighted_share_not_mean_of_shares(self):
        a = normalized(raw(totals=(100, 50, 20, 10), own=(50, 20, 10, 5)))
        b = normalized(raw(query="other", totals=(900, 450, 180, 90), own=(90, 45, 18, 9)))
        m = sqp.aggregate([a, b])
        self.assertAlmostEqual(m["impressions_share"], .14)
        self.assertNotAlmostEqual(m["impressions_share"], .3)

    def test_raw_rate_denominator_different_from_click_efficiency(self):
        m = sqp.aggregate([normalized()])
        self.assertEqual(m["market_purchases_per_query"], .1)
        self.assertEqual(m["market_clicks_per_query"], 1)
        self.assertEqual(m["market_clicks_per_impressions"], .1)

    def test_native_counts_win_conflict_is_visible(self):
        row = raw(); row["clicks_share"] = "50%"
        warnings = []
        n = sqp.normalize(row, {**CTX, "share_unit": "percent"}, "synthetic.csv", 2, warnings)
        self.assertEqual(n["own_clicks"], 100)
        self.assertEqual(n["clicks_share"], .1)
        self.assertEqual(n["reported_clicks_share"], .5)
        self.assertEqual(warnings[0]["code"], "count_share_conflict")

    def test_share_only_is_estimate_and_small_percent_is_not_fraction(self):
        row = raw(); row["own_clicks"] = None; row["clicks_share"] = .5
        n = sqp.normalize(row, {**CTX, "share_unit": "percent"}, "synthetic.csv", 2, [])
        self.assertEqual(n["own_clicks"], 5)
        self.assertEqual(n["own_clicks_source"], "estimated_from_share")

    def test_share_unit_required(self):
        row = raw(); row["clicks_share"] = .1
        with self.assertRaises(sqp.InputError):
            normalized(row)

    def test_missing_remains_null_in_summary(self):
        row = raw(); row["own_purchases"] = "--"
        m = sqp.aggregate([normalized(), normalized(row)])
        self.assertIsNone(m["own_purchases"])
        self.assertIsNone(m["purchases_share"])
        self.assertEqual(m["market_purchases"], 200)
        self.assertEqual(m["incomplete_rows"], 1)

    def test_zero_denominator_never_inf_or_fake_zero(self):
        m = sqp.aggregate([normalized(raw(totals=(0, 0, 0, 0), own=(0, 0, 0, 0)))])
        self.assertIsNone(m["clicks_per_impressions_index"])
        self.assertEqual(sqp.diagnose(m, sqp.DEFAULT_THRESHOLDS)["status"], "insufficient_data")

    def test_above_market_no_fake_weakest_stage(self):
        m = sqp.aggregate([normalized(raw(totals=(10000, 1000, 200, 100), own=(1000, 200, 60, 40)))])
        d = sqp.diagnose(m, sqp.DEFAULT_THRESHOLDS)
        self.assertEqual(d["below_market_stages"], [])
        self.assertEqual(d["status"], "no_below_market_stage")

    def test_low_sample_not_bad_performance(self):
        m = sqp.aggregate([normalized(raw(own=(10, 1, 0, 0)))])
        self.assertEqual(sqp.diagnose(m, sqp.DEFAULT_THRESHOLDS)["status"], "insufficient_data")

    def test_actual_below_market_stage(self):
        m = sqp.aggregate([normalized(raw(own=(2000, 100, 20, 10)))])
        d = sqp.diagnose(m, sqp.DEFAULT_THRESHOLDS)
        self.assertEqual(d["below_market_stages"], [{"stage": "impressions_to_clicks", "index": .5}])

    def test_fixed_queries_avoid_composition_shift(self):
        oct_ctx = {**CTX, "start_date": "2026-10-01", "end_date": "2026-10-31"}
        rows = [normalized(), normalized(raw(query="removed", volume=9000)),
                normalized(raw(volume=1200), oct_ctx), normalized(raw(query="added", volume=18000), oct_ctx)]
        out = sqp.analyze(rows, sqp.DEFAULT_THRESHOLDS)
        self.assertEqual(out["trends"][0]["query_count"], 1)
        self.assertAlmostEqual(out["trends"][0]["query_volume_change"], .2)
        self.assertEqual(out["coverage"][0]["query_volume_coverage"], .1)

    def test_single_period_has_no_trend(self):
        out = sqp.analyze([normalized()], sqp.DEFAULT_THRESHOLDS)
        self.assertEqual(out["trends"], [])

    def test_empty_common_queries_not_zero_growth(self):
        ctx = {**CTX, "start_date": "2026-10-01", "end_date": "2026-10-31"}
        out = sqp.analyze([normalized(), normalized(raw(query="other"), ctx)], sqp.DEFAULT_THRESHOLDS)
        self.assertFalse(out["trends"][0]["comparable"])
        self.assertIsNone(out["trends"][0]["query_volume_change"])

    def test_asin_comparison_does_not_sum_market_twice(self):
        a = normalized(ctx={**CTX, "view_type": "asin", "view_id": "B123456789"})
        b = normalized(ctx={**CTX, "view_type": "asin", "view_id": "B987654321"})
        out = sqp.analyze([a, b], sqp.DEFAULT_THRESHOLDS)
        common = [x for x in out["summary"] if x["basket"] == "common_asins"]
        self.assertEqual(len(common), 2)
        self.assertTrue(all(x["market_clicks"] == 1000 for x in common))

    def test_word_boundaries_and_one_contribution_per_query(self):
        out = sqp.analyze([normalized(raw(query="lamp lamp")), normalized(raw(query="clamp"))], sqp.DEFAULT_THRESHOLDS)
        root = next(x for x in out["roots"] if x["root"] == "lamp")
        self.assertEqual(root["query_count"], 1)
        self.assertEqual(root["query_volume"], 1000)

    def test_csv_tsv_bom_preamble_and_newline(self):
        for name in ("input.csv", "input.tsv"):
            manifest = self.manifest([raw(query="reading\nlamp")], name=name, prefix=True)
            _, rows, _, _, _ = sqp.load_inputs(manifest)
            self.assertEqual(rows[0]["query"], "reading lamp")

    def test_chinese_share_headers(self):
        row = {"搜索查询": "阅读灯", "搜索查询量": 1000, "曝光：曝光总量": 10000,
               "点击量：总次数": 1000, "购物车添加：总数": 200, "购买：下单总数": 100,
               "曝光: 品牌曝光占比 %": "10%", "点击量: 品牌点击占比 %": "10%",
               "购物车添加: 品牌份额 %": "10%", "购买次数: 品牌份额 %": "10%"}
        manifest = self.manifest([row], item={"share_unit": "percent"})
        _, rows, _, _, _ = sqp.load_inputs(manifest)
        self.assertEqual(rows[0]["own_purchases"], 10)
        self.assertEqual(rows[0]["own_purchases_source"], "estimated_from_share")

    def test_wrong_report_is_rejected(self):
        manifest = self.manifest([{"Search Term": "lamp", "Clicks": 100, "Spend": 20}])
        with self.assertRaises(sqp.InputError):
            sqp.load_inputs(manifest)

    def test_duplicate_count_and_conflict(self):
        manifest = self.manifest([raw(), raw()])
        _, rows, _, _, duplicates = sqp.load_inputs(manifest)
        self.assertEqual((len(rows), duplicates), (1, 1))
        self.assertEqual(len(rows[0]["sources"]), 2)
        manifest = self.manifest([raw(), raw(volume=1200)])
        with self.assertRaises(sqp.InputError):
            sqp.load_inputs(manifest)

    def test_invalid_numbers_block(self):
        for value in ("inf", -1, "wrong", True, 1.5):
            with self.subTest(value=value), self.assertRaises(sqp.InputError):
                sqp.number(value, "count")

    def test_context_conflict_and_incomplete_period(self):
        for ctx in ({**CTX, "end_date": "2026-09-28"}, {**CTX, "period": "WEEK"},
                    {**CTX, "view_type": "asin", "view_id": "brand"}):
            with self.assertRaises(sqp.InputError):
                normalized(ctx=ctx)
        row = raw(); row["marketplace"] = "UK"
        with self.assertRaises(sqp.InputError):
            normalized(row)

    def test_report_date_cannot_silently_mix_periods(self):
        row = raw(); row["report_date"] = "2026-10-01"
        with self.assertRaises(sqp.InputError):
            normalized(row)

    def test_mixed_granularity_rejected(self):
        manifest = self.manifest()
        config = json.loads(manifest.read_text())
        config["files"].append({**config["files"][0], "period": "WEEK", "start_date": "2026-09-06", "end_date": "2026-09-12"})
        manifest.write_text(json.dumps(config))
        with self.assertRaises(sqp.InputError):
            sqp.load_inputs(manifest)

    def test_period_gap_is_explicit(self):
        manifest = self.manifest()
        config = json.loads(manifest.read_text())
        config["files"].append({**config["files"][0], "start_date": "2026-11-01", "end_date": "2026-11-30"})
        manifest.write_text(json.dumps(config))
        _, rows, _, warnings, _ = sqp.load_inputs(manifest)
        self.assertEqual(warnings[0]["code"], "period_gap")
        self.assertFalse(sqp.analyze(rows, sqp.DEFAULT_THRESHOLDS)["trends"][0]["consecutive"])

    def test_official_json_shape_fraction(self):
        entry = {"startDate": "2026-09-01", "endDate": "2026-09-30", "asin": "B123456789",
                 "searchQueryData": {"searchQuery": "lamp", "searchQueryVolume": 1000, "searchQueryScore": 1},
                 "impressionData": {"totalQueryImpressionCount": 10000, "asinImpressionCount": 1000, "asinImpressionShare": .1},
                 "clickData": {"totalClickCount": 1000, "asinClickCount": 100, "asinClickShare": .1},
                 "cartAddData": {"totalCartAddCount": 200, "asinCartAddCount": 20, "asinCartAddShare": .1},
                 "purchaseData": {"totalPurchaseCount": 100, "asinPurchaseCount": 10, "asinPurchaseShare": .1}}
        obj = {"reportSpecification": {"reportType": sqp.REPORT_TYPE, "reportOptions": {"reportPeriod": "MONTH"},
                                      "marketplaceIds": ["ATVPDKIKX0DER"], "dataStartTime": "2026-09-01", "dataEndTime": "2026-09-30"},
               "dataByAsin": [entry]}
        manifest = self.manifest(obj, item={"marketplace": "ATVPDKIKX0DER", "view_type": "asin", "view_id": "B123456789"}, name="official.json")
        _, rows, _, warnings, _ = sqp.load_inputs(manifest)
        self.assertEqual(rows[0]["clicks_share"], .1)
        self.assertEqual(warnings, [])
        del obj["dataByAsin"][0]["impressionData"]["totalQueryImpressionCount"]
        (self.base / "official.json").write_text(json.dumps(obj))
        with self.assertRaises(sqp.InputError):
            sqp.load_inputs(manifest)

    def test_xlsx_requires_explicit_sheet(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl unavailable")
        manifest = self.manifest()
        row = raw()
        book = openpyxl.Workbook(); ws = book.active; ws.title = "Raw"
        ws.append(list(row)); ws.append(list(row.values())); book.create_sheet("Notes")
        book.save(self.base / "input.xlsx"); book.close()
        config = json.loads(manifest.read_text()); config["files"][0]["path"] = "input.xlsx"
        manifest.write_text(json.dumps(config))
        with self.assertRaises(sqp.InputError):
            sqp.load_inputs(manifest)
        config["files"][0]["sheet"] = "Raw"; manifest.write_text(json.dumps(config))
        self.assertEqual(sqp.load_inputs(manifest)[1][0]["own_clicks"], 100)

    def test_cli_artifacts_and_no_overwrite(self):
        manifest = self.manifest()
        output = self.base / "derived"
        cmd = [sys.executable, str(SCRIPT), "--inputs", str(manifest), "--output", str(output)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        audit = json.loads((output / "audit.json").read_text())
        self.assertEqual(audit["data_label"], "synthetic_test")
        self.assertEqual(audit["report_status"], "not_generated")
        self.assertEqual(len(list(output.glob("*.csv"))), 5)
        before = (output / "audit.json").read_bytes()
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
        self.assertEqual((output / "audit.json").read_bytes(), before)

    def test_formula_injection_escaped_in_csv_json_preserved(self):
        manifest = self.manifest([raw(query="=1+1")])
        sqp.run(manifest, self.base / "derived")
        json_rows = json.loads((self.base / "derived/normalized.json").read_text())
        self.assertEqual(json_rows[0]["query"], "=1+1")
        with (self.base / "derived/02_搜索词诊断.csv").open(encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.DictReader(f))["query"], "'=1+1")


    def test_optional_prices_shipping_and_reported_rates(self):
        r = raw(); r.update(reported_clicks_rate="100%", market_clicks_median_price=89.5,
            own_clicks_median_price=99.5, market_clicks_same_day_shipping=200)
        manifest = self.manifest([r], item={"currency":"USD"})
        _, rows, _, warnings, _ = sqp.load_inputs(manifest)
        m = sqp.aggregate(rows); evidence = sqp.optional_evidence(rows[0])
        self.assertEqual(warnings, [])
        self.assertEqual(rows[0]["reported_clicks_rate"], 1)
        self.assertEqual(evidence["prices"]["clicks"]["gap"], 10)
        self.assertEqual(evidence["shipping"]["clicks"]["proportions"]["same_day"], .2)
        self.assertIsNone(evidence["shipping"]["clicks"]["counts"]["one_day"])
        self.assertNotIn("market_clicks_median_price", m)
        self.assertAlmostEqual(m["purchase_identity"]["reconstructed_purchases"], 10)

    def test_price_currency_mismatch_is_not_comparable(self):
        r = raw(); r.update(market_clicks_median_price=80, own_clicks_median_price=90)
        for currency in (None, "EUR"):
            r.update(market_clicks_median_price_currency="USD", own_clicks_median_price_currency=currency)
            p = sqp.optional_evidence(normalized(r))["prices"]["clicks"]
            self.assertFalse(p["comparable"]); self.assertIsNone(p["gap"])

    def test_rate_units_and_conflict_do_not_change_counts(self):
        r = raw(); r["reported_clicks_rate"] = 200
        with self.assertRaises(sqp.InputError): normalized(r)
        warnings=[]
        n=sqp.normalize(r,{**CTX,"rate_unit":"percent"},"synthetic",2,warnings)
        self.assertEqual(n["reported_clicks_rate"],2)
        self.assertEqual(warnings[0]["code"],"reported_rate_conflict")
        self.assertEqual(sqp.aggregate([n])["market_clicks_per_query"],1)
        for bad in (-1, float("inf"), True):
            with self.assertRaises(sqp.InputError): sqp.decimal_value(bad,"price","amount")
        r["market_clicks_same_day_shipping"]=1001
        with self.assertRaises(sqp.InputError): sqp.normalize(r,{**CTX,"rate_unit":"percent"},"synthetic",2,[])

    def test_optional_duplicate_conflicts_not_silently_dropped(self):
        a=raw();a["own_clicks_median_price"]=10
        b=copy.deepcopy(a);b["own_clicks_median_price"]=11
        with self.assertRaises(sqp.InputError): sqp.load_inputs(self.manifest([a,b]))

    def test_optional_json_fields_follow_native_schema(self):
        entry={"asin":"B123456789","startDate":"2026-09-01","endDate":"2026-09-30",
            "searchQueryData":{"searchQuery":"lamp","searchQueryVolume":1000},
            "impressionData":{"totalQueryImpressionCount":10000,"asinImpressionCount":1000}}
        for stage, container, stem, total, own in [
            ("clicks","clickData","Click",1000,100),
            ("carts","cartAddData","CartAdd",200,20),
            ("purchases","purchaseData","Purchase",100,10)]:
            entry[container]={f"total{stem}Count":total,f"asin{stem}Count":own,f"total{stem}Rate":total/1000,
                f"totalMedian{stem}Price":{"amount":19.99,"currencyCode":"USD"},
                f"asinMedian{stem}Price":{"amount":24.99,"currencyCode":"USD"},
                f"totalSameDayShipping{stem}Count":10,f"totalOneDayShipping{stem}Count":20,
                f"totalTwoDayShipping{stem}Count":30}
        obj={"reportSpecification":{"reportType":sqp.REPORT_TYPE,"reportOptions":{"reportPeriod":"MONTH"},
            "marketplaceIds":["US"],"dataStartTime":"2026-09-01","dataEndTime":"2026-09-30"},"dataByAsin":[entry]}
        _, rows, _, warnings, _ = sqp.load_inputs(self.manifest(obj,item={"view_type":"asin","view_id":"B123456789"},name="official.json"))
        self.assertEqual(warnings,[])
        for stage in sqp.STAGES[1:]:
            self.assertEqual(rows[0][f"own_{stage}_median_price"],24.99)
            self.assertEqual(rows[0][f"market_{stage}_two_day_shipping"],30)
        self.assertAlmostEqual(rows[0]["reported_purchases_rate"],.1)


    def test_price_without_corresponding_events_is_not_evidence(self):
        r=raw(own=(1000,100,20,0));r.update(own_purchases_median_price=99,market_purchases_median_price=79)
        warnings=[];n=sqp.normalize(r,{**CTX,"currency":"USD"},"synthetic",2,warnings)
        self.assertEqual(n["own_purchases_median_price"],99)
        p=sqp.optional_evidence(n)["prices"]["purchases"]
        self.assertEqual(p["reported_own"],99);self.assertIsNone(p["own"])
        self.assertFalse(p["comparable"]);self.assertIsNone(p["gap"])
        self.assertEqual(warnings[0]["code"],"price_without_events")


if __name__ == "__main__":
    unittest.main()
