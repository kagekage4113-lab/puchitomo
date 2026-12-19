"""Run a development copy without writing conversation data into the source tree."""
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "app"
WORK = ROOT / ".local" / "app"


def prepare():
    for src in SOURCE.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(SOURCE)
        if "__pycache__" in rel.parts or rel.parts[0] in {"runs", "speech", "runtime", "TTS"}:
            continue
        if rel.name in {"connections.json", "install-language.txt"} or src.suffix in {".pyc", ".log"}:
            continue
        dst = WORK / rel
        if dst.exists() and (rel.parts[0] == "characters" or rel == Path("config.json")):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


if __name__ == "__main__":
    prepare()
    entry = "SheetLab/sheetlab.py" if "--creator" in sys.argv else "mascot.py"
    sys.exit(subprocess.call([sys.executable, "-B", "-X", "utf8", str(WORK / entry)], cwd=WORK))
