#!/usr/bin/env python3
"""竞品拆解报告渲染：data.json -> 自包含 HTML（可直接复制进飞书文档）。

用法：
    python render.py <data.json> [-o out.html]

设计原则：
- 只用标准库，不依赖网络资源；样式全部内联，飞书粘贴能保留表格与基本格式
- 字段缺了不报错，一律显示「未获取」，不编数字
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from html import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import cdq as cdq_scorer
except Exception:  # noqa: BLE001
    cdq_scorer = None

# ---------- 小工具 ----------

def e(x) -> str:
    return escape("" if x is None else str(x), quote=True)


def num(x, digits=2):
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    if digits == 0:
        return f"{int(round(f)):,}"
    return f"{f:,.{digits}f}"


def pct(x, digits=1) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return "未获取"
    if f <= 1.0:
        f *= 100
    return f"{f:.{digits}f}%"


def money(x) -> str:
    n = num(x)
    return f"${n}" if n is not None else "未获取"


def get(d, *keys, default=None):
    cur = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def img_url(u) -> str:
    """亚马逊图片地址归一并转义。

    接口偶尔返回带实验前缀的地址（/images/W/BW_MEDIAX_.../images/I/...），
    这种地址浏览器打不开，去掉中间那段就能正常显示。
    也兼容 {"url": "..."} 这种对象。
    """
    if isinstance(u, dict):
        u = u.get("url") or u.get("src") or ""
    s = str(u or "").strip()
    if not s:
        return ""
    s = re.sub(r"/images/W/[^/]+/images/", "/images/", s)
    # 大图（SL1500/SX1464）在报告里没必要，换成 640 宽，打开更快
    s = s.replace("._AC_SL1500_", "._AC_UL640_").replace("._AC_SL1600_", "._AC_UL640_")
    s = s.replace("_SX1464_", "_SX640_").replace("_SY1464_", "_SY640_")
    return escape(s, quote=True)


def rows_html(rows, headers=None, widths=None) -> str:
    """rows: list[list[str]] 已转义的单元格文本"""
    if not rows:
        return '<p style="color:#8b9099;font-size:12px;margin:6px 0">未获取</p>'
    out = ['<table style="border-collapse:collapse;width:100%;font-size:12px;margin:8px 0">']
    if headers:
        out.append("<tr>")
        for i, h in enumerate(headers):
            w = f' width="{widths[i]}"' if widths and i < len(widths) else ""
            out.append(
                f'<th{w} style="border:1px solid #d9d9de;background:#f5f5f7;padding:6px 8px;'
                f'text-align:left;font-weight:600;color:#1d1d1f">{e(h)}</th>'
            )
        out.append("</tr>")
    for r in rows:
        out.append("<tr>")
        for c in r:
            out.append(
                f'<td style="border:1px solid #d9d9de;padding:6px 8px;vertical-align:top;'
                f'color:#1d1d1f">{c}</td>'
            )
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def bullets(items, empty="未获取") -> str:
    items = [x for x in (items or []) if str(x).strip()]
    if not items:
        return f'<p style="color:#8b9099;font-size:12px;margin:6px 0">{e(empty)}</p>'
    lis = "".join(f'<li style="margin:4px 0;font-size:12.5px;color:#1d1d1f">{e(x)}</li>' for x in items)
    return f'<ul style="margin:6px 0;padding-left:20px">{lis}</ul>'


def h2(text) -> str:
    return (
        f'<h2 style="font-size:16px;font-weight:600;color:#1d1d1f;margin:26px 0 10px;'
        f'padding-bottom:6px;border-bottom:1px solid #e6e6ea">{e(text)}</h2>'
    )


def h3(text) -> str:
    return f'<h3 style="font-size:13px;font-weight:600;color:#1d1d1f;margin:16px 0 6px">{e(text)}</h3>'


def note(text) -> str:
    return f'<p style="font-size:11px;color:#8b9099;margin:6px 0;line-height:1.6">{e(text)}</p>'


def badge(text, ok=True) -> str:
    bg = "#eaf7ef" if ok else "#fdeceb"
    fg = "#1a7f45" if ok else "#c0392b"
    return (
        f'<span style="display:inline-block;padding:1px 7px;border-radius:10px;'
        f'background:{bg};color:{fg};font-size:11px">{e(text)}</span>'
    )


def bar(ratio, color="#f5c451") -> str:
    try:
        r = float(ratio)
    except (TypeError, ValueError):
        r = 0
    if r <= 1.0:
        r *= 100
    r = max(0.0, min(100.0, r))
    return (
        '<div style="background:#eeeef1;border-radius:4px;height:8px;width:100%;margin:3px 0">'
        f'<div style="height:8px;width:{r:.1f}%;background:{color};border-radius:4px"></div></div>'
    )


# ---------- 各区块 ----------

def section_profile(d) -> str:
    p = d.get("profile") or {}
    img = p.get("image") or ""
    rows = [
        ["ASIN", e(p.get("asin") or get(d, "meta", "asin") or "未获取")],
        ["品牌", e(p.get("brand") or "未获取")],
        ["当前价 / 原价", f'{money(p.get("price"))} / {money(p.get("listPrice")) if p.get("listPrice") else "—"}'],
        ["评分 / 评论数", f'{num(p.get("star"), 1) or "未获取"} / {num(p.get("reviews"), 0) or "未获取"}'],
        ["BSR", e(p.get("bsr") or "未获取")],
        ["上架时间", e(p.get("launch") or "未获取")],
        ["变体数", e(p.get("variants") or "未获取")],
        ["尺寸 / 重量", f'{e(p.get("dimensions") or "未获取")} / {e(p.get("weight") or "未获取")}'],
    ]
    thumb = (
        f'<img src="{img_url(img)}" width="120" referrerpolicy="no-referrer" style="border:1px solid #e6e6ea;border-radius:6px;margin-right:14px" />'
        if img
        else ""
    )
    return (
        h2("基础档案")
        + '<div style="display:flex;align-items:flex-start;gap:14px">'
        + thumb
        + '<div style="flex:1">'
        + f'<div style="font-size:13px;font-weight:600;color:#1d1d1f;margin-bottom:8px">{e(p.get("title") or "未获取")}</div>'
        + rows_html(rows, ["项目", "内容"], ["120", ""])
        + "</div></div>"
    )


def section_cdq(d) -> str:
    """CDQ 评分块：六维加权 + 红线 + 数据缺口（标准 v1.0 口径）"""
    if cdq_scorer is None:
        return ""
    try:
        r = cdq_scorer.score(d)
    except Exception as err:  # noqa: BLE001
        return h2("CDQ 评分") + note("打分失败：" + str(err))
    total = r.get("total")
    g = r.get("grade") or {}
    if total is None:
        return h2("CDQ 评分") + note("数据不足，未评分")

    grade_color = "#1a7f45" if total >= 80 else ("#b7791f" if total >= 70 else ("#b45309" if total >= 50 else "#c0392b"))
    head = (
        '<div style="display:flex;align-items:flex-end;gap:14px;margin:10px 0 4px">'
        f'<div style="font-size:40px;font-weight:700;line-height:1;color:{grade_color}">{total}</div>'
        f'<div style="font-size:12px;color:#5b5f66;padding-bottom:4px">/ 100 · '
        f'<b>{e(g.get("label") or "")}</b>（{e(g.get("key") or "")}） · {e(g.get("action") or "")}</div>'
        "</div>"
    )

    weight_sum = sum(x["weight"] for x in r.get("dims") or [] if not x.get("null"))
    rows = []
    for x in r.get("dims") or []:
        if x.get("null"):
            rows.append([e(x["name"]), str(x["weight"]) + "%", "—", "—",
                         "<br>".join(e(t) for t in x.get("evidence") or [])])
        else:
            rows.append([e(x["name"]), str(x["weight"]) + "%", f'{x["sub"]:.1f}', f'{x["points"]:.1f}',
                         "<br>".join(e(t) for t in x.get("evidence") or [])])

    red_rows = []
    for rl in r.get("redlines") or []:
        hit = rl.get("hit")
        tag = badge("命中", False) if hit is True else (badge("未命中", True) if hit is False else badge("需人工", True))
        red_rows.append([e(rl.get("id") or ""), e(rl.get("name") or ""), tag, e(rl.get("note") or "")])

    gaps = r.get("dataGaps") or []
    gaps_html = ""
    if gaps:
        gaps_html = h3("数据缺口（不计分或未核验）") + bullets(gaps)

    return (
        h2("CDQ 评分（标准 v1.0）")
        + head
        + rows_html(rows, ["维度", "权重", "子分", "得分", "判定依据"], ["110", "54", "50", "50", ""])
        + h3("红线筛查")
        + rows_html(red_rows, ["编号", "红线", "状态", "说明"], ["46", "120", "60", ""])
        + gaps_html
        + note("计分口径：" + (r.get("note") or "")
               + f"（按有数据的维度折算，权重合计 {weight_sum}%）")
    )


def section_listing(d) -> str:
    l = d.get("listing") or {}

    imgs = [x for x in (l.get("images") or [])][:6]
    imgs_html = ""
    if imgs:
        imgs_html = (
            h3("主图")
            + '<div style="display:flex;gap:8px;flex-wrap:wrap">'
            + "".join(
                f'<img src="{img_url(u)}" width="96" referrerpolicy="no-referrer" style="border:1px solid #e6e6ea;border-radius:6px" />'
                for u in imgs
            )
            + "</div>"
        )

    aligns = [x for x in (l.get("aplus") or [])][:4]
    aligns_html = ""
    if aligns:
        aligns_html = (
            h3("A+ 图片")
            + '<div style="display:flex;gap:8px;flex-wrap:wrap">'
            + "".join(
                f'<img src="{img_url(u)}" width="180" referrerpolicy="no-referrer" style="border:1px solid #e6e6ea;border-radius:6px" />'
                for u in aligns
            )
            + "</div>"
        )

    attrs = l.get("attributes") or []
    attr_rows = [[e(str(k)), e(str(v))] for k, v in attrs if str(k).strip()][:20]

    bullets_list = l.get("bullets") or []
    bullets_html = ""
    if bullets_list:
        items = "".join(
            f'<li style="margin:6px 0;font-size:12px;color:#1d1d1f;line-height:1.6">{e(x)}</li>'
            for x in bullets_list
        )
        bullets_html = h3("五点原文") + f'<ol style="margin:6px 0;padding-left:20px">{items}</ol>'

    return (
        h2("① 详情页")
        + (section_cdq(d) if cdq_scorer else "")
        + imgs_html
        + aligns_html
        + bullets_html
        + (h3("属性表") + rows_html(attr_rows, ["属性", "值"], ["160", ""]) if attr_rows else "")
    )


def section_reviews(d) -> str:
    r = d.get("reviews") or {}
    trend = r.get("trend") or []
    trend_rows = [[e(str(m)), e(str(v))] for m, v in trend][-12:]
    says = r.get("customersSay") or []
    pains = r.get("pains") or []
    return (
        h2("② 评论")
        + '<div style="display:flex;gap:26px;font-size:12.5px;color:#1d1d1f;margin:6px 0">'
        + f'<div>评分 <b style="font-size:16px">{num(r.get("star"), 1) or "未获取"}</b></div>'
        + f'<div>评论数 <b style="font-size:16px">{num(r.get("count"), 0) or "未获取"}</b></div>'
        + "</div>"
        + (h3("评论数趋势（按月）") + rows_html(trend_rows, ["月份", "评论数"], ["120", ""]) if trend_rows else "")
        + (h3("买家怎么说（Customers Say）") + bullets(says) if says else "")
        + (h3("高频痛点") + bullets(pains) if pains else "")
    )


def section_price(d) -> str:
    pr = d.get("price") or {}
    monthly = pr.get("monthly") or []
    rows = [[e(str(m)), money(v)] for m, v in monthly][-12:]
    src = pr.get("source") or "当前价 SIF / 月均 Sorftime"
    extra = []
    if pr.get("low") is not None:
        extra.append(f'近 12 个月最低 {money(pr.get("low"))}')
    if pr.get("high") is not None:
        extra.append(f'最高 {money(pr.get("high"))}')
    return (
        h2("③ 价格")
        + f'<div style="font-size:12.5px;color:#1d1d1f;margin:6px 0">当前价 <b style="font-size:16px">{money(pr.get("current"))}</b>'
        + (f'　<span style="color:#8b9099;font-size:11.5px">{" · ".join(extra)}</span>' if extra else "")
        + "</div>"
        + (h3("月度价格") + rows_html(rows, ["月份", "月均价"], ["120", ""]) if rows else "")
        + note("数据来源：" + src)
    )


def section_traffic(d) -> str:
    t = d.get("traffic") or {}
    nf = t.get("nf")
    ad = t.get("ad")
    ad_types = t.get("adTypes") or []
    rec = t.get("recommend") or []

    def ratio_row(name, ratio, color):
        return (
            f'<div style="margin:8px 0"><div style="font-size:12px;color:#1d1d1f">'
            f'{e(name)} <b>{pct(ratio)}</b></div>{bar(ratio, color)}</div>'
        )

    ad_rows = [[e(x.get("name") or ""), pct(x.get("ratio"))] for x in ad_types]
    rec_rows = [[e(x.get("name") or ""), pct(x.get("ratio"))] for x in rec]

    return (
        h2("④ 流量结构")
        + h3("自然 / 广告")
        + ratio_row("自然流量", nf, "#2fa84f")
        + ratio_row("广告流量", ad, "#f5a623")
        + (h3("广告类型") + rows_html(ad_rows, ["类型", "占广告流量"], ["200", ""]) if ad_rows else "")
        + (
            h3("推荐专栏来源")
            + rows_html(rec_rows, ["推荐专栏", "占推荐流量"], ["240", ""])
            if rec_rows
            else h3("推荐专栏来源") + note("该 ASIN 这一周没有推荐专栏数据（接口不返回 ≠ 0）")
        )
        + note("数据源：SIF ops_get_listing_traffic_overview，窗口 " + str(get(d, "meta", "week") or "近 7 天"))
    )


def section_ads(d) -> str:
    a = d.get("ads") or {}
    types = a.get("types") or []
    rows = [[e(x.get("type") or ""), num(x.get("campaigns"), 0) or "未获取"] for x in types]
    judge = a.get("judgement") or {}
    lines = [judge.get("concentration"), judge.get("skag"), judge.get("note")]
    lines = [x for x in lines if str(x or "").strip()]
    return (
        h2("⑤ 广告结构")
        + (rows_html(rows, ["广告类型", "Campaign 数"], ["160", ""]) if rows else note("未获取广告结构"))
        + (h3("判断") + bullets(lines) if lines else "")
        + note("预算 / 出价 / ACOS 在外部看不到，不推测。")
    )


def section_variants(d) -> str:
    vs = d.get("variants") or []
    rows = []
    for v in vs:
        rows.append(
            [
                e(v.get("asin") or ""),
                e(v.get("color") or "—"),
                e(v.get("size") or "—"),
                money(v.get("price")),
                num(v.get("star"), 1) or "未获取",
                num(v.get("reviews"), 0) or "未获取",
                e(v.get("bought") or "未获取"),
                pct(v.get("trafficShare")) if v.get("trafficShare") is not None else "未获取",
            ]
        )
    return (
        h2("⑥ 变体")
        + rows_html(
            rows,
            ["ASIN", "颜色", "尺寸", "价格", "评分", "评论", "月销", "流量占比"],
            ["110", "80", "70", "70", "50", "60", "70", "80"],
        )
    )


def section_offsite(d) -> str:
    o = d.get("offsite") or {}
    brand = o.get("brandSite") or []
    deals = o.get("deals") or []
    seo = o.get("seo") or []

    brand_rows = [[f'<a href="{e(x.get("url") or "")}" style="color:#1668c1">{e(x.get("url") or "")}</a>', e(x.get("note") or "")] for x in brand]
    deal_rows = [
        [e(x.get("site") or ""), badge("有", True) if x.get("found") else badge("未发现", False), e(x.get("note") or "")]
        for x in deals
    ]
    seo_rows = [[f'<a href="{e(x.get("url") or "")}" style="color:#1668c1">{e(x.get("url") or "")}</a>', e(x.get("note") or "")] for x in seo]

    return (
        h2("⑦ 站外")
        + h3("同品牌独立站")
        + (rows_html(brand_rows, ["链接", "说明"], ["260", ""]) if brand_rows else note("未发现同品牌独立站"))
        + h3("折扣站 / 社媒")
        + (rows_html(deal_rows, ["站点", "是否在投", "说明"], ["140", "90", ""]) if deal_rows else note("未查"))
        + h3("其他 SEO / 内容站")
        + (rows_html(seo_rows, ["链接", "说明"], ["260", ""]) if seo_rows else note("未发现"))
        + note("站外只记录公开可搜到的，搜不到写「未发现」，不代表一定没有。")
    )


def section_verdict(d) -> str:
    v = d.get("verdict") or {}
    angles = v.get("angles") or []
    angle_rows = [
        [e(x.get("angle") or ""), e(x.get("who") or ""), e(x.get("diff") or ""), e(x.get("proof") or ""), e(x.get("price") or "")]
        for x in angles
    ]
    return (
        h2("结论与打法")
        + h3("它靠什么赢")
        + bullets(v.get("win"))
        + h3("它守不住的地方")
        + bullets(v.get("weak"))
        + h3("三个切入角度")
        + (
            rows_html(angle_rows, ["角度", "目标人群", "差异点", "怎么证明", "定价"], ["110", "110", "", "", "80"])
            if angle_rows
            else note("未给")
        )
        + h3("Listing 反击要点")
        + bullets(v.get("listing"))
        + h3("我们的广告打法")
        + bullets(v.get("attack"))
        + h3("风险")
        + bullets(v.get("risk"))
    )


def render(d) -> str:
    meta = d.get("meta") or {}
    title = meta.get("title") or meta.get("asin") or "竞品拆解"
    head = (
        '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\','
        'PingFang SC,Hiragino Sans GB,Microsoft YaHei,sans-serif;color:#1d1d1f;'
        'max-width:900px;margin:0 auto;padding:24px 20px;background:#fff">'
        '<h1 style="font-size:22px;font-weight:700;margin:0 0 6px">竞品拆解 · ' + e(meta.get("asin") or "") + "</h1>"
        f'<div style="font-size:13px;color:#5b5f66;margin-bottom:4px">{e(title)}</div>'
        f'<div style="font-size:11px;color:#8b9099">站点 {e(meta.get("country") or "US")} · '
        f'窗口 {e(meta.get("week") or "近 7 天")} · 生成于 {e(meta.get("generatedAt") or "")} · '
        f'数据源 {e(" / ".join(meta.get("sources") or ["SIF", "Sorftime"]))}</div>'
    )
    body = "".join(
        [
            section_profile(d),
            section_listing(d),
            section_reviews(d),
            section_price(d),
            section_traffic(d),
            section_ads(d),
            section_variants(d),
            section_offsite(d),
            section_verdict(d),
        ]
    )
    foot = (
        '<p style="font-size:10.5px;color:#a0a4ab;margin-top:26px;line-height:1.6">'
        "本报告由工作台自动生成。数据来自 SIF / Sorftime / 公开网页，抓取时间和口径见各节标注；"
        "外部看不到的字段一律写「未获取」，不做推测。"
        "</p></div>"
    )
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>竞品拆解 · {e(meta.get('asin') or '')}</title></head><body "
        'style="margin:0;background:#f5f5f7">'
        + head
        + body
        + foot
        + "</body></html>"
    )


def find_latest_data():
    """没传数据文件时，自动找最新的 competitor-*.json（工作区优先）。"""
    bases = []
    ws = os.environ.get("ECOM_WORKSPACE", "")
    if ws:
        bases.append(Path(ws))
    bases.append(Path.cwd())
    found = []
    for base in bases:
        try:
            found += list(base.glob("competitor-*.json"))
        except OSError:
            continue
    if not found:
        return None
    return max(found, key=lambda p: p.stat().st_mtime)


def main(argv):
    arg = argv[1].strip() if len(argv) > 1 else ""
    if not arg:
        auto = find_latest_data()
        if auto is None:
            print("没找到数据文件：请传 competitor-<ASIN>.json，或先把它写到工作区")
            return 2
        src = auto
        print(f"未指定数据文件，自动使用：{src}")
    else:
        src = Path(arg)
        if not src.exists():
            alt = Path(os.environ.get("ECOM_WORKSPACE", "") or ".") / arg
            if alt.exists():
                src = alt
            else:
                print(f"文件不存在: {src}")
                return 2
    out = None
    if "-o" in argv:
        idx = argv.index("-o")
        if idx + 1 < len(argv):
            out = Path(argv[idx + 1])
    try:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
    except Exception as err:  # noqa: BLE001
        print(f"data.json 解析失败: {err}")
        return 2
    html = render(data)
    if out is None:
        # 默认写到技能目录的 out/：工作台只会把「技能目录里新生成的文件」
        # 收进 workspace/技能产出/ 并挂到对话里，写到别处就看不到文件卡片。
        out = Path(__file__).resolve().parent.parent / "out" / (src.stem + ".html")
    if not out.is_absolute():
        out = src.parent / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"已生成报告：{out}")
    print(f"大小：{len(html)/1024:.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
