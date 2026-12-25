#!/usr/bin/env python3
"""Build auditable business evidence and two mutually exclusive keyword pools.

No account access, bids, product capabilities or causal diagnoses are inferred.
Classification dictionaries and review overrides belong to the task config.
"""
import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from analyze_sqp import STAGES, CONTEXT, aggregate, divide, optional_evidence, write_csv, InputError

DEFAULTS = dict(impressions=100, clicks=30, carts=10, purchases=5)
PAIRS = (("impressions", "clicks", "点击/曝光"), ("clicks", "carts", "加购/点击"),
         ("carts", "purchases", "购买/加购"))


def validate_config(config):
    thresholds = {**DEFAULTS, **config.get("thresholds", {})}
    def valid_number(v):
        return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and v >= 0
    if set(thresholds) != set(DEFAULTS) or not all(valid_number(v) for v in thresholds.values()):
        raise InputError("thresholds 只接受非负有限 impressions/clicks/carts/purchases")
    scenarios = [dict(clicks=thresholds["clicks"], purchases=thresholds["purchases"])]
    for scenario in config.get("threshold_scenarios", []):
        if not isinstance(scenario, dict) or set(scenario) != {"clicks", "purchases"} or not all(valid_number(v) for v in scenario.values()):
            raise InputError("threshold_scenarios 每项只接受非负有限 clicks/purchases")
        if scenario not in scenarios:
            scenarios.append(scenario)
    roots = set()
    for rule in config.get("root_rules", []):
        if not isinstance(rule, dict) or not isinstance(rule.get("root"), str) or not rule["root"].strip() or not isinstance(rule.get("pattern"), str) or not rule["pattern"]:
            raise InputError("root_rules 每项须有非空 root 和 pattern")
        if rule["root"] in roots:
            raise InputError("root_rules 的 root 重复，请将同根变体合入一个 pattern")
        roots.add(rule["root"])
        try:
            re.compile(rule["pattern"])
        except re.error as exc:
            raise InputError("词根正则无效: " + rule["root"]) from exc
    return thresholds, scenarios


def tokens(query):
    return re.findall(r"[^\W_]+", query.casefold())


def extract_roots(query, config):
    """Keep literal query evidence; longest overlapping phrase wins, once per root."""
    candidates = []
    for rule in config.get("root_rules", []):
        for match in re.finditer(rule["pattern"], query, re.IGNORECASE):
            if match.end() > match.start():
                candidates.append((match.start(), match.end(), match.group(), rule))
    accepted = []
    for item in sorted(candidates, key=lambda x: (-(x[1]-x[0]), x[0])):
        if not any(item[0] < old[1] and old[0] < item[1] for old in accepted):
            accepted.append(item)
    roots = {}
    for start, end, surface, rule in sorted(accepted, key=lambda x: x[0]):
        record = roots.setdefault(rule["root"], dict(root=rule["root"], surfaces=[],
            listing_use=rule.get("listing_use", "核对产品后决定"),
            ad_expansion=rule.get("ad_expansion", "核对需求后决定")))
        if surface not in record["surfaces"]:
            record["surfaces"].append(surface)
    return list(roots.values())


def purchase_blockers(row, metrics, thresholds, issues, annotation):
    """All failed conditions, in fixed order; first entry supports exclusive attrition."""
    failures = []
    if issues: failures.append("数据质量不合格")
    if annotation.get("exclude"): failures.append("明确排除")
    index = metrics["purchases_per_clicks_index"]
    if index is None: failures.append("购买指数不可比")
    elif index <= 1: failures.append("购买率未高于市场")
    if row.get("own_clicks") is None or row["own_clicks"] < thresholds["clicks"]:
        failures.append("点击未达下限")
    if row.get("own_purchases") is None or row["own_purchases"] < thresholds["purchases"]:
        failures.append("购买未达下限")
    return failures


