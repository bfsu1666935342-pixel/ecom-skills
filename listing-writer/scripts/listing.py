#!/usr/bin/env python3
"""Listing 写作：校验 + Excel 导出。

流程：员工把草稿写成 draft-<spu>.json → 本脚本校验 → 通过才出 Excel。

草稿结构：
{
  "spu": "LS-66D38",
  "product": "办公椅",
  "title": "…",
  "bullets": [
    {"text": "…", "keyword": "big and tall gaming chair", "scene": "居家久坐"},
    …
  ],
  "backend": "…",
  "style_refs": ["k-xxxx"],          // 必须来自知识库（分类 Listing，含风格/语气/句式）
  "audience": [{"id": "a1", "text": "居家办公久坐族"}],
  "scenes": [{"id": "s1", "text": "宠物抢座"}]
}

用法：
  python listing.py build --input draft.json [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent

BANNED = [
    "best seller", "best-selling", "cheapest", "100%", "guaranteed cure",
    "#1 ", "number one", "fda", "medical grade", "cure", "treat ",
]
BAD_OPENERS = ["this chair", "our product", "this product", "the chair is"]
SCENE_HINTS = [
    "i ", "my ", "we ", "after ", "before ", "when ", "weekend", "morning",
    "evening", "night", "office", "home", "dorm", "desk", "kids", "child",
    "dog", "cat", "hours", "month", "week", "summer", "winter",
]
STYLE_HINTS = ["风格", "语气", "句式", "人称", "句长", "语气词", "口吻"]


def data_dir() -> Path:
    for cand in [
        os.environ.get("ECOM_DATA", ""),
        str(SKILL.parent.parent / "ecom-workbench" / "data"),
        str(Path.cwd() / "data"),
    ]:
        if cand and (Path(cand) / "knowledge.json").exists():
            return Path(cand)
    return SKILL.parent.parent / "ecom-workbench" / "data"


def load_knowledge() -> dict:
    p = data_dir() / "knowledge.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        return {it["id"]: it for it in doc.get("items", []) if not it.get("deleted")}
    except Exception:
        return {}


def words(text: str) -> list:
    return re.findall(r"[a-z']+", str(text or "").lower())


def check(draft: dict, kb: dict) -> list:
    """返回违规项列表，空列表=通过"""
    bad = []
    title = str(draft.get("title") or "").strip()
    bullets = [b for b in (draft.get("bullets") or []) if isinstance(b, dict)]
    backend = str(draft.get("backend") or "").strip()

    # 标题
    if not title:
        bad.append("标题为空")
    else:
        if len(title) > 200:
            bad.append(f"标题 {len(title)} 字符，超过 200")
        head = title[:80].lower()
        kws = []
        for b in bullets:
            for part in re.split(r"[/、,，;；|]", str(b.get("keyword") or "")):
                if part.strip():
                    kws.append(part.strip().lower())
        if kws and not any(k in head for k in kws):
            bad.append("标题前 80 字符没有出现任何埋入词")

    # 五点
    if len(bullets) < 5:
        bad.append(f"五点只有 {len(bullets)} 条，至少 5 条")
    confirmed_scenes = {str(s.get("text") or "") for s in (draft.get("scenes") or [])}
    for i, b in enumerate(bullets, 1):
        text = str(b.get("text") or "").strip()
        if not text:
            bad.append(f"五点第 {i} 条为空")
            continue
        if len(text) > 500:
            bad.append(f"五点第 {i} 条 {len(text)} 字符，超过 500")
        if text.lower().startswith(tuple(BAD_OPENERS)):
            bad.append(f"五点第 {i} 条以第三人称套话开头")
        kw = str(b.get("keyword") or "").strip()
        if kw:
            # 支持 "flip armrests / big and tall office chair" 这种多个备选
            options = [x.strip().lower() for x in re.split(r"[/、,，;；|]", kw) if x.strip()]
            if options:
                # Amazon 按词索引，不按整句短语：备选词里的每个词都出现就算命中
                low = text.lower()
                def hit(opt):
                    ws = [w for w in re.split(r"[^a-z0-9']+", opt) if w]
                    return bool(ws) and all(w in low for w in ws)
                if not any(hit(o) for o in options):
                    bad.append(
                        f"五点第 {i} 条正文缺词「{kw}」→ 把下面任意一个的词写进这一条正文：" + " / ".join(options)
                    )
        hits = sum(1 for h in SCENE_HINTS if h in text.lower())
        if hits < 1:
            bad.append(f"提示：五点第 {i} 条读不出具体场景（人/时间/动作）")
        scene = str(b.get("scene") or "")
        if confirmed_scenes and scene:
            def norm(x):
                return re.sub(r"[\s与和、/·]", "", str(x))
            ns = norm(scene)
            ok_scene = any(ns and (ns in norm(c) or norm(c) in ns) for c in confirmed_scenes)
            if not ok_scene:
                bad.append(f"提示：五点第 {i} 条的场景「{scene}」不在确认清单里")

    # 后台词
    if backend:
        # 超过 250 字节不算错误：自动按词边界截断，并提示截了多少
        raw = backend.encode("utf-8")
        if len(raw) > 250:
            cut = backend
            while len(cut.encode("utf-8")) > 250 and " " in cut:
                cut = cut.rsplit(" ", 1)[0]
            draft["backend"] = cut
            bad.append(
                f"提示：后台词 {len(raw)} 字节超过 250，已自动截断到 "
                f"{len(cut.encode('utf-8'))} 字节（末尾词被去掉）"
            )
        # 重复词只是浪费字节，Amazon 不禁，降为提示
        ws = words(draft.get("backend") or backend)
        dup = {w for w in ws if ws.count(w) > 1}
        if dup:
            bad.append("提示：后台词有重复（浪费字节，建议去掉）：" + "、".join(sorted(dup)[:5]))

    # 禁词 / 竞品
    whole = (title + " " + " ".join(str(b.get("text") or "") for b in bullets)).lower()
    for w in BANNED:
        if w in whole:
            bad.append(f"出现禁词「{w.strip()}」")
    for brand in draft.get("competitor_brands") or []:
        if brand and str(brand).lower() in whole:
            bad.append(f"出现竞品品牌「{brand}」")

    # 关键词密度
    tw = words(whole)
    if tw:
        kws = [str(b.get("keyword") or "").lower() for b in bullets if b.get("keyword")]
        hit = sum(1 for k in kws for _ in re.finditer(re.escape(k), whole))
        if hit / max(1, len(tw)) > 0.05:
            bad.append(f"关键词密度 {hit/len(tw)*100:.1f}%，超过 5%（像堆砌）")

    # 知识库引用（风格必须来自库）
    refs = draft.get("style_refs") or []
    if not refs:
        bad.append("缺 style_refs：先 search_knowledge 取风格条目再写")
    else:
        for rid in refs:
            item = kb.get(str(rid))
            if not item:
                bad.append(f"style_refs 里的「{rid}」在知识库中不存在")
                continue
            if "Listing" not in str(item.get("category") or ""):
                bad.append(f"「{rid}」不是 Listing 分类，不能当写作风格")
            # 只校验“存在 + 分类正确”，不再猜它像不像风格条目（误报太多）

    return bad


def export(draft: dict, out: Path, violations: list) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "Listing"
    head_fill = PatternFill("solid", fgColor="1F2937")
    thin = Side(style="thin", color="D9DDE3")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    headers = ["#", "模块", "英文内容（直接复制）", "字符数", "埋入词", "场景", "备注"]
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center")
        cell.border = border
    ws.row_dimensions[1].height = 24

    rows = [["1", "Title", draft.get("title", ""), len(str(draft.get("title", ""))), "", "", ""]]
    for i, b in enumerate(draft.get("bullets") or [], 1):
        text = str(b.get("text") or "")
        rows.append([str(i + 1), f"Bullet {i}", text, len(text), str(b.get("keyword") or ""), str(b.get("scene") or ""), ""])
    if draft.get("backend"):
        rows.append([str(len(rows) + 1), "Search Terms", draft["backend"], len(draft["backend"]), "", "", "不含已埋词，≤250 字节"])

    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.border = border
            cell.alignment = Alignment(vertical="top", horizontal="center" if c in (1, 4, 6) else "left", wrap_text=c == 3)
            if r % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F7F8FA")
        ws.row_dimensions[r].height = max(28, min(96, 15 * (len(str(row[2])) // 95 + 1)))

    for col, w in {'A': 5, 'B': 12, 'C': 100, 'D': 9, 'E': 26, 'F': 16, 'G': 28}.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:G{len(rows) + 1}"
    ws.sheet_properties.tabColor = "1F2937"

    if violations:
        bad = wb.create_sheet("未通过项")
        bad["A1"] = "以下问题未通过校验"
        bad["A1"].font = Font(bold=True)
        for i, v in enumerate(violations, 3):
            bad.cell(row=i, column=1, value=str(i - 2))
            bad.cell(row=i, column=2, value=v)
        bad.column_dimensions["B"].width = 80

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)


def draft_candidates(explicit: str = "") -> list:
    """优先用平台注入的 ECOM_WORKSPACE；没有才逐层找（老版本兜底）。"""
    out = []
    ws = os.environ.get("ECOM_WORKSPACE", "")
    if ws:
        out.append(Path(ws) / "draft-listing.json")
    if explicit:
        out.append(Path(explicit))
    out.append(Path.cwd() / "draft-listing.json")
    here = SKILL
    for _ in range(5):
        out.append(here / "draft-listing.json")
        out.append(here / "workspace" / "draft-listing.json")
        try:
            out.extend(sorted(here.glob("*/workspace/draft-listing.json")))
            out.extend(sorted(here.glob("*/draft-listing.json")))
        except OSError:
            pass
        here = here.parent
        if here == here.parent:
            break
    return out


def find_draft(explicit: str = "") -> Path | None:
    # 显式给了 --input：按「原样 → 工作区 → 当前目录」解析这个路径。
    # 解析不到就报错，不要悄悄退回默认草稿（那样可能用了错的文件）。
    if explicit:
        ws = os.environ.get("ECOM_WORKSPACE", "")
        tries = [Path(explicit)]
        if ws:
            tries.append(Path(ws) / explicit)
        tries.append(Path.cwd() / explicit)
        for p in tries:
            try:
                if p.exists():
                    return p
            except OSError:
                continue
        return None
    for c in draft_candidates(""):
        try:
            if c.exists():
                return c
        except OSError:
            continue
    return None


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("cmd", nargs="?", default="build")
    parser.add_argument("--input", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--force", action="store_true")
    args, _ = parser.parse_known_args()

    src = find_draft(args.input)
    if src is None:
        print('找不到草稿。找过这些位置：')
        for c in draft_candidates(args.input):
            print('  ' + str(c))
        return 2

    draft = json.loads(src.read_text(encoding="utf-8"))
    kb = load_knowledge()
    violations = check(draft, kb)
    blocking = [v for v in violations if not v.startswith("提示：")]
    hints = [v for v in violations if v.startswith("提示：")]

    spu = draft.get("spu") or "listing"
    out = Path(args.out) if args.out else src.parent / f"listing-{spu}.xlsx"

    force = bool(args.force) or bool(draft.get("_force"))
    if blocking and not force:
        print(f"未通过校验：{len(blocking)} 项必须改，{len(hints)} 项建议改（没生成正式文件）：")
        for v in blocking:
            print("  ✗ " + v)
        for v in hints:
            print("  · " + v.replace("提示：", ""))
        print("")
        print(f"✗ 必须改 {len(blocking)} 项（上面带 ✗ 的）；建议改 {len(hints)} 项。")
        print('改完重跑；或把 "_force": true 写进草稿直接导出（备注会标未通过项）。')
        return 1
    for v in hints:
        print("  · 提示：" + v.replace("提示：", ""))

    # 只有“阻断项”才进未通过页；提示项不算未通过
    export(draft, out, blocking)
    if blocking:
        print(f"已生成（带 {len(blocking)} 项未通过）：{out}")
    else:
        print(f"已生成：{out}")
    print(f"标题 {len(str(draft.get('title') or ''))} 字符，五点 {len(draft.get('bullets') or [])} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
