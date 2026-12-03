#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Listing 机械校验：只做能算的部分，不做相关性与合规判定。

用法:
    python scripts/check_listing.py draft.json

draft.json:
    {
      "title": "...",
      "highlights": "...",
      "bullets": ["...", "..."],
      "search_terms": "..."
    }

输出：stdout 一张表，同时写 <draft>.report.md。有任何 FAIL 时退出码为 1。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

TITLE_MAX = 75
HIGHLIGHTS_MAX = 125
BULLET_MAX = 500
BULLET_MIN = 3
BULLET_MAX_COUNT = 6
ST_MAX_BYTES = 249

# 标题受限字符
RESTRICTED_TITLE = "!$?_{}^¬¦"
# 全字段禁用符号（含商标/货币/装饰符号）
BANNED_SYMBOLS = "™®€…†‡¢£¥©±~☺☹✓❌"
# 促销、主观、保证、最高级（保守清单，只收硬规则里明确点名的）
BANNED_PATTERNS = [
    r"\bbest\b", r"\bcheapest\b", r"\bamazing\b", r"\btop rated\b",
    r"\bnumber one\b", r"\bno\.?\s?1\b", r"#\s?1", r"\bperfect\b",
    r"\bguarantee[ds]?\b", r"\bmoney[-\s]?back\b", r"\bfree shipping\b",
    r"\blimited time\b", r"\bon sale\b", r"\bavailable now\b",
    r"\bbest seller\b", r"\bbestseller\b", r"\b100\s?%", r"\bfree return",
]
STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "with", "to", "of", "in", "on",
    "at", "by", "from", "is", "are", "be", "it", "its", "this", "that",
    "your", "you", "as", "so", "not", "no", "up", "out", "when", "while",
}

rows: list[tuple[str, str, str]] = []


def add(name: str, verdict: str, detail: str = "") -> None:
    rows.append((name, verdict, detail))


def words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9']+", text)


def norm(tok: str) -> str:
    return tok.strip("'").lower()


