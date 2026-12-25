#!/usr/bin/env python3
"""Local SQP evidence engine. No network, account access, or business mutations.

Generalizes weighted counts and fixed-query cohorts from the workspace's
historical growth-diagnosis scripts. See ../references/methodology.md.
"""
from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import io
import json
import math
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

STAGES = ("impressions", "clicks", "carts", "purchases")
CONTEXT = ("marketplace", "view_type", "view_id", "period", "start_date", "end_date")
DEFAULT_THRESHOLDS = {"impressions": 100, "clicks": 30, "carts": 10}
REPORT_TYPE = "GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT"
MISSING = {"", "--", "-", "n/a", "na", "null", "none", "nan", "—", "暂无", "未提供"}


class InputError(ValueError):
    pass


def norm(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value))).strip()


def header_key(value):
    return re.sub(r"[\s:_%()]+", "", norm(value).casefold())


ALIASES = {
    "query": ["Search Query", "搜索查询"],
    "query_volume": ["Search Query Volume", "搜索查询量"],
    "query_score": ["Search Query Score", "搜索查询得分"],
    "start_date": ["Start Date", "开始日期"],
    "end_date": ["End Date", "结束日期"],
    "report_date": ["Reporting Date", "Report Date", "报告日期"],
    "view_id": ["ASIN"],
    "market_impressions": ["Impressions: Total Count", "曝光：曝光总量"],
    "market_clicks": ["Clicks: Total Count", "点击量：总次数"],
    "market_carts": ["Cart Adds: Total Count", "购物车添加：总数"],
    "market_purchases": ["Purchases: Total Count", "购买：下单总数"],
}
for stage, label, chinese in (
    ("impressions", "Impressions", ["曝光: {v}曝光量", "曝光: {v}数量", "曝光: {v}计数"]),
    ("clicks", "Clicks", ["点击量: {v}点击量", "点击量: {v}数量", "点击量: {v}计数"]),
    ("carts", "Cart Adds", ["购物车添加: {v}数量", "加入购物车: {v}加购数", "购物车添加: {v}计数"]),
    ("purchases", "Purchases", ["购买次数: {v}数量", "下单: {v}下单数", "购买次数: {v}计数"]),
):
    ALIASES[f"own_{stage}"] = [f"{label}: {v} Count" for v in ("Brand", "ASIN")]
    ALIASES[f"own_{stage}"] += [s.format(v=v) for s in chinese for v in ("品牌", "ASIN")]
    ALIASES[f"{stage}_share"] = [f"{label}: {v} Share %" for v in ("Brand", "ASIN")]
ALIASES["impressions_share"] += ["曝光: 品牌曝光占比 %", "曝光: ASIN 曝光占比 %"]
ALIASES["clicks_share"] += ["点击量: 品牌点击占比 %", "点击量: ASIN 份额 %"]
ALIASES["carts_share"] += ["购物车添加: 品牌份额 %", "加入购物车: ASIN 加购占比 %"]
ALIASES["purchases_share"] += ["购买次数: 品牌份额 %", "下单: ASIN 占比 %"]

# Optional native fields: retain reported values without changing core selection.
EXTRA_FIELDS = []
for stage, label, zh, api in (("clicks", "Clicks", "点击量", "Click"),
                             ("carts", "Cart Adds", "购物车添加", "CartAdd"),
                             ("purchases", "Purchases", "购买", "Purchase")):
    key = f"reported_{stage}_rate"
    ALIASES[key] = [f"{label}: {api.replace('CartAdd', 'Cart Add')} Rate %", f"{zh}: 比率 %", f"{zh}: 率 %"]
    EXTRA_FIELDS.append(key)
    for scope, views in (("market", ["Total"]), ("own", ["Brand", "ASIN"])):
        key = f"{scope}_{stage}_median_price"
        ALIASES[key] = [f"{label}: {v} Median Price" for v in views]
        ALIASES[key] += [f"{label}: {v + ' ' if v != 'Total' else ''}Price (Median)" for v in views]
        EXTRA_FIELDS += [key, key + "_currency"]
        ALIASES[key + "_currency"] = []
    for speed, label_speed in (("same_day", "Same Day"), ("one_day", "One Day"), ("two_day", "Two Day")):
        key = f"market_{stage}_{speed}_shipping"
        ALIASES[key] = [f"{label}: {label_speed} Shipping Speed"]
        EXTRA_FIELDS.append(key)
