# -*- coding: utf-8 -*-
"""代码层构建期检查。

这些是三轮红队反复抓到的问题在代码层的对应物：
1. 枚举单源——同一份枚举不得在两处各写一遍
2. 派生字段守卫——派生字段不得出现在任何输入签名里
3. 字段集一致——声明的必填集与实际校验的必填集必须相同
"""
from __future__ import annotations

import ast
import os
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

FAILS = []
CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


def _walk(root):
    for base, _dirs, files in os.walk(root):
        if "__pycache__" in base:
            continue
        # 检查器自身含被检查的字符串字面量，必须排除，否则自指误报
        if os.path.basename(base) == "checks":
            continue
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(base, f)


def _parse(path):
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read(), filename=path)


# ---------------------------------------------------------------- 检查

@check("封闭枚举只定义一次")
def _c_enum_single_source(root):
    # 枚举常量名 -> 允许定义它的模块
    enums = {"STEP_KINDS": "silicon_core/__init__.py",
             "QUESTION_TYPES": "silicon_core/__init__.py",
             "EVAL_ROLES": "silicon_core/__init__.py",
             "PLUGIN_KINDS": "silicon_core/__init__.py",
             "TOOL_RISKS": "silicon_core/__init__.py",
             "CLASS_A_PATHS": "silicon_core/__init__.py"}
    for path in _walk(root):
        tree = _parse(path)
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target.id]
            for name in targets:
                if name in enums and rel != enums[name]:
                    FAILS.append("枚举 %s 在 %s 重复定义（权威定义在 %s）"
                                 % (name, rel, enums[name]))


@check("派生字段不得出现在输入签名里")
def _c_derived_not_in_signature(root):
    derived = {"eval_set_role"}
    for path in _walk(root):
        tree = _parse(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            names = [a.arg for a in node.args.args + node.args.kwonlyargs]
            hit = derived & set(names)
            if hit:
                FAILS.append("%s:%s 的签名含派生字段 %s"
                             % (os.path.relpath(path, root), node.name, sorted(hit)))


@check("必填字段集与派生字段集自洽")
def _c_field_sets_match(root):
    sys.path.insert(0, root)
    try:
        from silicon_core import (CHANGE_FIELDS, COMPARISON_FIELDS,  # noqa
                                  OBJECTION_FIELDS, OBSERVATION_FIELDS,
                                  RECORD_FIELDS, TERMINATION_FIELDS,
                                  WINDOW_FIELDS, _DERIVED)
    except Exception as exc:  # noqa: BLE001
        FAILS.append("无法导入字段集: %s" % exc)
        return
    # 派生字段会出现在记录里（由构造器派生），但不得被要求由外部提供——
    # 后者由 _check_supplied 排除，这里只验证它在字段集内、不被误当成必填。
    for d in _DERIVED:
        if d not in RECORD_FIELDS:
            FAILS.append("派生字段 %s 必须出现在 RECORD_FIELDS 中" % d)

    # 三类记录允许共享字段（cost / eval_set_id 等），of_kind 用**子集匹配**区分。
    # 真正要保证的是：每一对类型都各有对方没有的字段，否则子集匹配会互相误判。
    named = [("留痕", set(RECORD_FIELDS)),
             ("候选比较", set(COMPARISON_FIELDS)),
             ("窗口", set(WINDOW_FIELDS)),
             ("反对", set(OBJECTION_FIELDS)),
             ("变更", set(CHANGE_FIELDS)),
             ("观测", set(OBSERVATION_FIELDS)),
             ("终止", set(TERMINATION_FIELDS))]
    for i in range(len(named)):
        for j in range(len(named)):
            if i == j:
                continue
            only_i = named[i][1] - named[j][1]
            if not only_i:
                FAILS.append("记录类型 %s 没有任何 %s 没有的字段——子集匹配无法区分二者"
                             % (named[i][0], named[j][0]))


@check("枚举校验必须引用常量而非字面量")
def _c_enum_checks_use_constants(root):
    literals = {"候选比较", "参数选择", "一次性确认", "阈值标定",
                "Choice", "Score", "Noul", "择优", "确认", "标定"}
    for path in _walk(root):
        src = open(path, encoding="utf-8").read()
        tree = _parse(path)
        rel = os.path.relpath(path, root)
        if rel.endswith("__init__.py"):
            continue  # 权威定义处允许字面量
        for node in ast.walk(tree):
            if not isinstance(node, ast.Raise):
                continue
            seg = ast.get_source_segment(src, node) or ""
            if "EnumViolation" not in seg:
                continue
            # 抛 EnumViolation 时若比较对象是字面量字符串，视为未引用枚举
            if any(('"%s"' % lit) in seg or ("'%s'" % lit) in seg for lit in literals):
                FAILS.append("%s 抛 EnumViolation 时用了字面量，应引用枚举常量" % rel)
                break


@check("沙箱档位判断只有一处实现")
def _c_sandbox_single(root):
    hits = []
    for path in _walk(root):
        src = open(path, encoding="utf-8").read()
        if "allows_class_a" in src and "def allows_class_a" in src:
            hits.append(os.path.relpath(path, root))
    if len(hits) > 1:
        FAILS.append("allows_class_a 在多处定义: %s" % hits)


# ---------------------------------------------------------------- 入口

def main(root="."):
    for name, fn in CHECKS:
        try:
            fn(root)
        except Exception as exc:  # noqa: BLE001
            FAILS.append("检查 %s 自身异常: %s" % (name, exc))
    print("运行 %d 项构建期检查" % len(CHECKS))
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
    sys.exit(main(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
