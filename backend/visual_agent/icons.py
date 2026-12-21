"""Line icons for the one-pager's Section 1 items (one_pager.py), drawn by code like the rest of the page.

The icons are Tabler Icons' outline set (MIT; assets/icons/tabler-outline.json, copied by scripts/update_icons.py):
each a few SVG paths on a 24 x 24 grid, drawn as 2-unit lines with round ends and joins. Pillow cannot draw SVG, so
render_icon turns each path (M L H V C S Q T A Z commands, absolute or relative) into straight segments and draws
them 4x larger, then scales down, for smooth edges.

An "icon" layer carries its icon's `paths` itself (and its `icon` name, for the Layers list), so it draws the same
however the icon set changes later. The Content agent picks a Section 1 item's icon from ICON_NAMES; pick_icons
keeps those picks and finds one for every item without a usable pick from the item's words (_KEYWORDS), never the
same icon twice in a section.
"""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw

ICON_FILE = Path(__file__).resolve().parent.parent / "assets" / "icons" / "tabler-outline.json"
_GRID = 24.0  # Tabler's viewBox
_STROKE = 2.0  # Tabler's stroke width, in grid units
_SUPERSAMPLE = 4


@lru_cache(maxsize=1)
def _icons() -> dict[str, tuple[str, ...]]:
    data = json.loads(ICON_FILE.read_text(encoding="utf-8"))
    return {name: tuple(paths) for name, paths in data["icons"].items()}


ICON_NAMES: tuple[str, ...] = tuple(_icons())
CHECK = "circle-check"  # Section 2's mark


def paths(name: str) -> list[str]:
    """The SVG paths of an icon; [] for a name that is not in the set."""
    return list(_icons().get(name, ()))


# --- SVG paths to points ---------------------------------------------------------------------------------------------

_TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _cubic(p0, p1, p2, p3, steps: int = 16) -> list[tuple[float, float]]:
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _quadratic(p0, p1, p2, steps: int = 12) -> list[tuple[float, float]]:
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


def _arc(p0, rx: float, ry: float, angle: float, large: bool, sweep: bool, p1) -> list[tuple[float, float]]:
    """An elliptical arc from p0 to p1 as points (SVG's endpoint to centre conversion, SVG 1.1 appendix F.6.5)."""
    if p0 == p1:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [p1]
    phi = math.radians(angle % 360)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1, y1 = cos_p * dx + sin_p * dy, -sin_p * dx + cos_p * dy
    scale = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if scale > 1:  # radii too small to reach: scaled up just enough
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    factor = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        factor = -factor
    cx1, cy1 = factor * rx * y1 / ry, -factor * ry * x1 / rx
    cx = cos_p * cx1 - sin_p * cy1 + (p0[0] + p1[0]) / 2
    cy = sin_p * cx1 + cos_p * cy1 + (p0[1] + p1[1]) / 2

    def angle_of(ux, uy):
        return math.atan2(uy, ux)

    start = angle_of((x1 - cx1) / rx, (y1 - cy1) / ry)
    delta = angle_of((-x1 - cx1) / rx, (-y1 - cy1) / ry) - start
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    steps = max(4, math.ceil(abs(delta) / math.radians(6)))
    out = []
    for i in range(1, steps + 1):
        t = start + delta * i / steps
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        out.append((cos_p * ex - sin_p * ey + cx, sin_p * ex + cos_p * ey + cy))
    out[-1] = p1
    return out


def _flags(tokens: list[str], i: int) -> tuple[list[float], int]:
    """An arc's seven numbers; its two flags may be written run together ("a1 1 0 011 1")."""
    values: list[float] = []
    while len(values) < 7 and i < len(tokens) and not tokens[i].isalpha():
        token = tokens[i]
        if len(values) in (3, 4) and len(token) > 1 and token[0] in "01" and token[1] in "01.":
            values.append(float(token[0]))
            tokens[i] = token[1:]
            continue
        values.append(float(token))
        i += 1
    return values, i