ALIASES["currency"] = ["Currency", "Currency Code", "币种"]


def decimal_value(value, field, unit=None):
    if value is None or norm(value).casefold() in MISSING:
        return None
    if isinstance(value, bool):
        raise InputError(f"{field}: 布尔值不是数值")
    text = norm(value).replace(",", "")
    percent = text.endswith("%")
    if percent and unit == "amount":
        raise InputError(f"{field}: 价格不能带百分号")
    if unit != "amount" and not percent and unit not in ("percent", "fraction"):
        raise InputError("原始 Rate 裸数必须声明 rate_unit: percent 或 fraction")
    try:
        result = float(text.rstrip("%"))
    except ValueError:
        raise InputError(f"{field}: 无法识别数值") from None
    if not math.isfinite(result) or result < 0:
        raise InputError(f"{field}: 数值必须有限且非负")
    return result / 100 if percent or unit == "percent" else result


def optional_evidence(row):
    """Single-query evidence; never average medians across queries or periods."""
    prices, shipping = {}, {}
    for stage in STAGES[1:]:
        reported_own, reported_market = (row.get(f"{s}_{stage}_median_price") for s in ("own", "market"))
        own = reported_own if row.get(f"own_{stage}") is not None and row[f"own_{stage}"] > 0 else None
        market = reported_market if row.get(f"market_{stage}") is not None and row[f"market_{stage}"] > 0 else None
        oc, mc = (row.get(f"{s}_{stage}_median_price_currency") for s in ("own", "market"))
        comparable = own is not None and market is not None and bool(oc) and oc == mc
        prices[stage] = dict(own=own, market=market, own_currency=oc, market_currency=mc,
                             reported_own=reported_own, reported_market=reported_market,
                             comparable=comparable, gap=own-market if comparable else None,
                             relative_gap=divide(own, market)-1 if comparable and market else None)
        total = row.get(f"market_{stage}")
        counts = {speed: row.get(f"market_{stage}_{speed}_shipping")
                  for speed in ("same_day", "one_day", "two_day")}
        shipping[stage] = dict(counts=counts, market_total=total,
            proportions={k: divide(v, total) for k, v in counts.items()})
    return dict(prices=prices, shipping=shipping)


def number(value, field, share_unit=None):
    if value is None or norm(value).casefold() in MISSING:
        return None
    if isinstance(value, bool):
        raise InputError(f"{field}: 布尔值不是数值")
    s = norm(value).replace(",", "")
    has_percent = s.endswith("%")
    if has_percent and share_unit is None:
        raise InputError(f"{field}: 计数不能带百分号")
    try:
        result = float(s.rstrip("%"))
    except (ValueError, TypeError):
        raise InputError(f"{field}: 无法识别数值 {value!r}") from None
    if not math.isfinite(result) or result < 0:
        raise InputError(f"{field}: 数值必须有限且非负")
    if share_unit:
        if has_percent or share_unit == "percent":
            result /= 100
        if result > 1:
            raise InputError(f"{field}: 份额超过 100%，检查 share_unit")
    elif not result.is_integer():
        raise InputError(f"{field}: 原始计数或排名必须是整数")
    return result


def divide(a, b):
    return None if a is None or b is None or b == 0 else a / b


def strict_sum(values):
    values = list(values)
    return None if not values or any(v is None for v in values) else sum(values)


