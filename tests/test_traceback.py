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