def subpaths(d: str) -> list[list[tuple[float, float]]]:
    """A path's subpaths as lists of points (grid units); a closed subpath ends at its first point."""
    tokens = _TOKEN.findall(d)
    out: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    x = y = 0.0
    start = (0.0, 0.0)
    last_control: tuple[float, float] | None = None
    last_command = ""
    command = ""
    i = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
        elif not command:
            raise ValueError(f"path data starts without a command: {d[:30]!r}")
        upper, relative = command.upper(), command.islower()
        if upper not in _ARGS:
            raise ValueError(f"unknown command {command!r} in {d[:30]!r}")
        if upper == "Z":
            if current:
                current.append(start)
            x, y = start
            last_control, last_command = None, "Z"
            command = ""  # a number straight after Z is an error, not another Z
            continue
        if upper == "A":
            values, i = _flags(tokens, i)
        else:
            chunk = tokens[i:i + _ARGS[upper]]
            if any(t.isalpha() for t in chunk):
                raise ValueError(f"incomplete {command} in {d[:30]!r}")
            values = [float(t) for t in chunk]
            i += len(chunk)
        if len(values) < _ARGS[upper]:
            raise ValueError(f"incomplete {command} in {d[:30]!r}")
        ox, oy = (x, y) if relative else (0.0, 0.0)
        control: tuple[float, float] | None = None
        if upper == "M":
            x, y = ox + values[0], oy + values[1]
            if len(current) > 1:
                out.append(current)
            current = [(x, y)]
            start = (x, y)
            command = "l" if relative else "L"  # further pairs after a moveto are linetos
        elif upper == "L":
            x, y = ox + values[0], oy + values[1]
            current.append((x, y))
        elif upper == "H":
            x = ox + values[0]
            current.append((x, y))
        elif upper == "V":
            y = oy + values[0]
            current.append((x, y))
        elif upper == "C":
            c1, c2 = (ox + values[0], oy + values[1]), (ox + values[2], oy + values[3])
            end = (ox + values[4], oy + values[5])
            current += _cubic((x, y), c1, c2, end)
            control, (x, y) = c2, end
        elif upper == "S":
            c1 = (2 * x - last_control[0], 2 * y - last_control[1]) if last_command in "CS" and last_control else (x, y)
            c2, end = (ox + values[0], oy + values[1]), (ox + values[2], oy + values[3])
            current += _cubic((x, y), c1, c2, end)
            control, (x, y) = c2, end
        elif upper == "Q":
            c1, end = (ox + values[0], oy + values[1]), (ox + values[2], oy + values[3])
            current += _quadratic((x, y), c1, end)
            control, (x, y) = c1, end
        elif upper == "T":
            c1 = (2 * x - last_control[0], 2 * y - last_control[1]) if last_command in "QT" and last_control else (x, y)
            end = (ox + values[0], oy + values[1])
            current += _quadratic((x, y), c1, end)
            control, (x, y) = c1, end
        elif upper == "A":
            end = (ox + values[5], oy + values[6])
            current += _arc((x, y), values[0], values[1], values[2], bool(values[3]), bool(values[4]), end)
            x, y = end
        if not current:
            current = [(x, y)]
        last_control, last_command = control, upper
    if len(current) > 1:
        out.append(current)
    return out


# --- Drawing ---------------------------------------------------------------------------------------------------------

def render_icon(image: Image.Image, layer: dict) -> None:
    """Draws an "icon" layer in place: its `paths` (else its `icon`'s) as lines in its `color`, as large as fits its
    box, centred in it."""
    icon_paths = layer.get("paths") or paths(str(layer.get("icon") or ""))
    if not icon_paths:
        return
    box_w = layer["width"] * image.width
    box_h = layer["height"] * image.height
    side = min(box_w, box_h)
    if side < 2:
        return
    try:
        rgb = ImageColor.getrgb(str(layer.get("color") or "#263367"))[:3]
    except ValueError:
        rgb = (38, 51, 103)
    ss = _SUPERSAMPLE
    big = max(1, round(side * ss))
    scale = big / _GRID
    width = max(1, round(_STROKE * scale))
    mask = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(mask)
    for d in icon_paths:
        try:
            parts = subpaths(str(d))
        except (ValueError, IndexError):
            continue
        for points in parts:
            xy = [(px * scale, py * scale) for px, py in points]
            draw.line(xy, fill=255, width=width, joint="curve")
            for px, py in (xy[0], xy[-1]):  # round ends
                draw.ellipse([px - width / 2, py - width / 2, px + width / 2, py + width / 2], fill=255)
    small = mask.resize((max(1, round(side)), max(1, round(side))), Image.LANCZOS)
    x = round(layer["x"] * image.width + (box_w - side) / 2)
    y = round(layer["y"] * image.height + (box_h - side) / 2)
    image.paste(Image.new("RGBA", small.size, (*rgb, 255)), (x, y), small)


# --- Choosing icons --------------------------------------------------------------------------------------------------

