# SQP 报告分析 Skill

版本 1.1.0 · 2026-11-13。给亚马逊运营使用：从原始 SQP 看品牌搜索表现、历史变化、需求词根与 Listing/广告行动，同时交付两个 Sheet 的广告关键词候选表。

包内包括计算规则、业务方法、Python 脚本、测试、三个月合成原表及示例报告。准备 1–3 份同站点、同对象、同粒度的完整 SQP 报告即可开始；单期可分析，多期可比较变化。示例均为人工合成。

## 怎么用

解压并保留整个 `zach-sqp-analyzer` 文件夹，不能只复制 SKILL.md。将文件夹放到你使用的 Agent 支持的 Skill 目录，或直接让 Agent 读取本文件夹的 SKILL.md；无需修改全局配置。运行环境为支持本地文件和 Python 3.10+ 的 Agent/终端；只有文本聊天、不能执行脚本的环境无法直接生成完整文件。

可以直接复制这段需求给 Agent：

> 请读取这个文件夹的 SKILL.md 和它要求的本地参考文件，按里面的计算口径分析我提供的这几份 SQP。先核对列名、品牌/ASIN、站点和完整周期，再生成一份完整 SQP 分析 HTML，以及一份用于广告调整的双 Sheet Excel 关键词明细。展开具体需求词根、Listing 用途、广告测试方向、阶段检查提示、价格配送线索和未入选条件；缺少产品或投放资料请明确标注，不编造。

先试跑包内合成示例，命令见 [运行指南](references/run-guide.md)。正式使用时提供自己的原始 SQP，告知对应品牌/ASIN与站点；产品功能、价格库存、历史操作记录和广告成本可提高业务建议的针对性。

## 最值得先看的文件

- [计算规则](references/methodology.md)：原始列名、分子分母、市场对照、聚合、空值、手算例子、变化分解。
- [业务框架与选词](references/business-framework.md)：六部分报告、两表条件、门槛解释和具体词根用途。
- [合成示例分析](examples/合成示例分析.html)：完整报告示范，数据来自随包三份 CSV。
- `examples/raw/` 与 `examples/business-config.json`：演示原表、分类和词根配置。词典只适用于演示，请按实际产品调整。

同样的原表、配置与脚本版本应产生同样的数值及候选；报告措辞、根因判断和具体行动仍受产品资料及模型推理影响，不保证商业效果一致。购买优势表示高于同词市场（市场包含自身），不等于广告盈利或已经可直接投放。本工具输出选词工作表，不是广告后台批量上传模板。

本包按 [LICENSE](LICENSE) 使用，来源见 [NOTICE.md](NOTICE.md)。个人学习及企业内部使用不要求新增界面署名；商业交付/在线服务与改编再分发按许可保留可见来源。自己的原表与分析结果不随工具自动公开。

## 推荐安装方式：让 AI 帮你装

把这个 `zach-sqp-analyzer` 文件夹放进你的 Agent 支持的 Skill 目录，或直接让 AI 读取 `SKILL.md`：

> 请帮我安装并验证 `zach-sqp-analyzer`（保留完整目录）。运行环境为 Python 3.10+。

## 如果安装或运行出错，直接让 AI 帮你排查

把下面这段直接发给你的 AI，并附上报错信息：

> 我在运行 `zach-sqp-analyzer` 时遇到报错。请先读 `SKILL.md`、`references/input-contract.md` 和 `references/run-guide.md`，核对原表列名、站点、视图和周期后再修复。

## 关于作者

关注「**Zach的进化笔记**」，获取 AI x 跨境电商的实战经验、工具和方法论：

<img src="../../assets/traffic/wechat-official-account.jpg" width="200" alt="公众号二维码" />

扫码加入交流群，一起交流 AI + 跨境电商的实战玩法：

<img src="../../assets/traffic/wechat-group.jpeg" width="200" alt="wechat-group" />
