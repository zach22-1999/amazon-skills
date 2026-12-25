#!/usr/bin/env python3
"""Pure SQP Analyzer (sqp-focus): market size & share, funnel stage indices,
S1-S4 signals, and actionable better-than-market / weaker-than-market keyword pools.

Zero external dependencies (Python 3.10+ stdlib only). No ad-account data required.
Rules:
  - Always compute rates from raw counts (never from SQP Rate columns divided by query volume).
  - Never fill missing values or zero denominators with 0.
  - S1/S2 require an adjacent prior period of matching granularity; single-period marks them "数据不够".
  - Brand/ASIN views, sites, and granularities are never mixed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

STAGES = ("impressions", "clicks", "carts", "purchases")
ACT, PASS, THIN = "需处理", "未命中", "数据不够"
GOOD = "好消息"

DEFAULT_THRESHOLDS = {
    "impressions": 100,
    "clicks": 30,
    "carts": 10,
    "purchases": 5,
    "volume_move": 0.20,
    "share_squeeze": 0.15,
    "funnel_index": 0.70,
}

# Column aliases (lower-cased, collapsed whitespace) covering official EN/ZH SQP exports (ASIN & Brand views)
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "query": ("search query", "搜索查询", "搜索词", "query"),
    "query_volume": ("search query volume", "搜索查询量", "搜索量", "query_volume"),
    "market_impressions": ("impressions: total count", "曝光量：总数", "展示量：总数", "market_impressions"),
    "own_impressions": ("impressions: asin count", "impressions: brand count", "曝光量：asin 计数", "曝光量：asin 数量", "曝光量：品牌计数", "曝光量：品牌数量", "own_impressions"),
    "market_clicks": ("clicks: total count", "点击量：总数", "market_clicks"),
    "own_clicks": ("clicks: asin count", "clicks: brand count", "点击量：asin 计数", "点击量：asin 数量", "点击量：品牌计数", "点击量：品牌数量", "own_clicks"),
    "market_carts": ("cart adds: total count", "购物车添加：总数", "加购数：总数", "market_carts"),
    "own_carts": ("cart adds: asin count", "cart adds: brand count", "购物车添加：asin 计数", "购物车添加：asin 数量", "购物车添加：品牌计数", "购物车添加：品牌数量", "own_carts"),
    "market_purchases": ("purchases: total count", "购买量：总数", "购买次数：总数", "market_purchases"),
    "own_purchases": ("purchases: asin count", "purchases: brand count", "购买量：asin 计数", "购买量：asin 数量", "购买量：品牌计数", "购买量：品牌数量", "own_purchases"),
    "reporting_date": ("reporting date", "报告日期", "start_date"),
    "end_date": ("end_date", "结束日期"),
    "period": ("period", "周期", "reporting range"),
    "impressions_share": ("impressions: asin share %", "impressions: brand share %", "曝光量：asin 占比 %", "曝光量：品牌占比 %"),
    "clicks_share": ("clicks: asin share %", "clicks: brand share %", "点击量：asin 占比 %", "点击量：品牌占比 %"),
    "carts_share": ("cart adds: asin share %", "cart adds: brand share %", "购物车添加：asin 占比 %", "购物车添加：品牌占比 %"),
    "purchases_share": ("purchases: asin share %", "purchases: brand share %", "购买量：asin 占比 %", "购买量：品牌占比 %"),
}

STAGE_LABELS = {
    "clicks_per_impressions": "曝光→点击",
    "carts_per_clicks": "点击→加购",
    "purchases_per_carts": "加购→购买",
    "purchases_per_clicks": "点击→购买",
}

RULES = (
    ("S1", "跟着需求动"),
    ("S2", "被挤出"),
    ("S3", "点击漏斗断"),
    ("S4", "购买漏斗断"),
)

MISSING_TOKENS = {"", "--", "-", "n/a", "na", "null", "none", "nan", "—", "暂无", "未提供"}


class InputError(ValueError):
    pass


def norm_text(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "")).strip().casefold()


def parse_number(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if s.casefold() in MISSING_TOKENS:
        return None
    s = s.replace(",", "").replace("%", "").strip()
    try:
        num = float(s)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def parse_share(val: Any) -> float | None:
    if val is None:
        return None
    raw = str(val).strip()
    if raw.casefold() in MISSING_TOKENS:
        return None
    num = parse_number(raw)
    if num is None:
        return None
    # Amazon SQP CSV Share % columns are always 0..100 percentages (even values < 1 like "0.59" = 0.59%)
    return num / 100.0


def divide(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def rel(new: float | None, old: float | None) -> float | None:
    if new is None or old is None or old == 0:
        return None
    return new / old - 1.0


def fmt_pct(v: float | None) -> str:
    if v is None:
        return "–"
    return "0%" if round(v * 100) == 0 else f"{v:+.0%}"


def parse_metadata_line(line: str) -> dict[str, str]:
    """Parse Seller Central SQP first metadata line like: ASIN=["B0..."],Reporting Range=["Weekly"],..."""
    meta: dict[str, str] = {}
    for m in re.finditer(r'([^=,]+)=\["([^"]*)"\]', line):
        meta[norm_text(m.group(1))] = m.group(2).strip()
    return meta


def infer_dates_from_meta(meta: dict[str, str], filename: str) -> tuple[str | None, str | None, str | None]:
    period = None
    rng = meta.get("reporting range", "").casefold()
    if "week" in rng:
        period = "WEEK"
    elif "month" in rng:
        period = "MONTH"
    elif "quarter" in rng:
        period = "QUARTER"
    # e.g. Select week=["Week 49 | 2026-11-29 - 2026-12-05 2026"] or dates in filename
    joined = " ".join(meta.values()) + " " + filename
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", joined)
    if len(dates) >= 2:
        return dates[-2], dates[-1], period
    dates_u = re.findall(r"\d{4}_\d{2}_\d{2}", joined)
    if len(dates_u) >= 2:
        return dates_u[-2].replace("_", "-"), dates_u[-1].replace("_", "-"), period
    return None, None, period


def resolve_columns(fieldnames: list[str], overrides: dict[str, str] | None = None) -> dict[str, str]:
    normalized = {norm_text(h): h for h in fieldnames if h is not None}
    mapping: dict[str, str] = {}
    overrides = overrides or {}
    for canonical, aliases in COLUMN_ALIASES.items():
        if canonical in overrides:
            target = overrides[canonical]
            if target not in fieldnames:
                raise InputError(f"列映射 {canonical} -> {target} 在原表中不存在")
            mapping[canonical] = target
            continue
        for alias in aliases:
            if alias in normalized:
                mapping[canonical] = normalized[alias]
                break
    required = ["query", "query_volume"] + [f"{scope}_{s}" for s in STAGES for scope in ("market", "own")]
    missing = [k for k in required if k not in mapping]
    if missing:
        raise InputError("SQP 文件缺少必需列：" + "、".join(missing))
    return mapping


def load_sqp_file(spec: dict[str, Any], default_meta: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = Path(spec["file"])
    if not path.exists():
        raise InputError(f"找不到 SQP 文件：{path}")
    raw_bytes = path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8-sig")
    lines = text.splitlines()
    if not lines:
        raise InputError(f"SQP 文件为空：{path}")

    meta: dict[str, str] = {}
    header_idx = 0
    if '=["' in lines[0] and "search query" not in lines[0].casefold() and "搜索" not in lines[0]:
        meta = parse_metadata_line(lines[0])
        header_idx = 1

    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = csv.DictReader(lines[header_idx:], delimiter=delim)
    if not reader.fieldnames:
        raise InputError(f"SQP 文件缺少表头：{path}")
    colmap = resolve_columns(reader.fieldnames, spec.get("column_map"))

    inferred_start, inferred_end, inferred_period = infer_dates_from_meta(meta, path.name)
    start_date = spec.get("start_date") or inferred_start
    end_date = spec.get("end_date") or inferred_end
    period = (spec.get("period") or inferred_period or default_meta.get("period") or "WEEK").upper()
    view_type = (spec.get("view_type") or ("asin" if "asin" in meta else "brand" if "brand" in meta else default_meta.get("view_type") or "asin")).lower()
    view_id = spec.get("view_id") or meta.get("asin") or meta.get("brand") or default_meta.get("view_id") or "DEFAULT"
    marketplace = (spec.get("marketplace") or default_meta.get("marketplace") or "US").upper()

    rows: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for line_no, raw in enumerate(reader, start=header_idx + 2):
        q_raw = str(raw.get(colmap["query"]) or "").strip()
        if not q_raw:
            continue
        q = norm_text(q_raw)
        row_start = start_date
        row_end = end_date
        if not row_start and "reporting_date" in colmap:
            rd = str(raw.get(colmap["reporting_date"]) or "").strip()
            if re.match(r"^\d{4}-\d{2}-\d{2}$", rd):
                row_end = rd
                if "end_date" in colmap and re.match(r"^\d{4}-\d{2}-\d{2}$", str(raw.get(colmap["end_date"]) or "").strip()):
                    row_start = rd
                    row_end = str(raw.get(colmap["end_date"])).strip()
                else:
                    delta_days = 6 if period == "WEEK" else 29 if period == "MONTH" else 89
                    row_start = (date.fromisoformat(rd) - timedelta(days=delta_days)).isoformat()
        if not row_start or not row_end:
            raise InputError(f"{path.name} 无法识别周期起止日期，请在配置或文件名中标明 start_date / end_date")

        item: dict[str, Any] = {
            "query": q,
            "query_raw": q_raw,
            "query_volume": parse_number(raw.get(colmap["query_volume"])),
            "marketplace": marketplace,
            "view_type": view_type,
            "view_id": view_id,
            "period": period,
            "start_date": row_start,
            "end_date": row_end,
            "source_file": path.name,
            "source_line": line_no,
        }
        quality_issues: list[str] = []
        for s in STAGES:
            mk = parse_number(raw.get(colmap[f"market_{s}"]))
            ow = parse_number(raw.get(colmap[f"own_{s}"]))
            if mk is None or ow is None:
                quality_issues.append(f"缺失计数:{s}")
            item[f"market_{s}"] = mk
            item[f"own_{s}"] = ow
            # Check reported share conflict if present (tolerance 0.5pp for rounding)
            sk = f"{s}_share"
            if sk in colmap:
                rep_share = parse_share(raw.get(colmap[sk]))
                calc_share = divide(ow, mk)
                if rep_share is not None and calc_share is not None and abs(rep_share - calc_share) > 0.005:
                    quality_issues.append(f"计数份额冲突:{s}")
        item["quality_issues"] = quality_issues

        dedup_key = f"{row_start}|{row_end}|{q}"
        if dedup_key in seen:
            prev = seen[dedup_key]
            same_counts = all(prev[f"{sc}_{s}"] == item[f"{sc}_{s}"] for sc in ("market", "own") for s in STAGES)
            if not same_counts:
                raise InputError(f"{path.name} 第 {line_no} 行存在冲突重复词：{q_raw}")
            warnings.append(f"{path.name}: 去重完全重复行 {q_raw} (行 {line_no})")
            continue
        seen[dedup_key] = item
        rows.append(item)

    source_info = {
        "file": path.name,
        "sha256": sha256,
        "rows": len(rows),
        "marketplace": marketplace,
        "view_type": view_type,
        "view_id": view_id,
        "period": period,
        "start_date": start_date,
        "end_date": end_date,
        "warnings": warnings,
    }
    return rows, source_info


def compute_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def strict_sum(key: str) -> float | None:
        vals = [r[key] for r in rows]
        if not vals or any(v is None for v in vals):
            return None
        return sum(vals)

    out: dict[str, Any] = {
        "query_count": len(rows),
        "query_volume": strict_sum("query_volume"),
    }
    for s in STAGES:
        for sc in ("market", "own"):
            out[f"{sc}_{s}"] = strict_sum(f"{sc}_{s}")
        out[f"{s}_share"] = divide(out[f"own_{s}"], out[f"market_{s}"])

    pairs = (
        ("impressions", "clicks"),
        ("clicks", "carts"),
        ("carts", "purchases"),
        ("clicks", "purchases"),
    )
    for before, after in pairs:
        name = f"{after}_per_{before}"
        for sc in ("market", "own"):
            out[f"{sc}_{name}"] = divide(out[f"{sc}_{after}"], out[f"{sc}_{before}"])
        out[f"{name}_index"] = divide(out[f"own_{name}"], out[f"market_{name}"])
    return out


def is_brand_query(query: str, brand_aliases: list[str]) -> bool:
    for alias in brand_aliases:
        a = norm_text(alias)
        if not a:
            continue
        if re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", query):
            return True
    return False


def is_adjacent(prior_end: str, curr_start: str) -> bool:
    return date.fromisoformat(curr_start) == date.fromisoformat(prior_end) + timedelta(days=1)


def weakest_substage(m: dict[str, Any]) -> tuple[str | None, float | None]:
    subs = {
        "点击→加购": m["carts_per_clicks_index"],
        "加购→购买": m["purchases_per_carts_index"],
    }
    valid = {k: v for k, v in subs.items() if v is not None}
    if not valid:
        return None, None
    key = min(valid, key=valid.get)
    return key, valid[key]


def stage_hint(stage_name: str | None) -> str:
    if stage_name == "曝光→点击":
        return "先核搜索缩略图、标题前段、价格展示与需求匹配"
    if stage_name == "点击→加购":
        return "先核详情页首屏、卖点差异化与购买顾虑"
    if stage_name == "加购→购买":
        return "先核售价优惠、库存可售、配送时效与评论"
    return "核产品匹配度、页面承接与价格配送"


def evaluate_rules(
    curr_row: dict[str, Any],
    curr_m: dict[str, Any],
    prior_row: dict[str, Any] | None,
    prior_m: dict[str, Any] | None,
    th: dict[str, float],
) -> list[dict[str, Any]]:
    bad = bool(curr_row["quality_issues"])
    has_prior = (
        not bad
        and prior_row is not None
        and prior_m is not None
        and not prior_row["quality_issues"]
        and is_adjacent(prior_row["end_date"], curr_row["start_date"])
    )
    cells: list[dict[str, Any]] = []

    # S1 / S2 demand move & share squeeze
    if not has_prior:
        msg = "无相邻上期 SQP 或数据质量异常"
        cells.append({"rule": "S1", "name": "跟着需求动", "state": THIN, "value": None, "note": msg})
        cells.append({"rule": "S2", "name": "被挤出", "state": THIN, "value": None, "note": msg})
    else:
        vol_chg = rel(curr_m["query_volume"], prior_m["query_volume"])
        imp_chg = rel(curr_m["impressions_share"], prior_m["impressions_share"])
        if vol_chg is None or imp_chg is None:
            msg = "搜索量或曝光份额不可算"
            cells.append({"rule": "S1", "name": "跟着需求动", "state": THIN, "value": None, "note": msg})
            cells.append({"rule": "S2", "name": "被挤出", "state": THIN, "value": None, "note": msg})
        else:
            note = f"搜索量 {fmt_pct(vol_chg)}，曝光份额相对 {fmt_pct(imp_chg)}"
            s1_hit = abs(vol_chg) >= th["volume_move"] and abs(imp_chg) < th["share_squeeze"]
            s2_hit = vol_chg > -th["volume_move"] and imp_chg <= -th["share_squeeze"]
            cells.append({"rule": "S1", "name": "跟着需求动", "state": ACT if s1_hit else PASS, "value": vol_chg, "note": note})
            cells.append({"rule": "S2", "name": "被挤出", "state": ACT if s2_hit else PASS, "value": imp_chg, "note": note})

    # S3 click funnel break
    ctr_idx = curr_m["clicks_per_impressions_index"]
    if bad or ctr_idx is None or (curr_row["own_impressions"] or 0) < th["impressions"]:
        cells.append({"rule": "S3", "name": "点击漏斗断", "state": THIN, "value": None, "note": f"曝光不足 {int(th['impressions'])} 或数据异常"})
    else:
        cells.append({
            "rule": "S3",
            "name": "点击漏斗断",
            "state": ACT if ctr_idx < th["funnel_index"] else PASS,
            "value": ctr_idx,
            "note": f"点击率为市场的 {ctr_idx:.2f} 倍",
        })

    # S4 purchase funnel break
    buy_idx = curr_m["purchases_per_clicks_index"]
    if bad or buy_idx is None or (curr_row["own_clicks"] or 0) < th["clicks"]:
        cells.append({"rule": "S4", "name": "购买漏斗断", "state": THIN, "value": None, "note": f"点击不足 {int(th['clicks'])} 或数据异常"})
    else:
        wk_name, wk_val = weakest_substage(curr_m)
        note = f"购买率为市场的 {buy_idx:.2f} 倍"
        if wk_name is not None and wk_val is not None:
            note += f"；更弱环节：{wk_name} {wk_val:.2f}"
        cells.append({
            "rule": "S4",
            "name": "购买漏斗断",
            "state": ACT if buy_idx < th["funnel_index"] else PASS,
            "value": buy_idx,
            "note": note,
        })
    return cells


def analyze(files: list[dict[str, Any]], config: dict[str, Any]) -> dict[str, Any]:
    th = {**DEFAULT_THRESHOLDS, **(config.get("thresholds") or {})}
    brand_aliases = config.get("brand_aliases") or []
    default_meta = {
        "marketplace": config.get("marketplace", "US"),
        "view_type": config.get("view_type"),
        "view_id": config.get("view_id"),
        "period": config.get("period"),
    }

    all_rows: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    for spec in files:
        rows, info = load_sqp_file(spec, default_meta)
        all_rows.extend(rows)
        sources.append(info)

    if not all_rows:
        raise InputError("所有 SQP 文件均无有效搜索词行")

    # Enforce consistent marketplace / view_type / view_id / period granularity
    contexts = {(r["marketplace"], r["view_type"], r["view_id"], r["period"]) for r in all_rows}
    if len(contexts) != 1:
        raise InputError(f"输入包含混合站点/视图/对象/周期粒度，请分开分析：{sorted(contexts)}")
    marketplace, view_type, view_id, period_type = next(iter(contexts))

    by_period: dict[tuple[str, str], dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in all_rows:
        pk = (r["start_date"], r["end_date"])
        if r["query"] in by_period[pk]:
            prev = by_period[pk][r["query"]]
            same = all(prev[f"{sc}_{s}"] == r[f"{sc}_{s}"] for sc in ("market", "own") for s in STAGES)
            if not same:
                raise InputError(f"跨文件存在冲突重复词 {r['query_raw']}（周期 {pk[0]} ~ {pk[1]}）")
            continue
        by_period[pk][r["query"]] = r

    periods = sorted(by_period.keys())
    latest = periods[-1]
    prev_period = periods[-2] if len(periods) >= 2 else None

    period_summaries = []
    for pk in periods:
        m = compute_metrics(list(by_period[pk].values()))
        period_summaries.append({"period": list(pk), **m})

    latest_rows = by_period[latest]
    board: list[dict[str, Any]] = []
    better_pool: list[dict[str, Any]] = []
    weaker_pool: list[dict[str, Any]] = []
    thin_pool: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []

    for q, row in latest_rows.items():
        m = compute_metrics([row])
        prior_row = by_period[prev_period].get(q) if prev_period else None
        prior_m = compute_metrics([prior_row]) if prior_row else None
        is_brand = is_brand_query(q, brand_aliases)
        kind = "品牌词" if is_brand else "通用词"
        bad = bool(row["quality_issues"])

        cells = evaluate_rules(row, m, prior_row, prior_m, th)
        cell_map = {c["rule"]: c for c in cells}

        # Check persistent advantage on adjacent prior period
        def passes_better(r: dict[str, Any], mm: dict[str, Any]) -> bool:
            idx = mm["purchases_per_clicks_index"]
            return (
                not r["quality_issues"]
                and (r["own_clicks"] or 0) >= th["clicks"]
                and (r["own_purchases"] or 0) >= th["purchases"]
                and idx is not None
                and idx > 1.0
            )

        is_better = passes_better(row, m)
        is_persistent = bool(
            is_better
            and prior_row is not None
            and prior_m is not None
            and is_adjacent(prior_row["end_date"], row["start_date"])
            and passes_better(prior_row, prior_m)
        )
        is_weaker = (
            not bad
            and (row["own_clicks"] or 0) >= th["clicks"]
            and m["purchases_per_clicks_index"] is not None
            and m["purchases_per_clicks_index"] < 1.0
        )

        # Weakest stage among valid funnel indices
        stage_indices = {
            "曝光→点击": m["clicks_per_impressions_index"],
            "点击→加购": m["carts_per_clicks_index"],
            "加购→购买": m["purchases_per_carts_index"],
        }
        valid_stages = {k: v for k, v in stage_indices.items() if v is not None}
        weakest_stage = min(valid_stages, key=valid_stages.get) if valid_stages else None

        trend = []
        for pk in periods:
            tr = by_period[pk].get(q)
            if tr is None:
                trend.append({"period": list(pk), "observed": False, "query_volume": None, "market_purchases": None, "own_purchases": None, "purchases_share": None, "impressions_share": None})
            else:
                tm = compute_metrics([tr])
                trend.append({
                    "period": list(pk),
                    "observed": True,
                    "query_volume": tm["query_volume"],
                    "market_purchases": tm["market_purchases"],
                    "own_purchases": tm["own_purchases"],
                    "purchases_share": tm["purchases_share"],
                    "impressions_share": tm["impressions_share"],
                })

        if is_better:
            pool_name = "比市场好"
            pool_tag = "连续两期优势" if is_persistent else "单期优势"
            ad_advice = "品牌防御：核对精准组是否覆盖与出价" if is_brand else "核对广告后台是否已单独建精准投放，未建就加"
        elif is_weaker:
            pool_name = "比市场弱"
            pool_tag = "点击够但购买弱"
            ad_advice = "暂不扩量；" + stage_hint(weakest_stage)
        else:
            pool_name = "观察"
            pool_tag = "数据质量异常" if bad else ("点击/购买样本不足" if (row["own_clicks"] or 0) < th["clicks"] else "购买与市场持平")
            ad_advice = "先补周期或继续观察，不据此大调广告"

        rec = {
            "query": q,
            "keyword": row["query_raw"],
            "kind": kind,
            "pool": pool_name,
            "pool_tag": pool_tag,
            "persistent": is_persistent,
            "query_volume": m["query_volume"],
            "market_impressions": m["market_impressions"],
            "own_impressions": m["own_impressions"],
            "market_clicks": m["market_clicks"],
            "own_clicks": m["own_clicks"],
            "market_carts": m["market_carts"],
            "own_carts": m["own_carts"],
            "market_purchases": m["market_purchases"],
            "own_purchases": m["own_purchases"],
            "impressions_share": m["impressions_share"],
            "clicks_share": m["clicks_share"],
            "carts_share": m["carts_share"],
            "purchases_share": m["purchases_share"],
            "stage_index": {
                "clicks_per_impressions": m["clicks_per_impressions_index"],
                "carts_per_clicks": m["carts_per_clicks_index"],
                "purchases_per_carts": m["purchases_per_carts_index"],
                "purchases_per_clicks": m["purchases_per_clicks_index"],
            },
            "own_ctr": m["own_clicks_per_impressions"],
            "market_ctr": m["market_clicks_per_impressions"],
            "own_buy_rate": m["own_purchases_per_clicks"],
            "market_buy_rate": m["market_purchases_per_clicks"],
            "weakest_stage": weakest_stage,
            "ad_advice": ad_advice,
            "quality_issues": row["quality_issues"],
            "cells": cells,
            "trend": trend,
        }
        board.append(rec)

        if is_better:
            better_pool.append(rec)
        elif is_weaker:
            weaker_pool.append(rec)
        else:
            thin_pool.append(rec)

        # Build operator action rows
        if cell_map["S2"]["state"] == ACT:
            actions.append({
                "priority": 1, "tag": "S2 被挤出", "state": ACT, "keyword": rec["keyword"], "kind": kind,
                "action": "查自然位与竞价", "where": "核查/广告", "evidence": cell_map["S2"]["note"],
                "advice": "先确认自然位是否下滑，再决定提竞价还是查 Listing", "review": "下周曝光份额",
            })
        if cell_map["S4"]["state"] == ACT:
            wk, _ = weakest_substage(m)
            actions.append({
                "priority": 2, "tag": "S4 购买漏斗断", "state": ACT, "keyword": rec["keyword"], "kind": kind,
                "action": "改详情页承接", "where": "Listing", "evidence": cell_map["S4"]["note"],
                "advice": "先不加广告；" + stage_hint(wk), "review": "下周购买/点击指数",
            })
        if cell_map["S3"]["state"] == ACT:
            actions.append({
                "priority": 3, "tag": "S3 点击漏斗断", "state": ACT, "keyword": rec["keyword"], "kind": kind,
                "action": "改主图/价格展示", "where": "Listing", "evidence": cell_map["S3"]["note"],
                "advice": "先不加广告；" + stage_hint("曝光→点击"), "review": "下周点击率指数",
            })
        if is_weaker and cell_map["S4"]["state"] != ACT:
            actions.append({
                "priority": 4, "tag": "弱词排查", "state": ACT, "keyword": rec["keyword"], "kind": kind,
                "action": "暂不扩量", "where": "广告后台", "evidence": f"点击 {int(row['own_clicks'])}，购买率指数 {m['purchases_per_clicks_index']:.2f}",
                "advice": rec["ad_advice"], "review": "下周购买/点击指数",
            })
        if cell_map["S1"]["state"] == ACT:
            direction = "加" if (cell_map["S1"]["value"] or 0) > 0 else "减"
            actions.append({
                "priority": 5, "tag": "S1 跟着需求动", "state": ACT, "keyword": rec["keyword"], "kind": kind,
                "action": f"跟着{direction}预算/备货", "where": "广告后台", "evidence": cell_map["S1"]["note"],
                "advice": f"市场搜索量波动较大但曝光份额稳定，评估{direction}投入", "review": "下周曝光份额与购买",
            })
        if is_better:
            actions.append({
                "priority": 6, "tag": "好词收割", "state": GOOD, "keyword": rec["keyword"], "kind": kind,
                "action": "核精准投放", "where": "广告后台", "evidence": f"{pool_tag}；购买 {int(row['own_purchases'])}，购买率指数 {m['purchases_per_clicks_index']:.2f}",
                "advice": rec["ad_advice"], "review": "精准组订单与 ACOS",
            })

    board.sort(key=lambda r: (-(r["query_volume"] or 0), r["query"]))
    better_pool.sort(key=lambda r: (r["kind"] != "通用词", not r["persistent"], -(r["own_purchases"] or 0), -(r["query_volume"] or 0)))
    weaker_pool.sort(key=lambda r: (-(r["own_clicks"] or 0), r["stage_index"]["purchases_per_clicks"] or 99))
    vol_map = {r["keyword"]: r["query_volume"] or 0 for r in board}
    actions.sort(key=lambda a: (a["priority"], -vol_map.get(a["keyword"], 0), a["keyword"]))
    for i, a in enumerate(actions, 1):
        a["no"] = i
        del a["priority"]

    # Default focus word: largest non-brand word with at least one ACT cell or weaker pool
    focus = next(
        (r for r in board if r["kind"] == "通用词" and (r["pool"] == "比市场弱" or any(c["state"] == ACT for c in r["cells"]))),
        board[0],
    )
    focus_q = norm_text(config.get("focus_query", ""))
    if focus_q:
        matched = next((r for r in board if r["query"] == focus_q), None)
        if not matched:
            raise InputError(f"focus_query 不在最新期：{config['focus_query']}")
        focus = matched

    # Rule counts
    rule_stats = []
    for rid, rname in RULES:
        counts = {s: sum(1 for r in board for c in r["cells"] if c["rule"] == rid and c["state"] == s) for s in (ACT, PASS, THIN)}
        rule_stats.append({"id": rid, "name": rname, "counts": counts})

    return {
        "schema_version": "1.0",
        "tool": "sqp-focus",
        "context": {
            "marketplace": marketplace,
            "view_type": view_type,
            "view_id": view_id,
            "period_type": period_type,
            "periods": [list(p) for p in periods],
            "latest_period": list(latest),
            "has_prior_adjacent": bool(prev_period and is_adjacent(prev_period[1], latest[0])),
        },
        "thresholds": th,
        "brand_aliases": brand_aliases,
        "sources": sources,
        "period_summaries": period_summaries,
        "rules": rule_stats,
        "counts": {
            "total_queries": len(board),
            "better": len(better_pool),
            "weaker": len(weaker_pool),
            "observe": len(thin_pool),
            "actions": len(actions),
        },
        "board": board,
        "better_keywords": better_pool,
        "weaker_keywords": weaker_pool,
        "actions": actions,
        "focus": {
            "keyword": focus["keyword"],
            "weakest_stage": focus["weakest_stage"],
            "stage_index": focus["stage_index"],
            "trend": focus["trend"],
            "ad_advice": focus["ad_advice"],
        },
        "notes": [
            "所有转化率均按原始计数计算（购买÷点击等），不使用原表除以搜索查询量的 Rate 列",
            "市场数值包含自身；“比市场好”仅表示高于同词市场均值，不等于广告盈利，投放前需核实际 CPC 与 ACOS",
            "S1–S4 阈值是筛查参数，不是平台官方标准或统计显著性证明",
            "本工具仅依赖 SQP 报告，不推算 CPC、ACOS、预算耗尽或 SP/SB 叠投",
        ],
    }


def csv_safe(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, (int, float)):
        return val
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        try:
            float(s)
        except ValueError:
            return "'" + s
    return s


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: csv_safe(r.get(k)) for k in fieldnames})


def export_outputs(result: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "focus_summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    write_csv(
        out_dir / "比市场好的词.csv",
        ["搜索词", "词类型", "持续性", "搜索量", "自身点击", "自身购买", "购买份额", "曝光→点击指数", "点击→加购指数", "加购→购买指数", "购买率指数", "广告建议"],
        [
            {
                "搜索词": r["keyword"],
                "词类型": r["kind"],
                "持续性": r["pool_tag"],
                "搜索量": r["query_volume"],
                "自身点击": r["own_clicks"],
                "自身购买": r["own_purchases"],
                "购买份额": round(r["purchases_share"], 4) if r["purchases_share"] is not None else "",
                "曝光→点击指数": round(r["stage_index"]["clicks_per_impressions"], 2) if r["stage_index"]["clicks_per_impressions"] is not None else "",
                "点击→加购指数": round(r["stage_index"]["carts_per_clicks"], 2) if r["stage_index"]["carts_per_clicks"] is not None else "",
                "加购→购买指数": round(r["stage_index"]["purchases_per_carts"], 2) if r["stage_index"]["purchases_per_carts"] is not None else "",
                "购买率指数": round(r["stage_index"]["purchases_per_clicks"], 2) if r["stage_index"]["purchases_per_clicks"] is not None else "",
                "广告建议": r["ad_advice"],
            }
            for r in result["better_keywords"]
        ],
    )

    write_csv(
        out_dir / "比市场弱的词.csv",
        ["搜索词", "词类型", "搜索量", "自身点击", "自身购买", "购买份额", "曝光→点击指数", "点击→加购指数", "加购→购买指数", "购买率指数", "最弱环节", "排查与广告建议"],
        [
            {
                "搜索词": r["keyword"],
                "词类型": r["kind"],
                "搜索量": r["query_volume"],
                "自身点击": r["own_clicks"],
                "自身购买": r["own_purchases"],
                "购买份额": round(r["purchases_share"], 4) if r["purchases_share"] is not None else "",
                "曝光→点击指数": round(r["stage_index"]["clicks_per_impressions"], 2) if r["stage_index"]["clicks_per_impressions"] is not None else "",
                "点击→加购指数": round(r["stage_index"]["carts_per_clicks"], 2) if r["stage_index"]["carts_per_clicks"] is not None else "",
                "加购→购买指数": round(r["stage_index"]["purchases_per_carts"], 2) if r["stage_index"]["purchases_per_carts"] is not None else "",
                "购买率指数": round(r["stage_index"]["purchases_per_clicks"], 2) if r["stage_index"]["purchases_per_clicks"] is not None else "",
                "最弱环节": r["weakest_stage"] or "",
                "排查与广告建议": r["ad_advice"],
            }
            for r in result["weaker_keywords"]
        ],
    )

    write_csv(
        out_dir / "本周操作单.csv",
        ["序号", "标签", "状态", "搜索词", "词类型", "动作", "在哪里做", "依据", "怎么处理", "复查看什么", "负责人", "完成"],
        [
            {
                "序号": a["no"], "标签": a["tag"], "状态": a["state"], "搜索词": a["keyword"], "词类型": a["kind"],
                "动作": a["action"], "在哪里做": a["where"], "依据": a["evidence"], "怎么处理": a["advice"],
                "复查看什么": a["review"], "负责人": "", "完成": "未完成",
            }
            for a in result["actions"]
        ],
    )

    write_csv(
        out_dir / "SQP诊断明细.csv",
        ["搜索词", "词类型", "分组", "搜索量", "市场购买", "自身购买", "曝光份额", "购买份额", "曝光→点击指数", "点击→加购指数", "加购→购买指数", "购买率指数", "S1", "S2", "S3", "S4", "最弱环节", "质量警告"],
        [
            {
                "搜索词": r["keyword"], "词类型": r["kind"], "分组": r["pool"],
                "搜索量": r["query_volume"], "市场购买": r["market_purchases"], "自身购买": r["own_purchases"],
                "曝光份额": round(r["impressions_share"], 4) if r["impressions_share"] is not None else "",
                "购买份额": round(r["purchases_share"], 4) if r["purchases_share"] is not None else "",
                "曝光→点击指数": round(r["stage_index"]["clicks_per_impressions"], 2) if r["stage_index"]["clicks_per_impressions"] is not None else "",
                "点击→加购指数": round(r["stage_index"]["carts_per_clicks"], 2) if r["stage_index"]["carts_per_clicks"] is not None else "",
                "加购→购买指数": round(r["stage_index"]["purchases_per_carts"], 2) if r["stage_index"]["purchases_per_carts"] is not None else "",
                "购买率指数": round(r["stage_index"]["purchases_per_clicks"], 2) if r["stage_index"]["purchases_per_clicks"] is not None else "",
                **{c["rule"]: c["state"] for c in r["cells"]},
                "最弱环节": r["weakest_stage"] or "",
                "质量警告": "；".join(r["quality_issues"]),
            }
            for r in result["board"]
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", nargs="+", required=True, help="1 个或多个 SQP CSV/TSV 文件")
    parser.add_argument("--config", help="可选 JSON 配置（brand_aliases、thresholds、focus_query 等）")
    parser.add_argument("--output", required=True, help="输出目录（需为空或不存在）")
    args = parser.parse_args()

    out_dir = Path(args.output)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise InputError(f"输出目录非空，避免覆盖已有证据：{out_dir}")

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8")) if args.config else {}
    file_specs = [{"file": p} for p in args.input]
    result = analyze(file_specs, cfg)
    export_outputs(result, out_dir)
    print(json.dumps({
        "latest_period": result["context"]["latest_period"],
        "counts": result["counts"],
        "output": str(out_dir),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