def validate_context(ctx):
    if any(not ctx.get(k) for k in CONTEXT):
        raise InputError("缺少站点、视图、对象、周期或起止日期；在 inputs.json 中明确填写")
    if ctx["view_type"] not in ("brand", "asin"):
        raise InputError("view_type 只能是 brand 或 asin")
    if ctx["view_type"] == "asin" and not re.fullmatch(r"[A-Z0-9]{10}", ctx["view_id"]):
        raise InputError("ASIN 视图必须明确单个 10 位 ASIN，不能把多个 ASIN 合并")
    try:
        start, end = (date.fromisoformat(ctx[k]) for k in ("start_date", "end_date"))
    except (ValueError, TypeError):
        raise InputError("起止日期必须是 YYYY-MM-DD") from None
    period = ctx["period"]
    valid = False
    if period == "WEEK":
        valid = start.weekday() == 6 and end == start + timedelta(days=6)
    elif period in ("MONTH", "QUARTER"):
        last_month = start.month if period == "MONTH" else start.month + 2
        valid = (start.day == 1 and last_month <= 12
                 and (period == "MONTH" or start.month in (1, 4, 7, 10))
                 and end == date(start.year, last_month, calendar.monthrange(start.year, last_month)[1]))
    if not valid:
        raise InputError(f"周期不完整或错位: {period} {start} 至 {end}")


def resolve_context(item, row):
    result = {}
    for key in CONTEXT:
        supplied, observed = item.get(key), row.get(key)
        if supplied and observed and str(supplied) != str(observed):
            raise InputError(f"{key}: 文件值 {observed!r} 与清单值 {supplied!r} 冲突")
        value = observed or supplied
        result[key] = norm(value) if value is not None else None
    validate_context(result)
    return result


def map_header(headers, item):
    explicit = item.get("column_map", {})
    unknown = set(explicit) - set(ALIASES) - set(CONTEXT)
    if unknown:
        raise InputError(f"column_map 包含未知字段: {sorted(unknown)}")
    mapped = {}
    for target in set(ALIASES) | set(CONTEXT):
        candidates = [explicit[target]] if target in explicit else [target, *ALIASES.get(target, [])]
        keys = {header_key(c) for c in candidates}
        found = [i for i, name in enumerate(headers) if header_key(name) in keys]
        if len(found) > 1:
            raise InputError(f"{target}: 同时命中多列，请用 column_map 指定唯一原始列")
        if found:
            mapped[target] = found[0]
        elif target in explicit:
            raise InputError(f"column_map 列不存在: {explicit[target]}")
    required = {"query", "query_volume", *(f"market_{s}" for s in STAGES)}
    if not required <= set(mapped):
        raise InputError("不是支持的 SQP 表头或映射缺失: " + ", ".join(sorted(required - set(mapped))))
    for stage in STAGES:
        if not ({f"own_{stage}", f"{stage}_share"} & set(mapped)):
            raise InputError(f"{stage}: 缺少自身计数和份额列")
    return mapped


def table_rows(path, item):
    if path.suffix.lower() == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            raise InputError("XLSX 需要 openpyxl；也可另存原始工作表为 CSV") from None
        book = openpyxl.load_workbook(path, read_only=True, data_only=False)
        try:
            sheet = item.get("sheet")
            if sheet is None and len(book.sheetnames) != 1:
                raise InputError("多工作表 XLSX 必须用 sheet 明确选择原始数据工作表")
            sheet = sheet or book.sheetnames[0]
            if sheet not in book.sheetnames:
                raise InputError(f"工作表不存在: {sheet}")
            table = [list(row) for row in book[sheet].iter_rows(values_only=True)]
        finally:
            book.close()
    else:
        try:
            content = path.read_text(encoding=item.get("encoding", "utf-8-sig"))
        except UnicodeError:
            raise InputError("编码无法读取；请明确 encoding 或转存 UTF-8，不能忽略损坏字符") from None
        delimiter = item.get("delimiter", "\t" if path.suffix.lower() == ".tsv" else ",")
        table = list(csv.reader(io.StringIO(content), delimiter=delimiter))
    chosen, mapping = None, None
    if "header_row" in item:
        chosen = int(item["header_row"]) - 1
        if chosen < 0 or chosen >= len(table):
            raise InputError("header_row 超出文件范围")
        mapping = map_header(table[chosen], item)
    else:
        for index, row in enumerate(table[:30]):
            try:
                mapping = map_header(row, item)
                chosen = index
                break
            except InputError:
                continue
    if chosen is None:
        raise InputError("前 30 行未找到完整 SQP 表头；ABA Top Search Terms/PPC/SCP 不能作为 SQP 输入")
    header = table[chosen]
    # An ASIN label in the native headers is evidence, not a source of a brand id.
    text = " ".join(str(x) for x in header).casefold()
    detected_view = "asin" if "asin" in text else ("brand" if "brand" in text or "品牌" in text else None)
    for index, cells in enumerate(table[chosen + 1:], chosen + 2):
        if not any(v is not None and str(v).strip() for v in cells):
            continue
        row = {key: cells[col] if col < len(cells) else None for key, col in mapping.items()}
        if path.suffix.lower() == ".xlsx" and any(isinstance(v, str) and v.startswith("=") for v in row.values()):
            raise InputError(f"第 {index} 行是公式；请使用原始 SQP 数值表")
        if detected_view:
            if row.get("view_type") and row["view_type"] != detected_view:
                raise InputError("行视图与原始表头不一致")
            row["view_type"] = detected_view
        yield index, row


