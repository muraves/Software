"""The data reconstruction scripts use flat imports (``from ReadEvent import ReadEvent``):
make their folder importable for the tests."""

import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
