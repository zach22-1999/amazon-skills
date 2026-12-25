# SQP 配置与运行指南

本文件只说明实现；业务阈值与交付要求见 [business-framework.md](business-framework.md)，原始文件映射见 [input-contract.md](input-contract.md)。示例为合成灯具，不表示任何真实租户或产品能力。

## 任务配置

Agent 在任务目录创建 `business-config.json`，无需让用户填写技术字段。下面示例可直接解析；替换词典与核实项，不把示例品牌或功能带入真实分析。

```json
{
  "brand_aliases": ["examplebrand"],
  "competitor_aliases": [],
  "generic_vocabulary": ["reading", "light", "lamp", "rechargeable", "dimmable"],
  "intent_patterns": {"充电需求": "\\brechargeable\\b", "调光需求": "\\bdimmable\\b"},
  "root_rules": [
    {"root":"rechargeable", "pattern":"\\brechargeable\\b", "listing_use":"五点/规格图：核对电池、充电接口与续航", "ad_expansion":"充电阅读灯长尾；组合词逐词验证"},
    {"root":"dimmable", "pattern":"\\bdimmable\\b", "listing_use":"五点/功能图：核对调光方式与范围", "ad_expansion":"调光需求单独测试，不推定所有亮度档位"}
  ],
  "thresholds": {"impressions":100, "clicks":30, "carts":10, "purchases":5},
  "threshold_scenarios": [{"clicks":30,"purchases":3}, {"clicks":30,"purchases":2}],
  "query_annotations": {}
}
```

- 四类词类型互斥：自有品牌优先于竞品；其余查询的全部词元都在显式通用词典中才归通用词，否则待确认。词典按清洗后查询核对，不能把所有非品牌词视作通用。
- `root_rules` 的同一 `root` 只定义一次，变体放在同一个正则里；重叠位置取较长短语。脚本保留实际命中写法，不把整个词典当作观察结果。`listing_use` 和 `ad_expansion` 为任务级建议，产品未经核实时须明确条件。
- `query_annotations` 以规范化查询为键，人工改词类型、相关性、目标ASIN或明确排除时提供 `annotation_basis`。没有依据不填真实功能或ASIN；勿手工覆盖脚本生成的根词证据。
- `threshold_scenarios` 只比较点击和购买下限，自动包含本次正式阈值作为基准，参数重复会去重。质量条件和指数>1不放宽；对比不会改变原两表。未配置时只有基准一行；优先词过少时由Agent按样本分布补两到三组有意义的对比。

人工注解使用以下键，其余计数、根词和筛选字段由脚本生成：

| 键 | 值与用途 |
|---|---|
| `annotation_basis` | 非空依据文字；只要有人工注解就必填 |
| `kind` | `自有品牌词` / `竞品品牌词` / `通用需求词` / `待确认词` |
| `exclude` | JSON布尔值 `true` 表示有依据地排除两表；不作为广告否词指令 |
| `relevance` | 产品相关性和核实情况的文字说明 |
| `target_asin` | 已核验的真实ASIN字符串；未知为 `null` |
| `match_type` | 匹配方式建议，默认 `Exact（建议）`；不代表已投放 |

例如 `"query_annotations": {"rechargeable lamp": {"exclude": true, "annotation_basis": "合成示例：已核对目标产品不支持充电"}}`。该例只演示字段，不能自动套用于真实产品。

## 独立运行

需要 Python 3.10+。CSV/TSV/JSON 的分析只用标准库；XLSX 输入需要 openpyxl，词表导出需要 XlsxWriter。这两个公开依赖列在包内 requirements.txt。安装依赖后即可处理本地报表。不要把本包安装到一个不允许执行 Python 的纯聊天环境后声称能运行；这类环境可以解释规则，文件计算需要支持代码执行的环境。

在本 Skill 文件夹中执行；Windows 如没有 python3，可用 python。安装环境按自己的工具约定选择，建议项目虚拟环境：

```bash
python3 -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell 对应 .venv\Scripts\Activate.ps1
python3 -m pip install -r requirements.txt
python3 -m unittest discover -s tests -v
python3 scripts/analyze_sqp.py --inputs examples/inputs.json --output demo-output/derived
python3 scripts/build_business_analysis.py --derived demo-output/derived --config examples/business-config.json --output demo-output/business
python3 scripts/build_keyword_workbook.py demo-output/business/business.json demo-output/广告关键词词表.xlsx
```

以上命令运行合成示例，产生数据证据和两表 Excel；Agent 接着依据 business.json 和报告契约写完整 HTML。示例报告在 examples/合成示例分析.html，仅用于看结构与复算，不能套作真实业务结论。重复运行时改为新的输出目录，不覆盖原证据。

真实业务：用户提供 1–3 份原始 SQP、真实对象/站点/期间，Agent 新建 inputs.json；按实际查询创建词典和根词配置。最好提供产品功能与 ASIN 对应、当前零售状态、优化动作时间线及广告成本；缺少这些不影响 SQP 计算，但相关业务结论须保留未知。先执行上述三步，再写报告并完成验收。所有路径相对输入清单，支持含中文和空格的路径（命令中加引号）。

## 输出字段与多对象

business.json 的 latest 保存全部最新词、原计数、指标、失败条件和逐期结果；pools 是两表候选，exclusions 为未入选词。summary 包含完整导出和固定同词；classes 为四类词的汇总；history 为数学变化分解。

selection_diagnostics 按站点/视图/对象/周期/词类型保留母集、互斥首因、正向词数、各门槛查询清单及新增/移出词。root_groups 保存实际命中词根、所有成员与计数汇总；组内质量问题和排除词仍显式保留，不能将组级优势推给每个词。

每本工作簿接受一个站点/视图/对象/粒度、最多三期。多个对象分别运行并分别交付两表工作簿；更长历史保留完整分析，另为最近三期生成工作簿并说明范围。源列为计数快照，比率写 Excel 公式及初始缓存。修改计数只会重算比率，候选/标签/排序仍须重跑，不是动态投放工具。没有原生 Excel 的自动化检查不能宣称原生重算已验。

JSON/CSV 证据中保存实际本机输入路径以便追溯，属于使用者私有产物。外发自己的报告前另行脱敏，不把这些输出打回 Skill 分享包。


## 新增线索的使用

完整原表含 Rate 裸数时，在对应 `files[]` 条目声明 `rate_unit`；金额需保留币种或声明 `currency`。按输入契约映射价格与配送列，缺列不补零。先看 `analysis.json` 的原始 Rate 重算、`purchase_identity` 与 `optional_evidence`，再看 `business.json` 每词的 `stage_reviews`、`stage_review_notes`、`retail_notes`。阶段提示不改变两表资格；报表使用者仍拿到一份 SQP 分析 HTML 和一份双 Sheet 广告关键词 Excel。