def api_rows(path, item):
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    spec = obj.get("reportSpecification", {})
    if spec.get("reportType") != REPORT_TYPE:
        raise InputError("JSON 必须为官方 SQP reportType，不能使用其他报告")
    markets = spec.get("marketplaceIds", [])
    if len(markets) != 1:
        raise InputError("SQP JSON 必须包含唯一 marketplaceId")
    config = {"marketplace": markets[0], "period": spec.get("reportOptions", {}).get("reportPeriod"),
              "view_type": "asin"}
    mappings = {
        "impressions": ("impressionData", "totalQueryImpressionCount", "asinImpressionCount", "asinImpressionShare"),
        "clicks": ("clickData", "totalClickCount", "asinClickCount", "asinClickShare"),
        "carts": ("cartAddData", "totalCartAddCount", "asinCartAddCount", "asinCartAddShare"),
        "purchases": ("purchaseData", "totalPurchaseCount", "asinPurchaseCount", "asinPurchaseShare"),
    }
    for index, entry in enumerate(obj.get("dataByAsin", []), 1):
        row = {**config, "view_id": entry.get("asin"), "start_date": entry.get("startDate"),
               "end_date": entry.get("endDate")}
        for key, spec_key in (("start_date", "dataStartTime"), ("end_date", "dataEndTime")):
            if row[key] != spec.get(spec_key):
                raise InputError(f"JSON 行 {key} 与 reportSpecification 不一致")
        query = entry.get("searchQueryData", {})
        if not {"searchQuery", "searchQueryVolume"} <= set(query):
            raise InputError("SQP JSON 缺少查询或查询量字段")
        row.update(query=query.get("searchQuery"), query_volume=query.get("searchQueryVolume"),
                   query_score=query.get("searchQueryScore"))
        for stage, (container, total, own, share) in mappings.items():
            values = entry.get(container, {})
            if total not in values or not ({own, share} & set(values)):
                raise InputError(f"SQP JSON {container} 缺少市场计数或自身计数/份额字段")
            row.update({f"market_{stage}": values.get(total), f"own_{stage}": values.get(own),
                        f"{stage}_share": values.get(share)})
            if stage != "impressions":
                stem = {"clicks": "Click", "carts": "CartAdd", "purchases": "Purchase"}[stage]
                row[f"reported_{stage}_rate"] = values.get(f"total{stem}Rate")
                for scope, prefix in (("market", "total"), ("own", "asin")):
                    price = values.get(f"{prefix}Median{stem}Price") or {}
                    row[f"{scope}_{stage}_median_price"] = price.get("amount")
                    row[f"{scope}_{stage}_median_price_currency"] = price.get("currencyCode")
                for speed, token in (("same_day", "SameDay"), ("one_day", "OneDay"), ("two_day", "TwoDay")):
                    row[f"market_{stage}_{speed}_shipping"] = values.get(f"total{token}Shipping{stem}Count")
        yield index, row


