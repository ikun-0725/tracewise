from tracewise.traceback_parser import parse_traceback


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
