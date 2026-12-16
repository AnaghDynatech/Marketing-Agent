# Prompt system rubric

This rubric scores one generated image (or one carousel slide) against the brand rules in `backend/analysis/brand-and-layout-findings.md`. A reviewer fills in `review.csv` next to each generated image:

```
python -m visual_agent.prompt_system.eval.run_eval --generate --yes
```

To total the scores:

```
python -m visual_agent.prompt_system.eval.run_eval --score
```

Each criterion scores 0, 1 or 2. The maximum is 18.

| criterion | 2 = meets | 1 = minor issue | 0 = fails |
|---|---|---|---|
| **exact_text** | Every text item appears exactly as written: words, spelling, capitals, punctuation, numbers. No text is missing or added. | One small slip, such as a hyphen or capital, that a reader would not notice. | Any wrong, missing, garbled or invented word. |
| **logo** | The attached lockup appears once, unchanged, in its zone, at about the planned width, on a light area. | Right artwork, but a slightly wrong size or position, or tight clear space. | Missing, redrawn, distorted, duplicated, recoloured, or on a dark background without a light tab. |
| **layout_match** | The zones follow the layout map and its reading order; the hierarchy reads as planned. | One zone noticeably moved or resized. | The layout is not recognisable, or elements overlap. |
| **palette** | White or very light dominates; Indigo and Curious Blue lead; green appears only as an accent; no other dominant colour. | One off-palette accent. | A secondary or off-brand colour dominates, such as purple, orange or cream. |
| **typography** | One geometric sans family; bold and regular used as planned; left-aligned where planned. | A slightly different weight or size step. | Condensed, script, serif or mixed families; outlined, 3D or glowing letters. |
| **motifs** | The planned motifs are present and small: stripes, accent square, dots, arrows, angled or hexagon panels. | One motif missing or overdone. | Motifs missing, or decoration crowds the text. |
| **imagery** | The hero art fits the topic, sits inside its frame, and contains no text, logos or people. | Generic art, or a frame shape that differs from the plan. | Readable or fake text, a logo, a generated person or face, or a copyrighted character in the art. |
| **mobile_readability** | Every text is legible at phone size: at least 2.2 % of width (1.8 % for one-pager body), contrast ≥ 4.5:1, 5 % safe margin. | One small or tight element. | Text cut off, too small, or low contrast, such as white on orange or text over busy art. |
| **defects_absent** | None of the known failure patterns K1-K11 appear: watermark, QR, emoji, hashtag, mock-up frame, extra marks. | One minor artefact. | Any listed defect. |

Speaker photos have one extra rule. A supplied face that is changed in any way (retouched, restyled, re-lit, a different person), or an added face, scores **0 on imagery and defects_absent**, and the image is rejected whatever its total.

## Acceptance thresholds (per layout)

These are also stored in `visual_agent/prompt_system/eval/eval_set.json`.

| layout | minimum total | must score 2 | other |
|---|---|---|---|
| event_or_webinar | 15/18 | exact_text, logo | no criterion at 0 |
| headline_boxes | 15/18 | exact_text, logo | no criterion at 0 |
| one_pager | 14/18 | exact_text, logo | no criterion at 0 (the densest layout, so the bar for small text is lower) |
| carousel (each slide) | 14/18 | exact_text, logo | no criterion at 0; all slides look like one set |

**Before any image exists**, the eval also runs 9 automated checks on the prompt itself, one per criterion. For example, every text item must appear quoted, the logo must be reference 1, and every negative rule must be present. Every prompt must score **18/18** on these. They show that the prompt *asks* for the right things; they do not show that the model delivers them.

## Regression rule

Any change to `brand.json`, `rules.json`, a layout file, an adapter or the builder code does four things:
- It **bumps that part's version**.
- It **re-runs the eval**: prompt checks always; images too when the change affects the look.
- It **updates the lock**: `run_eval --update-lock` writes the lock only after a clean prompt eval.
- It must **pass the lock test**: `tests/test_prompt_system.py::test_versions_lock_is_current` fails whenever content changed without a bump, or a bump was made without a new eval and lock.
