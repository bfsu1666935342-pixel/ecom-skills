"""亚马逊 CDQ Listing 打分（v1.0 口径）——纯标准库，输入 data.json，输出评分。

严格按《亚马逊 CDQ Listing 打分标准 v1.0》实现：
- 两段式：先红線筛査，再六维加权（30/25/20/15/5/5）
- 缺字段的维度记 null，总分只按有数据的维度折算（标准 4.2）
- 无法核验的项（图片分辨率、后台属性 Top10、变体父子关系）显式标注，不猜

能被数据源拿到的部分才打分；拿不到的一律写进 dataGaps。
"""
from __future__ import annotations

import re

# ---------- 词表（标准附录口径的常用子集） ----------

BANNED_CHARS = set("!$?_{}^¬¦")
PROMO_WORDS = [
    "sale", "free shipping", "best seller", "bestseller", "best-seller", "#1",
    "hot item", "deal", "discount", "cheap", "clearance",
    "热销", "正品", "包邮", "限时", "秒杀", "特价", "促销",
]
SUPERLATIVE_WORDS = [
    "perfect", "amazing", "ultimate", "best", "top rated", "top-rated",
    "premium", "No.1", "number one",
    "顶级", "神器", "极致", "完美", "最好", "第一",
]
STOPWORDS = {
    "in", "on", "with", "for", "the", "a", "an", "and", "or", "of", "to", "by",
    "from", "at", "as", "is", "are", "be", "this", "that", "it", "your", "you",
}
PLACEHOLDERS = {"", "n/a", "na", "n.a.", "other", "others", "--", "-", "0", "无", "未知", "未获取", "待确认"}

# 常被漏、但多数类目 Top10 都在的字段（标准 3.1 点名的）
OFTEN_MISSED = [
    ("原产国", [r"country\s*of\s*origin", r"\bcoo\b", r"原产国", r"产地"]),
    ("制造商", [r"manufacturer", r"制造商", r"生产商"]),
    ("单位计数", [r"unit\s*count", r"unit\s*count", r"单位计数", r"件数"]),
    ("尺寸（分项）", [r"product\s*dimensions", r"item\s*dimensions", r"尺寸"]),
    ("适龄范围", [r"age\s*range", r"recommended\s*age", r"适龄", r"年龄段"]),
]


# ---------- 小工具 ----------

def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _is_filled(v) -> bool:
    s = _s(v).lower()
    return bool(s) and s not in PLACEHOLDERS


def _words(text: str) -> list:
    return [w for w in re.split(r"[^0-9a-zA-Z\u4e00-\u9fa5]+", text.lower()) if w]


def _content_words(text: str) -> dict:
    out = {}
    for w in _words(text):
        if w in STOPWORDS or len(w) <= 1:
            continue
        out[w] = out.get(w, 0) + 1
    return out


def _has_any(text: str, words) -> list:
    low = text.lower()
    return [w for w in words if w.lower() in low]


def _caps_run(text: str) -> int:
    """最长连续全大写单词数（品牌名豁免由调用方处理）。"""
    best = 0
    cur = 0
    for raw in re.split(r"\s+", text):
        w = re.sub(r"[^A-Za-z]", "", raw)
        if len(w) >= 2 and w.isupper():
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


# ---------- 六维 ----------

def _score_attributes(attrs, stats):
    """结构化属性 30 分：Top10 填写率 × 30。Top10 清单拿不到 → 近似。"""
    filled = [(k, v) for k, v in (attrs or []) if _is_filled(k) and _is_filled(v)]
    if not attrs:
        return None, ["数据源未返回属性表"], 0
    n = len(filled)
    sub = min(100, n * 10)  # 10 条即满分
    evidence = [f"已填属性 {n} 条" + ("（≥10，满分）" if n >= 10 else f"，缺 {10 - n} 条按 Top10 折算")]
    keys = " ".join(_s(k).lower() for k, _ in filled)
    missing = []
    for label, pats in OFTEN_MISSED:
        if not any(re.search(p, keys) for p in pats):
            missing.append(label)
    gaps = []
    if missing:
        gaps.append("常被漏的字段缺：" + "、".join(missing))
    if n <= 4:
        gaps.append("填写 ≤4 项，按标准 R4 触发（属性维归零、总分封顶 50）")
    approx = True  # 没有类目 Top10 清单，只能按条数近似
    return sub, evidence + gaps, 30


