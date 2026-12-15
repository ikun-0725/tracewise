from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import typer
from dotenv import dotenv_values
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import FIXTURE
from .agent import build_live_model, run_diagnosis
from .demo_model import LocalPolicy
from .report import summary
from .safety import MAX_TRACEBACK_CHARS, Project, sensitive

app = typer.Typer(
    no_args_is_help=True, help="栈诊 · Python 导入与依赖故障诊断", add_completion=False
)
CASES = {
    "conflict": (FIXTURE, "lab_environment.json"),
    "compatible": (FIXTURE, "compatible.json"),
    "missing": (FIXTURE.parent / "missing_app", "lab_environment.json"),
}
STATUS = {
    "repeated": "重复工具请求",
    "budget": "超出本轮或总预算",
    "invalid_call": "工具或参数不合规",
    "invalid_report": "报告格式或证据引用无效",
    "model_error": "模型请求失败，请检查服务、网络与配置",
}
ProjectArg = Annotated[
    Path, typer.Option("--project", "-p", exists=True, file_okay=False, help="目标项目目录")
]
TraceArg = Annotated[
    Path, typer.Option("--traceback-file", "-t", exists=True, dir_okay=False, help="UTF-8 异常文本")
]
PythonArg = Annotated[
    Path | None, typer.Option("--python", help="只指定自己信任的 Python；省略则不启动解释器")
]
JsonArg = Annotated[bool, typer.Option("--json", help="输出含工具明细的 JSON，请勿公开敏感内容")]
EnvArg = Annotated[
    Path | None, typer.Option("--env-file", help="显式指定自己的模型配置文件，不自动搜索")
]


def load_case(case):
    if case not in CASES:
        raise typer.BadParameter("可用案例：" + ", ".join(CASES))
    root, filename = CASES[case]
    env = json.loads((root / filename).read_text(encoding="utf-8-sig"))
    return Project.open(root, demo_environment=env), (root / "captured.traceback").read_text(
        encoding="utf-8-sig"
    )


def _inputs(project, traceback_file, python, source):
    try:
        selected = Project.open(project, python, allow_source=source)
        path = traceback_file.resolve(strict=True)
        if sensitive(path) or not path.is_file() or path.stat().st_size > 4 * MAX_TRACEBACK_CHARS:
            raise ValueError
        text = path.read_text(encoding="utf-8-sig")
        if not text.strip() or len(text) > MAX_TRACEBACK_CHARS:
            raise ValueError
    except (ValueError, OSError, RuntimeError) as exc:
        raise typer.BadParameter(
            "请核对项目和解释器，报错必须为非空 UTF-8 文本，最多 60000 字符。"
        ) from exc
    return selected, text


def _live(project, env_file):
    if env_file is not None and not env_file.is_file():
        raise typer.BadParameter("指定的模型配置文件不存在")
    values = dotenv_values(env_file, encoding="utf-8-sig", interpolate=False) if env_file else {}

    def setting(key, default=""):
        return (os.environ.get(key) or values.get(key) or default).strip()

    key = setting("OPENAI_API_KEY")
    if not key:
        typer.echo(
            "No API key configured. 请使用 check / demo，或用 --env-file 指定配置。", err=True
        )
        raise typer.Exit(2)
    model = setting("OPENAI_MODEL", "gpt-4.1-mini")
    base = setting("OPENAI_BASE_URL", "https://api.openai.com/v1")
    try:
        target = urlsplit(base)
        local = target.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not target.hostname
            or target.username
            or target.password
            or target.query
            or target.fragment
            or "\\" in base
            or any(ch.isspace() for ch in base)
            or not (target.scheme == "https" or (local and target.scheme == "http"))
        ):
            raise ValueError
    except ValueError as exc:
        raise typer.BadParameter("模型地址请用 HTTPS，或本机回环 HTTP；勿内嵌凭据。") from exc
    typer.echo(
        f"在线诊断：{model} → {target.scheme}://{target.netloc}\n项目：{project.root}\n"
        f"解释器：{project.python or '未指定'}\n源码：{'开' if project.allow_source else '关'}\n"
        "会发送问题、异常路径和消息、依赖及工具结果，可能计费。请确认可外发。",
        err=True,
    )
    typer.echo("确认发送到上述服务？[y/N] ", err=True, nl=False)
    if sys.stdin.readline().strip().lower() not in {"y", "yes"}:
        raise typer.Exit(1)
    try:
        return build_live_model(model, key, base)
    except Exception as exc:
        typer.echo("模型客户端初始化失败，请检查本地配置。", err=True)
        raise typer.Exit(1) from exc


