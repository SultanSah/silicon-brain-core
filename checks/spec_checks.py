# -*- coding: utf-8 -*-
"""文档层构建期检查。

三轮红队反复抓到的是同一类问题：同一份枚举在多处各写一遍并漂移、
自称「机械可判定」的规则其实没有数据载体、术语表重复列举。
这些都能在构建期拦住，不必等红队。

运行：python3 checks/spec_checks.py <spec.md>
"""
from __future__ import annotations

import re
import sys
from typing import Dict, List, Set, Tuple

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

FAILS: List[str] = []
CHECKS: List[Tuple[str, str]] = []

#: 判据层枚举的识别关键词（出现 >=4 个即视为「在列举判据层」）
CRITERION_ITEMS = ["评测集", "选择集", "留出集", "校准集", "评分函数",
                   "判定器", "类型集", "验收判据", "渡劫基线", "回归测试集",
                   "反例测试用例库"]

#: 不可修法项枚举的识别关键词
IMMUTABLE_ITEMS = ["构成层不变量", "修法程序", "创世名", "创世指纹", "判据层",
                   "天道层实现", "机械钩子", "机械可信度扫描器", "承诺账本",
                   "因果簿", "命数", "继承物清单"]

#: 「指针引用」的标志词——出现即视为合规引用，不算副本
POINTER_MARKERS = ["逐字引用", "唯一权威定义", "见 5.18", "见 5.5.4",
                   "以规范 5.18", "以 5.18 为", "本条不重复列举"]

#: 自称机械可判定的标志词
MECHANICAL_MARKERS = ["机械可检", "机械可判定", "格式上不可表达", "缺字段即写不进去",
                      "须可机械检查", "机械载体"]

#: 数据载体标志——同一句或紧邻句必须出现其一
CARRIER_MARKERS = ["字段", "枚举", "哈希", "常量", "集合求交", "查表", "step_kind",
                   "eval_set_id", "eval_set_role", "question_type", "rec_hash",
                   "chain_hash", "set_id", "pid", "content_hash", "字段路径"]


def _lines(text: str) -> List[str]:
    return text.split("\n")


def _count_items(line: str, items: List[str]) -> int:
    return sum(1 for it in items if it in line)


def _is_pointer(line: str) -> bool:
    return any(m in line for m in POINTER_MARKERS)


# ---------------------------------------------------------------- 检查

def c_enum_single_source(text: str) -> None:
    """同一份枚举只能在权威处列举，其余必须是逐字引用或指针。"""
    lines = _lines(text)
    for label, items, auth_hint in (
        ("判据层", CRITERION_ITEMS, "唯一权威定义"),
        ("不可修法项", IMMUTABLE_ITEMS, "不可修法项（封闭枚举"),
    ):
        copies = []
        in_history = False
        for i, ln in enumerate(lines, 1):
            if re.match(r"^##\s+附录 E", ln):
                in_history = True
            elif re.match(r"^##\s", ln):
                in_history = False
            if in_history:
                continue                       # 版本史可以提及各项，不是副本
            if ln.lstrip().startswith("| T-") or ln.lstrip().startswith("| R-"):
                continue                       # 测试/风险表描述，不是枚举副本
            # 阈值取 7：完整枚举有 11-12 项，规则句里顺带提到 3-4 项不算副本
            if _count_items(ln, items) >= 7 and not _is_pointer(ln):
                copies.append((i, ln.strip()[:90]))
        if len(copies) > 1:
            auth = [c for c in copies if auth_hint in c[1]]
            others = [c for c in copies if c not in auth]
            if others:
                FAILS.append(
                    "%s枚举出现 %d 处副本，其中 %d 处未标注逐字引用：%s"
                    % (label, len(copies), len(others),
                       "; ".join("L%d %s" % (i, s) for i, s in others[:4]))
                )


def c_mechanical_must_name_carrier(text: str) -> None:
    """自称机械可判定的规则，必须能说出它读哪个字段/枚举/哈希。"""
    lines = _lines(text)
    in_block = False
    for i, ln in enumerate(lines, 1):
        if ln.strip().startswith("```"):
            in_block = not in_block
            continue
        if in_block:
            continue                       # 代码块内是引文或示例，不作规则主张
        if not any(m in ln for m in MECHANICAL_MARKERS):
            continue
        # 只有规则句才算主张；描述性陈述（如「越靠下越机械可判定」）不是
        if not any(v in ln for v in ("必须", "须", "不得", "禁止", "应")):
            continue
        if "元规则" in ln or "须转为" in ln or "本规范全部条款" in ln:
            continue                       # 元规则是「要求别人有载体」，自身无需载体
        window = ln
        if i < len(lines):
            window += lines[i]          # 允许载体写在紧邻下一行
        if any(c in window for c in CARRIER_MARKERS):
            continue
        FAILS.append("L%d 自称机械可判定但未指明数据载体：%s" % (i, ln.strip()[:90]))


