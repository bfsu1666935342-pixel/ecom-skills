---
name: competitor-teardown
description: "拆解亚马逊竞品 ASIN：详情页完整度、评论趋势、价格走势、SIF 流量结构（自然/广告/推荐专栏）、广告结构、变体分布、站外痕迹，最后出一份可一键粘贴到飞书的 HTML 报告。"
---

# 竞品拆解

不是把竞品夸一遍，是回答**「它靠什么赢、哪里守不住、我们怎么打」**。

## 适用场景

- 准备进入一个类目，先看头部怎么打
- 自家链接被竞品压制，找反击点
- 给新品定价格带、卖点、图片方向

不适用：类目整体评估（用「类目深度评估」）、单个关键词调研（用「关键词布局」）。

## 开工前先收三样

1. 竞品 ASIN（1–3 个，别一次给 20 个）
2. 你的产品 / 价格 / 差异点（没有也能拆，只是最后"怎么打"会空）
3. 站点（默认 US）

窗口默认**最近 7 天**；用户说"上周/某周"就用那一周（周起始日必须是**周日**）。

## 流程（按顺序，别跳）

### 第 1 步 · 基础档案

工具：`mcp__sif__market_get_asin_profile`（`asins` 传数组，`country`）

拿：标题、品牌、当前价、原价、评分、评论数、变体数、上架时间、尺寸、重量。
**这些是硬事实，后面所有判断都基于它。**

### 第 2 步 · 变体清单

工具：`mcp__sif__ops_get_asin_sales_list`（`asins`、`country`、`dimension: color` 或 `size`）

拿：每个变体的 ASIN、颜色/尺寸、价格、评分、评论数、月销、月销历史。
**多变体时，价格和流量都要按变体分别看**，不能只看父体。

### 第 3 步 · 详情页（主图 / 五点 / A+ / 属性）

工具：`mcp__sorftime__product_content`（`asin`、`amz_site`）

返回值里：

| 字段 | 是什么 |
|---|---|
| `main_image` | 主图 URL 数组 |
| `description` | 五点原文（可能带 HTML 标签，去掉标签再用） |
| `a_plus_images` | A+ 图片 URL 数组 |
| `property` / `product_info` | 属性表（JSON 字符串，解析后是 key/value 交替数组） |
| `feature` | 买家关注点评分 |

**完整度不用你手判**：渲染器会按《亚马逊 CDQ Listing 打分标准 v1.0》自动算分
（六维加权 30/25/20/15/5/5 + 红线闸门），口径文件在 `references/cdq-scoring-v1.0.html`，
需要解释某一项为什么扣分时用 `read_skill_file` 读它。

你只需要**如实把数据写进 data.json**：标题原文、属性表、五点原文、主图/A+ 图、变体。
**不要再自己写 `listing.checks`**（旧版的"完整/缺口"表已经废弃，会和 CDQ 口径打架）。

如果是你自己肉眼能确认的图片缺陷（有据可查才写），填进 `listing.imageDefects`，例如：

```json
"imageDefects": ["主图非纯白底（拼贴式多角度）"]
```

**截图做不到**：工作台没有浏览器渲染，只能拿图片 URL。报告里直接嵌图，别承诺"截图"。

### 第 4 步 · 评论

工具：

- `mcp__sorftime__product_trend`（`type: 7` = 评论数，`type: 1` = 销量）
- `mcp__sorftime__product_customers_say`（买家怎么说）

`product_trend` 返回的是**月度**扁平数组：`["202602",279.99,"202603",238.37,...]`，偶数位是月份，奇数位是值。
取最近 12 个月写进 `reviews.trend`。

`customers_say` 里挑 3–5 条写进 `reviews.customersSay`；负面集中的点写进 `reviews.pains`。

### 第 5 步 · 价格

**工作台没有 Keepa**，价格用两段拼：

| 来源 | 拿什么 |
|---|---|
| SIF `market_get_asin_profile` / `sales_list` | 当前价、原价、各变体价 |
| Sorftime `product_trend`（`type: 3` = 价格） | 月度价格走势 |

写进 `price`：`current`、`low`、`high`、`monthly`、`source`。
`source` 必须写清「当前价 SIF / 月均 Sorftime」，**不许写成 Keepa**。

### 第 6 步 · 流量结构（SIF）

工具：`mcp__sif__ops_get_listing_traffic_overview`

参数：

```
asin      必填
country   US
timePieceType   week
timePieceValue  该周的「周日」日期，如 2026-11-29
                不传则给最近一周；也可 timePieceType=latelyDay + timePieceValue=7/30
```

返回三层：

```
overview.nf / overview.ad     自然 vs 广告（score + ratio）
ad.sp / ad.recommend          SP(常规) vs SP(推荐)
recommend.<动态渠道名>         推荐专栏（Trending now / 4 stars and above …）
```

**两条铁律**（工具文档明写）：

1. `recommend` 下的键是**动态的**，必须遍历所有键，不能写死 12 个名字；
2. 某个渠道没有就是**没有数据**，不能当 0。

写进 `traffic.nf`、`traffic.ad`、`traffic.adTypes`、`traffic.recommend`。

