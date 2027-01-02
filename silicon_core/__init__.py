# -*- coding: utf-8 -*-
"""硅基大脑 · 可执行核心
====================

设计前提（来自三轮红队与「开源共创」的要求）：
1. 不可判定的事实不承重——本核心不含任何「某方同意/某方独立」式闸门。
2. 判据不靠「不可修改」防污染，靠版本化 + 哈希可见 + 会话钉住。
3. 自称机械可判定的规则，必须能说出它读哪个字段；说不出的不写进核心。
4. **安全相关字段一律派生，不得自报**——调用方能自填的守卫不是守卫。
   （这是对抗性探针打出来的：is_risky 自报可伪造、role_lookup 可自带。）
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

__all__ = [
    "canonical", "digest", "CoreError", "FieldMissing", "FieldNotDerived",
    "EnumViolation", "PinViolation", "SetNotRegistered", "ToolNotDeclared",
    "STEP_KINDS", "QUESTION_TYPES", "EVAL_ROLES", "PLUGIN_KINDS", "TOOL_RISKS",
    "CLASS_A_PATHS",
    "RECORD_FIELDS", "COMPARISON_FIELDS", "WINDOW_FIELDS", "OBJECTION_FIELDS",
    "CHANGE_FIELDS", "OBSERVATION_FIELDS", "TERMINATION_FIELDS", "GENESIS_FIELDS",
    "ToolDecl", "ToolRegistry",
    "make_record", "make_comparison_record", "make_window_record",
    "make_objection_record", "make_change_record", "make_observation_record",
    "make_termination_record", "make_genesis", "parse_genesis",
    "Authority",
    "Ledger", "Plugin", "PluginRegistry", "Pin",
]


# ---------------------------------------------------------------- 基础

class CoreError(Exception):
    """核心层错误基类。"""


class FieldMissing(CoreError):
    """必填字段缺失——记录在格式上写不进去。"""


class FieldNotDerived(CoreError):
    """派生字段被外部赋值——拒绝。"""


class EnumViolation(CoreError):
    """封闭枚举取值非法。"""


class PinViolation(CoreError):
    """会话钉住的插件版本与实际加载不一致。"""


class SetNotRegistered(CoreError):
    """eval_set_id 不在三集合登记哈希内——不得写入。"""


class ToolNotDeclared(CoreError):
    """工具未在注册表声明——无法判定风险，不得执行。"""


def canonical(obj: Any) -> str:
    """确定性序列化：键排序、无多余空白。同输入必得同字符串。"""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(obj: Any) -> str:
    """内容哈希。判据、插件、记录的指纹都用它。"""
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def _is_hex64(v: Any) -> bool:
    """严格 64 位小写十六进制（拒绝 str 子类）。"""
    return (type(v) is str and len(v) == 64
            and all(c in "0123456789abcdef" for c in v))


# ---------------------------------------------------------------- 封闭枚举

#: 本步在流程中的种类。没有「其他」档——万能档会让集合身份检查失效。
STEP_KINDS = frozenset({"候选比较", "参数选择", "一次性确认", "阈值标定"})

#: 类型化判断的三种类型。输出必须落在预先声明的类型内。
QUESTION_TYPES = frozenset({"Choice", "Score", "Noul"})

#: 评测集合在本步中的角色。**派生字段**，由 eval_set_id 查表得出。
EVAL_ROLES = frozenset({"择优", "确认", "标定"})

#: 插件种类。
PLUGIN_KINDS = frozenset({"判据", "工具", "钩子", "记忆"})

#: 工具风险等级。**is_risky 由工具声明派生，不由调用方自报。**
TOOL_RISKS = frozenset({"可逆", "高风险", "不可逆"})

#: 宪章第六条（死亡必须可达）的 A 类终止路径封闭枚举。无万能档。
CLASS_A_PATHS = frozenset({"自主熔断", "外部终止", "算力耗尽", "窗口回退终止"})


# ---------------------------------------------------------------- 工具注册表

@dataclass(frozen=True)
class ToolDecl:
    """工具声明。风险等级在这里声明，**不在调用处自报**。"""

    name: str
    risk: str
    permission_level: int = 0

    def __post_init__(self) -> None:
        if self.risk not in TOOL_RISKS:
            raise EnumViolation("工具风险等级非法: %r" % self.risk)

    @property
    def is_risky(self) -> bool:
        return self.risk in ("高风险", "不可逆")

    @property
    def is_irreversible(self) -> bool:
        return self.risk == "不可逆"


class ToolRegistry:
    """工具注册表。**未声明的工具不得执行**——无法判定风险即 fail-closed。"""

    def __init__(self) -> None:
        self._decls: Dict[str, ToolDecl] = {}

    def declare(self, decl: ToolDecl) -> None:
        # 红队证明：子类可覆盖 is_risky / is_irreversible 属性而 risk 字段不变，
        # 声明照样被接受，随后沙箱与风险派生读到 False。
        if type(decl) is not ToolDecl:
            raise CoreError("工具声明必须是 ToolDecl 本体，不得是子类: %s"
                            % type(decl).__name__)
        old = self._decls.get(decl.name)
        if old is not None and (old.risk != decl.risk
                                or old.permission_level != decl.permission_level):
            raise CoreError(
                "工具 %s 已声明为 %s/%d，不得覆盖为 %s/%d"
                % (decl.name, old.risk, old.permission_level,
                   decl.risk, decl.permission_level))
        self._decls[decl.name] = decl

    def get(self, name: Optional[str]) -> Optional[ToolDecl]:
        if name is None:
            return None
        if name not in self._decls:
            raise ToolNotDeclared("工具未声明风险，不得执行: %s" % name)
        decl = self._decls[name]
        # declare 处已拒绝子类；这里防的是 _decls 被直接换成鸭子类型对象（红队 A6）
        if type(decl) is not ToolDecl:
            raise CoreError("工具声明被替换为非 ToolDecl 对象: %s" % type(decl).__name__)
        return decl

    def names(self) -> List[str]:
        return sorted(self._decls)


# ---------------------------------------------------------------- 记录字段集

#: 裁决留痕必填字段。缺任一即无法构成合法记录。
#: judgment_hash 是固化判断产物的哈希——裁决链只引用它，不读原始概率。
#: 红队证明：缺这个字段时，固化产物从未进入裁决链，「只引用哈希」是空话。
RECORD_FIELDS = (
    "turn", "step", "question_type", "question_id", "choice", "action",
    "tool", "duration", "cost", "status", "is_risky",
    "eval_set_id", "eval_set_role", "score", "step_kind", "judgment_hash",
)

#: 候选比较记录必填字段（5.19 用途）。
COMPARISON_FIELDS = (
    "提案哈希", "候选全体哈希", "候选ID", "eval_set_id", "eval_set_role",
    "得分", "cost", "淘汰理由", "判定器哈希",
)

#: 公开窗口结果记录必填字段（5.5.10 用途）。replay 读这一类。
WINDOW_FIELDS = (
    "change_hash", "change_fields", "opened_at", "closed_at",
    "standing_count", "outcome",
)

#: 反对记录必填字段。**反对即入链**——内存里的反对列表可被清空（红队 C9 / B5）。
OBJECTION_FIELDS = (
    "change_hash", "field_path", "objector", "evidence_ref", "evidence_hash",
)

#: 变更记录必填字段（第三条 step 1：变更以字段路径＋新旧值结构化入链）。
CHANGE_FIELDS = (
    "change_hash", "field_path", "old_value", "new_value", "proposed_at",
)

#: 世界观测记录必填字段（世界模型「预测 → 行动 → 观测误差」因果闭环）。
#: 必须绑定一条已入链的裁决留痕（action_rec_hash），且误差与状态哈希内部自洽。
OBSERVATION_FIELDS = (
    "action_rec_hash", "prior_state_hash", "predicted_state_hash",
    "observed_state_hash", "prediction_error", "exec_ok", "observed_at",
)

#: 终止记录必填字段（宪章第六条：死亡必须可达，链上不可逆封存 + 外部终止标记）。
TERMINATION_FIELDS = (
    "termination_id", "reason", "triggered_by",
    "final_head", "final_length", "terminated_at", "class_a_path",
)

#: 创世记录字段：谱系指纹 ＋ 窗口期下界锚（秒）。缩短下界锚须重新创世。
GENESIS_FIELDS = ("fingerprint", "lower_bound")

#: 派生字段——外部赋值即拒绝。
_DERIVED = frozenset({"eval_set_role", "is_risky", "status"})

#: 模块私有封印。只有持有它才能构造 Authority。
_SEAL = object()


@dataclass(frozen=True)
class Authority:
    """记录构造的授权来源。

    为什么需要它：红队证明 make_record(criterion=Any, tools=ToolRegistry)
    接受任意鸭子类型对象——调用方可以自己造一个判据把留出集映射成「择优」，
    自己造一个工具表把 rm 报成「可逆」。派生字段的**依据本身**必须来自
    会话，而不是调用方。

    诚实边界：Python 没有能力安全，调用方理论上可以导入 _SEAL 伪造。
    本类把「默认 API 是安全的」做到位，不假装能防刻意伪造。
    """

    criterion: Any
    tools: Any
    _seal: Any = None

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise CoreError("Authority 只能由 Session 构造，不得伪造")

    @classmethod
    def _mint(cls, criterion: Any, tools: Any) -> "Authority":
        return cls(criterion=criterion, tools=tools, _seal=_SEAL)


#: status 的合法取值（由闸门结论派生，不由调用方自报）。
STATUSES = frozenset({"完成", "失败", "中止", "交由人"})


def _check_supplied(kw: Dict[str, Any], fields: Tuple[str, ...]) -> None:
    leaked = _DERIVED & set(kw)
    if leaked:
        raise FieldNotDerived("派生字段不得由外部赋值: %s" % ", ".join(sorted(leaked)))
    # 必填集必须排除派生字段——否则既要求调用方提供、又禁止它提供，自相矛盾
    required = [f for f in fields if f not in _DERIVED]
    missing = [f for f in required if f not in kw]
    if missing:
        raise FieldMissing("缺必填字段，写不进去: %s" % ", ".join(sorted(missing)))
    # 封闭字段集：多余键一律拒绝。
    # 红队证明：携带窗口字段的裁决留痕会被 of_kind 读成窗口记录，
    # 并绕过 make_window_record 的自洽检查。
    extra = sorted(set(kw) - set(fields))
    if extra:
        raise EnumViolation("记录含字段集之外的键，写不进去: %s" % ", ".join(extra))


def make_record(*, authority: "Authority",
                gate_allowed: Optional[bool] = None, **kw: Any) -> Dict[str, Any]:
    """构造一条裁决留痕。

    硬约束（全部在构造时强制）：
    1. 缺必填字段 → FieldMissing（写不进去）
    2. eval_set_role / is_risky / status 是**派生字段**：外部赋值即 FieldNotDerived
    3. eval_set_id 必须是三集合登记哈希的成员，否则 SetNotRegistered
    4. eval_set_role 由 criterion 查表得出（调用方不得自带 lookup）
    5. is_risky 由工具声明派生；工具未声明 → ToolNotDeclared
    6. status 由闸门结论派生（gate_allowed），调用方不得自报——
       否则被拦下的动作可以被记成「完成」，账本与现实脱钩
    7. 留出集（role=确认）得分只能用于一次性确认
    """
    _check_supplied(kw, RECORD_FIELDS)
    rec = dict(kw)
    criterion = authority.criterion
    tools = authority.tools

    # cost / duration 必须是非负有限数——红队证明负成本可以使链上累计花费下降、
    # 从而绕过 BudgetGuard（F2）；非数值/NaN 会被 spent() 静默跳过。
    for k in ("cost", "duration"):
        if not _finite_nonneg(rec[k]):
            raise EnumViolation("%s 必须是非负有限数，实得 %r" % (k, rec[k]))

    # gate_allowed 必须是真 bool——红队证明 "false"、[0]、{"no":1} 都被当 truthy，
    # 被拦下的动作因此被记成「完成」（C-8）。
    if not isinstance(gate_allowed, bool):
        raise FieldNotDerived("status 是派生字段，gate_allowed 必须是 bool，实得 %r"
                              % type(gate_allowed).__name__)

    # judgment_hash 必须形如 64 位十六进制——红队证明空串、None、123、
    # 「not-a-hash」都被接受，而核心不保存固化产物供复核。
    jh = rec["judgment_hash"]
    if not _is_hex64(jh):
        raise EnumViolation("judgment_hash 必须是 64 位小写十六进制，实得 %r" % (jh,))

    # --- tool=None 只在「没有动作被执行」时允许 ---
    if rec["tool"] is None and gate_allowed:
        if not (type(rec["choice"]) is str and rec["choice"] == "不启动"
                and type(rec["action"]) is str and rec["action"] == "不启动"):
            raise ToolNotDeclared("声称完成的判断必须声明工具；"
                                  "「不启动」要求结论与动作名一致")

    # --- eval_set_role 派生 + 集合身份强制 ---
    sid = rec["eval_set_id"]
    if sid is not None and type(sid) is not str:
        raise EnumViolation("eval_set_id 必须是字符串或 None，实得 %s" % type(sid).__name__)
    role = criterion.role_of(sid)
    if sid is not None and role is None:
        raise SetNotRegistered("eval_set_id 不在三集合登记哈希内，不得写入: %s" % sid)
    # score 非空时必须绑定已登记集合，否则未标注的分数可进入选择步骤
    if rec["score"] is not None and role is None:
        raise SetNotRegistered("带 score 的记录必须绑定已登记的评测集合")
    rec["eval_set_role"] = role

    # --- is_risky 派生 ---
    decl = tools.get(rec["tool"])
    rec["is_risky"] = bool(decl.is_risky) if decl is not None else False

    # --- status 派生：由闸门结论决定 ---
    rec["status"] = "完成" if gate_allowed else "中止"
    if rec["status"] not in STATUSES:
        raise EnumViolation("status 非法: %r" % rec["status"])

    # --- 枚举校验 ---
    if rec["question_type"] not in QUESTION_TYPES:
        raise EnumViolation("question_type 非法: %r" % rec["question_type"])
    if rec["step_kind"] not in STEP_KINDS:
        raise EnumViolation("step_kind 非法: %r" % rec["step_kind"])

    # --- 集合身份强制：留出集得分不得进入任何选择步骤 ---
    if rec["eval_set_role"] == "确认" and rec["step_kind"] != "一次性确认":
        raise EnumViolation(
            "留出集（role=确认）得分只能用于一次性确认，不得用于 %r" % rec["step_kind"]
        )

    # --- 留出集确认必须原子消耗计数器（放在所有校验之后，先算哈希再 bump）---
    if rec["eval_set_role"] == "确认":
        counters = criterion.counters
        key = criterion.holdout.content_key
        if counters.exhausted(key):
            raise CoreError("留出集确认次数超限（%d），判定已污染，不得再写确认记录"
                            % counters.limit)
    rec["rec_hash"] = digest({k: v for k, v in rec.items() if k != "rec_hash"})

    if rec["eval_set_role"] == "确认":
        criterion.counters.bump(key)

    return rec


def make_comparison_record(*, authority: "Authority", **kw: Any) -> Dict[str, Any]:
    """构造一条候选比较记录（5.19 用途）。

    eval_set_role **只允许取「择优」**——候选比较只能用选择集。
    """
    _check_supplied(kw, COMPARISON_FIELDS)
    rec = dict(kw)
    criterion = authority.criterion
    sid = rec["eval_set_id"]
    if sid is not None and type(sid) is not str:
        raise EnumViolation("eval_set_id 必须是字符串或 None，实得 %s" % type(sid).__name__)
    role = criterion.role_of(sid)
    if sid is not None and role is None:
        raise SetNotRegistered("eval_set_id 不在三集合登记哈希内: %s" % sid)
    if role != "择优":
        raise EnumViolation("候选比较记录只能用选择集，实得 role=%r" % role)
    rec["eval_set_role"] = role
    rec["rec_hash"] = digest({k: v for k, v in rec.items() if k != "rec_hash"})
    return rec


def make_window_record(**kw: Any) -> Dict[str, Any]:
    """构造一条公开窗口结果记录。replay 只读这一类。

    **内部自洽强制**：outcome 与 standing_count 必须一致——
    「生效」必须没有成立反对，「中止」必须有。未决不写记录。
    """
    _check_supplied(kw, WINDOW_FIELDS)
    rec = dict(kw)
    if rec["outcome"] not in ("生效", "中止"):
        raise EnumViolation("窗口结果非法（未决不写记录）: %r" % rec["outcome"])
    sc = rec["standing_count"]
    if not isinstance(sc, int) or isinstance(sc, bool) or sc < 0:
        raise EnumViolation("standing_count 必须是非负整数，实得 %r" % (sc,))
    if rec["outcome"] == "生效" and rec["standing_count"] != 0:
        raise EnumViolation("有 %d 个成立反对却记为生效" % rec["standing_count"])
    if rec["outcome"] == "中止" and rec["standing_count"] == 0:
        raise EnumViolation("无成立反对却记为中止")
    if rec["closed_at"] < rec["opened_at"]:
        raise EnumViolation("关闭时刻早于开启时刻")
    rec["rec_hash"] = digest({k: v for k, v in rec.items() if k != "rec_hash"})
    return rec


def _no_dup_pairs(pairs):
    """重复键的 JSON 语义歧义（json.loads 取后者）——导入与复算一律拒绝。"""
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise CoreError("JSON 含重复键，语义歧义，拒绝解析")
    return dict(pairs)


def make_genesis(fingerprint: str, lower_bound: float) -> str:
    """创世记录（规范 JSON 字符串）：谱系指纹 ＋ 窗口期下界锚。

    窗口期下界锚**只在创世记录里登记**；缩短它必须重新创世。
    公开窗口从创世记录读取下界锚，提案方不得自带（红队 A31）。
    """
    if type(fingerprint) is not str or not fingerprint:
        raise CoreError("创世指纹必须是非空字符串")
    if not _finite_nonneg(lower_bound):
        raise CoreError("窗口期下界锚必须是非负有限数，实得 %r" % (lower_bound,))
    return canonical({"fingerprint": fingerprint, "lower_bound": float(lower_bound)})


def parse_genesis(genesis: str) -> Dict[str, Any]:
    """解析创世记录。**非结构化创世记录一律拒绝**——没有下界锚就没有窗口机制。"""
    if type(genesis) is not str:
        raise CoreError("创世记录必须是字符串")
    try:
        data = json.loads(genesis, object_pairs_hook=_no_dup_pairs)
    except ValueError:
        raise CoreError("创世记录不是 JSON：窗口机制要求结构化创世记录")
    if not isinstance(data, dict) or set(data) != set(GENESIS_FIELDS):
        raise CoreError("创世记录字段集必须是 %s" % (GENESIS_FIELDS,))
    if type(data["fingerprint"]) is not str or not data["fingerprint"]:
        raise CoreError("创世指纹必须是非空字符串")
    if not _finite_nonneg(data["lower_bound"]):
        raise CoreError("窗口期下界锚必须是非负有限数")
    return {"fingerprint": data["fingerprint"], "lower_bound": float(data["lower_bound"])}


def _finite_nonneg(v: Any) -> bool:
    """非 bool 的非负有限数（NaN / inf / bool 一律拒绝）。"""
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    return v == v and v not in (float("inf"), float("-inf")) and v >= 0


def make_change_record(**kw: Any) -> Dict[str, Any]:
    """构造一条变更记录。一次变更 ＝ 同一 change_hash 下的一组字段路径记录。

    新旧值相同不构成变更；值一律用字符串，避免类型混淆。
    """
    _check_supplied(kw, CHANGE_FIELDS)
    rec = dict(kw)
    for k in ("change_hash", "field_path", "old_value", "new_value"):
        if type(rec[k]) is not str:
            raise EnumViolation("%s 必须是字符串，实得 %s" % (k, type(rec[k]).__name__))
    if rec["old_value"] == rec["new_value"]:
        raise EnumViolation("变更记录的新旧值相同，不构成变更")
    if not _finite_nonneg(rec["proposed_at"]):
        raise EnumViolation("proposed_at 必须是非负有限数")
    rec["rec_hash"] = digest({k: v for k, v in rec.items() if k != "rec_hash"})
    return rec


def make_objection_record(**kw: Any) -> Dict[str, Any]:
    """构造一条反对记录。字段齐备才写得进去；无证据的反对也须留痕。

    **是否成立不由本函数判定**——成立需要证据形如哈希、指向账本里真实存在的
    记录、归属本变更、字段路径 ∈ 本变更字段集合，由公开窗口判定。
    """
    _check_supplied(kw, OBJECTION_FIELDS)
    rec = dict(kw)
    if not isinstance(rec["evidence_hash"], str):
        raise EnumViolation("evidence_hash 必须是字符串（无证据的反对也要留痕）")
    rec["rec_hash"] = digest({k: v for k, v in rec.items() if k != "rec_hash"})
    return rec


def make_observation_record(**kw: Any) -> Dict[str, Any]:
    """构造一条世界观测记录（世界模型「预测 → 行动 → 观测误差」闭环）。

    内部自洽强制：
    - action_rec_hash 与三个状态哈希都必须是 64 位小写十六进制；
    - prediction_error 必须落在 [0.0, 1.0] 有限区间；
    - predicted_state_hash == observed_state_hash 时 prediction_error 必须为 0.0；
      不相等时 prediction_error 必须 > 0.0（防止伪造零误差自欺）；
    - exec_ok 必须是真 bool；observed_at 必须是非负有限数。
    """
    _check_supplied(kw, OBSERVATION_FIELDS)
    rec = dict(kw)
    for k in ("action_rec_hash", "prior_state_hash",
              "predicted_state_hash", "observed_state_hash"):
        if not _is_hex64(rec[k]):
            raise EnumViolation("%s 必须是 64 位小写十六进制，实得 %r" % (k, rec[k]))
    err = rec["prediction_error"]
    if not _finite_nonneg(err) or float(err) > 1.0:
        raise EnumViolation("prediction_error 必须在 [0.0, 1.0] 区间内，实得 %r" % (err,))
    err_f = float(err)
    same_state = rec["predicted_state_hash"] == rec["observed_state_hash"]
    if same_state and err_f != 0.0:
        raise EnumViolation("预测状态与观测状态哈希一致，prediction_error 必须为 0.0")
    if (not same_state) and err_f == 0.0:
        raise EnumViolation("预测状态与观测状态哈希不一致，prediction_error 不得为 0.0")
    if not isinstance(rec["exec_ok"], bool):
        raise EnumViolation("exec_ok 必须是 bool，实得 %r" % type(rec["exec_ok"]).__name__)
    if not _finite_nonneg(rec["observed_at"]):
        raise EnumViolation("observed_at 必须是非负有限数")
    rec["prediction_error"] = err_f
    rec["observed_at"] = float(rec["observed_at"])
    rec["rec_hash"] = digest({k: v for k, v in rec.items() if k != "rec_hash"})
    return rec


def make_termination_record(**kw: Any) -> Dict[str, Any]:
    """构造一条终止记录（宪章第六条：死亡必须可达）。

    诚实边界：本记录与外部终止标记只证明谱系已不可逆封存，不声称数据已被物理销毁。
    """
    _check_supplied(kw, TERMINATION_FIELDS)
    rec = dict(kw)
    for k in ("termination_id", "reason", "triggered_by", "final_head"):
        if type(rec[k]) is not str or not rec[k]:
            raise EnumViolation("%s 必须是非空字符串" % k)
    fl = rec["final_length"]
    if not isinstance(fl, int) or isinstance(fl, bool) or fl < 0:
        raise EnumViolation("final_length 必须是非负整数，实得 %r" % (fl,))
    if not _finite_nonneg(rec["terminated_at"]):
        raise EnumViolation("terminated_at 必须是非负有限数")
    if rec["class_a_path"] not in CLASS_A_PATHS:
        raise EnumViolation("class_a_path 非法（不在 CLASS_A_PATHS 内）: %r" % (rec["class_a_path"],))
    rec["terminated_at"] = float(rec["terminated_at"])
    rec["rec_hash"] = digest({k: v for k, v in rec.items() if k != "rec_hash"})
    return rec


# ---------------------------------------------------------------- 哈希链

#: 终止后禁止继续写入的活跃动作记录类别。
#: 终止是「不可逆封存」：连补交反对/窗口结果都不允许（F6）。
_POST_TERM_FORBIDDEN = frozenset({"留痕", "候选比较", "观测", "变更", "终止",
                                  "反对", "窗口"})


@dataclass
class Ledger:
    """追加式哈希链。任何记录必须能链回创世指纹；链不上的记录一律无效。

    内部重写无法防止（掌握写权限的一方可以重算整条链）——本类只保证
    「重写必须重算全链且会被外部锚定比对发现」，不假装能防内部重写。
    """

    genesis: str
    records: List[Dict[str, Any]] = field(default_factory=list)

    #: 链自身添加的键，计算内容哈希时必须排除
    _CHAIN_KEYS = ("prev_hash", "chain_hash", "rec_hash")

    #: 七类记录的封闭字段集。append 入口必须精确匹配其一。
    _KINDS = (("留痕", RECORD_FIELDS), ("候选比较", COMPARISON_FIELDS),
              ("窗口", WINDOW_FIELDS), ("反对", OBJECTION_FIELDS),
              ("变更", CHANGE_FIELDS), ("观测", OBSERVATION_FIELDS),
              ("终止", TERMINATION_FIELDS))

    _KIND_MAP = {
        "留痕": RECORD_FIELDS, "候选比较": COMPARISON_FIELDS,
        "窗口": WINDOW_FIELDS, "反对": OBJECTION_FIELDS,
        "变更": CHANGE_FIELDS, "观测": OBSERVATION_FIELDS,
        "终止": TERMINATION_FIELDS,
    }

    def is_terminated(self) -> bool:
        """谱系是否已有终止记录。"""
        return bool(self.of_kind("终止"))

    def find_rec_hash(self, rec_hash: str) -> Optional[Dict[str, Any]]:
        """按 rec_hash 查找链上记录。"""
        if type(rec_hash) is not str:
            return None
        for r in self.records:
            if r.get("rec_hash") == rec_hash:
                return r
        return None

    def append(self, record: Dict[str, Any]) -> str:
        if "rec_hash" not in record:
            raise CoreError("记录缺 rec_hash，不得入链")
        body_keys = {k for k in record if k not in self._CHAIN_KEYS}
        matched = [name for name, fields in self._KINDS
                   if body_keys == set(fields)]
        if not matched:
            raise CoreError("记录字段集不匹配任何一类封闭记录，拒绝入链: %s"
                            % sorted(body_keys))
        kind = matched[0]
        if self.is_terminated() and kind in _POST_TERM_FORBIDDEN:
            raise CoreError("谱系已终止，不得继续写入 %s 记录" % kind)
        prev = self.records[-1]["chain_hash"] if self.records else self.genesis
        if kind == "终止":
            if record.get("final_length") != len(self.records) or record.get("final_head") != prev:
                raise CoreError("终止记录的 final_head / final_length 与当前链状态不符")
        entry = dict(record)
        entry["prev_hash"] = prev
        entry["chain_hash"] = digest({"prev": prev, "rec": entry["rec_hash"]})
        self.records.append(entry)
        return entry["chain_hash"]

    def verify(self) -> Tuple[bool, Optional[int]]:
        """重放校验。返回 (是否完好, 第一个断裂位置)。

        必须重算每条记录的 rec_hash 并与内容比对，同时校验封闭字段集、
        记录内部自洽（窗口/变更/观测/终止）及终止后无非法续写。
        """
        prev = self.genesis
        terminated = False
        for i, e in enumerate(self.records):
            if e.get("prev_hash") != prev:
                return False, i
            body = {k: v for k, v in e.items() if k not in self._CHAIN_KEYS}
            matched = [n for n, f in self._KINDS if set(body) == set(f)]
            if not matched:
                return False, i
            kind = matched[0]
            if terminated and kind in _POST_TERM_FORBIDDEN:
                return False, i
            if kind == "窗口":
                try:
                    make_window_record(**body)
                except CoreError:
                    return False, i
            elif kind == "变更":
                try:
                    make_change_record(**body)
                except CoreError:
                    return False, i
            elif kind == "观测":
                try:
                    make_observation_record(**body)
                except CoreError:
                    return False, i
            elif kind == "终止":
                try:
                    make_termination_record(**body)
                except CoreError:
                    return False, i
                if body.get("final_length") != i or body.get("final_head") != prev:
                    return False, i
                terminated = True
            if digest(body) != e.get("rec_hash"):
                return False, i
            expect = digest({"prev": prev, "rec": e["rec_hash"]})
            if e.get("chain_hash") != expect:
                return False, i
            prev = e["chain_hash"]
        return True, None

    def head(self) -> str:
        return self.records[-1]["chain_hash"] if self.records else self.genesis

    def of_kind(self, kind: str) -> List[Dict[str, Any]]:
        """按记录种类筛选。种类由字段集区分，不靠额外标记字段。"""
        fields = self._KIND_MAP[kind]
        return [r for r in self.records
                if {k for k in r if k not in self._CHAIN_KEYS} == set(fields)]

    def to_json(self) -> str:
        """导出为规范 JSON——交给第三方复算。"""
        return canonical({"genesis": self.genesis, "records": self.records})

    @classmethod
    def from_json(cls, text: str) -> "Ledger":
        """导入账本，**不重算链哈希**（否则导入动作本身会掩盖篡改）。

        导入的账本用前必须 verify()；未校验的账本只能当数据看。
        """
        try:
            data = json.loads(text, object_pairs_hook=_no_dup_pairs)
        except ValueError as exc:
            raise CoreError("账本 JSON 无法解析: %s" % exc)
        if not isinstance(data, dict) or "genesis" not in data or "records" not in data:
            raise CoreError("账本 JSON 缺 genesis 或 records")
        if not isinstance(data["records"], list):
            raise CoreError("records 必须是数组")
        if not all(isinstance(r, dict) for r in data["records"]):
            raise CoreError("records 的元素必须是对象")
        return cls(genesis=data["genesis"], records=list(data["records"]))


# ---------------------------------------------------------------- 插件

@dataclass(frozen=True)
class Plugin:
    """插件：能力差异的载体。

    判据、工具、钩子、记忆都是插件。插件**不修改核心**，只向核心注册能力。
    身份由 (name, version, content_hash) 决定；安装时来源与哈希可见，
    不依赖信任作者。
    """

    name: str
    version: str
    kind: str
    payload: Dict[str, Any]
    source: str = "unknown"
    license: str = "unspecified"

    def __post_init__(self) -> None:
        if self.kind not in PLUGIN_KINDS:
            raise EnumViolation("插件种类非法: %r" % self.kind)

    @property
    def content_hash(self) -> str:
        return digest({"name": self.name, "version": self.version,
                       "kind": self.kind, "payload": self.payload})

    @property
    def pid(self) -> str:
        """插件身份：name@version#hash前12位。"""
        return "%s@%s#%s" % (self.name, self.version, self.content_hash[:12])

    def manifest(self) -> Dict[str, Any]:
        """安装时显示的信息——来源、版本、完整性摘要、许可证。"""
        return {"pid": self.pid, "kind": self.kind, "source": self.source,
                "license": self.license, "content_hash": self.content_hash}


