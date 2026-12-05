"""PyInstaller / installer entry that opens the Android Brake Shaker GUI."""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running from a checkout without installing the package.
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from abs_bridge.__main__ import main


if __name__ == "__main__":
    raise SystemExit(main(["gui", *sys.argv[1:]]))