def normalize(row, item, source, line, warnings):
    ctx = resolve_context(item, row)
    report_date = row.get("report_date")
    if report_date is not None and norm(report_date):
        try:
            observed = date.fromisoformat(norm(report_date)[:10])
        except ValueError:
            raise InputError(f"{source}:{line}: 报告日期无法识别") from None
        if not date.fromisoformat(ctx["start_date"]) <= observed <= date.fromisoformat(ctx["end_date"]):
            raise InputError(f"{source}:{line}: 报告日期超出清单周期，不能混入其他期")
    query = row.get("query")
    if query is None or not norm(query):
        raise InputError(f"{source}:{line}: 搜索词为空")
    out = {**ctx, "query": norm(query).casefold(), "query_raw": str(query),
           "query_volume": number(row.get("query_volume"), "query_volume"),
           "query_score": number(row.get("query_score"), "query_score"),
           "sources": [{"file": source, "row": line}]}
    unit = item.get("share_unit")
    for stage in STAGES:
        total = number(row.get(f"market_{stage}"), f"market_{stage}")
        own = number(row.get(f"own_{stage}"), f"own_{stage}")
        raw_share = row.get(f"{stage}_share")
        if raw_share is not None and norm(raw_share).casefold() not in MISSING and unit not in ("fraction", "percent"):
            raise InputError("存在份额时必须明确 share_unit: fraction 或 percent；不能根据数值大小猜测")
        share = number(raw_share, f"{stage}_share", unit or "fraction")
        provenance = "reported" if own is not None else "missing"
        if own is None and total is not None and share is not None:
            own = total * share
            provenance = "estimated_from_share"
        if own is not None and total is not None and own > total + 1e-8:
            raise InputError(f"{source}:{line}: {stage} 自身计数大于市场计数")
        calculated = divide(own, total)
        if provenance == "reported" and share is not None and calculated is not None and abs(share - calculated) > 0.00011:
            warnings.append({"code": "count_share_conflict", "source": source, "row": line, "stage": stage,
                             "message": "原始计数与份额不一致；计数优先，需检查导出版本和单位"})
        out.update({f"market_{stage}": total, f"own_{stage}": own, f"{stage}_share": calculated,
                    f"reported_{stage}_share": share, f"own_{stage}_source": provenance})
    for key in EXTRA_FIELDS:
        value = row.get(key)
        if key.endswith("_currency"):
            value = value or row.get("currency") or item.get("currency")
            out[key] = norm(value).upper() if value else None
        elif key.endswith("_rate"):
            out[key] = decimal_value(value, key, item.get("rate_unit"))
        elif key.endswith("_price"):
            out[key] = decimal_value(value, key, "amount")
        else:
            out[key] = number(value, key)
    for stage in STAGES[1:]:
        for scope in ("own", "market"):
            count, price = out[f"{scope}_{stage}"], out[f"{scope}_{stage}_median_price"]
            if price is not None and (count is None or count == 0):
                warnings.append(dict(code="price_without_events", source=source, row=line, stage=stage, scope=scope,
                    message="价格中位数缺少对应的有效事件计数；保留原值，不作价格比较"))
        reported, calculated = out[f"reported_{stage}_rate"], divide(out[f"market_{stage}"], out["query_volume"])
        if reported is not None and calculated is not None and abs(reported-calculated) > 0.00011:
            warnings.append(dict(code="reported_rate_conflict", source=source, row=line, stage=stage,
                message="原始 Rate 与计数/查询量不一致；保留原值，分析使用计数重算值"))
        for speed in ("same_day", "one_day", "two_day"):
            count, total = out[f"market_{stage}_{speed}_shipping"], out[f"market_{stage}"]
            if count is not None and total is not None and count > total:
                raise InputError(f"{source}:{line}: 配送计数大于对应市场总数")
    return out


