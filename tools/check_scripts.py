# -*- coding: utf-8 -*-
"""摄像头端脚本的离线预检（PC，不需要相机）。

跑一遍能抓出三类"上机才会炸"的问题：

1. 语法错误（compile）
2. 名字未定义（NameError 的静态版）——例如删了常量但 print 里还在用；
3. CSV 列数不一致——03/04/ball_app 的表头和数据行字段数必须相等。

用法：
    python tools\\check_scripts.py
退出码 0 表示全部通过。
"""

import ast
import builtins
import glob
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
OPENMV = os.path.join(ROOT, "openmv")

BUILTINS = set(dir(builtins))


def _undefined_globals(src, path):
    """返回 [(作用域名, 名字)]：在全局作用域被读、但模块里既没定义也没导入的名字。"""
    try:
        import symtable
    except ImportError:
        return []

    try:
        st = symtable.symtable(src, path, "exec")
    except SyntaxError:
        return []

    module_names = {s.get_name() for s in st.get_symbols()}
    bad = []

    def walk(table):
        for sym in table.get_symbols():
            name = sym.get_name()
            if sym.is_global() and not sym.is_assigned() and not sym.is_imported():
                if name not in module_names and name not in BUILTINS:
                    bad.append((table.get_name(), name))
        for child in table.get_children():
            walk(child)

    walk(st)
    return sorted(set(bad))


def _scan_files():
    files = sorted(glob.glob(os.path.join(OPENMV, "*.py")))
    files += sorted(glob.glob(os.path.join(OPENMV, "lib", "*.py")))
    return files


def _own_scope_nodes(fn):
    """遍历函数体，但不进入嵌套函数/类（它们有自己的作用域）。"""
    stack = list(getattr(fn, "body", []))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.Lambda, ast.ClassDef)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _used_before_assignment(src, path):
    """函数内"先读后赋值"的局部变量：运行时会 NameError / UnboundLocalError。

    典型场景：`import ball_vision as v`，函数后面又写 `v = sum/count`
    （把 v 当像素纵坐标），于是整个函数里的 v 都变成局部变量，
    函数开头那句 v.init_camera() 直接炸。compile() 查不出来，只有跑才炸。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []

    problems = []
    for fn in [n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        declared = set()
        stores = {}
        loads = {}
        for node in _own_scope_nodes(fn):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                declared.update(node.names)
            elif isinstance(node, ast.Name):
                if isinstance(node.ctx, ast.Store):
                    cur = stores.get(node.id)
                    if cur is None or node.lineno < cur:
                        stores[node.id] = node.lineno
                elif isinstance(node.ctx, ast.Load):
                    cur = loads.get(node.id)
                    if cur is None or node.lineno < cur:
                        loads[node.id] = node.lineno
        for name, ln in loads.items():
            st = stores.get(name)
            if st is None or name in declared:
                continue
            if ln < st:
                problems.append((fn.name, name, ln, st))
    return sorted(problems)


def _check_syntax_and_names(files):
    problems = 0
    for path in files:
        name = os.path.basename(path)
        src = io.open(path, encoding="utf-8").read()
        try:
            compile(src, path, "exec")
        except SyntaxError as err:
            print("FAIL  %-26s 语法: %s" % (name, err))
            problems += 1
            continue
        for scope, sym in _undefined_globals(src, path):
            print("FAIL  %-26s 未定义的名字 %r（在 %s 里）" % (name, sym, scope))
            problems += 1
        for scope, sym, ln, st in _used_before_assignment(src, path):
            print("FAIL  %-26s 局部变量 %r 在第 %d 行使用，但第 %d 行才赋值（在 %s 里）"
                  % (name, sym, ln, st, scope))
            problems += 1
    return problems


def _count_specifiers(fmt):
    return len(re.findall(r"%[-+ 0-9.]*[dfsxXeEgGc]", fmt))


def _check_csv(files):
    """表头字段数 == 数据行的字段数（含 '0,0,0,...' 那种字面量行）。"""
    problems = 0
    for path in files:
        name = os.path.basename(path)
        src = io.open(path, encoding="utf-8").read()
        headers = [ln for ln in src.splitlines() if ln.strip().startswith('print("t_ms')]
        if not headers:
            continue
        want = None
        for line in headers:
            want = len(line.split('"')[1].split(","))
            break
        # 所有以 %d,%.1f 开头的数据行格式串
        for fmt in re.findall(r'"(%[^"\n]*)"\s*%', src):
            if not fmt.startswith("%d,%.1f"):
                continue
            n_spec = _count_specifiers(fmt)
            try:
                row = fmt % tuple([1] * n_spec)
            except Exception as err:  # noqa: BLE001
                print("FAIL  %-26s CSV 格式串无法求值: %s" % (name, err))
                problems += 1
                continue
            got = len(row.split(","))
            if got != want:
                print("FAIL  %-26s CSV 列数 %d != 表头 %d" % (name, got, want))
                problems += 1
    return problems


def main():
    files = _scan_files()
    if not files:
        print("没有找到 openmv 脚本：", OPENMV)
        return 1

    print("检查 %d 个文件（%s）" % (len(files), OPENMV))
    problems = _check_syntax_and_names(files)
    problems += _check_csv(files)

    print("-" * 52)
    if problems:
        print("%d 个问题" % problems)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
