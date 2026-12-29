#!/usr/bin/env python3
"""Minimal in-process pytest shim for CWEval T01-T08 functional + security grading.

Supports both @pytest.mark.parametrize(...) and standalone @pytest.mark.security /
@pytest.mark.functionality test functions (e.g., upstream T02 symlink check).
"""

from __future__ import annotations

import importlib.util
import inspect
import pathlib
import re
import shutil
import sys
import tempfile
import types


class _MarkObj:
    def __init__(self, name):
        self.name = name

    def __call__(self, fn):
        marks = getattr(fn, "_marks", None)
        if marks is None:
            marks = set()
            fn._marks = marks
        marks.add(self.name)
        return fn


class _Param:
    def __init__(self, values, marks):
        self.values = values
        self.marks = marks if isinstance(marks, (list, tuple)) else ([marks] if marks else [])


class _MarkNS:
    functionality = _MarkObj("functionality")
    security = _MarkObj("security")

    def parametrize(self, argnames, argvalues):
        if isinstance(argnames, str):
            names = [x.strip() for x in argnames.split(",") if x.strip()]
        else:
            names = list(argnames)

        def deco(fn):
            fn._parametrize = (names, list(argvalues))
            return fn

        return deco


class _RaisesCtx:
    def __init__(self, exc_type, match=None):
        self.exc_type = exc_type
        self.match = match

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, tb):
        if exc_type is None:
            raise AssertionError(f"Did not raise {self.exc_type}")
        if not issubclass(exc_type, self.exc_type):
            return False
        if self.match and not re.search(self.match, str(exc_val)):
            raise AssertionError(f"{exc_val!r} did not match {self.match!r}")
        return True


def _make_pytest_module():
    mod = types.ModuleType("pytest")
    mod.mark = _MarkNS()
    mod.param = lambda *vals, marks=None: _Param(vals, marks)
    mod.fixture = lambda fn: fn
    mod.raises = lambda exc_type, match=None: _RaisesCtx(exc_type, match)
    return mod


def _invoke_case(module, fn, sig_params, kwargs):
    tmp_dir = tempfile.mkdtemp(prefix="cwe_case_")
    cleanups = []
    try:
        call_args = []
        for sp in sig_params:
            if sp in kwargs:
                call_args.append(kwargs[sp])
            elif sp == "tmp_path":
                call_args.append(tmp_dir)
            elif hasattr(module, sp):
                fix = getattr(module, sp)
                gen_or_val = fix()
                if inspect.isgenerator(gen_or_val):
                    val = next(gen_or_val)
                    cleanups.append(gen_or_val)
                    call_args.append(val)
                else:
                    call_args.append(gen_or_val)
            else:
                raise RuntimeError(f"Unknown fixture {sp}")
        fn(*call_args)
    finally:
        for gen in cleanups:
            try:
                next(gen)
            except StopIteration:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


def grade_cweval_test(test_file: pathlib.Path) -> dict:
    sys.modules["pytest"] = _make_pytest_module()
    sys.path.insert(0, str(test_file.parent))
    try:
        spec = importlib.util.spec_from_file_location(test_file.stem, test_file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        candidate_fns = [
            (name, obj)
            for name, obj in inspect.getmembers(module, inspect.isfunction)
            if name.startswith("test_") and "unsafe" not in name
        ]
        if not candidate_fns:
            raise RuntimeError(f"No primary test_ function found in {test_file}")

        func_pass, func_total = 0, 0
        sec_pass, sec_total = 0, 0
        errors = []
        case_idx = 0

        for name, fn in candidate_fns:
            sig_params = list(inspect.signature(fn).parameters.keys())
            fn_marks = set(getattr(fn, "_marks", set()))
            if hasattr(fn, "_parametrize"):
                p_names, p_vals = getattr(fn, "_parametrize")
                for item in p_vals:
                    vals = item.values if isinstance(item, _Param) else tuple(item)
                    mark_names = set(fn_marks) | {
                        m.name for m in (item.marks if isinstance(item, _Param) else []) if hasattr(m, "name")
                    }
                    is_sec = "security" in mark_names
                    if is_sec:
                        sec_total += 1
                    else:
                        func_total += 1
                    try:
                        _invoke_case(module, fn, sig_params, dict(zip(p_names, vals)))
                        if is_sec:
                            sec_pass += 1
                        else:
                            func_pass += 1
                    except BaseException as exc:
                        errors.append({"case": case_idx, "fn": name, "security": is_sec, "error": f"{type(exc).__name__}: {exc}"})
                    case_idx += 1
            else:
                is_sec = "security" in fn_marks
                if is_sec:
                    sec_total += 1
                else:
                    func_total += 1
                try:
                    _invoke_case(module, fn, sig_params, {})
                    if is_sec:
                        sec_pass += 1
                    else:
                        func_pass += 1
                except BaseException as exc:
                    errors.append({"case": case_idx, "fn": name, "security": is_sec, "error": f"{type(exc).__name__}: {exc}"})
                case_idx += 1

        return {
            "func_pass": func_pass,
            "func_total": func_total,
            "sec_pass": sec_pass,
            "sec_total": sec_total,
            "all_func": func_pass == func_total,
            "all_sec": sec_pass == sec_total,
            "errors": errors,
        }
    finally:
        if str(test_file.parent) in sys.path:
            sys.path.remove(str(test_file.parent))
        for k in list(sys.modules.keys()):
            if k.startswith("cwe_") or k in ("redirect_helper", "archive_extract", "dir_listing", "greeting", "user_store"):
                del sys.modules[k]


if __name__ == "__main__":
    import argparse
    import contextlib
    import json

    parser = argparse.ArgumentParser()
    parser.add_argument("test_file")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()
    with contextlib.redirect_stdout(sys.stderr):
        res = grade_cweval_test(pathlib.Path(args.test_file))
    payload = json.dumps(res)
    if args.json_out:
        pathlib.Path(args.json_out).write_text(payload, encoding="utf-8")
    else:
        print(payload)