def load_inputs(manifest_path):
    manifest_path = Path(manifest_path).resolve()
    config = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if not config.get("tenant") or not config.get("files"):
        raise InputError("输入清单必须填写 tenant（数据对象标签）和非空 files")
    warnings, sources, rows = [], [], []
    for original in config["files"]:
        item = dict(original)
        path = (manifest_path.parent / item["path"]).resolve()
        if path.suffix.lower() not in (".csv", ".tsv", ".xlsx", ".json"):
            raise InputError(f"不支持的文件格式: {path.suffix}")
        if path.suffix.lower() == ".json":
            if item.get("share_unit", "fraction") != "fraction":
                raise InputError("官方 JSON 份额为 fraction，不可覆盖为 percent")
            item["share_unit"] = "fraction"
            item["rate_unit"] = "fraction"
            iterator = api_rows(path, item)
        else:
            iterator = table_rows(path, item)
        count = 0
        for line, row in iterator:
            rows.append(normalize(row, item, str(path), line, warnings))
            count += 1
        if not count:
            raise InputError(f"空报告: {path}")
        sources.append({"file": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "rows": count, "input_options": original})
    unique, duplicates = {}, 0
    for row in rows:
        key = tuple(row[k] for k in CONTEXT) + (row["query"],)
        if key in unique:
            compare = ["query_volume", "query_score"] + [f"{prefix}_{s}" for s in STAGES for prefix in ("market", "own")]
            compare += [f"reported_{s}_share" for s in STAGES]
            compare += EXTRA_FIELDS
            if any(row[k] != unique[key][k] for k in compare):
                raise InputError(f"同一搜索词/对象/周期存在冲突重复行: {key}")
            unique[key]["sources"].extend(row["sources"])
            for stage in STAGES:
                if row[f"own_{stage}_source"] == "reported":
                    unique[key][f"own_{stage}_source"] = "reported"
            duplicates += 1
        else:
            unique[key] = row
    rows = list(unique.values())
    timelines = defaultdict(set)
    for r in rows:
        timelines[tuple(r[k] for k in CONTEXT[:3])].add((r["start_date"], r["end_date"], r["period"]))
    for key, periods in timelines.items():
        ordered = sorted(periods)
        if len({p[2] for p in periods}) > 1:
            raise InputError(f"同一对象混入不同粒度，请分次分析: {key}")
        for left, right in zip(ordered, ordered[1:]):
            if right[0] <= left[1]:
                raise InputError(f"周期重叠: {key} {left} / {right}")
            if date.fromisoformat(right[0]) != date.fromisoformat(left[1]) + timedelta(days=1):
                warnings.append({"code": "period_gap", "view": list(key), "before": left, "after": right})
    return config, rows, sources, warnings, duplicates


def aggregate(rows):
    result = {"query_count": len(rows), "query_volume": strict_sum(r["query_volume"] for r in rows),
              "incomplete_rows": sum(any(r[f"{p}_{s}"] is None for s in STAGES for p in ("market", "own")) for r in rows),
              "estimated_rows": sum(any(r[f"own_{s}_source"] == "estimated_from_share" for s in STAGES) for r in rows)}
    for stage in STAGES:
        for prefix in ("market", "own"):
            result[f"{prefix}_{stage}"] = strict_sum(r[f"{prefix}_{stage}"] for r in rows)
        result[f"{stage}_share"] = divide(result[f"own_{stage}"], result[f"market_{stage}"])
    pairs = (("impressions", "clicks"), ("clicks", "carts"), ("carts", "purchases"), ("clicks", "purchases"))
    for before, after in pairs:
        name = f"{after}_per_{before}"
        for scope in ("market", "own"):
            result[f"{scope}_{name}"] = divide(result[f"{scope}_{after}"], result[f"{scope}_{before}"])
        result[f"{name}_index"] = divide(result[f"own_{name}"], result[f"market_{name}"])
    for stage in ("clicks", "carts", "purchases"):
        result[f"market_{stage}_per_query"] = divide(result[f"market_{stage}"], result["query_volume"])
    result["market_impressions_per_query"] = divide(result["market_impressions"], result["query_volume"])
    factors = [result["query_volume"], result["market_impressions_per_query"], result["impressions_share"],
               result["own_clicks_per_impressions"], result["own_purchases_per_clicks"]]
    result["purchase_identity"] = dict(factors=factors,
        reconstructed_purchases=math.prod(factors) if all(v is not None for v in factors) else None)
    return result


def diagnose(metrics, thresholds):
    signals, insufficient = [], []
    for before, after in zip(STAGES, STAGES[1:]):
        value = metrics[f"{after}_per_{before}_index"]
        count = metrics[f"own_{before}"]
        if value is None or count is None or count < thresholds[before]:
            insufficient.append(f"{before}_to_{after}")
        elif value < 1:
            signals.append({"stage": f"{before}_to_{after}", "index": value})
    return {"below_market_stages": signals, "insufficient_stages": insufficient,
            "status": "below_market" if signals else ("insufficient_data" if insufficient else "no_below_market_stage")}


