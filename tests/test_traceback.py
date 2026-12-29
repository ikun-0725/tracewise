import traceback

from tracewise.demo_model import _names
from tracewise.traceback_parser import (
    distribution_candidate,
    import_path,
    module_attribute,
    parse_traceback,
)


def test_parser_extracts_exception_and_frames():
    trace = """Traceback (most recent call last):
  File "C:\\demo\\src\\service.py", line 8, in create
    build()
ImportError: cannot import name 'ClientConfig' from 'demo_core'
"""
    parsed = parse_traceback(trace)
    assert parsed.exception_type == "ImportError"
    assert "ClientConfig" in parsed.message
    assert parsed.frames[-1].path.endswith("service.py")
    assert parsed.frames[-1].line == 8


def test_parser_redacts_common_secrets():
    parsed = parse_traceback("ValueError: api_key=sk-abcdefghijklmnopqrstuvwxyz123456")
    assert "abcdefghijklmnopqrstuvwxyz" not in parsed.excerpt
    assert "[REDACTED]" in parsed.excerpt


def test_import_path_keeps_submodules_and_maps_distributions():
    """ModuleNotFoundError 保留完整路径，候选发行名只取顶级名并映射。"""
    trace = {"exception_type": "ModuleNotFoundError", "message": "No module named 'yaml.nodes'"}
    assert import_path(trace) == "yaml.nodes"
    assert distribution_candidate(trace) == "PyYAML"
    image = {"exception_type": "ModuleNotFoundError", "message": "No module named 'PIL.Image'"}
    assert distribution_candidate(image) == "Pillow"
    metrics = {
        "exception_type": "ModuleNotFoundError",
        "message": "No module named 'sklearn.metrics'",
    }
    assert distribution_candidate(metrics) == "scikit-learn"


def test_attribute_message_keeps_failed_name_and_suggestion_separate():
    """属性异常分开保存原失败属性与拼写提示，不把提示当成失败名。"""
    match = module_attribute("module 'numpy' has no attribute 'aray'. Did you mean: 'array'?")
    assert match and match[1] == "numpy" and match[2] == "aray"
    assert match["suggestion"] == "array"
    plain = module_attribute("'int' object has no attribute 'complex'")
    assert plain is None


def test_names_prioritize_candidate_and_skip_overlong_declarations():
    """异常候选排在最前，超长声明被跳过且不挤掉 12 项内的有效包名。"""
    long_name = "a" * 101
    trace = {"exception_type": "ModuleNotFoundError", "message": "No module named 'numpy.core'"}
    manifest = {
        "requirements": [
            {"name": long_name, "scope": "runtime", "marker": None},
            {"name": "Pillow", "scope": "runtime", "marker": None},
            *({"name": f"pkg{i}", "scope": "runtime", "marker": None} for i in range(20)),
        ]
    }
    names = _names(trace, manifest).split(",")
    assert names[0] == "numpy"
    assert "pillow" in names
    assert long_name not in names
    assert len(names) <= 12


def test_chained_exceptions_keep_frames_for_final_error():
    trace = """Traceback (most recent call last):
  File "old.py", line 3, in old_call
ValueError: first failure

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "new.py", line 8, in new_call
ModuleNotFoundError: No module named 'current'
"""
    parsed = parse_traceback(trace)
    assert parsed.exception_type == "ModuleNotFoundError"
    assert [frame.path for frame in parsed.frames] == ["new.py"]


def test_exception_group_type_is_preserved():
    parsed = parse_traceback("ExceptionGroup: task failures (2 sub-exceptions)")
    assert parsed.exception_type == "ExceptionGroup"
    assert "task failures" in parsed.message


def test_incomplete_last_trace_does_not_reuse_an_earlier_exception():
    parsed = parse_traceback("""Traceback (most recent call last):
ValueError: unrelated
Traceback (most recent call last):
  File "main.py", line 12, in run
""")
    assert parsed.exception_type == "UnknownError"
    assert "unrelated" not in parsed.message
    assert parsed.frames[-1].path == "main.py"