def _show(result, mode, as_json):
    if as_json:
        typer.echo(json.dumps({"mode": mode, **result}, ensure_ascii=False, indent=2))
    else:
        out = Console(markup=False, highlight=False)
        out.print(Text("栈诊  /  Tracewise", style="bold cyan"), Text(mode, style="yellow"))
        out.print(
            f"{result['rounds']} 轮决策  ·  {result['tool_count']} 次工具调用  ·  "
            f"{result['repairs']} 次报告修正"
        )
        table = Table.grid(padding=(0, 2), expand=True)
        table.add_column(width=3, style="cyan")
        table.add_column(ratio=1)
        for event in result["events"]:
            detail = Text(event["tool"] + "\n", style="dim")
            detail.append(summary(event) + "\n", style="default")
            table.add_row(event["id"], detail)
        out.print(table)
        report = result["report"]
        if report:
            body = Text()
            for key, label in [
                ("hypothesis", "判断"),
                ("verify", "如何验证"),
                ("unknown", "还不能确定"),
            ]:
                body.append(label + "  ", style="bold cyan")
                body.append(report[key] + "\n\n" if key != "unknown" else report[key])
            out.print(
                Panel(
                    body,
                    title="诊断建议",
                    subtitle="依据 " + " · ".join(report["evidence"]),
                    border_style="cyan",
                )
            )
        else:
            out.print(
                "调查未完成：" + STATUS[result["status"]] + "。仅保留以上证据。", style="yellow"
            )
        if "synthetic" in mode:
            out.print("合成案例，未安装依赖或运行示例程序。", style="dim")
    if result["status"] != "complete":
        raise typer.Exit(1)


@app.command()
def demo(
    case: Annotated[
        str, typer.Option("--case", help="conflict / compatible / missing")
    ] = "conflict",
    as_json: JsonArg = False,
    live: Annotated[bool, typer.Option("--live", help="用真实模型调查合成案例")] = False,
    env_file: EnvArg = None,
):
    """离线演示。仅加 --live 并确认后才会请求模型。"""
    project, text = load_case(case)
    model = _live(project, env_file) if live else LocalPolicy(demo=True)
    mode = "LIVE MODEL" if live else "DEMO REPLAY · 离线规则，非自主推理"
    _show(run_diagnosis(project, text, model), mode + " · synthetic / " + case, as_json)


@app.command()
def check(
    project: ProjectArg,
    traceback_file: TraceArg,
    python: PythonArg = None,
    as_json: JsonArg = False,
):
    """离线分析实际文件。使用规则，不访问模型服务。"""
    selected, text = _inputs(project, traceback_file, python, True)
    _show(run_diagnosis(selected, text, LocalPolicy()), "LOCAL · 离线规则", as_json)


@app.command()
def diagnose(
    project: ProjectArg,
    traceback_file: TraceArg,
    python: PythonArg = None,
    question: Annotated[str | None, typer.Option("--question", "-q")] = None,
    source: Annotated[bool, typer.Option("--source", help="允许发送报错帧附近的源码")] = False,
    env_file: EnvArg = None,
    as_json: JsonArg = False,
):
    """在线诊断。需支持原生工具调用的模型和发送前确认。"""
    selected, text = _inputs(project, traceback_file, python, source)
    model = _live(selected, env_file)
    _show(run_diagnosis(selected, text, model, question), "LIVE MODEL · 建议需人工核对", as_json)
