# Visual Agent prompt system

The prompt system is a deterministic, versioned prompt builder. It turns a post's Content Agent `graphic` into an image-model prompt that follows the DynaTech visual style. The rules and their evidence are in `backend/analysis/brand-and-layout-findings.md`.

## How it works

```
Content Agent graphic ──► slot mapper (exact text, limits) ─┐
visual_direction ──► art direction LLM (hero art only) ─────┼─► builder ─► model adapter ─► one image call ─► check hook
brand.json + layouts/<layout>.json + rules.json ────────────┘        │
                                                                     └─► spec (JSON) + versions, stored with the image
```

- **Slot mapper** (`slots.py`) copies text exactly.
  - An empty optional slot removes its element from the layout.
  - An empty required slot, or text over a limit, raises `PromptSystemError`. Text is never cut.
  - Headline line breaks and event detail roles (speaker, date, fact) are decided by code.
- **Art direction** (`art_direction.py`) is the only model-written part, and it describes the hero art only.
  - The builder strips quoted text and links from it.
  - The builder always adds its own rule: no readable text, no logos, no people, no fake UI text.
- **Builder** (`builder.py`): `build_prompt(graphic, layout, brand, art_brief, model, references, overrides)` returns:
  - `spec`, `spec_json`, `prompt_text`, `negative_prompt`, `reference_files`, `size`, `aspect_ratio`;
  - `versions` (brand, layout, rules, adapter, builder);
  - `alt_text`, `warnings`, `cache_key`.
  - Same inputs give byte-identical output: no clock, no randomness, sorted JSON.
- **Carousels**: `build_carousel()` builds the cover, each content slide in order, then the closing slide. All slides share one style block and the same reference files.
- **Edits**: `apply_edit(spec, {"art_brief.scene": "...", "graphic.boxes.1.title": "..."})` changes only the listed paths and builds again.
  - Logo, speaker photos, model, layout and platform cannot be edited, so a regeneration keeps the same files.
- **Check hook** (`checks.py`) checks size and aspect ratio, and whether the logo is present (a numpy template match).
  - Exact-text and extra-text checks need OCR. The repo has no OCR library, so they report `not_checked` through the `OcrEngine` interface.
  - A failed check is a warning stored with the spec. It never triggers a retry.

## Running it

```
cd backend
# print spec + prompt, no model call
python -m visual_agent.prompt_system.render_prompt event_or_webinar visual_agent/prompt_system/samples/event_or_webinar.json \
    --model gpt-image-2 --speaker "Krunal Patel=../Brand Asset/Directors and Employees photos/Krunal Patel Black BG.jpg"
python -m visual_agent.prompt_system.render_prompt carousel visual_agent/prompt_system/samples/carousel.json --model MAI-Image-2.6
# eval: free prompt checks; paid images only with --generate --yes and credentials
python -m visual_agent.prompt_system.eval.run_eval
```

**In the app**, the new path is behind `VISUAL_PROMPT_SYSTEM=on`, which is **off by default**. With the switch off, `app/routers/content.py` runs the classic Visual Agent unchanged.

With the switch on, LinkedIn versions that have a `graphic` get one complete image:
- one art-brief LLM call plus one image call, with the logo lockup and any named speaker photos attached;
- no layers: the version is a flat picture, like any version without layers;
- the spec is saved as `data/generated_images/<image>.prompt.json`, and in `audit_log` with action `image_prompt_spec` and entity `post_version` `<post>:<platform>:<version>`.

`VISUAL_PROMPT_SYSTEM_MODEL` chooses the adapter: `gpt-image-2` (the default) or `MAI-Image-2.6`.

## Files

| file | what it holds |
|---|---|
| `brand.json` | palette, contrast pairs, type, motifs, imagery, logo rules, date format (versioned) |
| `rules.json` | positive rules R1-R10 and the negative prompt list (versioned) |
| `layouts/<layout>.json` | canvas per platform, zone map in %, slots with limits, reading order, hierarchy (versioned) |
| `adapters/<model>.py` | one file per image model: size rules, prompt formatting, request, call |
| `pipeline.py` | the app's runtime path: switch, speaker-photo matching, spec sidecar |
| `eval/` | eval set (11 posts, all layouts), graphics, runner, thresholds |
| `versions.lock.json` | version + content hash of every part; the regression test compares against it |
| `sql/add_post_version_prompt_spec.sql` | optional, NOT run: dedicated columns instead of audit_log |

## How to add a layout

1. Copy the closest file in `layouts/` to `layouts/<new>.json` and set `"version": "1.0.0"`.
2. Fill in its parts:
   - `canvas` for each platform;
   - `zones` (box = x0, y0, x1, y1 in % of the canvas; `describe` may use `{indigo}`, `{curious_blue}`, `{deep_blue}`, `{block_fill}` and the other colour tokens);
   - `slots`, using an existing `kind`: text, boxes, sections, event_details or slide;
   - `decor`, `reading_order` and `hierarchy`.
3. Add the name to `LAYOUTS` in `loader.py`. A new slot *kind* needs a handler in `slots.py`, and that is a builder version bump.
4. Add a sample to `samples/` and at least one eval item, run the eval, then run `--update-lock`. Add the layout to the limit-alignment test if it uses Content Agent limits.

## How to add an image model (e.g. FLUX.2)

Add **one file**, `adapters/flux_2.py`, that defines a `ModelAdapter` subclass and `ADAPTER = FluxAdapter()`. The registry finds it by itself.

The subclass implements:
- `choose_size`: the model's size rules;
- `render`: how the model likes its prompt, built from the same sections;
- `describe_request`: parameters, with no secrets;
- `generate`: the one call, with credentials read from environment variables.

Set `max_references` to the model's limit. Then run the eval with `--model <name>` and run `--update-lock`. Nothing else changes.

## How to add a platform

Add a canvas for the platform to each layout's `canvas`, for example `"instagram": {"aspect_ratio": "4:5", ...}`, and bump those layouts' versions. Add the platform to `PLATFORM_LABELS` (builder) and `SUPPORTED_PLATFORMS` (pipeline), then re-run the eval and run `--update-lock`. Brand, rules and adapters are platform-agnostic.

## Versioning and regression

Every part carries a version, and every build result records all of them. The test `test_versions_lock_is_current` fails in two cases:
- a part's content changed but its version did not;
- a version changed but the eval was not re-run and the lock not updated (`run_eval --update-lock`, which refuses unless every prompt check scores 18/18).

## Cost, latency, limits

- **Per post image:** one LLM call (art brief) and one image call, the same count as the classic path.
- **Carousel:** in the app, only the cover is generated (the app stores one image per version). The full set would be one call per slide, 6-8 calls.
- **Retries:** none. Failures surface as an HTTP 502 or 422, and check failures as warnings.
- **Per-user limits** would hook in at `_generate_image_with_prompt_system` in `app/routers/content.py`, before `prompt_system.generate`. They are not built.
- **Caching:** `cache_key` is a sha256 of the prompt, reference paths, request and model.
  - The eval reuses an image with the same key, so it never pays twice.
  - The app does not reuse images on its own, because "regenerate" means the person wants a new picture.