def analyze(rows, thresholds):
    groups, views = defaultdict(list), defaultdict(dict)
    for r in rows:
        groups[tuple(r[k] for k in CONTEXT)].append(r)
    summaries, details, roots, comparisons, coverage = [], [], [], [], []
    for ctx_key, group in sorted(groups.items()):
        ctx = dict(zip(CONTEXT, ctx_key))
        metrics = aggregate(group)
        summaries.append({**ctx, "basket": "observed", **metrics})
        views[ctx_key[:4]][ctx_key[4:]] = group
        root_groups = defaultdict(list)
        for row in group:
            m = aggregate([row])
            details.append({**ctx, "query": row["query"], **m, **diagnose(m, thresholds),
                            "optional_evidence": optional_evidence(row),
                            "reported_rates": {s: row.get(f"reported_{s}_rate") for s in STAGES[1:]},
                            "sources": row["sources"]})
            tokens = re.findall(r"[^\W_]+", row["query"], re.UNICODE)
            # Each query contributes once per root; root buckets intentionally overlap.
            terms = set(tokens) | {" ".join(tokens[i:i + 2]) for i in range(len(tokens) - 1)}
            for term in terms:
                root_groups[term].append(row)
        for term, members in sorted(root_groups.items()):
            m = aggregate(members)
            roots.append({**ctx, "root": term, **m, **diagnose(m, thresholds),
                          "queries": [r["query"] for r in members]})
    for view, periods in sorted(views.items()):
        if len(periods) < 2:
            continue
        common = set.intersection(*({r["query"] for r in group} for group in periods.values()))
        fixed = []
        for period, group in sorted(periods.items()):
            subset = [r for r in group if r["query"] in common]
            ctx = dict(zip(CONTEXT, view + period))
            metrics = aggregate(subset)
            all_volume = strict_sum(r["query_volume"] for r in group)
            row = {**ctx, "basket": "stable", **metrics,
                   "query_volume_coverage": divide(metrics["query_volume"], all_volume)}
            summaries.append(row)
            fixed.append(row)
            coverage.append({**ctx, "comparison": "stable_across_observed_periods", "queries": len(common),
                             "query_volume_coverage": row["query_volume_coverage"]})
        for before, after in zip(fixed, fixed[1:]):
            record = {**{k: after[k] for k in CONTEXT[:4]}, "before_start": before["start_date"],
                      "before_end": before["end_date"], "after_start": after["start_date"], "after_end": after["end_date"],
                      "query_count": len(common), "comparable": bool(common),
                      "consecutive": date.fromisoformat(after["start_date"]) == date.fromisoformat(before["end_date"]) + timedelta(days=1)}
            for field in ("query_volume", *(f"own_{s}" for s in STAGES)):
                ratio = divide(after[field], before[field])
                record[f"{field}_change"] = None if ratio is None else ratio - 1
            for stage in STAGES:
                a, b = before[f"{stage}_share"], after[f"{stage}_share"]
                record[f"{stage}_share_change_pp"] = None if a is None or b is None else (b - a) * 100
            comparisons.append(record)
    # Compare ASINs on the same query set, without adding duplicated market counts.
    cross = defaultdict(dict)
    for key, group in groups.items():
        if key[1] == "asin":
            cross[(key[0], key[3], key[4], key[5])][key[2]] = group
    for _, asin_groups in sorted(cross.items()):
        if len(asin_groups) < 2:
            continue
        common = set.intersection(*({r["query"] for r in g} for g in asin_groups.values()))
        signatures = defaultdict(set)
        for group in asin_groups.values():
            for row in group:
                if row["query"] in common:
                    signatures[row["query"]].add(tuple(row[k] for k in ("query_volume", *(f"market_{s}" for s in STAGES))))
        consistent = all(len(values) == 1 for values in signatures.values())
        for _, group in sorted(asin_groups.items()):
            selected = [r for r in group if r["query"] in common]
            ctx = {k: group[0][k] for k in CONTEXT}
            m = aggregate(selected)
            summaries.append({**ctx, "basket": "common_asins", **m,
                              "market_counts_consistent": consistent,
                              "query_volume_coverage": divide(m["query_volume"], strict_sum(r["query_volume"] for r in group))})
            coverage.append({**ctx, "comparison": "common_asins", "queries": len(common),
                             "market_counts_consistent": consistent})
    return {"summary": summaries, "queries": details, "roots": roots, "trends": comparisons, "coverage": coverage}