# Word stems (an item's start-of-word matches) -> an icon, first match wins; the item's short title counts first.
_KEYWORDS: tuple[tuple[str, str], ...] = (
    (r"phish|secur|threat|protect|attack|malicious|fraud|fake|spoof|scam|safe", "shield-check"),
    (r"permission|access|sign-in|sign in|login|log in|auth|identity|credential|privacy", "lock"),
    (r"encrypt|secret|key\b", "key"),
    (r"error|fail|risk|issue|incident|outage|exception|alert|warning", "alert-triangle"),
    (r"bug|defect|debug", "bug"),
    (r"slow|delay|late\b|wait|time|hour|latency|deadline|duration", "clock"),
    (r"schedul|calendar|appointment|booking", "calendar"),
    (r"fast|speed|quick|instant|immediate|real-time|performance", "bolt"),
    (r"report|insight|analytic|dashboard|metric|kpi|telemetry|monitor", "report-analytics"),
    (r"forecast|trend|growth|grow\b|increase|scale\b", "trending-up"),
    (r"data\b|dataset|record|table|dataverse|database|sql|onelake|lakehouse", "database"),
    (r"server|infrastructure|hosting", "server"),
    (r"cloud|azure", "cloud"),
    (r"integrat|connect|connector|plug", "plug-connected"),
    (r"api\b|apis\b|endpoint|request", "api"),
    (r"dependenc|depend\b|hierarch|relationship|parent|child", "hierarchy-2"),
    (r"code|developer|deploy|pipeline|ci/cd|devops|git", "code"),
    (r"sync|refresh|mirror|replicat|recover|restore|backup|undo|roll back|rollback", "refresh"),
    (r"manual|automat|workflow|process|configur|setting|setup|set up", "settings"),
    (r"agent|copilot|ai\b|model|intelligen|predict|smart", "sparkles"),
    (r"chat|conversation|message|question", "message-chatbot"),
    (r"customer|service|support|case\b|cases\b|call", "headset"),
    (r"team|user|people|admin|staff|role|employee", "users"),
    (r"cost|budget|price|spend|saving|licens|invoice|payment|finance|revenue", "currency-dollar"),
    (r"inventory|stock|warehouse|product|package|order", "package"),
    (r"field|technician|truck|deliver|logistic|shipping|fleet|asset", "truck"),
    (r"factory|manufactur|plant\b|production|equipment", "building-factory-2"),
    (r"document|file|contract|log\b|logs\b", "file-text"),
    (r"complian|govern|audit|policy|policies|regulat", "scale"),
    (r"search|find|discover|catalog|scan|detect|inspect", "search"),
    (r"visib|view|trac|observ|transparen", "eye"),
    (r"global|region|world|countr|international|multi-site", "world"),
    (r"mistake|wrong|false positive|block", "alert-triangle"),
    (r"goal|target|accura|precis", "target"),
    (r"validat|verify|approv|quality|test", "clipboard-check"),
    (r"select|choose|filter|categor", "filter"),
    (r"detail|list\b|lists\b|checklist", "list-details"),
    (r"website|web\b|portal|site\b|sites\b|page\b|pages\b|online", "world"),
    (r"location|map\b|route", "map-pin"),
)
_KEYWORD_RES = tuple((re.compile(r"\b(?:" + stems + ")", re.I), icon) for stems, icon in _KEYWORDS)
_SPARE = ("bulb", "puzzle", "target", "stack-2", "sparkles", "bolt", "adjustments", "layout-dashboard", "rocket")
_LEAD = re.compile(r"^(.{2,60}?):\s+(\S.*)$")


def _guess(item: str, taken: set[str]) -> str:
    lead = _LEAD.match(item)
    texts = [lead[1], lead[2]] if lead else [item]
    for text in texts:  # the short title first, then the line
        for pattern, icon in _KEYWORD_RES:
            if icon not in taken and pattern.search(text):
                return icon
    return next((icon for icon in _SPARE if icon not in taken), _SPARE[0])


def pick_icons(items: list[str] | tuple[str, ...], chosen: list[str] | tuple[str, ...] = ()) -> list[str]:
    """An icon for every item, none twice: the Content agent's pick (`chosen`, in item order) when it is in the set
    and not used yet, otherwise one guessed from the item's words."""
    picks: list[str | None] = []
    taken: set[str] = set()
    for i, _ in enumerate(items):
        pick = chosen[i] if i < len(chosen) else None
        if pick in _icons() and pick not in taken and pick != CHECK:
            picks.append(pick)
            taken.add(pick)
        else:
            picks.append(None)
    out = []
    for item, pick in zip(items, picks):
        if pick is None:
            pick = _guess(item, taken | {CHECK})
            taken.add(pick)
        out.append(pick)
    return out