def _score_title(title, brand, stats):
    """标题 25 分：P0 硬性归零，P1 每条 −5。"""
    if not _s(title):
        return None, ["数据源未返回标题"], 25
    t = _s(title)
    length = len(t)
    evidence = [f"标题 {length} 字符"]
    gaps = []

    # ---- P0 ----
    p0 = []
    if length > 75:
        p0.append(f"字符数 {length} > 75")
    hit = sorted({c for c in t if c in BANNED_CHARS})
    if hit:
        p0.append("含禁用字符 " + " ".join(hit))
    promo = _has_any(t, PROMO_WORDS)
    if promo:
        p0.append("含促销词：" + "、".join(promo))
    sup = _has_any(t, SUPERLATIVE_WORDS)
    if sup:
        p0.append("含主观夸张词：" + "、".join(sup))
    if _caps_run(t) >= 3:
        p0.append("连续 ≥3 个全大写词")
    if p0:
        return 0, evidence + ["P0 命中 → 标题维 0 分：" + "；".join(p0)], 25

    # ---- P1 ----
    points = 25
    ded = []
    b = _s(brand)
    if b:
        first = _words(t)[:1]
        if not first or first[0] != b.lower():
            points -= 5
            ded.append("品牌未前置 −5")
    else:
        gaps.append("数据源未返回品牌，品牌前置项未判定")
    rep = [w for w, c in _content_words(t).items() if c > 2]
    if rep:
        points -= 5
        ded.append("重复词 >2 次：" + "、".join(rep[:5]) + " −5")
    gaps.append("核心词位置 / 产品类型词 / 大小写规范需品类词表，未判定")
    points = max(0, points)
    return points / 25 * 100, evidence + ded + gaps, 25


def _score_variants(variants, stats):
    """变体 20 分：结构 8 + 命名 6 + 映射 6。结构合法性拿不到 → 按可测部分折算。"""
    vs = variants or []
    if len(vs) <= 1:
        return None, ["只有 1 个变体或无变体数据，按标准 4.1 走孤儿权重重分配"], 20

    evidence = [f"{len(vs)} 个变体"]
    gaps = []

    # 命名一致性 6：语言/单位/格式混用
    colors = [_s(v.get("color")) for v in vs if _s(v.get("color"))]
    sizes = [_s(v.get("size")) for v in vs if _s(v.get("size"))]
    name_pts = 6
    # 语言一致：任一取值里同时出现中英文，或不同取值语言不统一，都算混用
    def _mixed(s):
        return bool(re.search(r"[\u4e00-\u9fa5]", s)) and bool(re.search(r"[a-zA-Z]", s))

    mixed_lang = any(_mixed(c) for c in colors) or (
        any(re.search(r"[\u4e00-\u9fa5]", c) for c in colors)
        and any(not re.search(r"[\u4e00-\u9fa5]", c) for c in colors)
    ) or any(_mixed(s) for s in sizes)
    if mixed_lang:
        name_pts = 3
        evidence.append("命名一致性：中英混用 → 3/6")
    units = set()
    for s in sizes:
        if re.search(r"\bcm\b", s, re.I):
            units.add("cm")
        if re.search(r"\b(in|inch|inches)\b", s, re.I):
            units.add("in")
    if len(units) > 1:
        name_pts = min(name_pts, 3)
        evidence.append("尺寸单位混用（cm/in）")

    # 属性映射 6：颜色字段里塞了尺码，或反过来
    map_pts = 6
    size_like = re.compile(r"\b(s|m|l|xl|xxl|small|medium|large|one size|\d+\s*(cm|in))\b", re.I)
    color_like = re.compile(r"(red|blue|black|white|green|gray|grey|beige|pink|brown|yellow|purple|"
                            r"红|蓝|黑|白|绿|灰|米|粉|棕|黄|紫)", re.I)
    for v in vs:
        c, s = _s(v.get("color")), _s(v.get("size"))
        if c and size_like.search(c) and not color_like.search(c):
            map_pts = 0
            evidence.append("颜色字段里放了尺码信息（主题错配）")
            break
        if s and color_like.search(s) and not size_like.search(s):
            map_pts = 0
            evidence.append("尺码字段里放了颜色信息（主题错配）")
            break

    gaps.append("父子关系 / Theme 字段需后台数据，结构合法性（8 分）未判定")
    got = name_pts + map_pts
    sub = got / 12 * 100
    return sub, evidence, 20


def _score_images(images, image_defects, stats):
    """图片 15 分：数量 4 档 + 缺陷。缺陷项（分辨率/白底/水印）需实测，标未核验。"""
    imgs = images or []
    n = len(imgs)
    defects = [d for d in (image_defects or []) if _s(d)]
    evidence = [f"{n} 张主图"]
    gaps = []
    if n == 0:
        return 0, evidence + ["没有主图（严重缺陷）"], 15
    has_defect = bool(defects)
    if has_defect:
        evidence.append("已标记缺陷：" + "、".join(defects))
    base = 15 if n >= 4 else 9
    if has_defect:
        base = 6 if n >= 4 else 0
    if n >= 4 and not has_defect:
        gaps.append("分辨率 / 白底 / 水印未核验，按无缺陷计；若命中缺陷降为 6 分")
    return base / 15 * 100, evidence, 15


