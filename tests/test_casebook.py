"""校验静态案例页与当前离线诊断输出一致，避免页面和源码脱节。"""

import runpy
from pathlib import Path


def test_casebook_matches_offline_output():
    """内存重建案例页后，与根目录 HTML 逐字比较，并核对案例数量与占位符。"""
    root = Path(__file__).parents[1]
    generated = runpy.run_path(str(root / "scripts/build_casebook.py"))["build"]()
    assert "<!-- CASES -->" not in generated
    assert generated.count("<article ") == 3
    assert generated == (root / "诊断案例.html").read_text(encoding="utf-8")
