"""Independent synthetic acceptance cases for the approved SQP business rules."""
import calendar
import copy
import csv
import importlib.util
import math
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import analyze_sqp as sqp
import build_business_analysis as business


def row(query="synthetic lamp", month=6, own=(1000, 100, 40, 20),
        market=(10000, 1000, 200, 100), view="SYNTHETIC", view_type="brand",
        marketplace="US", source="synthetic.csv", line=2):
    values = {"query": query, "query_volume": 1000}
    for stage, m, o in zip(sqp.STAGES, market, own):
        values["market_" + stage] = m
        values["own_" + stage] = o
    context = dict(marketplace=marketplace, view_type=view_type, view_id=view,
                   period="MONTH", start_date=f"2026-{month:02d}-01",
                   end_date=f"2026-{month:02d}-{calendar.monthrange(2026, month)[1]}")
    return sqp.normalize(values, context, source, line, [])


def build(rows, warnings=None, config=None):
    return business.build(rows, {"warnings": warnings or [], "sources": [{"sha256": "synthetic"}]}, config or {})


def latest(result, query="synthetic lamp"):
    return next(x for x in result["latest"] if x["query"] == query)


class BusinessAcceptance(unittest.TestCase):
    def test_sensitivity_preserves_pools_quality_and_exclusion_rules(self):
        rows=[row('strong'),row('thin',own=(1000,40,10,3),market=(10000,1000,200,50)),row('weak',own=(1000,100,40,1)),
              row('excluded'),row('estimated')]
        rows[-1]['own_purchases_source']='estimated_from_share'
        config={'generic_vocabulary':['strong','thin','weak','excluded','estimated'],
                'query_annotations':{'excluded':{'exclude':True,'annotation_basis':'Synthetic mismatch'}},
                'threshold_scenarios':[{'clicks':30,'purchases':3},{'clicks':30,'purchases':3},{'clicks':200,'purchases':5}]}
        result=build(rows,config=config)
        base=build(rows,config={k:v for k,v in config.items() if k!='threshold_scenarios'})
        self.assertEqual(result['pools'],base['pools'])
        d=result['selection_diagnostics'][0]
        self.assertEqual(sum(d['first_failure_counts'].values()),5)
        self.assertEqual(d['first_failure_counts'],{'通过':1,'购买未达下限':1,'购买率未高于市场':1,'明确排除':1,'数据质量不合格':1})
        self.assertEqual(len(d['sensitivity']),3)
        self.assertEqual(d['sensitivity'][1]['added_queries'],['thin'])
        self.assertEqual(d['sensitivity'][2]['removed_queries'],['strong'])

    def test_root_summary_is_weighted_and_isolates_context_and_brand(self):
        config={'brand_aliases':['alpha'],'generic_vocabulary':['lamp','bright'],
                'root_rules':[{'root':'lamp','pattern':r'\blamp\b'}]}
        out=build([row('lamp',own=(1000,30,10,3)),row('bright lamp'),row('alpha lamp'),row('lamp',marketplace='UK')],config=config)
        groups=out['root_groups']
        self.assertEqual(len(groups),3)
        r=next(g for g in groups if g['view'][0]=='US' and g['kind']=='通用需求词')
        self.assertEqual(r['query_count'],2)
        self.assertAlmostEqual(r['metrics']['purchases_per_clicks_index'],(23/130)/(200/2000))

    def test_root_summary_keeps_quality_issues_visible(self):
        r=row('lamp');r['own_purchases']=None;r['own_purchases_source']='missing'
        out=build([r],config={'root_rules':[{'root':'lamp','pattern':r'\blamp\b'}]})
        group=out['root_groups'][0]
        self.assertEqual(group['quality_issue_queries'],['lamp'])
        self.assertIsNone(group['metrics']['purchases_per_clicks_index'])
        self.assertEqual(group['purchase_pool_queries'],[])

    def test_invalid_scenarios_and_root_rules_are_rejected(self):
        configs=[{'threshold_scenarios':[{'clicks':True,'purchases':2}]},
                 {'threshold_scenarios':[{'clicks':30,'purchases':-1}]},
                 {'threshold_scenarios':[{'clicks':30,'purchases':2,'extra':1}]},
                 {'root_rules':[{'root':'lamp','pattern':'['}]},
                 {'root_rules':[{'root':'lamp','pattern':''}]},
                 {'root_rules':[{'root':'lamp','pattern':'lamp'},{'root':'lamp','pattern':'light'}]}]
        for config in configs:
            with self.subTest(config=config):
                with self.assertRaises(sqp.InputError):build([row()],config=config)

    def test_roots_keep_literal_variants_longest_phrase_and_boundaries(self):
        config={"root_rules":[{"root":"display","pattern":r"\bdisplay\b"},
                              {"root":"lyrics display","pattern":r"\blyrics?\s+display\b"},
                              {"root":"pro","pattern":r"\bpro\b"}]}
        roots=business.extract_roots("Lyric display and lyrics display product",config)
        self.assertEqual([x["root"] for x in roots],["lyrics display"])
        self.assertEqual(roots[0]["surfaces"],["Lyric display","lyrics display"])

    def test_root_annotations_do_not_change_pool_or_infer_product(self):
        original=latest(build([row()]))
        out=latest(build([row()],config={"root_rules":[{"root":"lamp","pattern":r"\blamp\b","listing_use":"Verify brightness"}]}))
        self.assertEqual(out['pool'],original['pool'])
        self.assertEqual(out['metrics'],original['metrics'])
        self.assertEqual(out['root_terms'],'lamp')
        self.assertIsNone(out['target_asin'])

    def test_all_failed_purchase_conditions_remain_visible(self):
        out=latest(build([row(own=(1000,29,10,1))]))
        self.assertEqual(out['purchase_blockers'],['购买率未高于市场','点击未达下限','购买未达下限'])
        out=latest(build([row(own=(1000,30,10,4))]))
        self.assertEqual(out['purchase_blockers'],['购买未达下限'])

    def test_noncomparable_and_quality_take_precedence_without_losing_failures(self):
        raw=row(own=(1000,0,0,0));raw['own_carts']=None
        out=latest(build([raw]))
        self.assertEqual(out['purchase_blockers'],['数据质量不合格','购买指数不可比','点击未达下限','购买未达下限'])

    def test_first_pool_requires_strict_purchase_advantage(self):
        strong = latest(build([row()]))
        self.assertEqual(strong["pool"], 1)
        self.assertAlmostEqual(strong["metrics"]["purchases_per_clicks_index"], 2)
        equal = latest(build([row(own=(1000, 100, 20, 10))]))
        self.assertIsNone(equal["pool"])
        self.assertFalse(equal["purchase_weak"])

    def test_first_pool_click_and_purchase_boundaries(self):
        self.assertEqual(latest(build([row(own=(1000, 30, 10, 5))]))["pool"], 1)
        for own in [(1000, 29, 10, 5), (1000, 30, 10, 4)]:
            with self.subTest(own=own):
                self.assertNotEqual(latest(build([row(own=own)]))["pool"], 1)

    def test_zero_to_four_purchases_weakness_blocks_expansion(self):
        for purchases in range(5):
            with self.subTest(purchases=purchases):
                r = latest(build([row(own=(1000, 100, 40, purchases))]))
                self.assertEqual(r["pool"], 2)
                self.assertTrue(r["purchase_weak"])
                self.assertTrue(r["action"].startswith("先核查承接，暂不扩量"))
                self.assertIn("加购/点击", r["reasons"])

    def test_low_clicks_not_called_purchase_weakness(self):
        r = latest(build([row(own=(100, 29, 10, 0))]))
        self.assertEqual(r["pool"], 2)
        self.assertFalse(r["purchase_weak"])
        self.assertTrue(r["action"].startswith("核对产品与购买样本后再决定"))
        self.assertNotIn("购买/点击", [x["stage"] for x in r["stage_reviews"]])

    def test_each_eligible_stage_can_enter_second_pool(self):
        cases = [((100, 30, 3, 1), "点击/曝光"),
                 ((1000, 30, 10, 2), "加购/点击"),
                 ((3000, 200, 10, 6), "购买/加购")]
        for own, stage in cases:
            with self.subTest(stage=stage):
                r = latest(build([row(own=own)]))
                self.assertEqual(r["pool"], 2)
                self.assertIn(stage, r["reasons"])

    def test_stage_thresholds_are_enforced(self):
        for own in [(99, 29, 9, 4), (3000, 200, 9, 5)]:
            with self.subTest(own=own):
                self.assertIsNone(latest(build([row(own=own)]))["pool"])

    def test_high_absolute_share_is_not_stage_advantage(self):
        r = latest(build([row(own=(8000, 800, 160, 80))]))
        self.assertIsNone(r["pool"])
        self.assertFalse(r["purchase_weak"])

    def test_pools_are_mutually_exclusive_and_latest_keys_unique(self):
        result = build([row("strong"), row("potential", own=(1000, 100, 40, 2))])
        self.assertEqual(result["pool_counts"], {"1": 1, "2": 1})
        identities = [tuple(r["view"]) + (r["query"],) for r in result["pools"]]
        self.assertEqual(len(identities), len(set(identities)))

    def test_missing_any_stage_excluded_from_both_pools(self):
        for stage in sqp.STAGES:
            for scope in ["market", "own"]:
                with self.subTest(stage=stage, scope=scope):
                    r = row(); r[scope + "_" + stage] = None
                    if scope == "own": r["own_" + stage + "_source"] = "missing"
                    out = build([r])
                    self.assertEqual(out["pools"], [])
                    self.assertTrue(out["latest"][0]["quality_issues"])

    def test_estimated_counts_never_fall_back_into_second_pool(self):
        for stage in sqp.STAGES:
            with self.subTest(stage=stage):
                r = row(); r["own_" + stage + "_source"] = "estimated_from_share"
                out = build([r])
                self.assertEqual(out["pools"], [])
                self.assertIn("非原始计数:" + stage, out["latest"][0]["quality_issues"])

    def test_count_share_conflict_on_any_source_excluded(self):
        r = row(); r["sources"].append({"file": "duplicate.csv", "row": 9})
        warning = {"code": "count_share_conflict", "source": "duplicate.csv", "row": 9}
        out = build([r], [warning])
        self.assertEqual(out["pools"], [])
        self.assertIn("计数份额冲突", out["latest"][0]["quality_issues"])
        clean = build([r], [{**warning, "row": 10}])
        self.assertEqual(clean["pool_counts"], {"1": 1})

    def test_explicit_irrelevance_excluded_and_annotation_requires_basis(self):
        annotation = {"synthetic lamp": {"exclude": True, "annotation_basis": "Synthetic mismatch"}}
        self.assertEqual(build([row()], config={"query_annotations": annotation})["pools"], [])
        with self.assertRaises(sqp.InputError):
            build([row()], config={"query_annotations": {"synthetic lamp": {"exclude": True}}})

    def test_three_month_total_cannot_hide_latest_weakness(self):
        out = build([row(month=4), row(month=5), row(month=6, own=(1000, 100, 40, 2))])
        r = latest(out)
        self.assertEqual(r["pool"], 2)
        self.assertFalse(r["persistent"])
        self.assertEqual(r["qualifying_purchase_periods"], 2)
        self.assertEqual([p["raw"]["own_purchases"] for p in r["per_period"]], [20, 20, 2])

    def test_two_latest_adjacent_periods_establish_persistence(self):
        out = build([row(month=4, own=(1000, 100, 20, 1)), row(month=5), row(month=6)])
        self.assertTrue(latest(out)["persistent"])
        self.assertEqual(latest(out)["evidence_level"], "连续两期购买优势")

    def test_observed_period_gap_never_claims_consecutive(self):
        out = build([row(month=4), row(month=6)])
        self.assertFalse(latest(out)["persistent"])
        self.assertFalse(out["history"][0]["consecutive"])
        self.assertEqual(latest(out)["evidence_level"], "单期购买优势")

    def test_query_missing_in_previous_period_is_not_zero_or_persistent(self):
        out = build([row(month=4), row("other", month=5), row(month=6)])
        r = latest(out)
        self.assertFalse(r["persistent"])
        self.assertFalse(r["per_period"][1]["observed"])
        self.assertNotIn("raw", r["per_period"][1])
        self.assertEqual(r["qualifying_purchase_periods"], 2)

    def test_previous_quality_failure_prevents_persistence(self):
        old = row(month=5, source="previous.csv")
        warning = {"code": "count_share_conflict", "source": "previous.csv", "row": 2}
        r = latest(build([old, row(month=6)], [warning]))
        self.assertEqual(r["pool"], 1)
        self.assertFalse(r["persistent"])

    def test_single_period_produces_no_history(self):
        self.assertEqual(build([row()])["history"], [])

    def test_exact_purchase_decomposition_and_zero_market_unresolved(self):
        cases = [(100, 120, 10, 18), (100, 80, 10, 4), (1, 997, 1, 617),
                 (991, 3, 17, 1), (0, 100, 0, 20), (100, 0, 20, 0)]
        for m0, m1, p0, p1 in cases:
            with self.subTest(case=(m0,m1,p0,p1)):
                d = business.decompose({"market_purchases":m0, "own_purchases":p0}, {"market_purchases":m1, "own_purchases":p1})
                self.assertEqual(d["delta"], p1-p0)
                resolved = sum(d[k] or 0 for k in ["market_effect","share_effect","interaction","unresolved"])
                self.assertAlmostEqual(resolved, p1-p0, places=9)
                if m0 and m1:
                    self.assertTrue(d["comparable"])
                    self.assertAlmostEqual(d["market_effect"], (m1-m0)*p0/m0)
                    self.assertAlmostEqual(d["share_effect"], (p1/m1-p0/m0)*m0)
                else:
                    self.assertFalse(d["comparable"])
                    self.assertIsNone(d["market_effect"])
                    self.assertEqual(d["unresolved"], p1-p0)

    def test_missing_purchase_delta_stays_unavailable(self):
        old=row(month=5); old["own_purchases"]=None; old["own_purchases_source"]="missing"
        history=build([old,row()])["history"][0]
        self.assertIsNone(history["entries"][0]["delta"])
        self.assertFalse(history["entries"][0]["comparable"])
        self.assertEqual(history["unavailable_delta_queries"],1)

    def test_empty_cohort_is_not_reported_as_measured_zero_change(self):
        history=build([row("old",month=5),row("new",month=6)])["history"][0]
        self.assertEqual(history["fixed_queries"],0)
        self.assertIsNone(history["contributions"]["delta"])
        self.assertIsNone(history["contributions"]["market_effect"])

    def test_all_missing_deltas_do_not_sum_to_zero(self):
        old=row(month=5); old["own_purchases"]=None; old["own_purchases_source"]="missing"
        history=build([old,row()])["history"][0]
        self.assertIsNone(history["contributions"]["delta"])
        self.assertIsNone(history["contributions"]["market_effect"])

    def test_estimates_and_conflicts_not_clean_history_evidence(self):
        for mode in ["estimated", "conflict"]:
            with self.subTest(mode=mode):
                old=row(month=5,source="old.csv")
                warnings=[]
                if mode=="estimated": old["own_purchases_source"]="estimated_from_share"
                else: warnings=[{"code":"count_share_conflict","source":"old.csv","row":2}]
                history=build([old,row()],warnings)["history"][0]
                self.assertFalse(history["entries"][0]["comparable"])
                self.assertIsNone(history["entries"][0]["market_effect"])

    def test_marketplace_view_object_remain_isolated(self):
        rows=[row(),row(view="B123456789",view_type="asin"),row(view="B987654321",view_type="asin"),row(marketplace="UK")]
        out=build(rows)
        self.assertEqual(len(out["pools"]),4)
        self.assertEqual(len({tuple(r["view"]) for r in out["pools"]}),4)
        self.assertTrue(all(r["metrics"]["market_clicks"]==1000 for r in out["pools"]))

    def test_raw_keyword_preserved_and_csv_formula_prefix_escaped(self):
        for keyword in ["=SUM(1,2)", "+Lamp", "@Brand", "\tRaw Lamp", "Mixed  Case & <lamp>"]:
            with self.subTest(keyword=keyword):
                result=build([row(keyword)])
                self.assertEqual(result["pools"][0]["keyword"],keyword)
                escaped=sqp.csv_value(result["pools"][0]["keyword"])
                self.assertEqual(escaped, "'"+keyword if keyword[0] in "=+@\t" else keyword)

    def test_duplicate_normalized_keys_stop(self):
        with self.assertRaises(sqp.InputError): build([row(),row()])

    def test_invalid_thresholds_stop(self):
        for value in [True,-1,float("nan"),float("inf"),"30"]:
            with self.subTest(value=value):
                with self.assertRaises(sqp.InputError): build([row()],config={"thresholds":{"clicks":value}})

    def test_classification_exclusive_and_historical_readiness(self):
        config={"brand_aliases":["alpha"],"competitor_aliases":["beta"],"generic_vocabulary":["lamp"]}
        out=build([row("alpha lamp"),row("beta lamp"),row("lamp"),row("unknown lamp")],config=config)
        self.assertEqual({r["kind"] for r in out["pools"]},{"自有品牌词","竞品品牌词","通用需求词","待确认词"})
        self.assertTrue(all(r["readiness"]=="历史候选，非当前可投" for r in out["pools"]))
        self.assertTrue(all(r["target_asin"] is None for r in out["pools"]))
        self.assertEqual(latest(out,"alpha lamp")["action"],"品牌防御词审核")


    def test_teaching_case_equal_purchase_rate_still_checks_checkout(self):
        a=row("smart glasses",month=9,own=(10000,400,160,60),market=(200000,5000,1500,600))
        b=row("smart glasses",month=10,own=(20000,800,320,96),market=(400000,10000,3000,1200))
        r=latest(build([a,b]),"smart glasses")
        self.assertEqual(r["pool"],2);self.assertFalse(r["purchase_weak"])
        self.assertIn("先核查购买/加购",r["action"])
        checkout=next(x for x in r["stage_reviews"] if x["stage"]=="购买/加购")
        self.assertTrue(checkout["below_market"]);self.assertTrue(checkout["declined"])
        self.assertAlmostEqual(checkout["own_change_pp"],-7.5)
        self.assertEqual(checkout["market_change_pp"],0)

    def test_purchase_pool_kept_with_separate_stage_warning(self):
        a=row(own=(10000,400,160,60),market=(200000,5000,1500,600))
        r=latest(build([a]))
        self.assertEqual(r["pool"],1)
        self.assertIn("同时核查购买/加购",r["action"])

    def test_trend_warning_requires_adjacent_valid_sample(self):
        a=row(month=4,own=(1000,100,40,30))
        b=row(month=6,own=(1000,100,40,20))
        r=latest(build([a,b]))
        self.assertFalse(any(x["declined"] for x in r["stage_reviews"]))
        a=row(month=5,own=(10,1,1,1))
        r=latest(build([a,b]))
        self.assertFalse(any(x["declined"] for x in r["stage_reviews"]))

    def test_own_decline_does_not_invent_market_deterioration(self):
        a=row(month=5,own=(1000,100,40,30),market=(10000,1000,400,250))
        b=row(month=6,own=(1000,100,40,20),market=(10000,1000,400,100))
        r=latest(build([a,b]));p=next(x for x in r["stage_reviews"] if x["stage"]=="购买/点击")
        self.assertTrue(p["declined"]);self.assertFalse(p["below_market"])
        self.assertAlmostEqual(p["own_change_pp"],-10)
        self.assertAlmostEqual(p["market_change_pp"],-15)


if __name__ == "__main__":
    unittest.main()
