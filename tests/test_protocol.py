"""使用 ChatOpenAI 客户端连接本地 HTTP 桩；密钥是测试占位值，不访问外部模型。"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from typer.testing import CliRunner

from tracewise.cli import app
from tracewise.report import DECLARED, ENV, SOURCE, TRACE


def response(turn):
    if turn == 1:
        requests = [(TRACE, {}), (DECLARED, {}), (ENV, {"packages": "Pillow"})]
        calls = [
            {
                "type": "function",
                "id": f"c{i}",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
            for i, (name, args) in enumerate(requests)
        ]
        return {"role": "assistant", "content": None, "tool_calls": calls}
    refs = ["E1", "E2", "E99" if turn == 2 else "E3"]
    report = dict(
        hypothesis="导入路径需要检查", evidence=refs, verify="用原环境复现", unknown="环境未知"
    )
    return {"role": "assistant", "content": json.dumps(report)}


@pytest.fixture
def endpoint(monkeypatch):
    received = []

    class Stub(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, request))
            msg = response(len(received))
            result = {
                "id": "chatcmpl-local",
                "object": "chat.completion",
                "created": 1,
                "model": "stub",
                "choices": [
                    {
                        "index": 0,
                        "message": msg,
                        "finish_reason": "tool_calls" if "tool_calls" in msg else "stop",
                    }
                ],
            }
            body = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Stub) as server:
        monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
        monkeypatch.setenv("OPENAI_API_KEY", "local-test-only")
        monkeypatch.setenv("OPENAI_MODEL", "stub")
        monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
        monkeypatch.delenv("OPENAI_PROXY", raising=False)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield received
        finally:
            server.shutdown()
            worker.join()


def test_no_confirmation_no_client_requests(endpoint):
    result = CliRunner().invoke(app, ["demo", "--live"], input="n\n")
    assert result.exit_code == 1, (result.exception, result.output)
    assert not endpoint


def test_loopback_client_tools_and_one_citation_repair(endpoint, tmp_path):
    trace = tmp_path / "captured.traceback"
    trace.write_text(
        'unrelated-private-log\n  File "main.py", line 1, in run\n'
        "ModuleNotFoundError: No module named 'PIL'\n",
        encoding="utf8",
    )
    (tmp_path / "main.py").write_text("private-source-line", encoding="utf8")
    args = ["diagnose", "-p", str(tmp_path), "-t", str(trace), "--json"]
    result = CliRunner().invoke(app, args, input="y\n")
    assert result.exit_code == 0, (result.exception, result.output)
    payload = json.loads(result.stdout)
    assert payload["repairs"] == 1 and payload["report"]["evidence"] == ["E1", "E2", "E3"]
    assert [path for path, _ in endpoint] == ["/v1/chat/completions"] * 3
    assert SOURCE not in [t["function"]["name"] for t in endpoint[0][1]["tools"]]
    assert "private-source-line" not in str(endpoint) and "unrelated-private-log" not in str(
        endpoint
    )
    observed = [m for m in endpoint[1][1]["messages"] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in observed] == ["c0", "c1", "c2"]
    assert [json.loads(m["content"])["id"] for m in observed] == ["E1", "E2", "E3"]
    assert "Invalid report" in endpoint[2][1]["messages"][-1]["content"]
