# -*- coding: utf-8 -*-
"""显式世界状态图谱、状态补丁与预测误差度量。

用带内容哈希的不可变结构化世界状态（实体、关系、事实、不确定度）替代纯文本对话历史，
为「预测状态 vs 观测状态」提供确定性、第三方可复算的预测误差信号。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from silicon_core import CoreError, canonical, digest

__all__ = [
    "Entity", "Relation", "StatePatch", "StatePrediction", "WorldState",
    "compute_prediction_error",
]


def _check_json_scalar(v: Any, label: str) -> None:
    if isinstance(v, float) and not math.isfinite(v):
        raise CoreError("%s 不得包含 NaN 或 Inf" % label)


@dataclass(frozen=True)
class Entity:
    """世界中的显式实体节点。"""

    entity_id: str
    kind: str
    attrs: Tuple[Tuple[str, Any], ...] = ()

    @classmethod
    def make(cls, entity_id: str, kind: str,
             attrs: Optional[Dict[str, Any]] = None) -> "Entity":
        if type(entity_id) is not str or not entity_id:
            raise CoreError("entity_id 必须是非空字符串")
        if type(kind) is not str or not kind:
            raise CoreError("entity.kind 必须是非空字符串")
        items = []
        for k, v in sorted((attrs or {}).items()):
            _check_json_scalar(v, "entity.attrs[%s]" % k)
            items.append((str(k), v))
        return cls(entity_id=entity_id, kind=kind, attrs=tuple(items))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "kind": self.kind,
            "attrs": {k: v for k, v in self.attrs},
        }


@dataclass(frozen=True)
class Relation:
    """世界中的有向因果/结构关系边。"""

    src: str
    rel: str
    dst: str
    weight: float = 1.0

    def __post_init__(self) -> None:
        if not (type(self.src) is str and self.src
                and type(self.rel) is str and self.rel
                and type(self.dst) is str and self.dst):
            raise CoreError("Relation 的 src / rel / dst 必须是非空字符串")
        if isinstance(self.weight, bool) or not isinstance(self.weight, (int, float)) \
                or not math.isfinite(self.weight):
            raise CoreError("Relation.weight 必须是有限数")

    def key(self) -> Tuple[str, str, str]:
        return (self.src, self.rel, self.dst)

    def to_dict(self) -> Dict[str, Any]:
        return {"src": self.src, "rel": self.rel, "dst": self.dst,
                "weight": float(self.weight)}


@dataclass(frozen=True)
class StatePatch:
    """结构化状态转移增量（可由世界模型预测或环境观测产生）。"""

    set_facts: Tuple[Tuple[str, Any], ...] = ()
    remove_facts: Tuple[str, ...] = ()
    set_entities: Tuple[Entity, ...] = ()
    remove_entities: Tuple[str, ...] = ()
    add_relations: Tuple[Relation, ...] = ()
    remove_relations: Tuple[Tuple[str, str, str], ...] = ()
    set_uncertainties: Tuple[Tuple[str, float], ...] = ()

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]] = None) -> "StatePatch":
        d = data or {}
        facts = tuple(sorted((str(k), v) for k, v in (d.get("set_facts") or {}).items()))
        for k, v in facts:
            _check_json_scalar(v, "set_facts[%s]" % k)
        rem_facts = tuple(sorted(str(x) for x in (d.get("remove_facts") or ())))
        ents = []
        for e in (d.get("set_entities") or ()):
            if isinstance(e, Entity):
                ents.append(e)
            elif isinstance(e, dict):
                ents.append(Entity.make(e["entity_id"], e["kind"], e.get("attrs")))
            else:
                raise CoreError("set_entities 元素必须是 Entity 或 dict")
        rem_ents = tuple(sorted(str(x) for x in (d.get("remove_entities") or ())))
        rels = []
        for r in (d.get("add_relations") or ()):
            if isinstance(r, Relation):
                rels.append(r)
            elif isinstance(r, dict):
                rels.append(Relation(r["src"], r["rel"], r["dst"], float(r.get("weight", 1.0))))
            else:
                raise CoreError("add_relations 元素必须是 Relation 或 dict")
        rem_rels = tuple(sorted(
            (str(x[0]), str(x[1]), str(x[2])) for x in (d.get("remove_relations") or ())
        ))
        uncs = []
        for k, v in sorted((d.get("set_uncertainties") or {}).items()):
            if isinstance(v, bool) or not isinstance(v, (int, float)) \
                    or not math.isfinite(v) or not (0.0 <= float(v) <= 1.0):
                raise CoreError("uncertainty 必须在 [0.0, 1.0] 区间内: %s=%r" % (k, v))
            uncs.append((str(k), float(v)))
        return cls(
            set_facts=facts,
            remove_facts=rem_facts,
            set_entities=tuple(sorted(ents, key=lambda x: x.entity_id)),
            remove_entities=rem_ents,
            add_relations=tuple(sorted(rels, key=lambda x: x.key())),
            remove_relations=rem_rels,
            set_uncertainties=tuple(uncs),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "set_facts": {k: v for k, v in self.set_facts},
            "remove_facts": list(self.remove_facts),
            "set_entities": [e.to_dict() for e in self.set_entities],
            "remove_entities": list(self.remove_entities),
            "add_relations": [r.to_dict() for r in self.add_relations],
            "remove_relations": [list(x) for x in self.remove_relations],
            "set_uncertainties": {k: v for k, v in self.set_uncertainties},
        }


@dataclass(frozen=True)
class WorldState:
    """不可变、版本化、带确定性内容指纹的世界状态快照。"""

    entities: Tuple[Entity, ...] = ()
    relations: Tuple[Relation, ...] = ()
    facts: Tuple[Tuple[str, Any], ...] = ()
    uncertainties: Tuple[Tuple[str, float], ...] = ()
    version: int = 0
    parent_hash: str = ""

    @classmethod
    def create(
        cls,
        *,
        facts: Optional[Dict[str, Any]] = None,
        entities: Iterable[Entity] = (),
        relations: Iterable[Relation] = (),
        uncertainties: Optional[Dict[str, float]] = None,
        version: int = 0,
        parent_hash: str = "",
    ) -> "WorldState":
        f_items = []
        for k, v in sorted((facts or {}).items()):
            _check_json_scalar(v, "facts[%s]" % k)
            f_items.append((str(k), v))
        u_items = []
        for k, v in sorted((uncertainties or {}).items()):
            if isinstance(v, bool) or not isinstance(v, (int, float)) \
                    or not math.isfinite(v) or not (0.0 <= float(v) <= 1.0):
                raise CoreError("uncertainty 必须在 [0.0, 1.0]: %s=%r" % (k, v))
            u_items.append((str(k), float(v)))
        ent_sorted = tuple(sorted(entities, key=lambda e: e.entity_id))
        rel_sorted = tuple(sorted(relations, key=lambda r: r.key()))
        return cls(
            entities=ent_sorted,
            relations=rel_sorted,
            facts=tuple(f_items),
            uncertainties=tuple(u_items),
            version=int(version),
            parent_hash=str(parent_hash),
        )

    def facts_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in self.facts}

    def entities_dict(self) -> Dict[str, Entity]:
        return {e.entity_id: e for e in self.entities}

    def relations_dict(self) -> Dict[Tuple[str, str, str], Relation]:
        return {r.key(): r for r in self.relations}

    def uncertainties_dict(self) -> Dict[str, float]:
        return {k: v for k, v in self.uncertainties}

    def content_dict(self) -> Dict[str, Any]:
        """状态语义本体（不含 version / parent_hash），用于跨分支比较预测与观测是否一致。"""
        return {
            "entities": [e.to_dict() for e in self.entities],
            "relations": [r.to_dict() for r in self.relations],
            "facts": {k: v for k, v in self.facts},
            "uncertainties": {k: v for k, v in self.uncertainties},
        }

    def to_dict(self) -> Dict[str, Any]:
        d = self.content_dict()
        d["version"] = self.version
        d["parent_hash"] = self.parent_hash
        return d

    @property
    def state_hash(self) -> str:
        """确定性 64 位状态内容哈希（语义完全一致的状态必得同一哈希）。"""
        return digest(self.content_dict())

    def apply(self, patch: StatePatch) -> "WorldState":
        """应用结构化补丁，返回下一版本不可变状态。"""
        f_map = self.facts_dict()
        for k in patch.remove_facts:
            f_map.pop(k, None)
        for k, v in patch.set_facts:
            f_map[k] = v

        e_map = self.entities_dict()
        for eid in patch.remove_entities:
            e_map.pop(eid, None)
        for e in patch.set_entities:
            e_map[e.entity_id] = e

        r_map = self.relations_dict()
        for rk in patch.remove_relations:
            r_map.pop(rk, None)
        for r in patch.add_relations:
            r_map[r.key()] = r

        u_map = self.uncertainties_dict()
        for k, v in patch.set_uncertainties:
            u_map[k] = v

        return WorldState.create(
            facts=f_map,
            entities=e_map.values(),
            relations=r_map.values(),
            uncertainties=u_map,
            version=self.version + 1,
            parent_hash=self.state_hash,
        )


@dataclass(frozen=True)
class StatePrediction:
    """动作执行前的世界转移预测。"""

    prior_state_hash: str
    expected_patch: StatePatch
    predicted_state: WorldState
    confidence: float
    rationale: str = ""

    @property
    def predicted_state_hash(self) -> str:
        return self.predicted_state.state_hash


def _value_distance(a: Any, b: Any) -> float:
    """标量/结构的归一化距离 [0.0, 1.0]。"""
    if a == b and type(a) is type(b):
        return 0.0
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) \
            and not isinstance(a, bool) and not isinstance(b, bool):
        denom = max(abs(float(a)), abs(float(b)), 1.0)
        return min(1.0, abs(float(a) - float(b)) / denom)
    return 1.0


def compute_prediction_error(
    predicted: WorldState, observed: WorldState
) -> Tuple[float, Dict[str, Any]]:
    """计算预测状态与观测状态之间的确定性结构误差，严格落在 [0.0, 1.0]。

    数学不变量（与 L0 `make_observation_record` 自洽约束完全对齐）：
    - `predicted.state_hash == observed.state_hash` ⟺ `error == 0.0`
    - `predicted.state_hash != observed.state_hash` ⟺ `0.0 < error <= 1.0`
    """
    if predicted.state_hash == observed.state_hash:
        return 0.0, {"fact_diffs": {}, "entity_diffs": [], "relation_diffs": [],
                     "uncertainty_diffs": {}}

    pf, of = predicted.facts_dict(), observed.facts_dict()
    pe, oe = predicted.entities_dict(), observed.entities_dict()
    pr, or_ = predicted.relations_dict(), observed.relations_dict()
    pu, ou = predicted.uncertainties_dict(), observed.uncertainties_dict()

    total_slots = 0
    total_err = 0.0

    fact_diffs: Dict[str, Dict[str, Any]] = {}
    for k in sorted(set(pf) | set(of)):
        total_slots += 1
        if k not in pf or k not in of:
            total_err += 1.0
            fact_diffs[k] = {"predicted": pf.get(k), "observed": of.get(k), "err": 1.0}
        else:
            d = _value_distance(pf[k], of[k])
            if d > 0.0:
                total_err += d
                fact_diffs[k] = {"predicted": pf[k], "observed": of[k], "err": round(d, 6)}

    entity_diffs: List[str] = []
    for eid in sorted(set(pe) | set(oe)):
        total_slots += 1
        if eid not in pe or eid not in oe or pe[eid].to_dict() != oe[eid].to_dict():
            total_err += 1.0
            entity_diffs.append(eid)

    rel_diffs: List[str] = []
    for rk in sorted(set(pr) | set(or_)):
        total_slots += 1
        if rk not in pr or rk not in or_ or pr[rk].to_dict() != or_[rk].to_dict():
            total_err += 1.0
            rel_diffs.append("%s->%s->%s" % rk)

    unc_diffs: Dict[str, Dict[str, float]] = {}
    for uk in sorted(set(pu) | set(ou)):
        total_slots += 1
        if uk not in pu or uk not in ou:
            total_err += 1.0
            unc_diffs[uk] = {"predicted": pu.get(uk, -1.0), "observed": ou.get(uk, -1.0)}
        else:
            d = abs(pu[uk] - ou[uk])
            if d > 0.0:
                total_err += min(1.0, d)
                unc_diffs[uk] = {"predicted": pu[uk], "observed": ou[uk]}

    raw = (total_err / total_slots) if total_slots > 0 else 1.0
    # 哈希不等时保底正误差，确保与 L0 观测记录自洽约束严格一致
    err = max(1e-6, min(1.0, round(raw, 6)))
    return err, {
        "fact_diffs": fact_diffs,
        "entity_diffs": entity_diffs,
        "relation_diffs": rel_diffs,
        "uncertainty_diffs": unc_diffs,
    }
