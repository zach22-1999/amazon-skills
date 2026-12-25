#!/usr/bin/env python3
"""Export two SQP keyword sheets with formulas and independently readable caches.

Uses XlsxWriter to write formulas and cached values.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path

from analyze_sqp import InputError, divide

NAMES = ("01_购买优势优先词", "02_点击份额潜力词")
BASE_SCHEMA = [
    ("keyword", "关键词"), ("kind", "词类型"), ("intent", "需求标签"), ("root_terms", "具体词根（原词）"),
    ("listing_use", "Listing 使用位置与核实项"), ("ad_expansion", "广告扩展方向（待测试）"),
    ("purchase_gap", "购买优势未过条件"), ("evidence_level", "证据持续性"),
    ("action", "建议动作"), ("stage_review_notes", "阶段检查提示"), ("retail_notes", "价格配送线索"), ("readiness", "投放状态"), ("target_asin", "目标 ASIN"),
    ("match_type", "建议匹配"), ("missing", "待补信息"), ("campaign", "Campaign"),
    ("ad_group", "Ad Group"), ("bid", "竞价（按站点币种）"), ("budget", "日预算（按站点币种）"),
    ("own_pc", "自身购买/点击"), ("market_pc", "市场购买/点击"), ("delta_pp", "购买率差(百分点)"),
    ("pc_index", "购买优势指数"), ("own_ctr", "自身点击/曝光"), ("market_ctr", "市场点击/曝光"),
    ("ctr_index", "点击优势指数"), ("cart_index", "加购/点击指数"),
    ("purchase_cart_index", "购买/加购指数"), ("purchase_share", "购买份额"), ("click_share", "点击份额"),
    ("qv", "最新期查询量"), ("oi", "最新期自身曝光"), ("mi", "最新期市场曝光"),
    ("oc", "最新期自身点击"), ("mc", "最新期市场点击"), ("oa", "最新期自身加购"),
    ("ma", "最新期市场加购"), ("op", "最新期自身购买"), ("mp", "最新期市场购买"),
]
RAW_KEYS = dict(qv="query_volume", oi="own_impressions", mi="market_impressions", oc="own_clicks",
                mc="market_clicks", oa="own_carts", ma="market_carts", op="own_purchases", mp="market_purchases")


def period_schema(data):
    if data.get("schema_version") != 2 or not data.get("historical_only"):
        raise InputError("需要版本 2 的历史候选 business.json")
    views = {tuple(s["view"]) for s in data["summary"]}
    periods = sorted({tuple(s["period"]) for s in data["summary"]})
    if len(views) != 1 or not periods:
        raise InputError("每本工作簿只接受一个站点/视图/对象/粒度")
    if len(periods) > 3:
        raise InputError("工作簿最多三期，请明确拆分最近三期，不覆盖完整分析")
    schema = BASE_SCHEMA.copy()
    for i, p in enumerate(periods[:-1]):
        for k, label in [("oc", "自身点击"), ("mc", "市场点击"), ("op", "自身购买"),
                         ("mp", "市场购买"), ("idx", "购买优势指数")]:
            schema.append((f"p{i}_{k}", f"{p[0]} {label}"))
    schema += [("valid_purchase_periods", f"购买率可比期数(点击≥{data['thresholds']['clicks']})"),
               ("qualifying_purchase_periods", "购买优势达标期数"), ("reason", "入选依据"),
               ("site", "站点"), ("view", "视图"), ("object", "分析对象"),
               ("start", "最新期开始"), ("end", "最新期结束"),
               ("source_file", "最新期来源文件"), ("source_row", "原文件行号")]
    for i, p in enumerate(periods[:-1]):
        schema.append((f"p{i}_source", f"{p[0]} 来源及行号"))
    schema += [("quality", "计数质量"), ("annotation_basis", "分类依据")]
    seen = set()
    for r in data["pools"]:
        key = (tuple(r["view"]), r["query"])
        if (key in seen or tuple(r["view"]) not in views or tuple(r["period"]) != periods[-1]
                or r["pool"] not in (1, 2) or r["quality_issues"] or r["exclude"]):
            raise InputError("候选重复、上下文不一致或含质量/排除记录")
        seen.add(key)
    return periods, schema


def row_values(record, periods):
    raw = record["raw"]
    v = {**record, **{k: raw[n] for k, n in RAW_KEYS.items()},
         "campaign": None, "ad_group": None, "bid": None, "budget": None,
         "reason": "、".join(record["reasons"]), "site": record["view"][0],
         "view": record["view"][1], "object": record["view"][2],
         "start": datetime.fromisoformat(record["period"][0]),
         "end": datetime.fromisoformat(record["period"][1]),
         "source_file": "；".join(Path(s["file"]).name for s in raw["sources"]),
         "source_row": "；".join(str(s["row"]) for s in raw["sources"]),
         "quality": "原始计数；无质量警告"}
    if len(raw["sources"]) == 1:
        v["source_row"] = raw["sources"][0]["row"]
    for i, period in enumerate(periods[:-1]):
        old = next((p for p in record["per_period"] if tuple(p["period"]) == period), None)
        for k in ("oc", "mc", "op", "mp"):
            v[f"p{i}_{k}"] = old["raw"][RAW_KEYS[k]] if old and old["observed"] else None
        v[f"p{i}_source"] = ("；".join(f"{Path(s['file']).name} 第{s['row']}行" for s in old["raw"]["sources"])
                              if old and old["observed"] else "该期未出现在导出中")
    return v


def formulas_and_values(v, schema, excel_row, periods):
    from xlsxwriter.utility import xl_col_to_name
    columns = {k: xl_col_to_name(i) for i, (k, _) in enumerate(schema)}
    cell = lambda k: f"{columns[k]}{excel_row}"
    result = {}

    def ratio(key, a, b):
        value = divide(v.get(a), v.get(b))
        result[key] = (f'=IF(AND(ISNUMBER({cell(a)}),ISNUMBER({cell(b)}),{cell(b)}>0),'
                       f'{cell(a)}/{cell(b)},"n.a.")', value)
        v[key] = value

    def relative(key, a, b, c, d):
        value = divide(divide(v.get(a), v.get(b)), divide(v.get(c), v.get(d)))
        guard = ",".join(f"ISNUMBER({cell(k)})" for k in (a, b, c, d))
        result[key] = (f'=IF(AND({guard},{cell(b)}>0,{cell(c)}>0,{cell(d)}>0),'
                       f'({cell(a)}/{cell(b)})/({cell(c)}/{cell(d)}),"n.a.")', value)

    ratio("own_pc", "op", "oc")
    ratio("market_pc", "mp", "mc")
    delta = None if v["own_pc"] is None or v["market_pc"] is None else (v["own_pc"]-v["market_pc"])*100
    result["delta_pp"] = (f'=IF(AND(ISNUMBER({cell("own_pc")}),ISNUMBER({cell("market_pc")})),'
                          f'({cell("own_pc")}-{cell("market_pc")})*100,"n.a.")', delta)
    ratio("pc_index", "own_pc", "market_pc")
    ratio("own_ctr", "oc", "oi")
    ratio("market_ctr", "mc", "mi")
    ratio("ctr_index", "own_ctr", "market_ctr")
    relative("cart_index", "oa", "oc", "ma", "mc")
    relative("purchase_cart_index", "op", "oa", "mp", "ma")
    ratio("purchase_share", "op", "mp")
    ratio("click_share", "oc", "mc")
    for i, _ in enumerate(periods[:-1]):
        relative(f"p{i}_idx", f"p{i}_op", f"p{i}_oc", f"p{i}_mp", f"p{i}_mc")
    return result


def export(data, output):
    import xlsxwriter
    output = Path(output)
    if output.exists():
        raise InputError("输出已存在，请使用新的文件名")
    periods, schema = period_schema(data)
    output.parent.mkdir(parents=True, exist_ok=True)
    widths = dict(keyword=42, kind=17, intent=24, root_terms=29, listing_use=46, ad_expansion=46,
                  purchase_gap=30, evidence_level=23, action=46, stage_review_notes=52, retail_notes=60, readiness=28, missing=54,
                  reason=35, source_file=34, annotation_basis=43)
    with xlsxwriter.Workbook(output, {"strings_to_formulas": False, "strings_to_urls": False}) as wb:
        wb.set_properties({"title": "SQP广告关键词候选", "author": "Zach Amazon Skills",
                           "comments": "本地生成；无客户示例。输入数据归使用者所有。"})
        wb.set_calc_mode("auto")
        title = wb.add_format({"font_name": "Arial", "font_size": 17, "bold": True, "font_color": "#17365D"})
        note = wb.add_format({"font_name": "Arial", "font_size": 10, "font_color": "#566477", "text_wrap": True})
        header = wb.add_format({"font_name": "Arial", "font_size": 11, "bg_color": "#17365D", "font_color": "white", "bold": True, "text_wrap": True, "valign": "vcenter"})
        fmt_cache = {}
        def fmt(key, row):
            num = "General"
            if key in ("own_pc", "market_pc", "own_ctr", "market_ctr", "purchase_share", "click_share"):
                num = "0.00%"
            elif key.endswith("index") or key.endswith("_idx"):
                num = "0.000"
            elif key in ("delta_pp", "bid", "budget"):
                num = "0.00"
            elif key in ("start", "end"):
                num = "yyyy-mm-dd"
            elif key in RAW_KEYS or key in ("source_row", "valid_purchase_periods", "qualifying_purchase_periods") or key.endswith(("_oc", "_mc", "_op", "_mp")):
                num = "#,##0"
            editable = key in ("target_asin", "campaign", "ad_group", "bid", "budget")
            style = (num, editable, row % 2)
            if style not in fmt_cache:
                fmt_cache[style] = wb.add_format({"font_name": "Arial", "font_size": 11, "text_wrap": True,
                    "valign": "vcenter", "num_format": num, "font_color": "#202C3C",
                    "bg_color": "#FFF3CD" if editable else "#EEF4FA" if row % 2 else "#FFFFFF"})
            return fmt_cache[style]
        for pool, name in enumerate(NAMES, 1):
            ws = wb.add_worksheet(name)
            records = [r for r in data["pools"] if r["pool"] == pool]
            ws.hide_gridlines(2)
            ws.freeze_panes(7, 2)
            ws.set_default_row(25)
            ws.merge_range("A2:H2", name[3:], title)
            ws.merge_range("A3:M3", f"历史选词快照 · {periods[0][0]} 至 {periods[-1][1]} · {len(records)} 个词 · 同词市场包含自身", note)
            t = data["thresholds"]
            ws.merge_range("A4:M4", f"样本筛查参数：购买优势点击≥{t['clicks']}、购买≥{t['purchases']}；阶段优势曝光≥{t['impressions']}、点击≥{t['clicks']}、加购≥{t['carts']}。", note)
            ws.merge_range("A5:M5", "黄色格供补充投放信息；本表不是广告批量导入文件。改原计数可重算比率，选词、标签与排序须重跑。币种按站点核实。", note)
            ws.set_row(1, 30)
            ws.set_row(4, 30)
            ws.set_row(6, 46)
            for col, (key, label) in enumerate(schema):
                ws.set_column(col, col, widths.get(key, 45 if key.endswith("_source") else 17))
                ws.write_string(6, col, label, header)
            if records:
                ws.add_table(6, 0, 6+len(records), len(schema)-1, {"name": f"SQPKeywords{pool}",
                    "columns": [{"header": label, "header_format": header} for _, label in schema],
                    "style": "Table Style Light 9"})
            else:
                ws.write_string(7, 0, "没有符合本次筛查条件的词。", note)
                ws.autofilter(6, 0, 6, len(schema)-1)
            for row, record in enumerate(records, 7):
                values = row_values(record, periods)
                formulas = formulas_and_values(values, schema, row+1, periods)
                for col, (key, _) in enumerate(schema):
                    f = fmt(key, row)
                    value = values.get(key)
                    if key in formulas:
                        expression, cached = formulas[key]
                        ws.write_formula(row, col, expression, f, "n.a." if cached is None else cached)
                    elif value is None:
                        ws.write_blank(row, col, None, f)
                    elif isinstance(value, datetime):
                        ws.write_datetime(row, col, value, f)
                    elif isinstance(value, (int, float)):
                        ws.write_number(row, col, value, f)
                    else:
                        ws.write_string(row, col, str(value), f)
                lines = max(1, *(sum(2 if ord(c)>255 else 1 for c in str(values.get(k) or "")) /
                                 widths.get(k, 45 if k.endswith("_source") else 17) for k, _ in schema))
                ws.set_row(row, min(200, max(44, int(lines+1)*15)))
            ws.set_landscape()
            ws.repeat_rows(6)
    return {"output": str(output), "sheets": [{"name": n, "rows": sum(r["pool"] == i for r in data["pools"])} for i,n in enumerate(NAMES,1)], "columns": len(schema)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("business_json")
    parser.add_argument("output_xlsx")
    args = parser.parse_args()
    print(json.dumps(export(json.loads(Path(args.business_json).read_text(encoding="utf-8")), args.output_xlsx), ensure_ascii=False))


if __name__ == "__main__":
    main()