def annotate(query, config):
    words = set(tokens(query))
    own = any(re.search(r"(?<!\w)" + re.escape(alias.casefold()) + r"(?!\w)", query)
              for alias in config.get("brand_aliases", []))
    rivals = [alias for alias in config.get("competitor_aliases", [])
              if re.search(r"(?<!\w)" + re.escape(alias.casefold()) + r"(?!\w)", query)]
    vocabulary = set(config.get("generic_vocabulary", []))
    kind = "自有品牌词" if own else "竞品品牌词" if rivals else "通用需求词" if words and words <= vocabulary else "待确认词"
    tags = [label for label, pattern in config.get("intent_patterns", {}).items() if re.search(pattern, query)]
    roots = extract_roots(query, config)
    result = dict(kind=kind, intent="、".join(tags) or "需求待确认", tags=tags,
                  roots=roots, root_terms="；".join(" / ".join(r["surfaces"]) for r in roots) or "未提取需求修饰词",
                  listing_use="；".join(dict.fromkeys(r["listing_use"] for r in roots)) or "按完整搜索词核对产品与页面",
                  ad_expansion="；".join(dict.fromkeys(r["ad_expansion"] for r in roots)) or "按完整搜索词判断，不自动扩词",
                  relevance="待核对产品", target_asin=None, match_type="Exact（建议）",
                  annotation_basis="词面词典，未核验具体产品功能", exclude=False)
    override = config.get("query_annotations", {}).get(query, {})
    if override and not override.get("annotation_basis"):
        raise InputError("逐词人工注解必须填写 annotation_basis: " + query)
    result.update(override)
    if result["kind"] not in ("自有品牌词", "竞品品牌词", "通用需求词", "待确认词"):
        raise InputError("未知词类型: " + result["kind"])
    return result


def quality(row, conflicts):
    issues = []
    for stage in STAGES:
        if any(row.get(f"{scope}_{stage}") is None for scope in ("own", "market")):
            issues.append("缺失计数:" + stage)
        if row.get(f"own_{stage}_source") != "reported":
            issues.append("非原始计数:" + stage)
    if any((s["file"], s["row"]) in conflicts for s in row["sources"]):
        issues.append("计数份额冲突")
    return issues


def purchase_good(row, metrics, thresholds, issues):
    return (not issues and row["own_clicks"] >= thresholds["clicks"]
            and row["own_purchases"] >= thresholds["purchases"]
            and metrics["purchases_per_clicks_index"] is not None
            and metrics["purchases_per_clicks_index"] > 1)


def select_pool(row, metrics, thresholds, issues, annotation):
    if issues or annotation.get("exclude"):
        return None, issues or ["人工排除:" + annotation["annotation_basis"]]
    if purchase_good(row, metrics, thresholds, issues):
        return 1, ["购买/点击高于同词市场且达到样本下限"]
    advantages = [label for before, after, label in PAIRS
                  if row[f"own_{before}"] >= thresholds[before]
                  and metrics[f"{after}_per_{before}_index"] is not None
                  and metrics[f"{after}_per_{before}_index"] > 1]
    return (2, advantages) if advantages else (None, ["没有达到样本下限的阶段优势"])


def decompose(before, after):
    """Exact per-query P = market P * share identity; never infer causality."""
    m0, m1 = before["market_purchases"], after["market_purchases"]
    p0, p1 = before["own_purchases"], after["own_purchases"]
    delta = None if p0 is None or p1 is None else p1 - p0
    s0, s1 = divide(p0, m0), divide(p1, m1)
    if s0 is None or s1 is None:
        return dict(delta=delta, market_effect=None, share_effect=None, interaction=None,
                    unresolved=delta, comparable=False)
    return dict(delta=delta, market_effect=(m1-m0)*s0, share_effect=(s1-s0)*m0,
                interaction=(m1-m0)*(s1-s0), unresolved=0, comparable=True)


def stage_reviews(row, metrics, thresholds, issues, prior=None):
    if issues:
        return []
    reviews = []
    for before, after, label in (*PAIRS, ("clicks", "purchases", "购买/点击")):
        key = f"{after}_per_{before}"
        own, market, index = metrics[f"own_{key}"], metrics[f"market_{key}"], metrics[f"{key}_index"]
        if row[f"own_{before}"] < thresholds[before] or own is None or index is None:
            continue
        old = prior["metrics"] if prior and not prior["quality_issues"] and prior["raw"][f"own_{before}"] >= thresholds[before] else None
        old_own = old[f"own_{key}"] if old else None
        old_market = old[f"market_{key}"] if old else None
        declined = old_own is not None and old_market is not None and own < old_own - 1e-12
        if index < 1 - 1e-12 or declined:
            reviews.append(dict(stage=label, own=own, market=market, index=index,
                below_market=index < 1 - 1e-12, declined=declined,
                own_change_pp=(own-old_own)*100 if declined else None,
                market_change_pp=(market-old_market)*100 if declined else None))
    return reviews