def test_parser_extracts_exception_from_pytest_collection_output():
    trace = """________________ ERROR collecting tests/test_import.py ________________
ImportError while importing test module 'tests/test_import.py'.
Traceback:
  File "tests/test_import.py", line 1, in <module>
    import missing_demo_dependency
E   ModuleNotFoundError: No module named 'missing_demo_dependency'
=========================== short test summary info ===========================
ERROR tests/test_import.py
"""
    parsed = parse_traceback(trace)
    assert parsed.exception_type == "ModuleNotFoundError"
    assert parsed.message == "No module named 'missing_demo_dependency'"
    assert parsed.frames[-1].path == "tests/test_import.py"


def test_parser_extracts_leaf_exception_from_exception_group():
    trace = """  + Exception Group Traceback (most recent call last):
  |   File "main.py", line 4, in <module>
  |     raise ExceptionGroup('imports', [error])
  | ExceptionGroup: imports (1 sub-exception)
  +-+---------------- 1 ----------------
    | Traceback (most recent call last):
    |   File "worker.py", line 8, in load
    |     import missing_demo_dependency
    | ModuleNotFoundError: No module named 'missing_demo_dependency'
    +------------------------------------
"""
    parsed = parse_traceback(trace)
    assert parsed.exception_type == "ModuleNotFoundError"
    assert parsed.message == "No module named 'missing_demo_dependency'"
    assert parsed.group_type == "ExceptionGroup"
    assert parsed.as_dict()["group_type"] == "ExceptionGroup"
    assert [frame.path for frame in parsed.frames] == ["worker.py"]


def test_group_leaf_without_trace_does_not_inherit_sibling_frames():
    parsed = parse_traceback("""  + Exception Group Traceback (most recent call last):
  | ExceptionGroup: errors (2 sub-exceptions)
  +-+---------------- 1 ----------------
    | Traceback (most recent call last):
    |   File "previous.py", line 1, in run
    | ValueError: previous
    +---------------- 2 ----------------
    | ImportError: last
    +------------------------------------
""")
    assert parsed.group_type == "ExceptionGroup"
    assert parsed.exception_type == "ImportError"
    assert parsed.frames == []


def test_chained_exception_after_group_is_not_a_group_member():
    parsed = parse_traceback("""ExceptionGroup: previous (1 sub-exception)

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "after.py", line 1, in run
ImportError: last
""")
    assert parsed.group_type is None
    assert parsed.exception_type == "ImportError"


def test_windows_pytest_frames_and_multiple_collection_failures():
    parsed = parse_traceback(r"""Traceback:
tests\test_previous.py:3: in <module>
E   ImportError: previous
Traceback:
C:\Program Files\Python314\Lib\importlib\__init__.py:88: in import_module
tests\test_cli.py:5: in <module>
E   ModuleNotFoundError: No module named 'typer'
ERROR tests/test_cli.py
""")
    assert parsed.message == "No module named 'typer'"
    assert [(f.path, f.line) for f in parsed.frames] == [
        (r"C:\Program Files\Python314\Lib\importlib\__init__.py", 88),
        (r"tests\test_cli.py", 5),
    ]


def test_nested_group_preserves_plain_exception_message():
    inner = ExceptionGroup("inner", [Exception("last failure")])
    group = ExceptionGroup("outer", [ImportError("previous"), inner])
    parsed = parse_traceback("".join(traceback.format_exception(group)))
    assert parsed.group_type == "ExceptionGroup"
    assert (parsed.exception_type, parsed.message) == ("Exception", "last failure")
    assert not parsed.frames


def test_trace_limits_do_not_invent_a_shorter_type_or_path():
    raw = "".join(f'File "file{i}.py", line 1, in run\n' for i in range(32))
    data = parse_traceback(raw + "X" * 500 + "Error: failed").as_dict()
    assert data["exception_type"] == "UnknownError" and data["type_omitted"]
    assert data["omitted_frames"] == 2 and data["frames"][0]["path"] == "file2.py"
    assert "message_truncated" not in parse_traceback("ValueError: " + "a" * 1500).as_dict()


def test_attribute_error_keeps_interpreter_spelling_suggestion():
    parsed = parse_traceback(
        "AttributeError: module 'numpy' has no attribute 'aray'. Did you mean: 'array'?"
    )
    data = parsed.as_dict()
    assert import_path(data) == "numpy"
    assert distribution_candidate(data) == "numpy"
    assert "Did you mean: 'array'?" in parsed.message