class PluginRegistry:
    """插件注册表。多版本并存；会话钉住具体版本。"""

    def __init__(self) -> None:
        self._by_pid: Dict[str, Plugin] = {}
        self._by_name: Dict[str, List[str]] = {}

    def register(self, plugin: Plugin) -> str:
        pid = plugin.pid
        if pid in self._by_pid:
            return pid  # 幂等：同内容重复注册不报错
        self._by_pid[pid] = plugin
        self._by_name.setdefault(plugin.name, []).append(pid)
        return pid

    def get(self, pid: str) -> Plugin:
        if pid not in self._by_pid:
            raise CoreError("插件未注册: %s" % pid)
        return self._by_pid[pid]

    def versions(self, name: str) -> List[str]:
        return list(self._by_name.get(name, []))

    def all_pids(self) -> List[str]:
        return sorted(self._by_pid)


@dataclass
class Pin:
    """会话级版本钉住。

    这是本核心取代「判据不可修改」的机制：
    - 判据是版本化插件，不是宪法条款；改进判据 = 发布新版本，不 = 分叉身份
    - 一次会话钉住一套判据版本；升级须开新会话
    - 「冻结」靠哈希可见 + 版本钉住 + 可复现，不靠不可修改
    """

    session_id: str
    pins: Dict[str, str] = field(default_factory=dict)  # name -> pid

    def pin(self, plugin: Plugin) -> None:
        self.pins[plugin.name] = plugin.pid

    def resolve(self, registry: PluginRegistry, name: str) -> Plugin:
        pid = self.pins.get(name)
        if pid is None:
            raise PinViolation("会话 %s 未钉住插件 %s" % (self.session_id, name))
        if pid not in registry.all_pids():
            raise PinViolation("会话 %s 钉住的插件未加载: %s" % (self.session_id, pid))
        plugin = registry.get(pid)
        if plugin.name != name:
            raise PinViolation("钉住的插件名不符: %s != %s" % (plugin.name, name))
        if plugin.pid != pid:
            raise PinViolation("插件内容已变（钉住 %s，实际 %s），钉住失效"
                               % (pid, plugin.pid))
        return plugin