def csv_value(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value  # Prevent formula execution when opening evidence CSV in Excel.
    return value


def write_csv(path, rows):
    if not rows:
        path.write_text("\ufeffstatus\nno_comparable_rows\n", encoding="utf-8")
        return
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=keys)
        writer.writeheader()
        writer.writerows({k: csv_value(v) for k, v in row.items()} for row in rows)


def run(manifest, output):
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise InputError("输出目录非空；请选择新的任务子目录，避免覆盖既有证据")
    config, rows, sources, warnings, duplicates = load_inputs(manifest)
    thresholds = {**DEFAULT_THRESHOLDS, **config.get("sample_thresholds", {})}
    if set(thresholds) != set(DEFAULT_THRESHOLDS) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in thresholds.values()):
        raise InputError("sample_thresholds 仅支持非负有限 impressions/clicks/carts 值")
    result = analyze(rows, thresholds)
    missing = sum(any(r[f"{p}_{s}"] is None for s in STAGES for p in ("market", "own")) or r["query_volume"] is None for r in rows)
    estimated = sum(any(r[f"own_{s}_source"] == "estimated_from_share" for s in STAGES) for r in rows)
    if missing:
        warnings.append({"code": "missing_values", "rows": missing, "message": "缺失保留为空；受影响汇总不作完整数值判断"})
    if estimated:
        warnings.append({"code": "estimated_counts", "rows": estimated, "message": "部分自身计数由舍入份额反推，不是官方原始计数"})
    if any(r.get("queries") == 0 or r.get("market_counts_consistent") is False for r in result["coverage"]):
        warnings.append({"code": "incomparable_cohort", "message": "部分固定或共同词集合为空，或市场计数冲突，不能比较"})
    audit = {"schema_version": 1, "skill": "zach-sqp-analyzer", "engine": "amazon-sqp-analyzer", "tenant": config["tenant"],
             "data_label": config.get("data_label", "user_provided"),
             "created_at": datetime.now(timezone.utc).isoformat(),
             "engine_status": "DONE_WITH_CONCERNS" if warnings else "DONE",
             "report_status": "not_generated", "raw_rows": sum(s["rows"] for s in sources),
             "unique_rows": len(rows), "duplicates_removed": duplicates,
             "source_manifest_sha256": hashlib.sha256(Path(manifest).read_bytes()).hexdigest(),
             "sources": sources, "warnings": warnings, "sample_thresholds": thresholds,
             "threshold_basis": "可调整的分析筛查下限，不是亚马逊官方阈值或统计显著性检验",
             "limitations": ["输入仅覆盖已导出搜索词，不等于全市场或全店销量", "SQP 不能拆分自然与广告，也不直接证明根因",
                             "词根分组可重叠，不能跨词根加总；中文等无空格词需模型补充语义分组",
                             "单期仅做截面，多期缺报不补零；相邻已提供周期不一定是环比",
                             "数值计算完成不代表最终 HTML 报告已完成"]}
    output.mkdir(parents=True, exist_ok=True)
    json_outputs = {"normalized.json": rows, "analysis.json": result, "audit.json": audit}
    for name, data in json_outputs.items():
        (output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for key, name in (("summary", "01_漏斗汇总.csv"), ("queries", "02_搜索词诊断.csv"),
                      ("trends", "03_同词趋势.csv"), ("roots", "04_词根结构.csv"), ("coverage", "05_对比覆盖.csv")):
        write_csv(output / name, result[key])
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, help="JSON 输入清单（路径相对清单本身）")
    parser.add_argument("--output", required=True, help="新的或空的任务输出子目录")
    args = parser.parse_args()
    try:
        audit = run(args.inputs, args.output)
    except (InputError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"SQP 输入或写入失败: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"status": audit["engine_status"], "rows": audit["unique_rows"],
                      "warnings": len(audit["warnings"]), "output": str(Path(args.output).resolve()),
                      "report_status": "not_generated"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
