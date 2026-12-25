# SQP 输入契约

由 Agent 根据原表创建 `inputs.json`，不要求用户手工填写技术字段。路径相对清单所在目录。`tenant` 仅记录数据归属，不替代用户授权。

```json
{
  "tenant": "ExampleBrand",
  "files": [{
    "path": "raw/sqp.csv",
    "marketplace": "US",
    "view_type": "brand",
    "view_id": "从原报告核实的品牌名",
    "period": "MONTH",
    "start_date": "2026-10-01",
    "end_date": "2026-10-31",
    "share_unit": "percent"
  }],
  "sample_thresholds": {"impressions": 100, "clicks": 30, "carts": 10}
}
```

示例品牌名须替换为实际报告对象；测试用合成数据时添加 `"data_label": "synthetic_test"`。每个 CSV/TSV/XLSX 工作表限定一个对象和一个周期，多文件逐条列出，不从目录名推断。用原表元数据确认时间和对象；若忽略了文件首行元数据，清单不能与它矛盾。跨期合并表先按明确起止日期拆分，不能把一份清单日期强套所有行。

## 格式与识别

- CSV 默认 UTF-8 BOM 可有可无、逗号分隔；TSV 默认制表符。其他编码或分隔符通过 `encoding` / `delimiter` 显式指定。不能用忽略解码错误方式吞字段。
- 前 30 行寻找完整 SQP 表头，允许原表前有说明行。`header_row` 是从 1 开始的表头行号，用于明确指定。
- XLSX 只读原始数值工作表，多工作表必须提供 `sheet`。公式不执行、不使用缓存值冒充原始数据；多层合并表头先转为单行且保留转换依据。
- JSON 必须为 `GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT` 的原始响应。`marketplaceIds`、周期和起止日期直接读取，`dataByAsin` 每个 ASIN 分开。清单不填重复元数据亦可；填了则必须与原响应完全一致（如 `ATVPDKIKX0DER` 不可另写 `US`）。官方 JSON 的 share 单位固定 fraction。
- 周为周日到周六，月/季为完整日历月/季。不同粒度分次分析，日期缺失或重叠停止。单期可用，不强求多期。

## 必需列

规范列名与常见原始字段都可识别；完整别名只有脚本 `ALIASES` 维护。不认识的表头用 `column_map` 明确指定原始列名（规范名 → 原始名），不以相似字符串猜测。

| 规范列 | 英文原始列示例 | 中文原始列示例 |
|---|---|---|
| `query` | Search Query | 搜索查询 |
| `query_volume` | Search Query Volume | 搜索查询量 |
| `market_impressions` | Impressions: Total Count | 曝光：曝光总量 |
| `market_clicks` | Clicks: Total Count | 点击量：总次数 |
| `market_carts` | Cart Adds: Total Count | 购物车添加：总数 |
| `market_purchases` | Purchases: Total Count | 购买：下单总数 |
| `own_impressions` / `impressions_share` | Impressions: Brand/ASIN Count 或 Share % | 品牌/ASIN 曝光计数或占比 |
| `own_clicks` / `clicks_share` | Clicks: Brand/ASIN Count 或 Share % | 品牌/ASIN 点击计数或占比 |
| `own_carts` / `carts_share` | Cart Adds: Brand/ASIN Count 或 Share % | 品牌/ASIN 加购计数或占比 |
| `own_purchases` / `purchases_share` | Purchases: Brand/ASIN Count 或 Share % | 品牌/ASIN 购买计数或占比 |

每个阶段至少有自身计数或份额列，单元格允许缺失但会记警告。`query_score` 可选，不作搜索量，也不跨 ASIN 比排名。计数必须是非负整数；份额范围 0–100% / 0–1。一个查询可能对应多次曝光/点击，不强制四阶段单调下降，也不把事件比裁成 100%。

