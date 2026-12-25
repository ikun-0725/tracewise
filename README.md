# Tracewise

Tracewise 是一个只读的命令行原型，用于排查 Python 导入和依赖错误。它会收集本地证据，允许 Agent 请求一组受限的诊断工具，并生成包含假设、证据引用、验证步骤和未知事项的报告。

## 功能

- 解析已保存的 traceback，并识别相关栈帧。
- 读取受支持的依赖声明；在显式配置后，还可从受信任的 Python 解释器中读取包元数据。
- 在启用源码访问时，读取 traceback 栈帧附近的少量源码。
- 使用 BM25 搜索一个小型本地知识库。
- 根据已知依赖约束检查拟定的包版本。
- 限制工具调用次数，并校验报告结构和证据引用。

这些工具不提供通用 shell、包安装器或项目写入操作。选择目标解释器会在该解释器中运行固定的元数据检查；请仅使用受信任的解释器。在线模型模式会在确认后，将诊断上下文发送给所配置的提供方。

## 运行离线演示

需要 Python 3.11–3.14。在项目根目录执行以下命令，创建环境并安装项目：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -X utf8 -m tracewise demo
```

在 Windows 上，`start.cmd` 会在需要时创建本地环境、安装项目，并运行同样的离线演示。

在 macOS 或 Linux 上，使用 `./.venv/bin/python` 执行相同的命令。

离线 `demo` 和 `check` 命令使用确定性的本地策略，无需模型服务即可复现完整流程。`--live` 和 `diagnose` 命令会在显式确认后使用已配置的模型提供方；批准请求前，请检查将要发送的数据。

仓库还包含一个静态案例查看器：[`诊断案例.html`](诊断案例.html)，由离线示例生成。它是一个报告页面，而不是 Web 服务。

## 评估与限制

当前评估覆盖六个手工构建的行为断言，以及针对小型本地语料库的八项 BM25 查询。协议测试使用本地模拟端点。尚未评估外部模型的诊断准确率、成本或延迟，也未在生产案例中进行测试。报告校验只检查结构和证据标识符，不检查所引用的证据是否支持结论；请在受控环境中核验报告。

## 开发检查

先统一指定项目虚拟环境中的解释器，再执行检查。这样四条命令共用同一个解释器，避免 `python` 从 PATH 解析到系统环境；后续打开终端也无需重新创建环境：

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pytest -q
& $py -m ruff check .
& $py -m ruff format --check .
& $py -X utf8 scripts/evaluate.py
```

`fixtures/` 中的测试数据是诊断工具的合成示例。请勿安装这些依赖文件；它们只是示例的输入，并非 Tracewise 的安装要求。

## 项目结构

```text
src/tracewise/   CLI、Agent 图、诊断工具、报告校验
tests/           行为、协议和边界测试
fixtures/        合成项目和采集的 traceback
knowledge/       供检索使用的本地诊断笔记
scripts/         离线评估和案例查看器生成脚本
```
