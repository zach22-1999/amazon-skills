"""Portable workbook behavior, values and safety; no native Excel engine claimed."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import analyze_sqp as sqp
import build_business_analysis as business
import build_keyword_workbook as excel
from openpyxl import load_workbook


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sqp-workbook-", dir=os.environ.get("TMPDIR"))
        self.output = Path(self.tmp.name)/"test.xlsx"
        examples = SCRIPTS.parent/"examples"
        _, rows, sources, warnings, _ = sqp.load_inputs(examples/"inputs.json")
        audit = dict(sources=sources, warnings=warnings)
        self.data = business.build(rows, audit, json.loads((examples/"business-config.json").read_text(encoding="utf-8")))

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_sheets_numbers_dates_formulas_and_blank_actions(self):
        result = excel.export(self.data, self.output)
        values = load_workbook(self.output, data_only=True)
        formulas = load_workbook(self.output, data_only=False)
        self.assertEqual(values.sheetnames, list(excel.NAMES))
        for pool, name in enumerate(excel.NAMES,1):
            ws, fs = values[name], formulas[name]
            records = [r for r in self.data["pools"] if r["pool"] == pool]
            self.assertEqual(ws.max_row, 7+len(records))
            self.assertEqual(ws.freeze_panes, "C8")
            self.assertFalse(ws.protection.sheet)
            self.assertEqual(len(ws.tables), 1)
            headers = {c.value:c.column for c in ws[7]}
            for row, record in enumerate(records,8):
                def val(label): return ws.cell(row,headers[label]).value
                r = record["raw"]
                self.assertEqual(val("关键词"),record["keyword"])
                self.assertEqual(val("阶段检查提示"),record["stage_review_notes"])
                self.assertEqual(val("价格配送线索"),record["retail_notes"])
                self.assertAlmostEqual(val("自身购买/点击"), r["own_purchases"]/r["own_clicks"])
                self.assertAlmostEqual(val("市场购买/点击"), r["market_purchases"]/r["market_clicks"])
                self.assertAlmostEqual(val("购买优势指数"), (r["own_purchases"]/r["own_clicks"])/(r["market_purchases"]/r["market_clicks"]))
                self.assertAlmostEqual(val("自身点击/曝光"), r["own_clicks"]/r["own_impressions"])
                for key in ["目标 ASIN","Campaign","Ad Group","竞价（按站点币种）","日预算（按站点币种）"]:
                    self.assertIsNone(val(key))
                self.assertTrue(hasattr(val("最新期开始"),"year"))
                self.assertEqual(fs.cell(row,headers["自身购买/点击"]).data_type,"f")
        self.assertEqual(result["columns"],63)
        values.close(); formulas.close()

    def test_zero_and_missing_purchase_cache_and_formula_guards(self):
        rec = self.data["pools"][0]
        periods, schema = excel.period_schema(self.data)
        for count, expected in [(0,0),(None,None)]:
            v = excel.row_values(rec,periods);v["op"]=count
            f = excel.formulas_and_values(v,schema,8,periods)
            self.assertEqual(f["own_pc"][1],expected)
            self.assertIn("ISNUMBER",f["own_pc"][0])
        v = excel.row_values(rec,periods);v["oc"]=0
        self.assertIsNone(excel.formulas_and_values(v,schema,8,periods)["own_pc"][1])

    def test_zero_market_purchase_is_incomparable(self):
        periods, schema = excel.period_schema(self.data)
        v = excel.row_values(self.data["pools"][0],periods);v["mp"]=0
        f=excel.formulas_and_values(v,schema,8,periods)
        self.assertIsNone(f["pc_index"][1])
        self.assertIsNone(f["purchase_cart_index"][1])

    def test_raw_formula_like_query_remains_text(self):
        self.data["pools"][0]["keyword"]='=HYPERLINK("https://example.invalid","x")'
        excel.export(self.data,self.output)
        book=load_workbook(self.output,data_only=False)
        self.assertEqual(book[excel.NAMES[0]]["A8"].data_type,"s")
        self.assertIsNone(book[excel.NAMES[0]]["A8"].hyperlink)
        book.close()

    def test_empty_pools_keep_two_sheets(self):
        self.data["pools"]=[]
        excel.export(self.data,self.output)
        book=load_workbook(self.output)
        self.assertEqual(book.sheetnames,list(excel.NAMES))
        self.assertEqual(book[excel.NAMES[1]]["A7"].value,"关键词")
        book.close()

    def test_no_overwrite(self):
        self.output.write_bytes(b"preserve")
        with self.assertRaises(sqp.InputError):excel.export(self.data,self.output)
        self.assertEqual(self.output.read_bytes(),b"preserve")

    def test_context_duplicates_and_quality_rejected(self):
        for mode in ("duplicate","context","quality","old","exclude"):
            d=copy.deepcopy(self.data)
            if mode=="duplicate":d["pools"].append(d["pools"][0])
            if mode=="context":d["pools"][0]["view"][0]="UK"
            if mode=="quality":d["pools"][0]["quality_issues"]=["missing"]
            if mode=="old":d["pools"][0]["period"]=["2026-07-01","2026-07-31"]
            if mode=="exclude":d["pools"][0]["exclude"]=True
            with self.assertRaises(sqp.InputError):excel.export(d,self.output)
            self.assertFalse(self.output.exists())

    def test_multiple_contexts_and_more_than_three_periods_rejected(self):
        d=copy.deepcopy(self.data);s=copy.deepcopy(d["summary"][0]);s["view"][0]="UK";d["summary"].append(s)
        with self.assertRaises(sqp.InputError):excel.export(d,self.output)
        d=copy.deepcopy(self.data);s=copy.deepcopy(d["summary"][0]);s["period"]=["2026-06-01","2026-06-30"];d["summary"].append(s)
        with self.assertRaises(sqp.InputError):excel.export(d,self.output)


if __name__ == "__main__":
    unittest.main()
