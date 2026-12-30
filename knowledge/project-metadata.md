# Reading project metadata

可选依赖按用途分组，锁文件记录一次解析的结果。The `[project].dependencies` array in `pyproject.toml` contains PEP 508 requirement strings. Optional dependencies are grouped by extra. A lockfile records a particular resolution; its syntax and source of truth depend on the tool that generated it. Do not assume a requirements file and a lockfile express the same intent.

Tracewise reads top-level `pyproject.toml`, requirements/constraints input files and bounded `-r` includes. It does not execute build backends, parse arbitrary setup code, follow external URLs, or claim to resolve lockfiles. Build-system metadata is not the application's runtime dependency list.

Sources: [PyPA `pyproject.toml` specification](https://packaging.python.org/en/latest/specifications/pyproject-toml/), [dependency specifiers](https://packaging.python.org/en/latest/specifications/dependency-specifiers/).