def review_text(reviews):
    notes = []
    for r in reviews:
        parts = ["低于市场"] if r["below_market"] else []
        if r["declined"]:
            parts.append(f"较上期{r['own_change_pp']:+.2f}个百分点，市场{r['market_change_pp']:+.2f}个百分点")
        notes.append(r["stage"] + "：" + "；".join(parts))
    return "；".join(notes) or "未触发有足够样本的阶段检查提示"


def retail_text(evidence):
    labels = dict(clicks="点击", carts="加购", purchases="购买")
    notes = []
    for stage, p in evidence["prices"].items():
        if p["own"] is not None or p["market"] is not None:
            notes.append(f"{labels[stage]}价格中位数：自身{p['own'] if p['own'] is not None else '缺失'} {p['own_currency'] or '币种未知'} / 市场{p['market'] if p['market'] is not None else '缺失'} {p['market_currency'] or '币种未知'}")
    ship = evidence["shipping"]["purchases"]
    if any(v is not None for v in ship["counts"].values()):
        notes.append("市场购买配送承诺次数（当日/次日/两日）：" + "/".join(
            str(ship["counts"][k]) if ship["counts"][k] is not None else "缺失" for k in ("same_day", "one_day", "two_day")))
    return "；".join(notes) + "；仅作排查线索" if notes else "原表未提供价格/配送线索，需另核实"


def summarize_selection(detail, thresholds, scenarios):
    """Explain latest-period selection without altering either keyword pool."""
    grouped = defaultdict(list)
    for record in detail:
        grouped[(tuple(record["view"]), tuple(record["period"]), record["kind"])].append(record)
    diagnostics, root_groups = [], []
    for (view, period, kind), records in sorted(grouped.items()):
        baseline = {r["query"] for r in records if r["pool"] == 1}
        sensitivity = []
        for scenario in scenarios:
            kept = {r["query"] for r in records if not r["exclude"] and purchase_good(
                r["raw"], r["metrics"], {**thresholds, **scenario}, r["quality_issues"])}
            sensitivity.append(dict(**scenario, count=len(kept), queries=sorted(kept),
                                    added_queries=sorted(kept-baseline), removed_queries=sorted(baseline-kept)))
        diagnostics.append(dict(view=list(view), period=list(period), kind=kind,
            query_count=len(records), first_failure_counts=dict(Counter((r["purchase_blockers"] or ["通过"])[0] for r in records)),
            positive_purchase_queries=sum(not r["quality_issues"] and not r["exclude"] and (r["metrics"]["purchases_per_clicks_index"] or 0)>1 for r in records),
            sensitivity=sensitivity))
        by_root = defaultdict(list)
        for record in records:
            for root in {r["root"] for r in record["roots"]}:
                by_root[root].append(record)
        for root, members in sorted(by_root.items()):
            root_groups.append(dict(view=list(view), period=list(period), kind=kind, root=root,
                observed_forms=sorted({s for r in members for match in r["roots"] if match["root"]==root for s in match["surfaces"]}),
                query_count=len(members), queries=sorted(r["query"] for r in members),
                quality_issue_queries=sorted(r["query"] for r in members if r["quality_issues"]),
                excluded_queries=sorted(r["query"] for r in members if r["exclude"]),
                purchase_pool_queries=sorted(r["query"] for r in members if r["pool"]==1),
                metrics=aggregate([r["raw"] for r in members])))
    return diagnostics, root_groups


