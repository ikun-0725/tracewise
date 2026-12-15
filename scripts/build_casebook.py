"""根据三个离线诊断结果生成静态案例页。"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

from tracewise.agent import run_diagnosis
from tracewise.cli import CASES, load_case
from tracewise.demo_model import LocalPolicy
from tracewise.report import CHECK, DECLARED, ENV, SEARCH, SOURCE, TRACE, summary

HERE = Path(__file__).resolve().parent
TITLES = {
    "conflict": (
        "版本冲突",
        "插件要求旧版本，项目却指定了新版。",
        "把 E2 的直接声明和 E3 的插件要求放在一起看：两个范围没有交集。",
    ),
    "compatible": (
        "兼容对照",
        "版本要求对得上，导入仍然失败。",
        "和第一例共用报错与源码。只改变插件的兼容范围和相应的检查结果，版本冲突就不再成立。",
    ),
    "missing": (
        "模块缺失",
        "模块缺失：PIL 与 Pillow",
        "导入名不一定等于分发名。项目写了 Pillow，环境里却没有它的分发记录。",
    ),
}
LABELS = {
    TRACE: "异常",
    DECLARED: "项目声明",
    ENV: "环境快照",
    SOURCE: "失败位置",
    SEARCH: "资料检索",
    CHECK: "候选版本",
}


def render_event(event):
    raw = escape(json.dumps(event["data"], ensure_ascii=False, indent=2))
    name = event["tool"]
    return f"""<details><summary><span class="id">{event["id"]}</span>
      <span><strong>{LABELS[name]}</strong><code>{escape(name)}</code>
      <span class="body">{escape(summary(event))}</span></span></summary>
      <pre>{raw}</pre></details>"""


def render_case(case, number):
    project, trace = load_case(case)
    result = run_diagnosis(project, trace, LocalPolicy(demo=True))
    if result["status"] != "complete":
        raise RuntimeError("Incomplete case: " + case)
    report = result["report"]
    _, headline, intro = TITLES[case]
    facts = "".join(render_event(e) for e in result["events"])
    sections = "".join(
        f"<h3>{label}</h3><p>{escape(report[k])}</p>"
        for k, label in [
            ("hypothesis", "初步判断"),
            ("verify", "如何验证"),
            ("unknown", "还不能确定"),
        ]
    )
    return f'''<article class="{case}">
      <small>CASE 0{number} / 03　 ·　PYTHON {project.demo_environment["python"]}
      </small><h1>{headline}</h1><p class="intro">{intro}</p>
      <pre class="trace">{escape(trace.strip())}</pre>
      <div class="cols"><section><h2>调查记录 <em>点击条目展开工具原文</em></h2>{facts}</section>
      <aside><h2>诊断笔记</h2>
      <div class="count">{result["rounds"]} 轮决策　/　{result["tool_count"]} 次工具调用</div>
      {sections}<div class="refs">依据　{" · ".join(report["evidence"])}</div>
      <h3>本地复现</h3><code>python -m tracewise demo --case {case}</code>
      </aside></div></article>'''


def build():
    template = (HERE / "casebook.html.in").read_text(encoding="utf-8")
    cases = "".join(render_case(case, i) for i, case in enumerate(CASES, 1))
    return template.replace("<!-- CASES -->", cases)


if __name__ == "__main__":
    destination = HERE.parent / "诊断案例.html"
    destination.write_text(build(), encoding="utf-8", newline="\n")
    print(destination)
