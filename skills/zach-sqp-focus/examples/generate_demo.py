#!/usr/bin/env python3
"""生成 4 周合成 SQP 演示数据（虚构品牌 ABC · Bluetooth Speaker · ASIN B0DEMO0SPK）。

严格为人工合成数据，不对应任何真实店铺、品牌或客户。
覆盖场景：高量弱点击词、连续两期强转化收割词、被挤出词（S2）、需求上涨词（S1）、
加购/购买漏斗断词（S4）、品牌词防御、以及点击不足的观察词。
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

RAW = Path(__file__).resolve().parent / "raw"
RAW.mkdir(parents=True, exist_ok=True)

HEADERS = [
    "Search Query", "Search Query Score", "Search Query Volume",
    "Impressions: Total Count", "Impressions: ASIN Count", "Impressions: ASIN Share %",
    "Clicks: Total Count", "Clicks: ASIN Count", "Clicks: ASIN Share %", "Clicks: Price (Median)", "Clicks: ASIN Price (Median)",
    "Cart Adds: Total Count", "Cart Adds: ASIN Count", "Cart Adds: ASIN Share %", "Cart Adds: Price (Median)", "Cart Adds: ASIN Price (Median)",
    "Purchases: Total Count", "Purchases: ASIN Count", "Purchases: ASIN Share %", "Purchases: Price (Median)", "Purchases: ASIN Price (Median)",
    "Reporting Date",
]

# (query, base_vol, mkt_ctr, mkt_cart, mkt_buy, imp_share, ctr_idx, cart_idx, buy_idx, price_mkt, price_own)
TERMS = [
    ("bluetooth speaker", 185000, 0.11, 0.24, 0.36, 0.11, 0.65, 0.96, 1.18, 49.99, 54.99),
    ("portable bluetooth speaker", 132000, 0.10, 0.23, 0.34, 0.14, 0.92, 0.98, 0.94, 44.99, 54.99),
    ("waterproof bluetooth speaker", 78000, 0.12, 0.26, 0.38, 0.10, 0.88, 1.05, 1.24, 59.99, 54.99),
    ("wireless bluetooth speaker", 64000, 0.09, 0.22, 0.33, 0.09, 0.62, 1.02, 1.26, 39.99, 54.99),
    ("abc bluetooth speaker", 18500, 0.34, 0.35, 0.52, 0.68, 1.18, 1.10, 1.15, 54.99, 54.99),
    ("outdoor speaker waterproof", 42000, 0.11, 0.25, 0.35, 0.12, 0.95, 1.04, 1.28, 69.99, 54.99),
    ("mini bluetooth speaker", 51000, 0.12, 0.24, 0.36, 0.08, 0.48, 0.64, 0.72, 24.99, 54.99),
    ("shower speaker waterproof", 33000, 0.10, 0.22, 0.33, 0.07, 0.78, 0.92, 0.58, 22.99, 54.99),
    ("bass bluetooth speaker", 29000, 0.11, 0.26, 0.37, 0.13, 1.04, 1.08, 1.16, 79.99, 54.99),
    ("party speaker with lights", 46000, 0.10, 0.24, 0.35, 0.11, 0.86, 0.60, 0.95, 89.99, 54.99),
    ("abc mini speaker", 6200, 0.30, 0.32, 0.46, 0.62, 1.12, 1.05, 1.08, 54.99, 54.99),
    ("bluetooth speaker for bike", 11500, 0.08, 0.18, 0.28, 0.03, 0.80, 0.85, 0.90, 29.99, 54.99),
]

random.seed(20261225)
start = date(2026, 11, 8)
for w in range(4):
    wk_start = start + timedelta(weeks=w)
    wk_end = wk_start + timedelta(days=6)
    wk_num = 46 + w
    fname = RAW / f"sqp_abc_B0DEMO0SPK_US_week{wk_num}_{wk_start.isoformat()}_{wk_end.isoformat()}.csv"
    with fname.open("w", encoding="utf-8-sig", newline="") as fh:
        fh.write(f'ASIN=["B0DEMO0SPK"],Reporting Range=["Weekly"],Select week=["Week {wk_num} | {wk_start.isoformat()} - {wk_end.isoformat()} {wk_end.year}"]\n')
        writer = csv.writer(fh)
        writer.writerow(HEADERS)
        for score, (q, bvol, mctr, mcart, mbuy, sh, ci, ki, bi, pmkt, pown) in enumerate(TERMS, 1):
            vol = int(bvol * (1 + 0.02 * w) * random.uniform(0.97, 1.03))
            imp_sh = sh
            cur_ci, cur_ki, cur_bi = ci, ki, bi
            # Inject clear demo scenarios in the latest week (w == 3)
            if q == "portable bluetooth speaker" and w == 3:
                imp_sh = sh * 0.78  # S2: 被挤出 (-22%)
            if q == "outdoor speaker waterproof" and w == 3:
                vol = int(bvol * 1.32)  # S1: 跟着需求动 (+32% vs prior)
            if q == "outdoor speaker waterproof" and w == 2:
                vol = bvol

            mi = int(vol * random.uniform(2.8, 3.2))
            mc = max(1, int(mi * mctr))
            ma = max(1, int(mc * mcart))
            mp = max(1, int(ma * mbuy))

            oi = max(1, min(mi, int(mi * imp_sh)))
            oc = max(0, min(mc, int(oi * mctr * cur_ci)))
            oa = max(0, min(ma, int(oc * mcart * cur_ki)))
            op = max(0, min(mp, int(oa * mbuy * cur_bi)))
            if op > oa:
                oa = min(ma, op)

            # Thin sample word stays below clicks threshold
            if q == "bluetooth speaker for bike":
                oc = min(oc, 18)
                oa = min(oa, 4)
                op = min(op, 1)

            def pct(a, b):
                return f"{(a / b * 100):.2f}" if b else "0.00"

            writer.writerow([
                q, score, vol,
                mi, oi, pct(oi, mi),
                mc, oc, pct(oc, mc), f"{pmkt:.2f}", f"{pown:.2f}",
                ma, oa, pct(oa, ma), f"{pmkt:.2f}", f"{pown:.2f}",
                mp, op, pct(op, mp), f"{pmkt:.2f}", f"{pown:.2f}",
                wk_end.isoformat(),
            ])
print("generated", len(list(RAW.glob("*.csv"))), "demo SQP CSV files in", RAW)
