#!/usr/bin/env python3
"""尾程费用计算：读费率卡，按包裹尺寸/重量/Zone 出报价。

规则（以无忧达 FedEx Ground 为例，别的渠道按卡里的 dim/rules 走）：
1) cm → inch 向上取整；体积重 = L*W*H / DIM，向上取整
2) 计费重 = max(实重, 体积重)，向上取整
3) 查表得基础运费（可选折扣价）
4) 附加费：AHS 三项 / OS 取最高一项，不累加；命中 AHS-Dim 基础运费最低按 40lb，
   命中 OS 最低按 90lb
5) 燃油 =（基础运费 + 附加费）× 费率
6) 出库履约费：按计费重(kg, DIM 9000) 的重量段；仓配一体 / 分离两套价
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path


def ecom_data_dir() -> Path:
    p = os.environ.get("ECOM_DATA", "")
    if p:
        return Path(p)
    return Path(__file__).resolve().parent.parent / ".data"


def cards_dir() -> Path:
    return ecom_data_dir() / "rates"


def load_cards():
    d = cards_dir()
    out = []
    if not d.exists():
        return out
    for f in sorted(d.glob("*.json")):
        if f.name == "index.json":
            continue
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            continue
    return out


def pick_card(cards, provider, channel):
    if not cards:
        return None
    if provider:
        cards = [c for c in cards if provider.lower() in str(c.get("provider", "")).lower()]
    if channel:
        cards = [c for c in cards if channel.lower() in str(c.get("channel", "")).lower()]
    if not cards:
        return None
    return cards[0]


def zone_index(card, zone_raw):
    """把 2 / 'Zone 5' / HI / AK / 9 / 17 映射到列索引。"""
    z = str(zone_raw).strip().lower().replace("zone", "").strip()
    zones = card.get("zones") or []
    for i, name in enumerate(zones):
        low = str(name).lower()
        num = re.search(r"(\d+)", low)
        if z in low:
            return i
        if num and z == num.group(1) and ("hi" in low or "ak" in low):
            return i
    # 纯数字：优先匹配不带 HI/AK 的列
    if z.isdigit():
        for i, name in enumerate(zones):
            low = str(name).lower()
            num = re.search(r"(\d+)", low)
            if num and num.group(1) == z and "hi" not in low and "ak" not in low:
                return i
    return None


def rate_for(card, weight_lb, zidx, use_discount=False):
    weights = card.get("weights") or []
    table = card.get("base") or []
    if use_discount and card.get("discount"):
        disc = card["discount"]
        dzones = disc.get("zones") or []
        if zidx is not None and zidx < len(card.get("zones") or []):
            zname = (card.get("zones") or [])[zidx]
            if zname in dzones:
                table = disc.get("base") or table
                zidx = dzones.index(zname)
            else:
                use_discount = False
    if not weights or not table:
        return None, None
    w = max(1, min(int(math.ceil(weight_lb)), int(weights[-1])))
    if w < int(weights[0]):
        w = int(weights[0])
    row_idx = w - int(weights[0])
    if row_idx >= len(table):
        row_idx = len(table) - 1
    row = table[row_idx]
    if zidx is None or zidx >= len(row):
        return w, None
    return w, row[zidx]


def ahs_tier(zidx, zones):
    """AHS 价格分四档：Z2 / Z3-4 / Z5-6 / Z7+"""
    name = zones[zidx] if zidx is not None and zidx < len(zones) else ""
    n = re.search(r"(\d+)", name)
    k = int(n.group(1)) if n else 0
    if k <= 2:
        return 0
    if k <= 4:
        return 1
    if k <= 6:
        return 2
    return 3


FULFILL_TIERS = [
    (2.0, 1.0, 2.0),
    (5.0, 1.2, 2.0),
    (10.0, 1.5, 2.3),
    (20.0, 1.5, 2.3),
    (30.0, 1.5, 3.0),
    (40.0, 1.5, 4.5),
    (50.0, 3.5, 6.0),
    (68.0, 4.5, 7.5),
    (100.0, 10.0, 13.0),
    (float("inf"), 15.0, 18.0),
]


def fulfillment_fee(kg, mode="integrated"):
    for limit, integrated, separated in FULFILL_TIERS:
        if kg <= limit:
            return separated if mode == "separated" else integrated
    return None


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--l", type=float, required=False)
    ap.add_argument("--w", type=float, required=False)
    ap.add_argument("--h", type=float, required=False)
    ap.add_argument("--weight", type=float, required=False, help="实重，默认 kg")
    ap.add_argument("--unit", default="cm", choices=["cm", "in"])
    ap.add_argument("--wunit", default="kg", choices=["kg", "lb"])
    ap.add_argument("--zone", default="")
    ap.add_argument("--provider", default="")
    ap.add_argument("--channel", default="")
    ap.add_argument("--discount", nargs="?", const="1", default="", help="用折扣价（如果有）")
    ap.add_argument("--residential", nargs="?", const="1", default="")
    ap.add_argument("--das", default="", choices=["", "contiguous", "extended", "remote", "ak"])
    ap.add_argument("--fuel", type=float, default=None, help="燃油费率，如 0.15")
    ap.add_argument("--irregular", nargs="?", const="1", default="", help="异形包装（AHS-Packaging）")
    ap.add_argument("--fulfill", default="on", choices=["on", "off"])
    ap.add_argument("--fulfill-mode", default="integrated", choices=["integrated", "separated"])
    ap.add_argument("--list", action="store_true", help="列出已导入的费率卡")
    args = ap.parse_args(argv[1:])

    def truthy(v):
        return str(v).strip().lower() not in ("", "0", "no", "false", "n")

    cards = load_cards()
    if args.list:
        if not cards:
            print("还没有费率卡：先用「导入报价单」把 xlsx 导进来")
            return 0
        for c in cards:
            zones = c.get("zones") or []
            w = c.get("weights") or []
            print(f"- {c.get('provider')} · {c.get('channel')} | {w[:1]}–{w[-1:]} lb | {len(zones)} Zone | 导入 {c.get('source',{}).get('importedAt','')}")
        return 0

    card = pick_card(cards, args.provider, args.channel)
    if not card:
        print("找不到费率卡。已导入的：")
        for c in cards:
            print(f"  - {c.get('provider')} · {c.get('channel')}")
        return 2

    if args.l is None or args.w is None or args.h is None or args.weight is None:
        print("需要包裹三边和实重：--l 长 --w 宽 --h 高 --weight 实重")
        return 2
    if not args.zone:
        print("需要 Zone：--zone 5（或 HI / AK）")
        return 2

    zones = card.get("zones") or []
    zidx = zone_index(card, args.zone)
    if zidx is None:
        print("未知 Zone：" + args.zone + "；可选：" + " / ".join(zones))
        return 2

    # 1) 尺寸换算
    if args.unit == "cm":
        sides_in = [math.ceil(v / 2.54) for v in (args.l, args.w, args.h)]
    else:
        sides_in = [math.ceil(v) for v in (args.l, args.w, args.h)]
    sides_in_sorted = sorted(sides_in, reverse=True)
    volume_in3 = sides_in[0] * sides_in[1] * sides_in[2]

    # 2) 计费重（lb）
    dim = float(card.get("rules", {}).get("dim") or 250)
    dim_lb = volume_in3 / dim
    actual_lb = args.weight * 2.2046226218 if args.wunit == "kg" else args.weight
    charge_lb = math.ceil(max(dim_lb, actual_lb))

    # 3) 基础运费
    use_disc = truthy(args.discount) and bool(card.get("discount"))
    row_w, base = rate_for(card, charge_lb, zidx, use_disc)
    if base is None:
        print("这个 Zone 在费率卡里没有价格（可能只在折扣表里）：" + str(args.zone))
        return 2

    # 4) 附加费判定
    sur = card.get("surcharges") or {}
    tier = ahs_tier(zidx, zones)
    max_side, mid_side, min_side = sides_in_sorted
    girth = max_side + 2 * (mid_side + min_side)

    a_dims = (sur.get("ahsDimension") or {}).get("values") or []
    a_weight = (sur.get("ahsWeight") or {}).get("values") or []
    a_pack = (sur.get("ahsPackaging") or {}).get("values") or []
    os_home = (sur.get("osHome") or {}).get("values") or []

    def pick(vals):
        return vals[tier] if len(vals) > tier else (vals[-1] if vals else None)

    hits = []
    os_hit = (girth > 130) or (max_side > 96) or (actual_lb > 110) or (volume_in3 > 17280)
    if os_hit:
        p = pick(os_home)
        if p is not None:
            hits.append(("OS 超大件", p))

    ahs_dim_hit = (girth > 105) or (max_side > 48) or (mid_side > 30) or (volume_in3 > 10368)
    if ahs_dim_hit:
        p = pick(a_dims)
        if p is not None:
            hits.append(("AHS 超尺", p))
    if actual_lb > 50:
        p = pick(a_weight)
        if p is not None:
            hits.append(("AHS 超重", p))
    if truthy(args.irregular):
        p = pick(a_pack)
        if p is not None:
            hits.append(("AHS 异形包装", p))

    # AHS / OS 不累加：取最高一项
    surcharge = 0.0
    surcharge_name = "无"
    if hits:
        surcharge_name, surcharge = max(hits, key=lambda x: x[1])

    # 命中 AHS-Dim / OS 时基础运费有最低计费重
    min_base_w = None
    if os_hit:
        min_base_w = 90
    elif ahs_dim_hit:
        min_base_w = 40
    if min_base_w and charge_lb < min_base_w:
        _, base2 = rate_for(card, min_base_w, zidx, use_disc)
        if base2 is not None:
            base = base2
            charge_lb_effective = min_base_w
        else:
            charge_lb_effective = charge_lb
    else:
        charge_lb_effective = charge_lb

    das = 0.0
    if args.das:
        das = float((sur.get("das") or {}).get(args.das) or 0)
    residential = float(sur.get("residential") or 0) if truthy(args.residential) else 0.0

    subtotal = base + surcharge + das + residential
    fuel_rate = args.fuel
    fuel = subtotal * fuel_rate if fuel_rate else 0.0

    # 6) 履约费（按 kg 计费重，DIM 9000）
    kg_actual = args.weight if args.wunit == "kg" else args.weight / 2.2046226218
    volume_cm3 = (args.l if args.unit == "cm" else args.l * 2.54) * (args.w if args.unit == "cm" else args.w * 2.54) * (args.h if args.unit == "cm" else args.h * 2.54)
    kg_dim = volume_cm3 / 9000
    charge_kg = math.ceil(max(kg_actual, kg_dim) * 100) / 100
    ffee = fulfillment_fee(charge_kg, args.fulfill_mode) if args.fulfill == "on" else 0.0

    total = subtotal + fuel + (ffee or 0)

    print(f"报价：{card.get('provider')} · {card.get('channel')}")
    print(f"包裹：{args.l:g}×{args.w:g}×{args.h:g} {args.unit} → {sides_in[0]}×{sides_in[1]}×{sides_in[2]} inch")
    print(f"实重 {args.weight:g} {args.wunit}（{actual_lb:.2f} lb）| 体积重 {dim_lb:.2f} lb | 计费重 {charge_lb} lb")
    if charge_lb_effective != charge_lb:
        print(f"  ※ 命中最低计费重，按 {charge_lb_effective} lb 取价")
    print(f"Zone：{zones[zidx]}" + ("（折扣价）" if use_disc else ""))
    print("-" * 46)
    print(f"基础运费        {base:>8.2f}")
    if surcharge:
        print(f"{surcharge_name:<10}    {surcharge:>8.2f}")
    if das:
        print(f"偏远附加({args.das})  {das:>8.2f}")
    if residential:
        print(f"住宅派送        {residential:>8.2f}")
    if fuel_rate:
        print(f"燃油 {fuel_rate*100:.1f}%      {fuel:>8.2f}")
    else:
        print("燃油            未计（可加 --fuel 0.15，或联网取最新费率）")
    if args.fulfill == "on":
        mode = "仓配一体" if args.fulfill_mode == "integrated" else "仓配分离"
        print(f"出库履约费({mode}, {charge_kg:g}kg)  {(ffee or 0):>6.2f}")
    print("-" * 46)
    print(f"合计            {total:>8.2f} USD")
    if args.unit == "cm":
        print("口径：cm→inch 向上取整；体积重按 DIM " + str(int(dim)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
