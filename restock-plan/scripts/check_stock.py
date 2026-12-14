#!/usr/bin/env python3
"""备货核对：拿备货表 + 领星实际销量，核对每个 SKU / 每个 SPU 的计划 vs 实际。

口径：
- 备货表「销量预测-AMZ」：第 1 行周区间日期，第 2 行 ISO 周标签，A 列 SKU
- 领星 amazon_sales_stat_product_list：groupType=sku、searchField=local_sku，
  返回每行的 trend_data.main（按天的销量），按 ISO 周汇总
- 精确匹配 local_sku（领星会带出 -FBA / -CA 这类近似项，必须过滤）

输出：
- reports/备货核对-<截至周>.html   按 SPU 分块的表：计划 / 实际 / 差异 / 差异率，块尾给合计与日均
- reports/备货核对-<截至周>.json   同样的数据，便于二次处理
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    from openpyxl import load_workbook
except ImportError:
    print("缺少 openpyxl")
    raise SystemExit(2)

from mcp import MCPClient  # noqa: E402


# ---------------- 基础 ----------------

def ecom_data() -> Path:
    p = os.environ.get("ECOM_DATA", "")
    return Path(p) if p else HERE.parent / ".data"


def ecom_workspace() -> Path:
    p = os.environ.get("ECOM_WORKSPACE", "")
    return Path(p) if p else HERE.parent / "workspace"


def lingxing_client() -> MCPClient:
    cfg_path = ecom_data() / "mcp.json"
    if not cfg_path.exists():
        raise SystemExit("找不到 mcp.json：请先在「数据源」里配好领星")
    doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    servers = doc.get("servers") or doc.get("list") or doc
    srv = None
    for s in servers if isinstance(servers, list) else []:
        if (s.get("preset") or "") == "lingxing":
            srv = s
            break
    if not srv:
        raise SystemExit("mcp.json 里没有领星")
    url = str(srv.get("url") or "")
    token = str(srv.get("token") or "")
    # 领星要的是请求头 x-mcp-key，不是 query 参数
    return MCPClient(url, token, auth="header", key_param="X-Mcp-Key", label="领星")


def iso_week_range(year: int, week: int):
    """ISO 周 → (周一, 周日)"""
    monday = dt.date.fromisocalendar(year, week, 1)
    return monday, monday + dt.timedelta(days=6)


def parse_week_label(text: str):
    m = re.match(r"\s*(\d{4})-W(\d{1,2})", str(text or ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


# ---------------- 读备货表 ----------------

def read_plan(path: Path, sheet: str):
    wb = load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet in wb.sheetnames else wb[wb.sheetnames[0]]
    # 找周标签行：第一列是 SKU、且有 2026-Wxx
    header_row = None
    for r in range(1, min(6, ws.max_row) + 1):
        if str(ws.cell(row=r, column=1).value or "").strip().upper() == "SKU":
            header_row = r
            break
    if header_row is None:
        raise SystemExit("找不到表头（第 1 列应为 SKU）")

    weeks = []  # [(col_idx, (year, week))]
    for c in range(2, ws.max_column + 1):
        parsed = parse_week_label(ws.cell(row=header_row, column=c).value)
        if parsed:
            weeks.append((c, parsed))

    rows = []
    for r in range(header_row + 1, ws.max_row + 1):
        sku = str(ws.cell(row=r, column=1).value or "").strip()
        if not sku:
            rows.append(None)  # 块分隔
            continue
        if not re.match(r"^[A-Z]{2}-", sku, re.I):
            rows.append(None)
            continue
        planned = {}
        for c, (y, w) in weeks:
            v = ws.cell(row=r, column=c).value
            planned[f"{y}-W{w:02d}"] = v
        rows.append({"row": r, "sku": sku, "planned": planned})
    return ws.title, weeks, rows


# ---------------- 领星取数 ----------------

def candidates(sku: str):
    """备货表 SKU 与领星 local_sku 的写法可能不同，给出候选写法。

    实测：LS-66D3801（备货表）= LS-66D38-01（领星）。
    """
    out = [sku]
    m = re.match(r"^(LS-\d{2}[A-Z]\d{2})(\d{2})$", sku)
    if m:
        out.append(m.group(1) + "-" + m.group(2))
    m2 = re.match(r"^(LS-\d{2}[A-Z]\d{2})-(\d{2})$", sku)
    if m2:
        out.append(m2.group(1) + m2.group(2))
    return out


def fetch_batch(client: MCPClient, candidates, start: dt.date, end: dt.date):
    """一次批量查所有候选写法，返回 {local_sku: {date: qty}}。

    领星搜索接口对单条/分组搜索不稳定（实测 8~18/29 波动），
    但一次传全部候选、pageSize=200 时结果稳定（实测 23/29 全命中）。
    """
    out = {}
    if not candidates:
        return out
    params = {
        "queryType": "volume", "groupType": "sku", "filterDateType": "day",
        "startDate": start.isoformat(), "endDate": end.isoformat(),
        "searchField": "local_sku", "searchValues": candidates,
        "page": 1, "pageSize": 200,
    }
    payload = client.call("action", {"toolId": "amazon_sales_stat_product_list", "params": params})
    data = (payload or {}).get("data") or {}
    inner = data.get("data") if isinstance(data.get("data"), dict) else data
    rows = (inner or {}).get("list") or []
    for row in rows:
        locals_ = row.get("local_sku") or []
        if isinstance(locals_, str):
            locals_ = [locals_]
        main = ((row.get("trend_data") or {}).get("main")) or {}
        if not locals_ or not main:
            continue
        for lk in locals_:
            if lk not in candidates:
                continue
            bucket = out.setdefault(lk, {})
            for day, cell in main.items():
                try:
                    qty = float((cell or {}).get("value") or 0)
                except (TypeError, ValueError):
                    qty = 0.0
                bucket[day] = bucket.get(day, 0.0) + qty
    return out


def match_plan(skus, all_rows):
    """把备货表 SKU 匹配到领星 local_sku（含别名候选）。"""
    actuals = {}
    matched_via = {}
    missing = []
    for sku in skus:
        cands = candidates(sku)
        hit = next((c for c in cands if c in all_rows), None)
        if hit:
            actuals[sku] = all_rows[hit]
            matched_via[sku] = hit
        else:
            missing.append(sku)
    return actuals, missing, matched_via


# ---------------- 汇总 ----------------

def week_sum(days: dict, monday: dt.date, sunday: dt.date) -> float:
    total = 0.0
    d = monday
    while d <= sunday:
        total += days.get(d.isoformat(), 0.0)
        d += dt.timedelta(days=1)
    return total


def build(rows, actuals, weeks, targets):
    """按块汇总。块 = 连续的 SKU 行。"""
    blocks = []
    cur = []
    for item in rows:
        if item is None:
            if cur:
                blocks.append(cur)
                cur = []
            continue
        cur.append(item)
    if cur:
        blocks.append(cur)

    result = []
    for block in blocks:
        spu = block[0]["sku"].split("-")[0] + "-" + block[0]["sku"].split("-")[1]
        out_rows = []
        for item in block:
            days = actuals.get(item["sku"], {})
            cells = {}
            for wk in targets:
                y, w = weeks[wk]
                mon, sun = iso_week_range(y, w)
                plan = item["planned"].get(wk)
                act = week_sum(days, mon, sun)
                cells[wk] = {
                    "plan": plan,
                    "actual": act,
                    "diff": (act - float(plan)) if isinstance(plan, (int, float)) else None,
                }
            out_rows.append({"sku": item["sku"], "cells": cells, "found": item["sku"] in actuals})
        total = {}
        for wk in targets:
            plan_sum = sum(float(r["cells"][wk]["plan"]) for r in out_rows if isinstance(r["cells"][wk]["plan"], (int, float)))
            act_sum = sum(r["cells"][wk]["actual"] for r in out_rows)
            total[wk] = {"plan": plan_sum, "actual": act_sum, "diff": act_sum - plan_sum}
        matched = sum(1 for r in out_rows if r["found"])
        result.append({"spu": spu, "rows": out_rows, "total": total, "matched": matched, "count": len(out_rows)})
    return result


# ---------------- 输出 ----------------

def fmt(v, digits=0):
    if v is None:
        return "—"
    if digits:
        return f"{v:,.{digits}f}"
    return f"{v:,.0f}"


def pct(diff, plan):
    if diff is None or not plan:
        return "—"
    return f"{diff / plan * 100:+.0f}%"


def render_html(title, targets, blocks, missing):
    cols = len(targets)
    head = "".join(f'<th colspan="3" style="border:1px solid #d9d9de;background:#f5f5f7;padding:6px">{t}</th>' for t in targets)
    sub = "".join('<th style="border:1px solid #d9d9de;background:#fafafb;padding:4px">计划</th>'
                  '<th style="border:1px solid #d9d9de;background:#fafafb;padding:4px">实际</th>'
                  '<th style="border:1px solid #d9d9de;background:#fafafb;padding:4px">差异</th>' for _ in targets)

    body = []
    for b in blocks:
        body.append(f'<tr><td colspan="{1 + cols * 3}" style="border:1px solid #d9d9de;background:#eef2f7;'
                    f'padding:6px 8px;font-weight:600;font-size:13px">{b["spu"]}</td></tr>')
        for r in b["rows"]:
            tds = [f'<td style="border:1px solid #d9d9de;padding:5px 8px">{r["sku"]}'
                   + ('' if r["found"] else ' <span style="color:#c0392b;font-size:11px">未匹配</span>') + '</td>']
            for wk in targets:
                c = r["cells"][wk]
                color = "#1d1d1f"
                if c["diff"] is not None:
                    color = "#c0392b" if c["diff"] < 0 else "#1a7f45"
                tds.append(f'<td style="border:1px solid #d9d9de;padding:5px 8px;text-align:right">{fmt(c["plan"])}</td>')
                tds.append(f'<td style="border:1px solid #d9d9de;padding:5px 8px;text-align:right">{fmt(c["actual"])}</td>')
                tds.append(f'<td style="border:1px solid #d9d9de;padding:5px 8px;text-align:right;color:{color}">'
                           f'{fmt(c["diff"])}（{pct(c["diff"], c["plan"])}）</td>')
            body.append("<tr>" + "".join(tds) + "</tr>")
        tds = ['<td style="border:1px solid #d9d9de;padding:6px 8px;background:#f7f7f9;font-weight:600">合计 / 日均<br>'
                   f'<span style="font-weight:400;color:'
                   + ('#1a7f45' if b["matched"] == b["count"] else '#c0392b')
                   + ';font-size:11px">覆盖 ' + str(b["matched"]) + '/' + str(b["count"]) + ' SKU</span></td>']
        for wk in targets:
            t = b["total"][wk]
            tds.append(f'<td style="border:1px solid #d9d9de;padding:6px 8px;background:#f7f7f9;text-align:right">{fmt(t["plan"])}</td>')
            tds.append(f'<td style="border:1px solid #d9d9de;padding:6px 8px;background:#f7f7f9;text-align:right">'
                       f'{fmt(t["actual"])} <span style="color:#8b9099;font-size:11px">/ 日均 {fmt(t["actual"] / 7, 1)}</span></td>')
            tds.append(f'<td style="border:1px solid #d9d9de;padding:6px 8px;background:#f7f7f9;text-align:right">'
                       f'{fmt(t["diff"])}（{pct(t["diff"], t["plan"])}）</td>')
        body.append("<tr>" + "".join(tds) + "</tr>")

    miss = ""
    if missing:
        miss = ('<p style="font-size:12px;color:#c0392b;margin-top:14px">'
                f'未在领星匹配到 {len(missing)} 个 SKU（未计入合计）：{ "、".join(missing) }</p>')

    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{title}</title></head>
<body style="margin:0;background:#f5f5f7;font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif">
<div style="max-width:1100px;margin:0 auto;padding:24px 20px;background:#fff">
<h1 style="font-size:20px;margin:0 0 6px">{title}</h1>
<p style="font-size:12px;color:#5b5f66;margin:0 0 14px">口径：备货表计划量 vs 领星实际销量（SKU 维度，按 ISO 周汇总）；差异 = 实际 − 计划。</p>
<table style="border-collapse:collapse;width:100%;font-size:12px">
<thead><tr><th rowspan="2" style="border:1px solid #d9d9de;background:#f5f5f7;padding:6px">SKU</th>{head}</tr>
<tr>{sub}</tr></thead>
<tbody>{''.join(body)}</tbody></table>
{miss}
<p style="font-size:11px;color:#a0a4ab;margin-top:18px">数据源：领星销量统计（amazon_sales_stat_product_list，local_sku 精确匹配）。</p>
</div></body></html>"""