def c_references_resolve(text: str, external: str = "") -> None:
    """条款号、测试号、风险号引用必须可解析。

    external：其他文档的全文；条款号若在外部文档中可解析，不算悬空。
    """
    headings: Set[str] = set()
    for ln in _lines(text):
        m = re.match(r"^#{2,4}\s+(\d+(?:\.\d+)*)\s", ln)
        if m:
            headings.add(m.group(1))
    tests = set(re.findall(r"^\|\s*(T-\d+)\s*\|", text, re.M))
    risks = set(re.findall(r"^\|\s*(R-\d+)\s*\|", text, re.M))

    # 已披露的历史保留编号（附录 E / 编号保留说明明文记录）不算悬空
    hist_c: Set[str] = set()
    hist_r: Set[str] = set()
    m = re.search(r"历史节号说明.{0,600}", text, re.S)
    if m:
        hist_c = {re.sub(r"\s+", "", x)
                  for x in re.findall(r"\d+\.\d+(?:\.\d+)*", m.group(0))}
    m = re.search(r"编号保留说明.{0,400}", text, re.S)
    if m:
        hist_r = set(re.findall(r"R-\d+", m.group(0)))

    # 跨文档引用：标题含「对应/对照/映射」的整节，或行内提到其他文档，
    # 其条款号指向别的文档，不算悬空。
    ext_markers = ("v2.1", "规范 5.", "整体方案", "CHARTER")
    lines = _lines(text)
    in_xref_section = False
    for i, ln in enumerate(lines):
        if re.match(r"^#{2,4}\s", ln):
            in_xref_section = any(k in ln for k in ("对应", "对照", "映射", "关系"))
        if in_xref_section or any(m in ln for m in ext_markers):
            lines[i] = re.sub(r"(?<![\d.\w])(\d+(?:\s*\.\s*\d+)+)(?![\d.])", "XREF", ln)
    body = re.sub(r"T\d\s+\d+\.\d+", "TSCALE", "\n".join(lines))
    # URL 里的版本号（徽章、链接）不是条款引用
    body = re.sub(r"https?://\S+", "URL", body)
    raw_refs = re.findall(r"(?<![\d.\w$])(\d+(?:\s*\.\s*\d+)+)(?![\d.])", body)
    clause_refs = {re.sub(r"\s+", "", x) for x in raw_refs}
    clause_refs = {c for c in clause_refs if not re.match(r"^[01]\.0$", c)}
    ext_headings: Set[str] = set()
    if external:
        for ln in _lines(external):
            m = re.match(r"^#{2,4}\s+(\d+(?:\.\d+)*)\s", ln)
            if m:
                ext_headings.add(m.group(1))

    dang_c = sorted(c for c in clause_refs
                    if c not in headings and c not in hist_c and c not in ext_headings)

    dang_t = sorted(set(re.findall(r"\bT-\d+\b", body)) - tests)
    dang_r = sorted(set(re.findall(r"\bR-\d+\b", body)) - risks - hist_r)

    if dang_c:
        FAILS.append("悬空条款引用 %d 处：%s" % (len(dang_c), ", ".join(dang_c[:8])))
    if dang_t:
        FAILS.append("悬空测试引用 %d 处：%s" % (len(dang_t), ", ".join(dang_t[:8])))
    if dang_r:
        FAILS.append("悬空风险引用 %d 处：%s" % (len(dang_r), ", ".join(dang_r[:8])))


def c_glossary_no_copy(text: str) -> None:
    """术语表不得重复列举权威枚举，只能给指针。"""
    lines = _lines(text)
    in_glossary = False
    for i, ln in enumerate(lines, 1):
        if re.match(r"^##\s+11\s+术语表", ln) or re.match(r"^##\s+附录 B\s+术语", ln):
            in_glossary = True
            continue
        if in_glossary and re.match(r"^##\s", ln):
            in_glossary = False
        if not in_glossary:
            continue
        for label, items in (("判据层", CRITERION_ITEMS), ("不可修法项", IMMUTABLE_ITEMS)):
            if _count_items(ln, items) >= 7 and not _is_pointer(ln):
                FAILS.append("术语表 L%d 重复列举%s，应只给指针：%s"
                             % (i, label, ln.strip()[:80]))


CHECKS = [
    ("枚举单源（副本必须标注逐字引用）", c_enum_single_source),
    ("自称机械可判定必须指明数据载体", c_mechanical_must_name_carrier),
    ("条款/测试/风险引用可解析", c_references_resolve),
    ("术语表不得重复列举权威枚举", c_glossary_no_copy),
]


def main(path: str, external_paths: List[str] = None) -> int:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    external = ""
    for ep in (external_paths or []):
        try:
            with open(ep, encoding="utf-8") as fh:
                external += fh.read() + "\n"
        except OSError:
            FAILS.append("外部文档读不到: %s" % ep)
    for name, fn in CHECKS:
        try:
            if fn is c_references_resolve:
                fn(text, external)
            else:
                fn(text)
        except Exception as exc:  # noqa: BLE001
            FAILS.append("检查「%s」自身异常: %s" % (name, exc))
    print("运行 %d 项文档层检查：%s" % (len(CHECKS), path))
    for name, _ in CHECKS:
        print("  ·", name)
    if FAILS:
        print("\n失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  ✗", f)
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print("用法: python3 spec_checks.py <doc.md> [--external <other.md> ...]")
        sys.exit(2)
    doc = args[0]
    exts: List[str] = []
    i = 1
    while i < len(args):
        if args[i] == "--external" and i + 1 < len(args):
            exts.append(args[i + 1])
            i += 2
        else:
            i += 1
    sys.exit(main(doc, exts))
