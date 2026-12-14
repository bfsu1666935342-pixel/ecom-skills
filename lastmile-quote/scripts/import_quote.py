#!/usr/bin/env python3
"""导入物流商报价表（xlsx）→ 费率卡 JSON。

只解析「结构化网格」的部分：计费重 × Zone 的运费表 + 折扣表 + 附加费块。
解析不到的一律报「未识别」，不猜数值。

用法：
    python import_quote.py <xlsx> --provider 无忧达 --channel "FedEx Ground" [--sheet "FedEx Ground"]

输出：<ECOM_DATA>/rates/<slug>.json，并把旧版备份到 rates/history/
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

try:
    from openpyxl import load_workbook
except ImportError:
    print("缺少 openpyxl：请在工作台 runtime 里安装，或改用已导出的 JSON")
    raise SystemExit(2)


def ecom_data_dir() -> Path:
    p = os.environ.get("ECOM_DATA", "")
    if p:
        return Path(p)
    return Path(__file__).resolve().parent.parent / ".data"


def slugify(text: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", str(text)).strip("-").lower()
    return s or "rate"


def num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("$", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def is_money_cell(v) -> bool:
    return num(v) is not None and not isinstance(v, str) or (isinstance(v, str) and re.fullmatch(r"[\d.,$]+", v.strip()) is not None)


def zone_groups(ws, header_row: int):
    """把表头里的 Zone 列按「连续」切组：第一组是基础价，第二组通常是折扣价。"""
    header = [ws.cell(row=header_row, column=c).value for c in range(1, ws.max_column + 1)]
    cols = []
    for idx, val in enumerate(header, start=1):
        if val is None:
            continue
        text = re.sub(r"\s+", " ", str(val)).strip()
        if re.match(r"^zone\s*\d+", text, re.I):
            cols.append((idx, text))
    groups = []
    for col, name in cols:
        if groups and col == groups[-1][-1][0] + 1:
            groups[-1].append((col, name))
        else:
            groups.append([(col, name)])
    return groups


def parse_grid(ws, header_row: int, weight_col: int, zone_cols=None):
    """解析「计费重 + 若干 Zone 列」的价格网格。返回 (weights, zones, matrix)。"""
    if zone_cols is None:
        groups = zone_groups(ws, header_row)
        zone_cols = groups[0] if groups else []
    if not zone_cols:
        return [], [], []

    weights, matrix = [], []
    for r in range(header_row + 1, ws.max_row + 1):
        w = num(ws.cell(row=r, column=weight_col).value)
        if w is None:
            continue
        row_vals = []
        ok = False
        for col, _ in zone_cols:
            v = num(ws.cell(row=r, column=col).value)
            row_vals.append(v)
            if v is not None:
                ok = True
        if not ok:
            continue
        weights.append(int(w) if float(w).is_integer() else w)
        matrix.append(row_vals)
    zones = [name for _, name in zone_cols]
    return weights, zones, matrix


def find_label_row(ws, keywords, start=1, end=None):
    end = end or ws.max_row
    for r in range(start, end + 1):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(row=r, column=c).value
            if v is None:
                continue
            t = str(v)
            if all(k.lower() in t.lower() for k in keywords):
                return r, c
    return None, None


def numbers_right(ws, row: int, start_col: int, limit=8):
    out = []
    for c in range(start_col, min(ws.max_column, start_col + limit) + 1):
        v = num(ws.cell(row=row, column=c).value)
        if v is not None:
            out.append(v)
    return out


def parse_surcharges(ws):
    """附加费块是半结构化的，按标签定位；解析不到的记进 unparsed。"""
    out = {}
    unparsed = []

    r, c = find_label_row(ws, ["Fuel"])
    if r:
        out["fuel"] = {"type": "percent", "value": None, "note": "官网费率每周更新，计算时确认"}
    else:
        unparsed.append("Fuel")

    r, c = find_label_row(ws, ["Residential"])
    if r:
        vals = numbers_right(ws, r, c + 1)
        if vals:
            out["residential"] = vals[0]
    else:
        unparsed.append("Residential")

    def row_numbers(r):
        vals = []
        for c in range(1, ws.max_column + 1):
            v = num(ws.cell(row=r, column=c).value)
            if v is not None:
                vals.append(v)
        return vals

    for key, label in [
        ("ahsDimension", ["AHS-Dimension"]),
        ("ahsWeight", ["AHS-Weight"]),
        ("ahsPackaging", ["AHS-Packaging"]),
        ("osHome", ["OS", "Home"]),
    ]:
        r, c = find_label_row(ws, label)
        if not r:
            unparsed.append(label[-1])
            continue
        vals = row_numbers(r)
        # 同一行里可能混着「触发条件」的数字（如 105 / 48），只取末尾 4 个价格
        prices = [v for v in vals if v < 1000]
        if len(prices) >= 4:
            out[key] = {"values": prices[-4:]}
        elif prices:
            out[key] = {"values": prices}
        else:
            unparsed.append(label[-1])

    # 偏远（DAS）：Contiguous / Extended / Remote / AK，逐行按标签取该行数字
    das = {}
    for r in range(1, ws.max_row + 1):
        texts = []
        for c in range(1, min(ws.max_column, 24) + 1):
            v = ws.cell(row=r, column=c).value
            if isinstance(v, str):
                texts.append(v)
        joined = " ".join(texts).lower()
        if not joined.strip():
            continue
        nums = [v for v in row_numbers(r) if v > 0]
        if not nums:
            continue
        if "extended" in joined:
            das.setdefault("extended", nums[-1])
        elif "remote" in joined:
            das.setdefault("remote", nums[-1])
        elif "contiguous" in joined and "extended" not in joined and "remote" not in joined:
            das.setdefault("contiguous", nums[-1])
        elif re.search(r"(?<![a-z])ak(?![a-z])", joined):
            das.setdefault("ak", nums[-1])
    if das:
        out["das"] = das
    else:
        unparsed.append("DAS")

    return out, unparsed


def parse_rules(ws):
    """把右侧备注里的关键规则抓出来（DIM 系数、取整方式、最低计费重）。"""
    text = []
    for r in range(1, min(ws.max_row, 12) + 1):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(row=r, column=c).value
            if isinstance(v, str) and len(v) > 20:
                text.append(v)
    joined = "\n".join(text)
    dim = None
    m = re.search(r"DIM\s*[：:]\s*(\d+)", joined)
    if m:
        dim = int(m.group(1))
    if dim is None:
        m = re.search(r"体积系数[^\d]{0,6}(\d{3,4})", joined)
        if m:
            dim = int(m.group(1))
    ceil = "向上取整" in joined
    min_weight = None
    m = re.search(r"最低按\s*(\d+)\s*lb", joined, re.I)
    if m:
        min_weight = int(m.group(1))
    return {"dim": dim, "rounding": "ceil" if ceil else "round", "minWeightLb": min_weight, "raw": joined[:2000]}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--provider", default="")
    ap.add_argument("--channel", default="")
    ap.add_argument("--sheet", default="")
    ap.add_argument("--header-row", type=int, default=4)
    args = ap.parse_args(argv[1:])

    src = Path(args.xlsx)
    if not src.exists():
        alt = Path(os.environ.get("ECOM_WORKSPACE", "") or ".") / args.xlsx
        if alt.exists():
            src = alt
        else:
            print(f"文件不存在: {src}")
            return 2

    # 没给供应商/渠道时：如果已经有一张卡，沿用它（这是“更新报价”的常见路径）
    out_dir = ecom_data_dir() / "rates"
    existing = []
    if out_dir.exists():
        existing = [p for p in out_dir.glob("*.json") if p.name != "index.json"]
    if not args.provider:
        if len(existing) == 1:
            try:
                prev = json.loads(existing[0].read_text(encoding="utf-8"))
                args.provider = prev.get("provider") or "未命名物流商"
                if not args.channel:
                    args.channel = prev.get("channel") or "FedEx Ground"
            except Exception:
                args.provider = "未命名物流商"
        else:
            args.provider = "未命名物流商"
    if not args.channel:
        args.channel = "FedEx Ground"

    wb = load_workbook(src, data_only=True)
    sheet = args.sheet or args.channel
    if sheet not in wb.sheetnames:
        print("找不到工作表：" + sheet)
        print("可选：" + " / ".join(wb.sheetnames))
        return 2
    ws = wb[sheet]

    # 表头里的 Zone 列按连续段分组：第 1 组基础价，第 2 组折扣价
    groups = zone_groups(ws, args.header_row)
    if not groups:
        print("没解析到费率网格：表头里找不到 Zone 列")
        return 2
    weights, zones, base = parse_grid(ws, args.header_row, 2, groups[0])
    if not weights:
        print("没解析到费率网格：重量列不是第 2 列，或价格为空")
        return 2

    discount = None
    if len(groups) > 1:
        disc_cols = groups[1]
        disc_weights, disc_matrix = [], []
        for r in range(args.header_row + 1, ws.max_row + 1):
            w = num(ws.cell(row=r, column=2).value)
            if w is None:
                continue
            vals = [num(ws.cell(row=r, column=c).value) for c, _ in disc_cols]
            if all(v is None for v in vals):
                continue
            disc_weights.append(int(w) if float(w).is_integer() else w)
            disc_matrix.append(vals)
        if disc_weights:
            discount = {
                "note": "表内附加折扣价（同表头第二组 Zone 列）",
                "zones": [name for _, name in disc_cols],
                "base": disc_matrix,
            }

    surcharges, unparsed = parse_surcharges(ws)
    rules = parse_rules(ws)

    card = {
        "provider": args.provider,
        "channel": args.channel,
        "source": {"file": src.name, "sheet": sheet, "importedAt": datetime.now().strftime("%Y-%m-%d %H:%M")},
        "currency": "USD",
        "unit": {"length": "inch", "weight": "lb"},
        "weights": weights,
        "zones": zones,
        "base": base,
        "discount": discount,
        "surcharges": surcharges,
        "rules": rules,
        "unparsed": unparsed,
    }

    out_dir = ecom_data_dir() / "rates"
    hist = out_dir / "history"
    out_dir.mkdir(parents=True, exist_ok=True)
    hist.mkdir(parents=True, exist_ok=True)
    name = slugify(args.provider) + "-" + slugify(args.channel)
    target = out_dir / (name + ".json")

    diff_lines = []
    if target.exists():
        try:
            old = json.loads(target.read_text(encoding="utf-8"))
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            (hist / (name + "-" + stamp + ".json")).write_text(
                json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            diff_lines = diff_cards(old, card)
        except Exception as err:  # noqa: BLE001
            print("旧卡读取失败（仍继续写入）：" + str(err))

    target.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")

    idx_path = out_dir / "index.json"
    idx = {}
    if idx_path.exists():
        try:
            idx = json.loads(idx_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            idx = {}
    idx.setdefault("cards", {})
    idx["cards"][name] = {
        "provider": args.provider,
        "channel": args.channel,
        "file": name + ".json",
        "importedAt": card["source"]["importedAt"],
        "weights": [weights[0], weights[-1]],
        "zones": len(zones),
    }
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")

    print("已导入：" + args.provider + " · " + args.channel)
    print(f"计费重 {weights[0]}–{weights[-1]} lb | {len(zones)} 个 Zone：" + " / ".join(zones))
    print(f"DIM 系数 {rules.get('dim')} | 取整 {rules.get('rounding')} | 最低计费重 {rules.get('minWeightLb')}")
    print("附加费：" + ("、".join(surcharges.keys()) if surcharges else "（未解析到）"))
    if unparsed:
        print("未识别：" + "、".join(unparsed))
    if discount:
        print(f"折扣表：{len(discount['base'])} 行 × {len(discount['zones'])} 个 Zone")
    if diff_lines:
        print("与上一版相比：" + str(len(diff_lines)) + " 处变化")
        for line in diff_lines[:15]:
            print("  " + line)
    else:
        print("上一版不存在或没有变化")
    print("费率卡：" + str(target))
    return 0


def diff_cards(old, new, limit=20):
    out = []
    ow, nw = old.get("weights") or [], new.get("weights") or []
    if ow != nw:
        out.append(f"重量段 {ow[:1]}–{ow[-1:]} → {nw[:1]}–{nw[-1:]}")
    oz, nz = old.get("zones") or [], new.get("zones") or []
    if oz != nz:
        out.append("Zone 列变化：" + " / ".join(oz) + " → " + " / ".join(nz))
    ob, nb = old.get("base") or [], new.get("base") or []
    for i, (orow, nrow) in enumerate(zip(ob, nb)):
        for j, (a, b) in enumerate(zip(orow, nrow)):
            if a != b:
                out.append(f"{nw[i] if i < len(nw) else '?'}lb {nz[j] if j < len(nz) else '?'}: {a} → {b}")
                if len(out) >= limit:
                    return out
    os_, ns = old.get("surcharges") or {}, new.get("surcharges") or {}
    for k in set(os_) | set(ns):
        if os_.get(k) != ns.get(k):
            out.append(f"附加费 {k}: {os_.get(k)} → {ns.get(k)}")
            if len(out) >= limit:
                return out
    return out


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