def write_xlsx(path, targets, blocks):
    """导出 Excel：一行一个 SKU，每个周四列（计划/实际/差异/差异率）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "备货核对"

    head = ["SPU", "SKU", "匹配"]
    for t in targets:
        head += [f"{t} 计划", f"{t} 实际", f"{t} 差异", f"{t} 差异率"]
    ws.append(head)
    for c in range(1, len(head) + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="F2F2F4")
        cell.alignment = Alignment(horizontal="center")

    gray = PatternFill("solid", fgColor="F7F7F9")
    red = Font(color="C0392B")
    green = Font(color="1A7F45")

    for blk in blocks:
        for r in blk["rows"]:
            row = [blk["spu"], r["sku"], "是" if r["found"] else "未匹配"]
            for wk in targets:
                c = r["cells"][wk]
                plan = c["plan"] if isinstance(c["plan"], (int, float)) else None
                act = c["actual"]
                diff = c["diff"]
                rate = (diff / plan) if (diff is not None and plan) else None
                row += [plan, round(act, 2), (round(diff, 2) if diff is not None else None),
                        (round(rate, 4) if rate is not None else None)]
            ws.append(row)
            if not r["found"]:
                for cc in range(1, len(head) + 1):
                    ws.cell(row=ws.max_row, column=cc).font = red
            else:
                for wi, wk in enumerate(targets):
                    diff = r["cells"][wk]["diff"]
                    if diff is not None:
                        cell = ws.cell(row=ws.max_row, column=4 + wi * 4)
                        cell.font = green if diff >= 0 else red
        # 块合计
        row = [blk["spu"], f"合计（覆盖 {blk['matched']}/{blk['count']}）", ""]
        for wk in targets:
            tt = blk["total"][wk]
            rate = (tt["diff"] / tt["plan"]) if tt["plan"] else None
            row += [tt["plan"], round(tt["actual"], 2), round(tt["diff"], 2),
                    (round(rate, 4) if rate is not None else None)]
        ws.append(row)
        for cc in range(1, len(head) + 1):
            cell = ws.cell(row=ws.max_row, column=cc)
            cell.font = Font(bold=True)
            cell.fill = gray

    for wi, t in enumerate(targets):
        for j in range(4):
            col = 4 + wi * 4 + j
            ws.cell(row=1, column=col).alignment = Alignment(horizontal="center")
    for c in range(1, len(head) + 1):
        ws.column_dimensions[get_column_letter(c)].width = 14 if c <= 3 else 12
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, float) and abs(cell.value) < 2:
                cell.number_format = "0.0%"
    ws.freeze_panes = "C2"

    # 第二个 sheet：未匹配清单
    if any(not r["found"] for blk in blocks for r in blk["rows"]):
        ws2 = wb.create_sheet("未匹配 SKU")
        ws2.append(["SPU", "SKU", "说明"])
        for c in range(1, 4):
            ws2.cell(row=1, column=c).font = Font(bold=True)
        for blk in blocks:
            for r in blk["rows"]:
                if not r["found"]:
                    ws2.append([blk["spu"], r["sku"], "领星这两个周没有该 local_sku 的销量记录"])
        ws2.column_dimensions["A"].width = 14
        ws2.column_dimensions["B"].width = 20
        ws2.column_dimensions["C"].width = 46

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("file", help="备货表 xlsx（工作区路径）")
    ap.add_argument("--sheet", default="销量预测-AMZ")
    ap.add_argument("--weeks", default="", help="要核对的周，如 2026-W49,2026-W50；默认取表里最近两个已结束的周")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv[1:])

    src = Path(args.file)
    if not src.exists():
        alt = ecom_workspace() / args.file
        if alt.exists():
            src = alt
        else:
            print("文件不存在：" + str(src))
            return 2

    sheet, weeks, rows = read_plan(src, args.sheet)
    if not weeks:
        print("表头里没有 2026-Wxx 这样的周标签")
        return 2

    all_weeks = [f"{y}-W{w:02d}" for _, (y, w) in weeks]
    if args.weeks:
        targets = [w.strip() for w in args.weeks.split(",") if w.strip()]
    else:
        today = dt.date.today()
        ended = []
        for _, (y, w) in weeks:
            mon, sun = iso_week_range(y, w)
            if sun < today:
                ended.append(f"{y}-W{w:02d}")
        targets = ended[-2:]
    if not targets:
        print("没有已结束的周可核对")
        return 2
    unknown = [t for t in targets if t not in all_weeks]
    if unknown:
        print("表里没有这些周：" + "、".join(unknown) + "；可选：" + "、".join(all_weeks))
        return 2

    week_map = {f"{y}-W{w:02d}": (y, w) for _, (y, w) in weeks}
    skus = [r["sku"] for r in rows if r]
    if not skus:
        print("没读到 SKU 行")
        return 2

    starts = [iso_week_range(*week_map[t])[0] for t in targets]
    ends = [iso_week_range(*week_map[t])[1] for t in targets]
    start, end = min(starts), max(ends)

    print(f"核对区间：{start} → {end} | 周：{'、'.join(targets)} | SKU {len(skus)} 个")
    client = lingxing_client()
    client.ensure()
    all_cands = []
    for s in skus:
        all_cands.extend(candidates(s))
    all_cands = list(dict.fromkeys(all_cands))
    all_rows = fetch_batch(client, all_cands, start, end)
    print(f"领星返回 {len(all_rows)} 个 local_sku 的日销量")
    actuals, missing, matched_via = match_plan(skus, all_rows)
    print(f"领星匹配 {len(actuals)}/{len(skus)} 个 SKU；未匹配 {len(missing)} 个")
    renamed = {k: v for k, v in matched_via.items() if k != v}
    if renamed:
        print("写法不同但已匹配：" + "、".join(f"{k}→{v}" for k, v in list(renamed.items())[:8]))

    blocks = build(rows, actuals, week_map, targets)

    # 输出到技能目录 out/：工作台会把这里的文件复制到「技能产出」，
    # 并在对话里发文件卡片（写到 workspace/reports 不会被收集）
    out_dir = HERE.parent / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = targets[-1].replace("-", "")
    html_path = Path(args.out) if args.out else out_dir / f"备货核对-{tag}.html"
    if not html_path.is_absolute():
        html_path = out_dir / html_path
    html_path.parent.mkdir(parents=True, exist_ok=True)
    title = "备货核对 · " + "、".join(targets)
    html_path.write_text(render_html(title, targets, blocks, missing), encoding="utf-8")

    json_path = html_path.with_suffix(".json")
    json_path.write_text(json.dumps({
        "weeks": targets, "range": [start.isoformat(), end.isoformat()],
        "blocks": blocks, "missing": missing,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    xlsx_path = html_path.with_suffix(".xlsx")
    write_xlsx(xlsx_path, targets, blocks)

    print("报告：" + str(html_path))
    print("数据：" + str(json_path))
    print("表格：" + str(xlsx_path))

    # 控制台也给一眼结论
    for b in blocks:
        parts = []
        for wk in targets:
            t = b["total"][wk]
            parts.append(f'{wk} 计划 {fmt(t["plan"])} / 实际 {fmt(t["actual"])}（{fmt(t["diff"])}）')
        print(f'  {b["spu"]}: ' + "；".join(parts))
    if missing:
        print("未匹配：" + "、".join(missing))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
