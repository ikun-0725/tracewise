from pathlib import Path

__version__ = "0.1.0"
PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE / "data" if (PACKAGE / "data").is_dir() else PACKAGE.parents[1]
FIXTURE = ROOT / "fixtures" / "broken_app"
KNOWLEDGE_DIR = ROOT / "knowledge"