def content_tokens(text: str) -> set[str]:
    return {norm(w) for w in words(text) if norm(w) not in STOPWORDS and len(norm(w)) > 1}


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python check_listing.py draft.json")
        return 2

    src = Path(sys.argv[1])
    if not src.exists():
        print(f"文件不存在: {src}")
        return 2
    data = json.loads(src.read_text(encoding="utf-8-sig"))

    title = (data.get("title") or "").strip()
    highlights = (data.get("highlights") or "").strip()
    bullets = [b.strip() for b in (data.get("bullets") or []) if str(b).strip()]
    st = (data.get("search_terms") or "").strip()

    # ---------- 标题 ----------
    if title:
        add("标题字符数 ≤75", "PASS" if len(title) <= TITLE_MAX else "FAIL", f"{len(title)} 字符")
        bad = sorted({c for c in title if c in RESTRICTED_TITLE})
        add("标题受限字符", "FAIL" if bad else "PASS", f"命中 {' '.join(bad)}" if bad else "无")

        counts: dict[str, int] = {}
        for w in words(title):
            k = norm(w)
            if k in STOPWORDS or len(k) < 2:
                continue
            counts[k] = counts.get(k, 0) + 1
        over = {k: v for k, v in counts.items() if v > 2}
        add(
            "标题重复词 ≤2",
            "FAIL" if over else "PASS",
            "; ".join(f"{k}×{v}" for k, v in over.items()) if over else "无",
        )
    else:
        add("标题", "FAIL", "缺失")

    # ---------- 亮点 ----------
    if highlights:
        add("亮点字符数 ≤125", "PASS" if len(highlights) <= HIGHLIGHTS_MAX else "FAIL", f"{len(highlights)} 字符")
        hl = {norm(w) for w in words(highlights)}
        title_tokens = {norm(w) for w in words(title)} if title else set()
        overlap = sorted(t for t in hl & title_tokens if t not in STOPWORDS and len(t) > 2)
        add(
            "亮点与标题词重叠（提示）",
            "WARN" if overlap else "PASS",
            ", ".join(overlap) if overlap else "无",
        )
        tt = words(title)
        bigrams_title = {
            (norm(tt[i]), norm(tt[i + 1])) for i in range(len(tt) - 1)
        }
        hw = words(highlights)
        bigrams_hl = {(norm(hw[i]), norm(hw[i + 1])) for i in range(len(hw) - 1)}
        shared = bigrams_title & bigrams_hl
        add(
            "亮点与标题短语重叠",
            "FAIL" if shared else "PASS",
            "; ".join(f"{a} {b}" for a, b in sorted(shared)) if shared else "无",
        )
    else:
        add("亮点", "FAIL", "缺失")

    # ---------- 五点 ----------
    add("五点条数 3–6", "PASS" if BULLET_MIN <= len(bullets) <= BULLET_MAX_COUNT else "FAIL", f"{len(bullets)} 条")
    long_b = [(i + 1, len(b)) for i, b in enumerate(bullets) if len(b) > BULLET_MAX]
    add(
        "每条五点 ≤500 字符",
        "FAIL" if long_b else "PASS",
        "; ".join(f"第{i}条 {n}" for i, n in long_b) if long_b else "全部合规",
    )
    bad_fmt = []
    for i, b in enumerate(bullets, 1):
        if not b[:1].isupper():
            bad_fmt.append(f"第{i}条未大写开头")
        if ":" not in b[:80]:
            bad_fmt.append(f"第{i}条缺标题头冒号")
        if b.endswith("."):
            bad_fmt.append(f"第{i}条以句号结尾")
        if b[:1] in "•●✓-*":
            bad_fmt.append(f"第{i}条以项目符号开头")
    add("五点格式", "FAIL" if bad_fmt else "PASS", "; ".join(bad_fmt) if bad_fmt else "—")

    # ---------- 全字段 ----------
    all_text = " ".join([title, highlights] + bullets + [st])
    sym = sorted({c for c in all_text if c in BANNED_SYMBOLS})
    add("禁用符号", "FAIL" if sym else "PASS", " ".join(sym) if sym else "无")

    hits = []
    for pat in BANNED_PATTERNS:
        for m in re.finditer(pat, all_text, flags=re.IGNORECASE):
            hits.append(m.group(0))
    add("禁词/促销/最高级", "FAIL" if hits else "PASS", ", ".join(sorted(set(hits))) if hits else "无")

    unit_gap = re.findall(r"\b\d+(?:\.\d+)?(?:lbs?|kgs?|cms?|mms?|in(?:ch(?:es)?)?|ft|w|v)\b", all_text, flags=re.IGNORECASE)
    add(
        "数字与单位之间留空格（提示）",
        "WARN" if unit_gap else "PASS",
        ", ".join(sorted(set(unit_gap))) if unit_gap else "无",
    )

    # ---------- ST ----------
    if st:
        nbytes = len(st.encode("utf-8"))
        add("ST ≤249 bytes", "PASS" if nbytes <= ST_MAX_BYTES else "FAIL", f"{nbytes} bytes")
        st_bad = []
        if st != st.lower():
            st_bad.append("含大写")
        if re.search(r"[^a-z0-9 ]", st):
            st_bad.append("含标点或特殊字符")
        if "  " in st:
            st_bad.append("连续空格")
        if st != st.strip():
            st_bad.append("首尾空格")
        add("ST 格式", "FAIL" if st_bad else "PASS", "; ".join(st_bad) if st_bad else "—")

        front = content_tokens(" ".join([title, highlights] + bullets))
        st_toks = content_tokens(st)
        dup = sorted(st_toks & front)
        add("ST 逐词去重", "FAIL" if dup else "PASS", ", ".join(dup) if dup else "无重叠")

        near = []
        for t in st_toks - front:
            for f in front:
                if len(t) > 2 and len(f) > 2 and (t.rstrip("s") == f.rstrip("s")):
                    near.append(f"{t}≈{f}")
        add("ST 单复数近似（提示）", "WARN" if near else "PASS", ", ".join(sorted(set(near))) if near else "无")
    else:
        add("Search Terms", "WARN", "未填写")

    # ---------- 汇总 ----------
    fails = [r for r in rows if r[1] == "FAIL"]
    warns = [r for r in rows if r[1] == "WARN"]
    lines = ["# Listing 机械校验", "", "| 检查项 | 结论 | 说明 |", "|---|---|---|"]
    lines += [f"| {n} | {v} | {d} |" for n, v, d in rows]
    lines.append("")
    verdict = "PASS" if not fails else "FAIL"
    lines.append(f"**结论：{verdict}**（FAIL {len(fails)} 项，WARN {len(warns)} 项）")
    lines.append("")
    lines.append("> 机械校验只覆盖字符、字节、重复、符号与禁词。相关性、真实性、合规、埋词分配仍需按规则人工判定。")

    report = "\n".join(lines)
    out = src.with_suffix(".report.md")
    out.write_text(report, encoding="utf-8")

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(report)
    print(f"\n报告已写入: {out}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