份额单位必须声明：`percent` 的裸数 0.5 表示 0.5%；`fraction` 的裸数 0.5 表示 50%。带 `%` 的文本按百分数读取。两种裸数单位不得混在一列；Excel 原始数值按其真实存储单位声明，不能只看显示格式。全部使用原始计数且无份额列时可省略 `share_unit`。

原始 Count 与 Share 冲突时计数优先并记警告；差异容忍度为 0.00011 fraction（约 0.011 个百分点，用于导出舍入），不能因此省略人工复核。缺失用空白/`--`/N/A/null 等表示；无穷大、非法数值、负数、自身数大于市场数均停止。

## 可选原始 Rate、价格和配送字段

这些字段缺失时仍可运行核心分析；提供了则保留并检查，不自动推断不存在的值。英文别名可按脚本识别，不同导出表头用 `column_map` 明确映射。规范字段如下，`stage` 为 `clicks` / `carts` / `purchases`：

| 字段 | 内容与单位 |
|---|---|
| `reported_{stage}_rate` | 原表市场 Rate；裸数必须在该文件声明 `rate_unit: percent` 或 `fraction`，带 `%` 的文本直接按百分数 |
| `market_{stage}_median_price`、`own_{stage}_median_price` | 市场与自身价格中位数，有限非负金额，允许小数 |
| 上述价格字段加 `_currency` | 各价格币种；CSV 也可用 `currency` 列或清单中的 `currency` 声明统一币种，不能只由站点猜币种 |
| `market_{stage}_same_day_shipping` | 市场当日配送承诺事件次数 |
| `market_{stage}_one_day_shipping` | 市场次日配送承诺事件次数 |
| `market_{stage}_two_day_shipping` | 市场两日配送承诺事件次数 |

例如 `column_map` 可将 `own_clicks_median_price` 指向本次原表“点击量：品牌价格（中位数）”。映射对象必须实际存在，不按示例猜列名。官方 JSON 直接读取 `total/asinMedianClickPrice`、`MedianCartAddPrice`、`MedianPurchasePrice` 的 `amount/currencyCode` 及 `totalSameDay/OneDay/TwoDayShipping…Count`；Rate 固定 fraction。字段定义核对：[Amazon 官方 SQP Schema](https://github.com/amzn/selling-partner-api-models/blob/main/schemas/reports/sellingPartnerSearchQueryPerformanceReport.json)，2026-11-13。

新字段也参与重复行冲突检查。价格、Rate 非有限/负数，配送计数非整数或超过同阶段市场总数时停止并核实。有中位数但对应阶段次数为零或缺失时记录警告，不使用该价格比较。Rate 与计数重算值不一致只记录警告；核心分析继续使用计数。`normalized.json` 保留逐词值，`analysis.json` 的 `optional_evidence` 保留价格差和各配送承诺占比；不生成跨词平均中位数。

## 输出字段

所有机器 share 和 ratio 为 0–1 比例或可大于 1 的事件比；明确以 `_pp` 结尾的变化为百分点。HTML 展示百分比时乘 100，指数保持倍数。

同一「站点、视图类型、对象、粒度、起止日期、规范化查询」是唯一键。查询只做 Unicode 归一化、大小写和空白清理，不词干化、不合并同义词。完全相同重复记录保留来源后去重；数值不同直接停止，不能静默选较新行。

`normalized.json` 保留原始 share、计算 share、`reported` / `estimated_from_share` / `missing` 来源。汇总按计数相加后求比，不平均百分比；任何必要值缺失时该汇总指标为空，避免不同分子/分母样本制造“精确”结果。完整数据可另行明确分组，不能静默删掉不完整行。

`audit.json` 的 `engine_status` 为计算阶段状态，`report_status` 固定为 `not_generated`；最终报告的验证状态由 Agent 单独记录。错误返回码 2，完整输入检查通过前不写分析结果；非空输出目录拒绝覆盖。CSV 中危险公式前缀加单引号，原查询与真实值以 JSON 为准。
