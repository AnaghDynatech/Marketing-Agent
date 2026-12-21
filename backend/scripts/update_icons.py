"""Copies the one-pager's icons (visual_agent/icons.py) out of Tabler Icons into backend/assets/icons.

Tabler Icons (MIT, https://tabler.io/icons) is already a frontend dependency; its outline icons are 24 x 24 stroked
SVG paths. This copies the paths of the icons named in NAMES into assets/icons/tabler-outline.json, and Tabler's
licence beside it. Run it again after changing NAMES (the Content agent may then pick the new names):

    python -m scripts.update_icons

from backend/, after `npm install` in frontend/.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
TABLER = BACKEND.parent / "frontend" / "node_modules" / "@tabler" / "icons"
OUT = BACKEND / "assets" / "icons"

# Icons for B2B topics: security, time, data, analytics, integration, AI, people, operations, money, compliance.
NAMES = """
shield-check shield-lock lock key fingerprint alert-triangle bug clock hourglass calendar bolt rocket gauge
chart-bar chart-line chart-pie report-analytics presentation-analytics trending-up database server cloud cloud-upload
stack-2 cpu code api plug-connected link git-merge arrows-shuffle refresh settings adjustments tools robot brain
sparkles message-chatbot wand users user-check headset building building-factory-2 building-store truck package
shopping-cart receipt currency-dollar coin file-text files checklist clipboard-check search eye filter world map-pin
route target scale gavel certificate mail bell device-desktop-analytics device-mobile layout-dashboard puzzle
circle-check hierarchy-2 list-details activity heart-rate-monitor leaf school briefcase calculator bulb
""".split()


def main() -> None:
    nodes = json.loads((TABLER / "tabler-nodes-outline.json").read_text(encoding="utf-8"))
    version = json.loads((TABLER / "package.json").read_text(encoding="utf-8"))["version"]
    icons: dict[str, list[str]] = {}
    for name in NAMES:
        elements = nodes[name]
        if any(tag != "path" for tag, _ in elements):
            raise SystemExit(f"{name}: only <path> elements are supported")
        icons[name] = [attrs["d"] for _, attrs in elements]
    OUT.mkdir(parents=True, exist_ok=True)
    payload = {"source": f"@tabler/icons {version} outline (MIT, https://tabler.io/icons)", "icons": icons}
    (OUT / "tabler-outline.json").write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    shutil.copyfile(TABLER / "LICENSE", OUT / "LICENSE-tabler.txt")
    print(f"{len(icons)} icons from @tabler/icons {version} -> {OUT}")


if __name__ == "__main__":
    main()
