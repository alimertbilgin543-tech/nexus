"""Package edition and features supported by the portable distribution."""

from __future__ import annotations

import sys
from pathlib import Path

VOICE_UNAVAILABLE = "Ses özellikleri bu metin betasında bulunmuyor. Tam sürümü kaynaktan çalıştırabilirsiniz."
SEARCH_UNAVAILABLE = "Web araması bu metin betasında bulunmuyor. URL okuma aracı kullanılabilir."


def is_text_beta() -> bool:
    bundle = getattr(sys, "_MEIPASS", None)
    return bool(getattr(sys, "frozen", False) and bundle
                and (Path(bundle) / "beta-text.marker").is_file())