def build(rows, audit, config):
    thresholds, scenarios = validate_config(config)
    conflicts = {(w["source"], w["row"]) for w in audit.get("warnings", []) if w["code"] == "count_share_conflict"}
    views = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        key = tuple(row[k] for k in CONTEXT[:4])
        period = (row["start_date"], row["end_date"])
        if row["query"] in views[key][period]:
            raise InputError("业务分析输入含重复行，请使用引擎 normalized.json")
        views[key][period][row["query"]] = row
    pools, exclusions, detail, summaries, history, classes = [], [], [], [], [], []
    for view, periods_map in sorted(views.items()):
        periods = sorted(periods_map)
        latest, previous = periods[-1], periods[-2] if len(periods) > 1 else None
        common = set.intersection(*(set(periods_map[p]) for p in periods))
        for period in periods:
            all_rows = list(periods_map[period].values())
            for basket, subset in (("完整导出", all_rows), ("固定同词", [r for r in all_rows if r["query"] in common])):
                summaries.append(dict(view=list(view), period=list(period), basket=basket,
                                      days=(date.fromisoformat(period[1])-date.fromisoformat(period[0])).days+1,
                                      **aggregate(subset)))
            groups = defaultdict(list)
            for row in all_rows:
                a = annotate(row["query"], config)
                groups[a["kind"]].append(row)
            for kind, group in groups.items():
                classes.append(dict(view=list(view), period=list(period), kind=kind, **aggregate(group)))
        for left, right in zip(periods, periods[1:]):
            entries = []
            for query in sorted(common):
                a, b = periods_map[left][query], periods_map[right][query]
                issues = quality(a, conflicts) + quality(b, conflicts)
                parts = decompose(a,b)
                if issues:
                    parts.update(market_effect=None, share_effect=None, interaction=None,
                                 unresolved=parts["delta"], comparable=False)
                entries.append(dict(query=query, before_purchases=a["own_purchases"], after_purchases=b["own_purchases"],
                                    quality_issues=issues, **parts))
            unknown_delta = sum(e["delta"] is None for e in entries)
            fields = ("delta","market_effect","share_effect","interaction","unresolved")
            partial = {k:sum(e[k] for e in entries if e[k] is not None) for k in fields}
            history.append(dict(view=list(view), before=list(left), after=list(right), fixed_queries=len(common),
                                consecutive=date.fromisoformat(right[0]) == date.fromisoformat(left[1])+timedelta(days=1),
                                comparable=bool(entries) and not unknown_delta and all(e["comparable"] for e in entries),
                                totals_available=bool(entries) and not unknown_delta,
                                contributions=partial if entries and not unknown_delta else {k:None for k in fields},
                                available_subtotal=partial if entries else {k:None for k in fields},
                                unavailable_delta_queries=unknown_delta, entries=entries))
        for query, row in periods_map[latest].items():
            annotation = annotate(query, config)
            m, issues = aggregate([row]), quality(row, conflicts)
            pool, reasons = select_pool(row, m, thresholds, issues, annotation)
            blockers = purchase_blockers(row, m, thresholds, issues, annotation)
            per_period = []
            for period in periods:
                r = periods_map[period].get(query)
                if r is None:
                    per_period.append(dict(period=list(period), observed=False, purchase_good=False))
                else:
                    pm, pq = aggregate([r]), quality(r, conflicts)
                    per_period.append(dict(period=list(period), observed=True, raw=r, metrics=pm, quality_issues=pq,
                                           purchase_good=purchase_good(r, pm, thresholds, pq)))
            consecutive = bool(previous and date.fromisoformat(latest[0]) == date.fromisoformat(previous[1])+timedelta(days=1))
            persistent = pool == 1 and consecutive and per_period[-2]["purchase_good"]
            prior = per_period[-2] if consecutive and per_period[-2]["observed"] else None
            reviews = stage_reviews(row, m, thresholds, issues, prior)
            evidence = optional_evidence(row)
            check_labels = "、".join(r["stage"] for r in reviews)
            weak = (not issues and row["own_clicks"] >= thresholds["clicks"]
                    and m["purchases_per_clicks_index"] is not None and m["purchases_per_clicks_index"] < 1)
            if pool == 1:
                action = "品牌防御词审核" if annotation["kind"] == "自有品牌词" else "产品匹配后精准投放候选"
            elif weak:
                action = "先核查承接，暂不扩量"
            else:
                action = "核对产品与购买样本后再决定" if pool == 2 else "观察或补证据"
            if reviews:
                if weak:
                    action += "；重点检查" + check_labels
                elif pool == 1:
                    action += "；同时核查" + check_labels
                elif pool == 2:
                    action = ("核对产品与购买样本后再决定；另核查" + check_labels
                              if row["own_clicks"] < thresholds["clicks"] else
                              "先核查" + check_labels + "，确认后再测试投放")
            record = dict(query=query, keyword=row["query_raw"], view=list(view), period=list(latest),
                          pool=pool, reasons=reasons, **annotation, metrics=m, raw=row,
                          quality_issues=issues, purchase_weak=weak, persistent=bool(persistent),
                          purchase_blockers=blockers, purchase_gap="；".join(blockers) or "购买优势条件通过",
                          evidence_level="连续两期购买优势" if persistent else "单期购买优势" if pool == 1 else "阶段优势待验证",
                          valid_purchase_periods=sum(p["observed"] and not p.get("quality_issues") and p["metrics"]["purchases_per_clicks_index"] is not None and p["raw"]["own_clicks"] >= thresholds["clicks"] for p in per_period),
                          qualifying_purchase_periods=sum(p["purchase_good"] for p in per_period),
                          readiness="历史候选，非当前可投", action=action,
                          stage_reviews=reviews, stage_review_notes=review_text(reviews),
                          optional_evidence=evidence, retail_notes=retail_text(evidence),
                          missing="当前数据；目标ASIN及功能；可售/库存/价格/配送；广告CPC及利润边界",
                          per_period=per_period)
            detail.append(record)
            if pool:
                pools.append(record)
            else:
                exclusions.append(dict(query=query, view=list(view), period=list(latest), reasons=reasons, sources=row["sources"]))
    # Separate brand-defense and acquisition strategies in each pool; no invented score.
    pools.sort(key=lambda r:(r["pool"], ["自有品牌词","通用需求词","竞品品牌词","待确认词"].index(r["kind"]),
                             not r["persistent"], r["purchase_weak"], -r["metrics"]["own_purchases"],
                             -(r["metrics"]["query_volume"] or 0), -(r["metrics"]["purchases_per_clicks_index"] or 0), r["query"]))
    diagnostics, root_groups = summarize_selection(detail, thresholds, scenarios)
    return dict(schema_version=2, thresholds=thresholds, historical_only=True,
                classification_note="词面分类不证明产品适配；不同需求标签可重叠，四类词类型互斥",
                source_sha256s=[s["sha256"] for s in audit["sources"]],
                pool_counts=dict(Counter(str(r["pool"]) for r in pools)), excluded_count=len(exclusions),
                latest_query_count=len(detail), pools=pools, exclusions=exclusions, latest=detail,
                summary=summaries, classes=classes, history=history,
                selection_diagnostics=diagnostics, root_groups=root_groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--derived", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    directory, config_path, output = Path(args.derived), Path(args.config), Path(args.output)
    if output.exists() and any(output.iterdir()):
        raise InputError("输出目录非空，避免覆盖证据")
    result = build(json.loads((directory/"normalized.json").read_text(encoding="utf-8")),
                   json.loads((directory/"audit.json").read_text(encoding="utf-8")), json.loads(config_path.read_text(encoding="utf-8")))
    result["config_sha256"] = hashlib.sha256(config_path.read_bytes()).hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    (output/"business.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n", encoding="utf-8")
    write_csv(output/"未入选词及原因.csv", result["exclusions"])
    write_csv(output/"词类型汇总.csv",result["classes"])
    write_csv(output/"同词购买变化分解.csv", [dict(view=h["view"],before=h["before"],after=h["after"],**e) for h in result["history"] for e in h["entries"]])
    write_csv(output/"筛选条件与词根明细.csv", [dict(query=r["keyword"],view=r["view"],period=r["period"],kind=r["kind"],pool=r["pool"],
        root_terms=r["root_terms"],listing_use=r["listing_use"],ad_expansion=r["ad_expansion"],
        first_failure=(r["purchase_blockers"] or ["通过"])[0],purchase_blockers=r["purchase_blockers"],
        own_clicks=r["raw"]["own_clicks"],own_purchases=r["raw"]["own_purchases"],
        market_clicks=r["raw"]["market_clicks"],market_purchases=r["raw"]["market_purchases"],
        purchase_index=r["metrics"]["purchases_per_clicks_index"],sources=r["raw"]["sources"]) for r in result["latest"]])
    write_csv(output/"需求词根汇总.csv", result["root_groups"])
    write_csv(output/"门槛敏感性.csv", [dict(view=d["view"],period=d["period"],kind=d["kind"],**s) for d in result["selection_diagnostics"] for s in d["sensitivity"]])
    print(json.dumps({k:result[k] for k in ("pool_counts","excluded_count","latest_query_count")},ensure_ascii=False))


if __name__ == "__main__":
    main()