按变体拆流量：`mcp__sif__ops_get_listing_traffic_structure`
（`dimension` 只能是 `asin` / `color` / `size`；返回空就换 dimension 或去掉时间参数再试）。

### 第 7 步 · 广告结构

工具：

- `mcp__sif__ads_get_asin_ad_structure`（`asin`、`country`）→ 各广告类型的 campaign 数
- `mcp__sif__ads_get_asin_ad_window_feature_profile`（窗口内结构、集中度）
- 需要深挖再调 `ads_get_campaign_structure` / `ads_get_ad_group_keyword_breakdown`

**判断框架**（这是用户要的，按这四条下结论，别自由发挥）：

| 判断 | 依据 |
|---|---|
| 集中还是分散 | 前 3 个 campaign 占了多少流量；campaign 总数 |
| 是不是 SKAG | 广告组数 ÷ 关键词数接近 1:1 → 偏 SKAG；一个组几十个词 → 偏广泛 |
| 自动还是手动 | campaign/ad group 的类型与命名分布 |
| 主推哪个变体 | 广告流量集中在哪个颜色/尺码 |

写进 `ads.types` 和 `ads.judgement`（`concentration` / `skag` / `note`）。
**预算、出价、ACOS 外部看不到，不推测。**

### 第 8 步 · 站外

工具：`web_search`（必要时 `read_url`）

查三样，查不到就写「未发现」：

1. 同品牌独立站（品牌名 + .com）
2. 折扣站：dealnews、slickdeals、koupon、Facebook、Instagram
3. 其他 SEO/内容站（测评站、榜单）

写进 `offsite.brandSite` / `offsite.deals` / `offsite.seo`。

### 第 9 步 · 写 data.json

落到 `workspace/competitor-<ASIN>.json`，**结构必须是这样**（渲染器按它出报告）：

```json
{
  "meta": { "asin": "B0...", "title": "标题", "country": "US", "week": "2026-11-29", "generatedAt": "2026-12-11 15:30", "sources": ["SIF", "Sorftime", "Web"] },
  "profile": { "asin": "", "title": "", "brand": "", "price": 0, "listPrice": 0, "star": 0, "reviews": 0, "bsr": "", "launch": "", "variants": 0, "weight": "", "dimensions": "", "image": "" },
  "listing": {
    "images": ["url"], "aplus": ["url"], "bullets": ["五点1", "五点2"],
    "attributes": [["Material", "Alloy Steel"]],
    "checks": [{ "item": "主图", "ok": true, "note": "7 张，白底" }]
  },
  "reviews": { "star": 0, "count": 0, "trend": [["2026-09", 200]], "customersSay": [""], "pains": [""] },
  "price": { "current": 0, "low": 0, "high": 0, "monthly": [["2026-09", 189.9]], "source": "当前价 SIF / 月均 Sorftime" },
  "traffic": { "nf": 0.98, "ad": 0.017, "adTypes": [{ "name": "SP(常规)", "ratio": 0.62 }], "recommend": [{ "name": "Trending now", "ratio": 0.84 }] },
  "ads": { "types": [{ "type": "SP", "campaigns": 17 }], "judgement": { "concentration": "", "skag": "", "note": "" } },
  "variants": [{ "asin": "", "color": "", "size": "", "price": 0, "star": 0, "reviews": 0, "bought": "", "trafficShare": 0 }],
  "offsite": { "brandSite": [{ "url": "", "note": "" }], "deals": [{ "site": "slickdeals", "found": false, "note": "" }], "seo": [{ "url": "", "note": "" }] },
  "verdict": {
    "win": ["它靠什么赢"], "weak": ["哪里守不住"],
    "angles": [{ "angle": "", "who": "", "diff": "", "proof": "", "price": "" }],
    "listing": ["Listing 反击要点"], "attack": ["我们的广告打法"], "risk": ["风险"]
  }
}
```

抓不到的字段**留空或写「未获取」**，不要编；渲染器会把空的显示成「未获取」。

### 第 10 步 · 出报告

跑本技能的命令「① 生成竞品报告（HTML）」，参数 **key 是 `input`**，值填 `competitor-<ASIN>.json`。

留空也能跑：渲染器会自动找工作区里最新的 `competitor-*.json`。

渲染好的 HTML 会自动复制到 **`workspace/技能产出/competitor-teardown/`**，
并且**工作台会在对话里直接发一张文件卡片**（可打开 / 下载），用户不用去「内容产出」翻。

交付时说清三件事：

1. 报告已经作为文件卡片发在对话里，也可以去「内容产出」按名字找
2. 这份报告**没有截图功能**，图片是亚马逊原图链接
3. 价格是「当前价 SIF + 月均 Sorftime」，不是 Keepa

**用户问「html 在哪」→ 直接说「就在上面那条文件卡片里，点『打开』」**，不要再给一堆绕的方式。

## 红线

1. 不编评论数、BSR、销量、上架时间；抓不到写「未获取」。
2. 不把推测写成事实，成本/专利尤其标注。
3. 不复制竞品文案、图片、品牌元素。
4. 不建议恶意点击、刷评、合并变体等违规操作。
5. 观察有时效，报告里注明抓取窗口。
6. **不承诺截图**——工作台没有浏览器。
