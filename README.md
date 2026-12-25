# Amazon Skills

> **作者**：[Zach](https://github.com/zach22-1999) ｜ 公众号「Zach的进化笔记」
>
> Learn in public！把亚马逊卖家的实战经验做成可安装、可执行、可交付的 AI skill。

![Amazon Skills Cover](./assets/social/github-cover.svg)

---

## 这个仓库是什么

一个面向亚马逊卖家的公开 skill 仓库。

这里放的是亚马逊业务相关的 skill，例如选品验证、Listing 健康检查、关键词与市场分析。  
这里不放品牌私有资料、真实店铺数据、领星服务器配置或内部工作成果。

## 当前状态

**Status: Ready to Push**

发布前固定流程见：
[docs/release-gate.md](./docs/release-gate.md)

GitHub Social preview 上传说明见：
[docs/github-social-preview.md](./docs/github-social-preview.md)

---

## 推荐安装方式：让 AI 帮你装

推荐在以下 IDE 中直接用自然语言安装：

- Claude Code
- Codex
- Cursor

把下面这句话直接发给你的 AI：

```text
帮我安装 `zach-seller-skill-creator` 这个 skill，来源仓库是 `amazon-skills`。直接装到当前工作区，并把依赖一起检查好。
```

如果你要装其他 skill，把 skill 名换成：

```text
zach-feature-demand-validator
zach-listing-health-checker
zach-search-term-analyzer
zach-search-term-report-analyzer
zach-sif-cvr-threshold-analyzer
```

手动安装仍然保留，但只作为降级方案：
[docs/manual-install.md](./docs/manual-install.md)

---

## 商业复用需要保留来源

允许免费使用、修改和商用。用于商业交付、Agent 搭建或商业在线服务时，请在客户交付说明及用户可见的来源入口展示 Zach、公众号「Zach的进化笔记」和项目地址；这是本版本的许可条件。详细要求见随包的 [许可全文](LICENSE) 和 [来源说明](NOTICE.md)。

> 本项目使用了 Zach 的 Amazon Skills。
>
> Skill 来源：Zach｜公众号「Zach的进化笔记」。
>
> 项目地址：[Amazon Skills](https://github.com/zach22-1999/amazon-skills)

个人学习、企业内部使用无需增加界面署名。单独安装或再分发时，请保留这两个文件及适用的第三方许可证；来源说明不代表 Zach 为衍生产品背书。

## 当前 Skills

| Skill | 解决什么问题 | 数据源 | 状态 |
|---|---|---|---|
| [zach-product-research](./skills/zach-product-research/README.md) | 用 Sorftime 做选品分析，输出市场调研三件套与原始数据 | Sorftime MCP | Ready |
| [zach-feature-demand-validator](./skills/zach-feature-demand-validator/README.md) | 验证一个微创新功能到底是不是用户真实在意 | Sorftime + WebSearch 或本地评论包 | Ready |
| [zach-listing-health-checker](./skills/zach-listing-health-checker/README.md) | 用真实消费者视角巡检 Listing 健康状态 | Amazon 网页抓取 | Ready |
| [zach-search-term-analyzer](./skills/zach-search-term-analyzer/README.md) | 场景化分析 Brand Analytics 热门搜索词报告：自家在/不在点击 TOP3 走不同判断（收割/漏水/预警 vs 机会/伏击/头部满足），输出市场结构象限与成交系数 | Brand Analytics 导出 CSV | Ready |
| [zach-search-term-report-analyzer](./skills/zach-search-term-report-analyzer/README.md) | 用词根级 AI 分类与决策继承分析 Amazon Ads 搜索词报告，输出 Markdown、CSV、HTML 和 JSON 六类结果 | 本地报表 + 可选 Amazon 网页抓取 | Ready |
| [zach-sif-cvr-threshold-analyzer](./skills/zach-sif-cvr-threshold-analyzer/README.md) | 对齐 ASIN 360 业务报表和自然排名数据，输出 CVR 观察线、危险线和广告确认线 | 领星 ASIN 360 业务报表 + 用户自己的 SIF MCP | Ready |
| [zach-sqp-analyzer](./skills/zach-sqp-analyzer/README.md) | SQP 搜索表现、历史复盘、价格配送与 Listing/广告行动，附双 Sheet 关键词明细 | 用户原始 SQP 文件；包内仅合成示例 | 本地版本 1.1.0，尚未发布 |
| [zach-sqp-focus](./skills/zach-sqp-focus/README.md) | 纯 SQP 聚焦版（零广告后台依赖）：局面气泡图、漏斗热力表、S1–S4、比市场好/弱词表与可勾选操作单 | 用户原始 SQP 文件；包内为合成 Bluetooth Speaker / ABC 示例 | 本地版本 1.0.0，尚未发布 |
| [zach-seller-skill-creator](./skills/zach-seller-skill-creator/README.md) | 把亚马逊卖家的实战流程沉淀成可安装、可评测、可迭代的 skill | 本地文件 + 可选评测脚本 | Ready |

---

## 仓库边界

这个仓库只接收：

- 亚马逊业务相关的公开 skill
- 可公开的参考资料、脚本和示例
- 不含真实店铺数据与私有品牌身份的工作流

这个仓库不接收：

- 领星 MCP、固定出口网关、服务器部署资料
- 私人品牌运营资料、内部知识库、飞书身份、令牌
- 工作成果、历史归档、真实业务报表

---

## 关于作者

关注「**Zach的进化笔记**」，获取 AI x 跨境电商的实战经验、工具和方法论：

<img src="./assets/traffic/wechat-official-account.jpg" width="200" alt="公众号二维码" />

扫码加入交流群，一起交流 AI + 跨境电商的实战玩法：

<img src="./assets/traffic/wechat-group.jpeg" width="200" alt="交流群二维码" />

---

## License

[Zach Amazon Skills 署名许可 1.0](LICENSE)。允许商用，商业交付及商业 Agent 服务须展示来源；这是自定义许可，不是标准 MIT，也不声称已获 OSI 认证。第三方例外见 [来源说明](NOTICE.md)，版本边界见 [变更记录](CHANGELOG.md)。
