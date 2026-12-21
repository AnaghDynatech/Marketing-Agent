"""Prints the render font's capital height and descender depth at every text size, for the canvas window's preview
(frontend/src/components/canvas/CanvasText.tsx).

The canvas window draws a styled text smaller when its box is too small for it, as render_styled_text does. To pick
the same size it needs the text's height as the server measures it, from the first line's capitals to the last line's
descenders (compositor._cap_height and _descent). Font hinting rounds those to whole pixels in uneven steps, so the
preview keeps them as a table: the value at 10 px, then one digit per pixel size up to 200 px for how much it grows
(the same for every weight). Run it again after changing the font or Pillow, and paste its output over CAPS and
DESCENTS in CanvasText.tsx:

    python -m scripts.canvas_font_metrics

from backend/.
"""
from __future__ import annotations

from pathlib import Path

from visual_agent import compositor as cp

SIZES = range(10, 201)  # the server's smallest and largest text sizes (styled_text._MIN_SIZE to 200)


def steps(values: list[int]) -> str:
    return "".join(str(b - a) for a, b in zip(values, values[1:]))


def main() -> None:
    font = Path(cp.DEFAULT_FONT_PATH)
    faces = [cp._load_face(font, size, 400) for size in SIZES]
    caps = [cp._cap_height(face) for face in faces]
    descents = [cp._descent(face) for face in faces]
    for name, values in (("CAPS", caps), ("DESCENTS", descents)):
        print(f'const {name} = metricTable({values[0]}, "{steps(values)}");')


if __name__ == "__main__":
    main()
