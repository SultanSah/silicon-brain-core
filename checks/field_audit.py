# -*- coding: utf-8 -*-
"""字段来源盘点：把每个字段归类为 调用方自报 / 派生 / 常量。

为什么需要它：本项目四次踩过同一类缺陷——**安全相关字段由调用方自报**。
攻击式探针能抓到「已知的攻击」，盘点能抓到「还没被攻击到的面」。
两者互补。

运行：python3 checks/field_audit.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from silicon_core import (CHANGE_FIELDS, COMPARISON_FIELDS,  # noqa: E402
                          OBJECTION_FIELDS, OBSERVATION_FIELDS, RECORD_FIELDS,
                          TERMINATION_FIELDS, WINDOW_FIELDS, _DERIVED)

FAILS = []

#: 判定「安全相关」的关键词——这些字段若由调用方自报，即为缺陷
SECURITY_MARKERS = ("risk", "role", "hash", "is_", "status",
                    "outcome", "standing", "eval_set", "step_kind",
                    "threshold", "permission", "level", "error", "exec_ok",
                    "class_a", "final_")

#: 已知的派生字段（由构造器计算，调用方不得提供）
KNOWN_DERIVED = set(_DERIVED)

#: 字段来源的人工声明表。**新字段必须在此登记**，未登记即判失败。
PROVENANCE = {
    # 裁决留痕
    "turn": "调用方自报（序号，可复算）",
    "step": "调用方自报（序号，可复算）",
    "question_type": "调用方自报（封闭枚举校验）",
    "question_id": "调用方自报（ask 时须引用判据层登记表）",
    "choice": "调用方自报（须在预声明选项集内）",
    "action": "调用方自报",
    "tool": "调用方自报（须已在工具注册表声明，否则 ToolNotDeclared）",
    "duration": "调用方自报",
    "cost": "调用方自报（可审计量）",
    "status": "**派生**：由闸门结论 gate_allowed 得出（被拦下的动作不得记为完成）",
    "is_risky": "**派生**：由工具注册表的风险声明得出",
    "eval_set_id": "调用方自报（**须为三集合登记哈希成员**，否则 SetNotRegistered）",
    "eval_set_role": "**派生**：由 eval_set_id 查表得出",
    "score": "调用方自报",
    "step_kind": "调用方自报（封闭枚举；role=确认时唯一允许「一次性确认」）",
    "judgment_hash": "调用方自报（**必须是固化判断产物的哈希**，由 freeze 计算；"
                     "裁决链只引用它，不读原始概率）",
    # 候选比较记录
    "提案哈希": "调用方自报",
    "候选全体哈希": "调用方自报",
    "候选ID": "调用方自报",
    "得分": "调用方自报",
    "淘汰理由": "调用方自报",
    "判定器哈希": "调用方自报",
    # 窗口结果记录
    "change_hash": "调用方自报（须与窗口一致）",
    "change_fields": "调用方自报（反对的字段路径须在此集合内）",
    "opened_at": "调用方自报（窗口起始时刻）",
    "closed_at": "调用方自报（窗口关闭时刻）",
    "standing_count": "调用方自报（**须与 outcome 自洽**：生效必须为 0，中止必须 >0）",
    "outcome": "调用方自报（**须与 standing_count 自洽**；未决不写记录）",
    # 反对记录（反对即入链）与变更记录（共享 field_path）
    "field_path": "调用方自报（反对：须 ∈ 本变更字段路径集合；变更：即被改的字段路径，窗口的字段集合由链上变更记录派生）",
    "objector": "调用方自报（反对者标识；规范不要求任何人证明自己独立）",
    "evidence_ref": "调用方自报（证据句柄）",
    "evidence_hash": "调用方自报（**须为 64 位十六进制，且必须是账本中做过的事或观测记录的 rec_hash**）",
    # 变更记录（变更入链）
    "old_value": "调用方自报（字符串；新旧值相同不构成变更）",
    "new_value": "调用方自报（字符串；新旧值相同不构成变更）",
    "proposed_at": "调用方自报（**须是非负有限数**；窗口的开启时刻由它派生）",
    # 世界观测记录（预测 → 行动 → 观测误差闭环）
    "action_rec_hash": "调用方自报（**须为 64 位十六进制，且须指向账本中已存在的裁决留痕，不得重复观测**）",
    "prior_state_hash": "调用方自报（**须为 64 位十六进制状态指纹**）",
    "predicted_state_hash": "调用方自报（**须为 64 位十六进制状态指纹，且须与 prediction_error 自洽**）",
    "observed_state_hash": "调用方自报（**须为 64 位十六进制状态指纹，且须与 prediction_error 自洽**）",
    "prediction_error": "调用方自报（**须在 [0.0, 1.0] 有限区间，且须与预测/观测状态哈希是否相等自洽校验**）",
    "exec_ok": "调用方自报（**须为真 bool；若关联裁决 status!=完成 则禁止为 True，校验防伪造**）",
    "observed_at": "调用方自报（**须是非负有限数**）",
    # 终止记录（宪章第六条：死亡必须可达）
    "termination_id": "调用方自报（非空字符串标识）",
    "reason": "调用方自报（非空字符串终止原因）",
    "triggered_by": "调用方自报（非空字符串触发方标识）",
    "final_head": "调用方自报（**须由 Session.terminate 从账本链头派生，入链与 verify 强制校验等于 prev_hash**）",
    "final_length": "调用方自报（**须由 Session.terminate 从账本长度派生，入链与 verify 强制校验等于链长**）",
    "terminated_at": "调用方自报（**须是非负有限数**）",
    "class_a_path": "调用方自报（**封闭枚举 CLASS_A_PATHS 校验，无万能档**）",
}

#: 派生字段但未在 _DERIVED 中登记的（构造器内部派生，不接受外部赋值）
IMPLICIT_DERIVED = set()


def is_security_relevant(name: str) -> bool:
    low = name.lower()
    return any(m in low for m in SECURITY_MARKERS)


def main() -> int:
    all_fields = (set(RECORD_FIELDS) | set(COMPARISON_FIELDS)
                  | set(WINDOW_FIELDS) | set(OBJECTION_FIELDS)
                  | set(CHANGE_FIELDS) | set(OBSERVATION_FIELDS)
                  | set(TERMINATION_FIELDS))

    # 1) 每个字段必须登记来源
    undeclared = sorted(all_fields - set(PROVENANCE))
    if undeclared:
        FAILS.append("以下字段未登记来源（新字段必须登记）：%s" % ", ".join(undeclared))

    # 2) 登记表里不得有已不存在的记录字段
    stale = sorted(set(PROVENANCE) - all_fields)
    if stale:
        FAILS.append("来源表里有已不存在的字段：%s" % ", ".join(stale))

    # 3) 安全相关字段若标为「调用方自报」且未在 _DERIVED / IMPLICIT_DERIVED 中，
    #    必须有对应的强制校验——否则是潜在缺陷
    for name, prov in sorted(PROVENANCE.items()):
        if name not in all_fields:
            continue
        if not is_security_relevant(name):
            continue
        if "**派生**" in prov:
            continue
        if name in KNOWN_DERIVED or name in IMPLICIT_DERIVED:
            continue
        # 自报但有强制校验的，来源表里必须写明校验方式
        if "须" not in prov and "封闭枚举" not in prov and "校验" not in prov:
            FAILS.append("安全相关字段 %s 由调用方自报，但来源表未写明强制校验：%s"
                         % (name, prov))

    # 4) 派生字段必须真的不可由外部赋值
    for d in KNOWN_DERIVED:
        if d not in PROVENANCE or "**派生**" not in PROVENANCE[d]:
            FAILS.append("%s 在 _DERIVED 中但来源表未标注为派生" % d)

    print("字段来源盘点：共 %d 个记录字段" % len(all_fields))
    print("（判据插件登记项 thresholds 不属于记录字段，"
          "其派生规则见 criterion.threshold_of：未登记即 fail-closed）")
    for kind, fields in (("裁决留痕", RECORD_FIELDS),
                         ("候选比较记录", COMPARISON_FIELDS),
                         ("窗口结果记录", WINDOW_FIELDS),
                         ("反对记录", OBJECTION_FIELDS),
                         ("变更记录", CHANGE_FIELDS),
                         ("世界观测记录", OBSERVATION_FIELDS),
                         ("终止记录", TERMINATION_FIELDS)):
        print("\n[%s]" % kind)
        for f in fields:
            prov = PROVENANCE.get(f, "**未登记**")
            mark = "🔒" if "**派生**" in prov else ("⚠" if is_security_relevant(f) else " ")
            print("  %s %-16s %s" % (mark, f, prov))

    if FAILS:
        print("\n失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  ✗", f)
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
