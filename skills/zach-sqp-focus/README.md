# zach-sqp-focus —— 只用 SQP 报告就能跑的亚马逊搜索诊断 Skill

> **作者**：Zach ｜ 公众号「Zach的进化笔记」
>
> Learn in public！不需要广告后台，丢入原始 SQP 文件就能拿到局面、漏斗短板和可直接优化广告的词表与操作单。

给亚马逊运营和 AI Agent 使用的精简开源工具：**不需要接广告后台 API，也不用导广告搜索词报告**，只要 1–N 份原始 SQP（Search Query Performance）CSV/TSV 文件，就能出齐：

- **局面气泡图**：每个词的市场多大（搜索量）、我们拿到多少（购买份额）
- **卡在哪一步热力表**：每一步我们的转化 ÷ 市场（曝光→点击、点击→加购、加购→购买）
- **精简四条规则（S1–S4）**：跟着需求动、被挤出、点击漏斗断、购买漏斗断
- **直接拿去优化广告的两份词表**：`比市场好的词.csv`（核精准投放/加码）与 `比市场弱的词.csv`（暂不扩量、先排查短板）
- **可勾选、可导出的运营操作单**：HTML 页面里直接筛选、打勾、填负责人、导出 CSV（也同步落盘 `本周操作单.csv`）

随包示例使用**完全人工合成**的 `Bluetooth Speaker` / 虚构品牌 `ABC`（ASIN `B0DEMO0SPK`）四周 SQP 周报，不含任何真实店铺数据。

## 快速体验

环境要求：Python 3.10+（**零第三方依赖**，只用标准库）。

```bash
# 1. 运行内置合成示例（4 周 Bluetooth Speaker / ABC 周报）
python3 scripts/analyze_sqp_focus.py \
  --input examples/raw/*.csv \
  --config examples/config.json \
  --output /tmp/sqp-focus-out

# 2. 跑单元测试
python3 -m unittest discover -s tests -v
```

示例成品报告直接双击打开：[`examples/demo_report.html`](examples/demo_report.html)（离线单文件，无需联网）。

## 推荐安装方式：让 AI 帮你装

把这个 `zach-sqp-focus` 文件夹放进你的 Agent 支持的 Skill 目录，或直接让 AI 读取 `SKILL.md`：

> 请帮我安装并验证 `zach-sqp-focus`（确保保留整个文件夹，包括 `scripts/`、`assets/`、`references/`、`examples/`）。运行环境只需要 Python 3.10+ 标准库，不需要安装第三方包。

## 让你的 Agent 使用

把整个 `sqp-focus` 文件夹放进 Agent 支持的 Skill 目录（或直接让 Agent 读取 `SKILL.md`），附上你的 1–4 份 SQP 原始 CSV/TSV，说：

> 请读取 `sqp-focus/SKILL.md`，用我的 SQP 文件运行 `scripts/analyze_sqp_focus.py`，再按自带组件库写一份单文件离线 HTML 报告，重点告诉我：局面、卡在哪一步、哪些词比市场好、哪些词比市场弱，并把操作单做出来。

可选配置文件（`--config`）：

```json
{
  "marketplace": "US",
  "brand_aliases": ["abc"],
  "thresholds": {
    "impressions": 100,
    "clicks": 30,
    "purchases": 5,
    "volume_move": 0.2,
    "share_squeeze": 0.15,
    "funnel_index": 0.7
  },
  "focus_query": "bluetooth speaker"
}
```

## 目录说明

- `SKILL.md`：给 Agent 的执行指令与口径红线
- `scripts/analyze_sqp_focus.py`：纯标准库计算引擎（支持英文/中文官方表头、品牌/ASIN 视图、单期/多期）
- `scripts/pack_html.py`：将 HTML 草稿、组件样式脚本与 JSON 数据打包为离线单文件
- `assets/rk-ui.css`、`assets/rk-ui.js`：离线报告组件库（中性灰设计变量、亮暗模式、内联 SVG 图表与可操作清单）
- `references/methodology.md`：计算公式、分母规则与 S1–S4 取舍说明
- `examples/`：合成 `Bluetooth Speaker` / `ABC` 四周原表、配置与成品报告
- `tests/`：核心口径与打包逻辑单元测试

## 边界说明

- **为什么只有 S1–S4**：不含依赖广告后台的预算耗尽、CPC 涨幅、烧钱词、SP/SB 叠投规则，避免没接广告数据时满屏「数据不够」。
- **不是自动投放脚本**：「比市场好」只表示购买/点击高于同词市场均值（市场包含自身），不代表广告一定盈利；实际加减竞价与预算前需在广告后台核对 CPC 与目标 ACOS。
- **隐私安全**：本工具只在本地运行，所有原始报表和浏览器勾选进度都不上传任何服务器。

## 如果安装或运行出错，直接让 AI 帮你排查

把下面这段直接发给你的 AI，并附上报错信息：

> 我在运行 `zach-sqp-focus` 时遇到报错。请先读 `SKILL.md` 和 `references/methodology.md`，核对我的 SQP 原表表头、站点、视图（Brand/ASIN）和日期范围，再给出最小修复步骤。

## 商业复用需要保留来源

允许免费使用、修改和商用。用于商业交付、Agent 搭建或商业在线服务时，请在客户交付说明及用户可见的来源入口展示 Zach、公众号「Zach的进化笔记」和项目地址。许可协议见 [LICENSE](LICENSE)，来源见 [NOTICE.md](NOTICE.md)。

个人学习、企业内部使用无需增加界面署名。单独安装或再分发时，请保留这两个文件。

## 关于作者

关注「**Zach的进化笔记**」，获取 AI x 跨境电商的实战经验、工具和方法论：

<img src="../../assets/traffic/wechat-official-account.jpg" width="200" alt="公众号二维码" />

扫码加入交流群，一起交流 AI + 跨境电商的实战玩法：

<img src="../../assets/traffic/wechat-group.jpeg" width="200" alt="wechat-group" />
