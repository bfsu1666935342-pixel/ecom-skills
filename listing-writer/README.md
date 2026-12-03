# Listing 撰写 Skill

亚马逊 Listing 撰写：先读规则、盘资料、出确认单，再写标题 / 亮点 / 五点 / ST，写完回读规则做自检后交付。

## 目录结构

```
listing-writer/
  SKILL.md                       # 主文档：七道门流程
  skill.json                     # 工作台登记信息（id / 分组 / 表单字段）
  README.md                      # 本文件
  references/
    01-title-and-highlights.md   # 标题 75 / 亮点 125 / 重复词 / 受限字符
    02-bullets.md                # 五点条数 / 每条 500 / 格式 / 禁用符号
    03-search-terms.md           # ST 249 bytes / 格式 / 逐词去重
    04-keyword-placement.md      # 埋词分层 / 字段配额 / 去重 / 冲突裁决
  scripts/
    check_listing.py             # 机械校验（仅 Python 标准库）
```

## 怎么装

- 工作台：整个 `listing-writer/` 放进 `ecom-skills/`，重启工作台即可在「上架与内容」看到。
- DSH / Codex：放进技能目录，`SKILL.md` 的 frontmatter 已带 `name` 与 `description`。

## 怎么用

对话里说「帮我写一条 XX 的 Listing，资料在这」，或直接在工作台表单里填：产品/类目/站点、产品事实、关键词、主卖点优先级。

七道门，每道有出口条件，没过不进下一步：

| 门 | 内容 |
|---|---|
| G0 | 读全四份规则（读不到就停） |
| G1 | 资料盘点：必须 / 尽量 / 可选 |
| G2 | 缺的资料一次问完 |
| G3 | 出确认单，等用户明确确认 |
| G4 | 埋词分配计划 |
| G5 | 写标题 → 亮点 → 五点 → ST |
| G6 | 回读规则 + 机械校验，逐条给 PASS/FAIL |
| G7 | 交付正文 + 埋词表 + 自检表 + 未采用词 |

## 机械校验

```bash
python scripts/check_listing.py draft.json
```

`draft.json`：

```json
{ "title": "...", "highlights": "...", "bullets": ["...", "..."], "search_terms": "..." }
```

输出 PASS/FAIL 表并写 `<draft>.report.md`；有 FAIL 时退出码 1。

只检查能算的：字符数、UTF-8 字节数、标题重复词、受限字符、禁用符号、禁词、ST 格式与逐词去重。
**不检查**相关性、真实性、合规——这三项只能人读规则判定。

## 边界

- 只覆盖 Amazon 美国站非媒体类目；其他站点需另定词表与阈值。
- 不写 A+ 文案、不做图片、不做广告。
- 不保证通过 Amazon 审核、不保证收录与排名。
- 本包内 `01`–`03` 为用户原文逐字节复制（SHA256 一致），未经改写。

## 版本

v0.1 — `04-keyword-placement.md` 为首版埋词规则（去掉了参考资料与待确认项，把待确认项定为默认规则）。
