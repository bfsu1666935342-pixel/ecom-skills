#!/usr/bin/env python3
"""listing-writer 自测：验证这个技能到底能不能产出 Excel。

覆盖：
1. 合格草稿 → 通过、生成 xlsx、列和行都对
2. 不合格草稿 → 阻断、不生成文件、报错可读
3. 带 _force 的不合格草稿 → 生成 xlsx，且带“未通过项”页
4. 不传 --input、靠 ECOM_WORKSPACE 找草稿（确认卡真实调用方式）
5. 不生成 csv

用法：python tests/selftest.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "listing.py"
PY = sys.executable

PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "  <- " + str(detail)))


def run(args, cwd=None, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run(
        [PY, str(SCRIPT)] + args,
        cwd=str(cwd or SKILL),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=e,
    )
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def pick_style_id() -> str:
    """从知识库里取一条真实的 Listing 分类条目 id；取不到返回空。"""
    cands = []
    env = os.environ.get("ECOM_DATA")
    if env:
        cands.append(Path(env) / "knowledge.json")
    here = SKILL
    for _ in range(4):
        cands.append(here / "ecom-workbench" / "data" / "knowledge.json")
        cands.append(here / "data" / "knowledge.json")
        here = here.parent
    for c in cands:
        try:
            if not c.exists():
                continue
            doc = json.loads(c.read_text(encoding="utf-8"))
            for it in doc.get("items", []):
                if it.get("deleted"):
                    continue
                if "Listing" in str(it.get("category") or ""):
                    return str(it.get("id") or "")
        except Exception:
            continue
    return ""


def good_draft():
    return {
        "spu": "SELFTEST",
        "title": "Big and Tall Office Chair, Wide Seat, Flip Armrests",
        "bullets": [
            {"text": "I sit cross-legged for hours in my big and tall office chair; the wide seat leaves room to move.",
             "keyword": "big and tall office chair / cross legged office chair", "scene": "盘腿坐"},
            {"text": "My desk sits against a wall, so I flip armrests up and slide in without moving furniture.",
             "keyword": "flip armrests / big and tall office chair", "scene": "扶手外翻"},
            {"text": "After eight hours in this wide seat desk chair the pocket spring deck still holds me up.",
             "keyword": "wide seat desk chair / pocket spring", "scene": "久坐不塌"},
            {"text": "When I lean back in this ergonomic office chair the magnetic lumbar pillow follows my back.",
             "keyword": "ergonomic office chair / magnetic lumbar pillow", "scene": "后仰"},
            {"text": "In summer the mesh back lets air through, so no towel on the seat.",
             "keyword": "", "scene": "夏天透气"},
        ],
        "backend": "tall heavy duty desk chair cross legged",
        "style_refs": [STYLE_ID] if STYLE_ID else [],
        "scenes": [{"id": "s1", "text": "盘腿坐"}, {"id": "s2", "text": "扶手外翻"}],
    }


def bad_draft():
    d = good_draft()
    d["title"] = "Office Chair"
    d["bullets"][0]["text"] = "This chair is good. Best seller on Amazon, 100% quality."
    return d


def write(path: Path, obj) -> Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def check_xlsx(path: Path, expect_violations: bool):
    try:
        import openpyxl
    except ImportError:
        return False, "没有 openpyxl"
    if not path.exists():
        return False, "文件不存在"
    wb = openpyxl.load_workbook(path)
    if "Listing" not in wb.sheetnames:
        return False, "没有 Listing 工作表"
    ws = wb["Listing"]
    header = [c.value for c in ws[1]]
    want = ["#", "模块", "英文内容（直接复制）", "字符数", "埋入词", "场景", "备注"]
    if header != want:
        return False, "表头不对：" + str(header)
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    if len(rows) < 6:
        return False, f"数据行只有 {len(rows)} 行"
    has_violation_sheet = "未通过项" in wb.sheetnames
    if expect_violations != has_violation_sheet:
        return False, f"未通过项页存在={has_violation_sheet}，期望={expect_violations}"
    return True, ""


STYLE_ID = pick_style_id()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="listing-selftest-", dir=str(Path(__file__).resolve().parent)))
    print("临时目录:", tmp)
    print("使用的风格条目:", STYLE_ID or "（没找到，测试 1 会失败）")

    # 1) 合格草稿
    print("\n[1] 合格草稿")
    g = write(tmp / "good.json", good_draft())
    code, out = run(["build", "--input", str(g)])
    xlsx = tmp / "listing-SELFTEST.xlsx"
    ok("退出码 0", code == 0, out[-300:])
    ok("生成了 xlsx", xlsx.exists(), str(xlsx))
    if xlsx.exists():
        good, why = check_xlsx(xlsx, expect_violations=False)
        ok("xlsx 结构正确", good, why)

    # 2) 不合格草稿
    print("\n[2] 不合格草稿（应阻断）")
    b = write(tmp / "bad.json", bad_draft())
    bdir = tmp / "bad"
    bdir.mkdir()
    b2 = write(bdir / "draft.json", bad_draft())
    code, out = run(["build", "--input", str(b2)])
    ok("退出码 1", code == 1, out[-300:])
    ok("没有生成文件", not (bdir / "listing-SELFTEST.xlsx").exists())
    ok("报错里说清必须改几项", "必须改" in out, out[-300:])

    # 3) _force
    print("\n[3] 带 _force 的不合格草稿（应导出并标未通过）")
    fd = bad_draft()
    fd["_force"] = True
    fdir = tmp / "force"
    fdir.mkdir()
    f = write(fdir / "draft.json", fd)
    code, out = run(["build", "--input", str(f)])
    fx = fdir / "listing-SELFTEST.xlsx"
    ok("退出码 0", code == 0, out[-300:])
    ok("生成了 xlsx", fx.exists(), str(fx))
    if fx.exists():
        good, why = check_xlsx(fx, expect_violations=True)
        ok("带未通过项页", good, why)

    # 4) 不传 --input，靠 ECOM_WORKSPACE
    print("\n[4] 靠 ECOM_WORKSPACE 找草稿（确认卡的真实调用方式）")
    ws = tmp / "workspace"
    ws.mkdir()
    write(ws / "draft-listing.json", good_draft())
    code, out = run(["build"], cwd=tmp, env={"ECOM_WORKSPACE": str(ws)})
    ok("退出码 0", code == 0, out[-300:])
    ok("在工作区生成 xlsx", (ws / "listing-SELFTEST.xlsx").exists(), out[-200:])

    # 4b) 确认卡会传相对文件名（draft-listing.json），要能在工作区解析到
    print("\n[4b] --input 传相对文件名（确认卡的真实参数）")
    code, out = run(["build", "--input", "draft-listing.json"], cwd=tmp, env={"ECOM_WORKSPACE": str(ws)})
    ok("相对文件名能解析", code == 0, out[-300:])
    code, out = run(["build", "--input", "nope-not-exist.json"], cwd=tmp, env={"ECOM_WORKSPACE": str(ws)})
    ok("不存在的名字要报错", code != 0 and "找不到草稿" in out, out[-200:])

    # 5) 不产生 csv
    print("\n[5] 不该出现 csv")
    csvs = list(tmp.rglob("*.csv"))
    ok("没有 csv", not csvs, str(csvs[:3]))

    print("\n" + "=" * 46)
    print(f"通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        for f in FAIL:
            print("  FAIL:", f)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