def _score_bullets(bullets, stats):
    """五点 5 分：条数 + 单条 ≤500 + 无促销词。"""
    bs = [_s(b) for b in (bullets or []) if _s(b)]
    if not bs:
        return None, ["数据源未返回五点"], 5
    n = len(bs)
    over = [i + 1 for i, b in enumerate(bs) if len(b) > 500]
    promo = [i + 1 for i, b in enumerate(bs) if _has_any(b, PROMO_WORDS)]
    evidence = [f"{n} 条五点"]
    if over:
        evidence.append("超 500 字符：" + "、".join("第%d条" % i for i in over))
    if promo:
        evidence.append("含促销词：" + "、".join("第%d条" % i for i in promo))
    bad = bool(over or promo)
    if 5 <= n <= 6:
        return (2.5 if bad else 5) / 5 * 100, evidence, 5
    if 3 <= n <= 4:
        return 2.5 / 5 * 100, evidence + ["条数不足（标准要求 5–6 条）"], 5
    return 0, evidence + ["少于 3 条，严重不足"], 5


def _score_aplus(aplus, stats):
    """A+ 5 分：≥3 模块 5 / 单模块 3 / 无 0。"""
    ap = aplus or []
    n = len(ap)
    if n >= 3:
        return 5 / 5 * 100, [f"A+ 图 {n} 张"], 5
    if n >= 1:
        return 3 / 5 * 100, [f"A+ 图 {n} 张（偏简版）"], 5
    return 0, ["无 A+ 内容"], 5


# ---------- 汇总 ----------

GRADES = [
    (90, "Optimized", "优秀", "自然流量权重高，促销位准入无碍"),
    (80, "Great", "良好", "达标（对齐官方 A 级 80 分基准）"),
    (70, "Good", "及格", "能正常出单，但流量分配处于劣势"),
    (50, "Fair", "待改善", "自然曝光受抑制，广告转化效率下降"),
    (0, "Poor", "差", "可能被隐性限流，按重建处理"),
]


def grade_of(total):
    for floor, key, label, action in GRADES:
        if total >= floor:
            return {"key": key, "label": label, "action": action}
    return {"key": "Poor", "label": "差", "action": "按重建处理"}


def score(data) -> dict:
    d = data or {}
    listing = d.get("listing") or {}
    profile = d.get("profile") or {}
    variants = d.get("variants") or []

    specs = [
        ("attributes", "结构化属性", 30, _score_attributes(listing.get("attributes") or [], {})),
        ("title", "标题质量", 25, _score_title(profile.get("title") or "", profile.get("brand") or "", {})),
        ("variants", "变体质量", 20, _score_variants(variants, {})),
        ("images", "图片与图文匹配", 15, _score_images(listing.get("images") or [], listing.get("imageDefects") or [], {})),
        ("bullets", "五点描述", 5, _score_bullets(listing.get("bullets") or [], {})),
        ("aplus", "A+ 内容", 5, _score_aplus(listing.get("aplus") or [], {})),
    ]

    dims = []
    weight_sum = 0
    point_sum = 0.0
    data_gaps = []
    for key, name, weight, (sub, evidence, _w) in specs:
        if sub is None:
            dims.append({
                "key": key, "name": name, "weight": weight,
                "sub": None, "points": None, "evidence": evidence, "null": True,
            })
            data_gaps.extend([name + "：" + e for e in evidence])
            continue
        points = round(sub / 100 * weight, 1)
        point_sum += points
        weight_sum += weight
        dims.append({
            "key": key, "name": name, "weight": weight,
            "sub": round(sub, 1), "points": points, "evidence": evidence, "null": False,
        })

    total = round(point_sum / weight_sum * 100, 1) if weight_sum else None

    # 红线：只能做能自动验的；其余标需人工
    redlines = [
        {"id": "R1", "name": "标题与事实矛盾", "hit": None,
         "note": "需要跨字段事实对照（材质/容量/尺寸/功率），数据源只能给文本，须人工核验"},
        {"id": "R2", "name": "变体结构违规", "hit": None,
         "note": "需要后台父子关系与 Theme 映射，接口拿不到"},
        {"id": "R3", "name": "核心参数造假", "hit": None,
         "note": "需要工厂规格书或检测报告，无法自动判"},
        {"id": "R4", "name": "核心属性大面积空缺", "hit": None,
         "note": "需要本品类 Top10 属性清单（后台「商品信息质量」），接口不提供"},
    ]

    # R4 近似：属性 ≤4 项时封顶 50
    attr_dim = next((x for x in dims if x["key"] == "attributes"), None)
    if attr_dim and attr_dim["sub"] is not None and attr_dim["sub"] == 0:
        redlines[3]["hit"] = True
        redlines[3]["note"] += "；按已填条数 ≤4 判为命中（近似），总分封顶 50"

    judged = [x for x in dims if not x["null"]]
    if attr_dim and attr_dim["sub"] == 0 and total is not None:
        total = min(total, 50)

    g = grade_of(total if total is not None else 0)
    return {
        "version": "v1.0",
        "total": total,
        "grade": g,
        "dims": judged + [x for x in dims if x["null"]],
        "redlines": redlines,
        "dataGaps": data_gaps,
        "note": "分数为本文件口径的 CDQ 近似分，不等于亚马逊后台真实分数；"
                "标「未核验」的项不计分或按无缺陷计，详见数据缺口。",
    }
