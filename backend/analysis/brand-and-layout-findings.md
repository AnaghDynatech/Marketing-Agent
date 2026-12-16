# Brand and layout findings: DynaTech LinkedIn single images

Input to the Visual Agent prompt design system (`backend/visual_agent/prompt_system/`).
Companion table: `image-inventory.csv` (one row per image: format, topic type, size, aspect ratio, brand elements, weak-example flag).

## 0. Scope, method and tags

- **Scope.** "Only consider one pagers": every single-image post in `Posts Folder`, meaning image files directly inside a month folder. That is 869 images: 2024 = 424, 2025 = 283, 2026 = 162. Excluded: carousel sub-folders (`-01..-NN` pages and PDFs), videos, GIFs, and `__` error folders. Marketing's own `Content/One Pagers` folder holds both event posters and single explainers, so "one pager" is read as "single image", not only the A4-style document.
- **Method.**
  - All 869 images were viewed on numbered contact sheets and classified by hand.
  - 26 were measured on a 10 % grid overlay, giving zones as % of canvas (x = from left, y = from top).
  - Colours come from median-cut quantisation of 20 images, plus element sampling with WCAG contrast computed.
  - The analysis scripts stayed outside the repo.
  - The brand guide PDF (`Guidelines/…05042023…pdf`, 20 pages, image-only) gives the official palette and logo rules.
- **Tags.**
  - **OBSERVED** = seen in 3 or more images.
  - **LIKELY** = seen in 1 or 2 images.
  - **ASSUMED** = not seen; decided for the system.
  - **[BRAND GUIDE]** = stated in the brand guide PDF.
  - **NEEDS DESIGNER CONFIRMATION** (NDC) marks rules listed as questions in section 9.
- **Weak examples.** 65 images are flagged `weak - do not learn style`, and 35 Microsoft video reshares are flagged `exclude`. Rules are never derived from these.
- **Untrusted content.** Text inside images was read as data only.

### Evidence key (index → file, relative to `Posts Folder`)

Indices are the `index` column of `image-inventory.csv`.

| # | file | size |
|---|---|---|
| 0 | 2024/2024/10_October/10th October, 2024_1.jpg | 2700x2700 |
| 228 | 2024/2024/3_March/21st March, 2024_1.jpg | 2250x2812 |
| 236 | 2024/2024/3_March/4th March, 2024_1.jpg | 2250x4000 |
| 290 | 2024/2024/5_May/13th, May, 2024_1.webp | 6156x3470 |
| 309 | 2024/2024/5_May/23rd May, 2024_3.jpg | 1080x1350 |
| 391 | 2024/2024/7_July/23rd, July, 2024_1.jpg | 6948x3917 |
| 430 | 2025/2025/11_November/12th, November, 2025_1.png | 2250x2813 |
| 442 / 443 | 2025/2025/11_November/4th, October, 2025_1.png / _2.png | 6980x3917 / 2250x2250 |
| 455 | 2025/2025/12_December/17th, December, 2025_1.png | 2250x2813 |
| 464 | 2025/2025/12_December/24th December, 2025_1.png | 2250x2813 |
| 470 | 2025/2025/12_December/2nd December, 2025_2.jpg | 2250x2250 |
| 488 | 2025/2025/1_January/17th January, 2025_2.jpg | 3350x1880 |
| 521 | 2025/2025/2_February/11th February, 2025_1.jpg | 1600x900 |
| 600 | 2025/2025/4_April/29th April, 2025_2.jpg | 6979x3917 |
| 630 | 2025/2025/5_May/4th May, 2025_1.png | 1080x1080 |
| 636 | 2025/2025/5_May/6th May, 2025_3.jpg | 4167x4167 |
| 712 | 2026/Posts/1_January/14th January, 2026_1.png | 2000x2000 |
| 732 | 2026/Posts/2_February/16th February, 2026_1.png | 2250x2250 |
| 736 | 2026/Posts/2_February/18th February, 2026_1.jpg | 2250x2812 |
| 737 | 2026/Posts/2_February/19th February, 2026_1.png | 3917x3917 |
| 741 | 2026/Posts/2_February/24th February, 2026_2.png | 2250x2250 |
| 745 | 2026/Posts/2_February/25th February, 2026_2.jpg | 1620x1620 |
| 747 | 2026/Posts/2_February/2nd February, 2026_1.jpg | 3350x1880 |
| 763 | 2026/Posts/3_March/1st March, 2026_2.png | 2250x2250 |
| 768 | 2026/Posts/3_March/23rd March, 2026_2.jpg | 4500x4500 |
| 780 | 2026/Posts/4_April/16th April, 2026_1.png | 3334x1875 |
| 784 | 2026/Posts/4_April/6th April, 2026_1.png | 5836x3290 |
| 785 | 2026/Posts/4_April/6th April, 2026_2.png | 4167x4167 |
| 791 | 2026/Posts/5_May/11th May, 2026_1.png | 2250x2813 |
| 797 | 2026/Posts/5_May/4th May, 2026_1.jpg | 1080x1080 |
| 802 | 2026/Posts/6_June/11th June, 2026_1.jpg | 2160x2700 |
| 805 | 2026/Posts/6_June/15th June, 2026_3.jpg | 2250x2812 |
| 806 | 2026/Posts/6_June/16th June, 2026_1.png | 6980x3917 |
| 821 | 2026/Posts/6_June/29th June, 2026_1.jpg | 1600x900 |
| 843 / 844 / 845 | 2026/Posts/7_July/21st July, 2026_1.png / _2.png / _3.png | 6700x3760 / 2160x2160 / 2160x3840 |
| 848 | 2026/Posts/7_July/28th July, 2026_2.jpg | 2251x2251 |
| 864 | 2026/Posts/8_August/3rd August, 2026_4.jpg | 800x800 |
| 866 | 2026/Posts/8_August/4th August, 2026_2.png | 1081x1080 |

Series membership (all EV rows in the CSV):
- **Agile Navigator Insights** (Krunal Patel): 442-444, 469-472, 688-690, 748, 771, 806-808, 843-845.
- **The Growth Equation** (Harshit Shah): 438, 461-463, 682-684, 718-720, 740-741, 743, 746, 792-794, 799-801, 835-837, 857-859.
- **The Future is Digital Finance** (Jinesh Shah): 431-433, 452-454, 702-704, 710, 733-735, 759-761, 823-825, 839-841, 865-867.
- **CodeMinds Chronicle** (Mehul Thacker): 427-429, 477-479, 695-697, 727-729, 753-755, 786-788, 818-820, 847-849.

## 1. Format inventory

| format type (CSV) | images | years | typical export sizes | maps to layout |
|---|---|---|---|---|
| other: headline + hero visual (HH) | 483 | 2024: 274, 2025: 166, 2026: 43 | 16:9 (6979x3917, 3350x1880, 1280x720), 1:1 (3125², 4167², 2250²), 9:16 (2250x4000, 1080x1920), 4:3 (2500x1875) | `headline_boxes` (closest; see 3.3) |
| event/webinar poster (EV) | 133 | 2024: 2, 2025: 45, 2026: 86 | 16:9 (51), 1:1 (48), 9:16 (29), 1.91:1 (5) | `event_or_webinar` |
| one-pager (OP) | 71 | 2024: 36, 2025: 17, 2026: 18 | 4:5 (67: 2250x2813, 2160x2700, 1080x1350), A4 (3: 794x1123) | `one_pager` |
| newsletter cover (Boardroom Buzz) | 58 | all | 1:1 | out of scope |
| festival/greeting | 48 | all | 1:1 | out of scope |
| Microsoft video still reshare | 35 | all | 16:9 | excluded (third-party) |
| weekly engagement/hiring, quote, announcement, photo, promo | 41 | mostly 2024 | mixed | out of scope |

- **F1 (OBSERVED).** One design is exported in several crops of the same post: `_1` landscape ≈16:9, `_2` square (or 4:5), `_3` vertical 9:16. Examples: 843/844/845, 442/443, 806.
  - Zones are re-flowed per crop, not scaled. In 843 the series block is a top band; in 845 it sits above the hero.
- **F2 (OBSERVED).** One-pagers are 4:5 portrait (67 of 71). This is LinkedIn's tallest feed format.
- **F3 (OBSERVED).** Topic mix: speaker insight series 93, event attendance/sponsorship 35+15, webinars 5+4, product releases 37, thought-leadership 434.

## 2. Brand layer (identical in all in-scope formats)

**Logo**
- **B1 (OBSERVED, all formats; 26/26 measured).** The logo lockup is "DynaTech | Systems" plus a vertical divider plus the "Microsoft Solutions Partner" badge, in one row. Examples: 443, 455, 600, 741, 763, 785, 802, 821, 843, 866. The supplied file `backend/data/assets/…_DT_with_Microsoft_logo.png` is this exact lockup (1027x102 px, RGBA, aspect ≈10:1).
- **B2 (OBSERVED).** Lockup position:
  - Top-left on landscape and most square images, at x 3-10 %, y 2-12 %. Examples: 443, 600, 741, 785, 802, 821, 843.
  - Top-centre on some square and vertical images: 763 (inside the glass card), 866 (white tab at the top edge), 845.
- **B3 (OBSERVED).** Lockup width as a share of canvas width:
  - 16:9: 34-40 % (600, 821, 843).
  - 1:1: 46-55 % (443, 741, 763, 844).
  - 4:5: 43-48 % (455, 802).
  - 9:16: 68 % (845).
  - The brand guide minimum is 285 px (horizontal) [BRAND GUIDE]. All observed widths exceed it.
- **B4 (OBSERVED).** The lockup always sits on a light area: white canvas, a white tab or a white glass card. On dark designs a white rounded tab is placed behind it (600, 741, 785, 866). No reversed (white) lockup was seen in 2025-26 measured images.
  - The brand guide asks for the reversed logomark on dark backgrounds and the full-white logo on coloured backgrounds [BRAND GUIDE].
  - Only the dark-on-light file is supplied. Decision: always place the supplied lockup on a light tab or area. NDC Q1.
- **B5 [BRAND GUIDE].** Clear space around the logo equals the size of its square-and-arrow mark. Do not rotate, stretch, recolour, outline, shadow or texture it. Do not place it inside body text. Do not enlarge it beyond half the document width. Use the horizontal form; the stacked form only when the horizontal one does not fit.
- **B6 (LIKELY).** Some festival posts use "DynaTech | Systems" without the Microsoft badge (712, 731; also 714). Not used by the system: v1 always uses the supplied lockup file.

**Company name and contact**
- **B7 (OBSERVED).** The company name in image text is "DynaTech Systems" (785 speaker cards, 802 body, 821 footer "Powered by DynaTech Systems"). "Dynatech Consultancy" never appears as a name; only the domain `dynatechconsultancy.com` and the email do.
- **B8 (OBSERVED).** Contact line formats:
  - One-pagers: "Contact us: sales@dynatechconsultancy.com | Visit: www.dynatechconsultancy.com" (455), or a web | email pill (802).
  - Speaker series: footer "dynatechconsultancy.com" plus LinkedIn and Instagram icons (741, 848, 866).
  - Separator: a vertical bar "|".

**Typeface and headline style**
- **B9 (OBSERVED).** One clean geometric sans-serif family per image; there is no serif anywhere in 2025-26.
  - The closest families are **Montserrat** (speaker series 443, 741, 843-845, 866) and **Poppins** (one-pagers 455, 802; webinar 821).
  - 2026 glass headline posts use a humanist sans close to Segoe UI (763).
  - The brand guide typeface was identified visually only (Overpass-like). NDC Q2.
- **B10 (OBSERVED).** Two-tone headline emphasis: one or two key phrases are set bold in a brand colour (or on a highlight box), and the rest is regular weight in navy, black or white.
  - Examples: 443/843-845 (alternate lines bold Curious Blue / regular navy), 455 ("Security Agent", "Power Pages" bold), 600 (highlight boxes), 741 (white box), 802 (lines 1 and 3 bold), 866 (last line green).

**Motifs and things never seen on the image**
- **B11 (OBSERVED).** Decorative motifs come from a small set:
  - diagonal stripe bands (443, 843, 845, 741 top-left);
  - a small solid accent square next to the headline (443, 843, 844, 845);
  - dot grids (455, 763, 843);
  - outline chevron or triangle arrows (843 "◁◁◁◁", 600 "»»»");
  - angled or hexagon-cut photo panels (443, 600, 741, 843);
  - rounded cards (455, 763, 802).
  - Brand guide adds outlined square grids and accent squares [BRAND GUIDE].
- **B12 (OBSERVED, 0 of 26 measured).** No hashtags on the image.
- **B13 (OBSERVED).** No URLs other than the company domain; no emoji in on-image text.

## 3. Findings per layout

Zones are given as x0-x1 %, y0-y1 % of canvas.

### 3.1 `event_or_webinar` (133 EV + 19 event one-pagers)

Two families share one element set: the **speaker insight series** (93) and the **event / webinar poster** (40).

**Zone map, speaker series, Agile Navigator Insights template.** Measured on 443 and 844 (1:1), 843 (16:9) and 845 (9:16). The same template is OBSERVED across 442-444, 469-472, 688-690, 748, 771, 806-808 and 843-845.

| zone | 1:1 (844) | 16:9 (843) | 9:16 (845) |
|---|---|---|---|
| diagonal stripes (navy/green) | 0-27, 0-2 | 6-20, 0-5 | 0-40, 0-3 |
| logo lockup | 8-58, 7-11 | 6-40, 12-18 | 10-78, 7-10 |
| accent square (Curious Blue) | 5-9, 16-19 | 5-6.5, 30-33 | 10-13, 13-15 |
| headline (4 lines) | 8-62, 18-38 | 6-41, 32-56 | 14-82, 15-30 |
| series block (blue, white title) | 67-100, 0-45 | 50-93, 0-15 | 26-100, 35-40 |
| hero panel (angled, top-left corner cut) | 38-100, 40-100 | 41-100, 15-100 | 18-100, 41-82 |
| speaker photo (circle, dark ring) | 8-17, 46-56 | 6-13, 65-77 | 10-20, 84-91 |
| speaker name / title | 8-30, 57-63 | 14-27, 67-73 | 22-45, 86-90 |
| date block (black calendar disc + "DATE" + date) | 8-30, 70-82 | 7-28, 83-92 | 56-85, 86-90 |
| arrows motif | 4-18, 95-97 | 30-38, 94-97 | 0-12, 53-55 |

Rules (one per line; 1-2 sentences each)
- **EV1 (OBSERVED).** Every speaker-series post carries the same set of elements: lockup, series name, headline, hero image, one speaker (circular photo + name + job title), and a date block with a calendar icon and the label "DATE". Examples: 443, 741, 843, 848, 866.
  - Each series has its own template: blue block and white canvas (Agile), dark navy with a series pill (741 Growth Equation), photo card with a green tag (866 Digital Finance).
  - v1 builds the Agile template (the seed) as the default style variant. ASSUMED that one variant is enough for v1.
- **EV2 (OBSERVED).** Headline: 3-4 lines, Title Case, alternating **bold Curious Blue** and **regular dark navy** lines, starting with bold (443, 843, 844, 845).
- **EV3 (OBSERVED).** Speaker block:
  - name on one line in regular/semibold black, larger than the title; job title below in small regular type (443, 741, 843, 866);
  - the photo is a real staff photo in a circle with a thin dark or white ring;
  - one speaker per series post.
- **EV4 (OBSERVED).** Date block: a solid disc (black 843, navy 741, green 866) holding a white calendar icon; a small caps label "DATE"; then the date in regular weight. Day ordinal suffix is superscript (843, 741, 866).
- **EV5 (OBSERVED).** Footer on series posts (Growth Equation, Digital Finance, CodeMinds): "dynatechconsultancy.com" plus LinkedIn and Instagram icons (741, 848, 866). The Agile template has no footer (843-845).
  - The Content Agent adds the contact line to events; v1 renders it as a small footer line. ASSUMED.
- **EV6 (OBSERVED).** Event or attendance posters (0, 732, 737, 785, 864):
  - headline "We're Attending <Event>" with the event name in bold;
  - a sponsor-level pill;
  - a row of venue and date facts, each with a pin or calendar icon;
  - a row of up to 3-8 speaker circles with name (bold, accent colour), title and company;
  - a "What We're Bringing" row of 4 icon boxes (785, 864);
  - a QR code with a "Register now" CTA band at the bottom (785, 732).
- **EV7 (OBSERVED).** Webinar posters (521, 780, 821):
  - a pill row "Live Webinar | date | time" with icons;
  - time as "11:00 AM PDT" / "08:00 AM PDT" (zero-padded hour, uppercase AM/PM, US zone);
  - a "What to Expect" bullet list;
  - a "Reserve Your Seat" / "Register now" pill;
  - the speaker in a hexagon or circle frame with a name card.
- **EV8 (LIKELY).** The angled hero panel's art in 843 is an AI-style robot illustration; in 866, a data dashboard photo. It is never a portrait of a real person.
- **EV9 (ASSUMED).** QR codes are never generated by the image model: they would be fake. v1 has no QR slot. A real QR file can be supplied as a reference later. NDC Q8.

Counts: OBSERVED 8, LIKELY 1, ASSUMED 1 (+ table).

### 3.2 `one_pager` (71)

**Zone map, 4:5 portrait.** Measured on 455 (2250x2813) and 802 (2160x2700); also checked 430, 464, 736.

| zone | 455 | 802 | system default (ASSUMED from both) |
|---|---|---|---|
| logo lockup | 5-48, 3-6 | 3-48, 2-5 | 5-48, 2-6 |
| hero image (rounded rect / angled frame) | 60-97, 5-32 | 53-100, 0-31 | 58-96, 5-30 |
| headline (2-3 lines) | 5-57, 14-24 | 3-50, 8-19 | 5-56, 9-21 |
| intro paragraph (subheadline/overview) | 5-57, 25-32 | 3-50, 21-30 | 5-56, 22-31 |
| sections band (cards/columns) | 4-96, 34-88 | 1-99, 33-85 | 4-96, 33-86 |
| CTA band (navy/indigo, white text) | 0-100, 90-96 | 1-99, 86-93 | 0-100, 87-94 |
| contact line | 10-90, 96-99 | 16-84, 94-98 | 8-92, 95-99 |

- **OP1 (OBSERVED).** Reading order: lockup → headline → intro → sections → CTA band → contact line. Seen in 455, 802, 430, 464, 736.
- **OP2 (OBSERVED).** Sections are presented as:
  - a rounded white or tinted card with a title and a short body (455 "What It Does?");
  - a full-width indigo or violet band holding a white card with 3 icon + bold-lead + text rows (455 "Key Benefits");
  - 3-5 icon columns (455 "Capabilities at a Glance", 802 "How DynaTech Helps");
  - two side-by-side coloured cards (802 "Key Benefits" / "Why This Matters").
- **OP3 (OBSERVED).** Bullet style: a bold lead phrase in a colour, then regular text ("Lead: text" in the Content Agent maps to this) (455, 802, 430).
- **OP4 (OBSERVED).** Each section title has a short coloured underline bar (455 "What It Does?", "Capabilities at a Glance"; 802).
- **OP5 (OBSERVED).** The CTA line sits on a full-width navy (#283060 sampled, ≈ Indigo #263367) band in white with bold emphasis (455, 464, 736). The contact line sits below it on white.
- **OP6 (OBSERVED).** Dominant section colour in 2025-26 is a **violet-indigo** (#433FAE / #493FCA / #3838A0 / #603CA5 sampled in 455, 802, 736, 430). This is not in the brand guide palette (closest is Indigo #263367). The system uses brand-guide Indigo and Blue by default. NDC Q3.
- **OP7 (OBSERVED).** Line icons in one accent colour (indigo/violet) inside sections; never photos in the sections band (455, 802, 736).
- **OP8 (OBSERVED).** Body text is small. About 1.8 % of canvas width (≈40 px at 2250 wide, ≈19 px at 1080 wide) in 455 and 802. That is below the system's mobile minimum. See section 6, T7.
- **OP9 (LIKELY).** Event one-pagers (791, 805) use the same frame with date/time pills, a speaker photo and a QR. v1 routes those to `event_or_webinar`.

Counts: OBSERVED 8, LIKELY 1, ASSUMED 1 (default zone column).

### 3.3 `headline_boxes` (closest real format: headline + hero, 483)

The Content Agent's `headline_boxes` (headline, 2-3 box labels, bottom line) has **no exact twin** among single images. The headline + hero format is the dominant single-image post; box rows exist only as components:
- event "What We're Bringing" rows: 785, 813, 817, 864;
- one-pager icon columns: 455, 802;
- headline highlight boxes: 600, 636.

The layout is therefore composed from OBSERVED parts. The composition itself is ASSUMED.

| zone (1:1 default, ASSUMED composition) | evidence |
|---|---|
| logo lockup 6-56, 5-11 | B2/B3 (443, 741, 763) |
| headline 6-62, 15-38, 2-3 lines | 600 (x 6-55, y 30-63 at 16:9), 763 (13-58, 27-38) |
| hero visual 50-100, 10-62, angled or hexagon-cut panel or glass card | 600, 741, 763 |
| box row: 3 rounded cards with icon + label, 6-94, 62-84 | 785 (14-96, 62-85), 802 (2-98, 33-53) |
| bottom line 6-94, 87-94 | 455 CTA band, 802 |

- **HB1 (OBSERVED).** The headline is 1-4 lines, Title Case, left-aligned, with two-tone emphasis (B10) (600, 636, 741, 763, 843).
- **HB2 (OBSERVED).** The hero visual occupies the right half (16:9: x 45-100; 1:1: right or lower half). It is framed by an angled, hexagon or rounded shape, never a full-bleed photo behind the headline. Seen in 600, 741, 763, 843, plus 2024 HH rows ("hexagon photo", "circle photo").
- **HB3 (OBSERVED).** 2026 headline posts use a glassmorphism style: a translucent white rounded card over soft blue/teal shapes, with product-style 3D icons (707-709, 715-717, 747, 750-752, 763, 768, 810-812, 827-829, 852-855, 861-863). This is a style variant, not a different layout.
- **HB4 (OBSERVED).** Box cards are rounded rectangles with a line icon above a 2-6 word label, centred text, and light grey or white fill on a light background (785, 864, 802).
- **HB5 (ASSUMED).** The bottom line sits in a full-width navy band at the bottom, like the one-pager CTA band (OP5).
- **HB6 (OBSERVED).** Microsoft product icons appear as illustrations on many 2025-26 posts (600 Power BI and Fabric icons, 763, 768). They are third-party marks and are not allowed unless the official file is supplied. See section 7, K5.

Counts: OBSERVED 5, LIKELY 0, ASSUMED 1 (+ composition).

### 3.4 Carousel: `carousel_cover`, `carousel_content`, `carousel_closing` (outside the analysed set)

Carousels are folders of pages, excluded by "only consider one pagers". Rules come from brand guide p.18 (carousel intro/outro designs) and the single-image brand layer. **All carousel zone maps are ASSUMED.**

- **CA1 [BRAND GUIDE].** Intro (cover) and outro (closing) slides have their own designs; content slides share one plain frame.
- **CA2 (ASSUMED).** Every slide uses 4:5 (1080x1350): the same frame as one-pagers, the tallest LinkedIn document page.
- **CA3 (ASSUMED).** Cover zones:
  - lockup 8-56, 5-10;
  - title 8-92, 30-58 (3-10 words, two-tone);
  - cover line 8-92, 60-70;
  - hero art 0-100, 72-100;
  - a "swipe" chevron motif bottom-right.
- **CA4 (ASSUMED).** Content slide zones:
  - small lockup 8-40, 4-8;
  - slide number 84-92, 4-8;
  - title 8-92, 14-30;
  - body 8-92, 34-80;
  - an optional icon 70-92, 82-94.
  - No photo.
- **CA5 (ASSUMED).** Closing slide zones:
  - lockup 20-80, 10-16;
  - CTA 8-92, 36-62;
  - contact line 8-92, 84-92 on a navy band.
- **CA6 (ASSUMED).** One style block (palette, type, motifs, background treatment) is shared by every slide of a carousel, so slides look like one set.

Counts: OBSERVED 0, LIKELY 0, ASSUMED 5, BRAND GUIDE 1.

## 4. Colour (exact values)

| role | hex | source | evidence | tag |
|---|---|---|---|---|
| primary dark (text, bands) | **#263367** Indigo | brand guide | sampled #283060 (455 CTA band), #273685 (464), #2B3D6B (732) | OBSERVED |
| primary blue (blocks, emphasis) | **#1D99D5** Curious Blue | brand guide | sampled #1898D0 / #1F9CD7 / #239DD7 (443, 843, 844) | OBSERVED |
| primary green (accents, stripes, tags) | **#83C041** Green Peas | brand guide | sampled #80C040 (866 tag), 843 stripes, 741 band | OBSERVED |
| light warm background | **#FFF9E9** Cosmic Latte | brand guide | not seen dominant in 2025-26 | ASSUMED available |
| secondary blue (emphasis text on light) | **#1870B8** | brand guide | sampled #1A71AE (732), #1868A0 | OBSERVED |
| sky / tint | #21BBEC, #ADE9FB | brand guide | glass posts 763, 768 (#B6D7EC, #9BC6E8) | OBSERVED |
| accent warm | #FEB813 (gold) | brand guide | sampled #FCB517 (732), orange #F08820 / #D48040 (785, 0) | OBSERVED |
| neutrals | #F2F2F2, #828282, #505050 | brand guide | #F4F4F4 / #EBECEC (785), light tint #F4FAFF (455) | OBSERVED |
| white canvas | #FFFFFF | – | 47-49 % of 443 / 844; 35 % of 455 | OBSERVED |
| headline navy (regular lines) | #0B1A3F (sampled #081840) | not in guide | 843 | LIKELY: system uses #263367 |
| violet-indigo (one-pager sections) | #433FAE / #493FCA | not in guide | 430, 455, 736, 802 | OBSERVED, NDC Q3 |
| purple (webinar background) | #3E0972 / #7830A6 | ≈ secondary #682879 | 780, 821 | OBSERVED, conflicts with guide |

- **C1 [BRAND GUIDE].** Secondary colours must never be the dominant colour.
  - 780 and 821 (purple-dominant webinars) and the 2024 cream/orange posts (228, 263-266, 401-404) break this.
  - Treated as known failure pattern K7.
- **C2 (OBSERVED).** Ratio of use in the best examples:
  - white or very light ≈ 45-55 %;
  - Curious Blue 13-16 %;
  - navy/indigo 10-20 %;
  - green ≤ 5 % (accent only);
  - the hero image takes the rest (443, 844, 455).
- **Contrast pairs** (WCAG 2.1, computed):

| pair | ratio | verdict at 4.5:1 |
|---|---|---|
| #263367 on #FFFFFF | 11.99:1 | pass, any size |
| #FFFFFF on #263367 | 11.99:1 | pass |
| #505050 on #FFFFFF | 8.06:1 | pass |
| #1870B8 on #FFFFFF | 5.19:1 | pass |
| #83C041 on #263367 | 5.47:1 | pass |
| #21BBEC on #263367 | 5.36:1 | pass |
| #FEB813 on #263367 | 6.90:1 | pass |
| #000000 on #1D99D5 | 6.57:1 | pass |
| **#1D99D5 on #FFFFFF** (series headline emphasis) | 3.20:1 | **fails 4.5:1**; passes 3:1 large text only |
| **#FFFFFF on #1D99D5** (series block title) | 3.20:1 | **fails 4.5:1**; large text only |
| **#83C041 on #FFFFFF** | 2.19:1 | fails |
| **#FFFFFF on #F08820** (785 CTA band) | 2.4-2.55:1 | **fails** (K8) |

- **C3 (decision, ASSUMED).** All on-image text must meet 4.5:1.
  - Emphasis text on light backgrounds uses #1870B8 (5.19:1), not #1D99D5.
  - Curious Blue is used for shapes, blocks and decorative elements.
  - A block that carries text uses #1870B8 or #263367 fill with white text.
  - `brand.json` has a switch `allow_large_text_3_to_1` (default **false**) that, when true, restores the observed Curious Blue headline emphasis for text at headline size. NDC Q4.

## 5. Typography

- **T1 (OBSERVED).** Sizes relative to canvas height:

| element | 1:1 | 16:9 | 4:5 one-pager | evidence |
|---|---|---|---|---|
| headline line height | ≈5 % (cap ≈3.5 %) | ≈6 % | ≈3.2 % | 844, 843, 455 |
| series title | ≈4 % | ≈4.5 % | – | 844, 843 |
| speaker name | ≈2.5 % | ≈3 % | – | 843, 844 |
| speaker title / "DATE" label | ≈1.3 % | ≈1.7 % | – | 843 |
| date | ≈2.5 % | ≈3 % | – | 843 |
| one-pager body | – | – | ≈1.4 % of height (1.8 % of width) | 455, 802 |

- **T2 (OBSERVED).** Weights: bold (700) for emphasis and names on event posters; regular (400) for the rest of the headline, body and titles; semibold (600) for section titles (455, 802, 843).
- **T3 (OBSERVED).** Alignment is left-aligned for headlines and body. Centred text appears only inside box cards, icon columns and CTA bands (785, 802, 455).
- **T4 (OBSERVED).** Line counts: headline 2-4 lines; speaker block 2 lines; date block 2 lines; one-pager bullet 1-2 lines.
- **T5 (OBSERVED).** Maximum words per element match the Content Agent limits: headline ≤14 words, box label ≤6, bottom line ≤20, one-pager bullet ≤18, detail line ≤20. The longest observed headline is 14 words (843: "Why the Next Generation of Supply Chains Will Be Built on Intelligence, Not Just Visibility"). The Content Agent limits are the source of truth.
- **T6 (ASSUMED).** Image models cannot be forced to use a named font. The prompt asks for "a clean geometric sans-serif similar to Montserrat" and one family per image.
- **T7 (ASSUMED, mobile minimum).** Minimum text size:
  - 2.2 % of canvas width for all text except one-pager body and footer lines;
  - 1.8 % of width for those (the observed one-pager practice).
  - That gives ≈24 px / ≈19 px at 1080 px wide. NDC Q5.

## 6. Text rules

- **X1 (OBSERVED).** Headlines and titles are in Title Case (443, 600, 763, 785, 802, 843). The system does **not** change case: the text is copied exactly.
- **X2 (OBSERVED).** Date format, events and series:
  - Zero-padded day, ordinal suffix (superscript), full month name, four-digit year.
  - Until June 2026 there was no comma ("04th November 2025" 443, "24th February 2026" 741).
  - From April/July 2026 a comma before the year appears ("07th April, 2026" 785, "21st July, 2026" 843/844, "04th August, 2026" 866).
  - Inconsistent within one post: 845 (vertical crop of 843) shows "21st July 2026" without the comma. This is a defect (K9).
  - Rule for the system: house format **`DDth Month, YYYY`** (latest pattern). It is applied only to dates the system formats itself; Content Agent text is never rewritten. NDC Q6.
- **X3 (OBSERVED).** Times: "11:00 AM PDT", "08:00 AM PDT", "11:00 AM PST" (521, 780, 821).
- **X4 (LIKELY).** Date ranges are inconsistent: "March 17-19, 2025" (522), "May 12 – 15, 2026" (781), "Oct 19-23 2025" (691). Copied exactly.
- **X5 (OBSERVED).** Names appear as "First Last" with no honorifics, and the job title on its own line (443, 741, 785, 843, 866). Event posters add the company "DynaTech Systems" on a third line (785).
- **X6 (OBSERVED).** Contact line: `sales@dynatechconsultancy.com | www.dynatechconsultancy.com` (Content Agent `CONTACT_LINE`). One-pagers prefix "Contact us:" / "Visit:" (455). The system copies the supplied contact line exactly.
- **X7 (OBSERVED).** No hashtags on images (B12). No emoji. Punctuation as written; a question mark in headlines is allowed (741).
- **X8 (OBSERVED).** Booth and sponsor: "Booth #465" style, "Proud Sponsor | …" with pipe separators (785, 732).

## 7. Known failure patterns (become negative rules)

| id | pattern | evidence | negative rule in `rules.json` |
|---|---|---|---|
| K1 | third-party character IP | 630 (Yoda), 797 (Darth Vader) | no copyrighted characters, mascots or film/TV references |
| K2 | photos of real public figures not owned | 488-490 (Satya Nadella), 117, 152, 161, 165, 185, 189 (historic figures), 569 | never depict a real or look-alike person; only supplied staff photos |
| K3 | AI-generated person | 309 (AI avatar) | never generate a human face; people only from supplied photo files |
| K4 | third-party company logos | 18-20, 52-54, 118-121, 176-177, 290-293, 512-514, 518-520, 565, 742, 784 | no logos except the supplied lockup; no partner or award badges unless supplied |
| K5 | Microsoft product icons redrawn by the model | 600, 763, 768 (product icons as art) | no Microsoft product logos or icons unless the official file is supplied; never redraw the Microsoft partner badge |
| K6 | condensed off-brand typeface | 236-239, 391-394, 515-516, 529-531 | one geometric sans-serif family; no condensed, script or serif faces |
| K7 | secondary colour dominant | 228, 263-266, 401-404, 780, 821 | the palette must be dominated by white/light, Indigo and Blue; secondary colours only as accents |
| K8 | low-contrast text | 785 (white on orange 2.4:1); Curious Blue text on white 3.2:1 (443, 843) | all text meets 4.5:1 (C3) |
| K9 | inconsistent date format within one post | 843/844 vs 845 | one date format per post; dates copied exactly |
| K10 | QR codes and fake UI text | 785, 737 (real QRs); 843 hero shows gibberish UI text in the robot screen | no QR codes; no readable text in art (screens use abstract shapes) |
| K11 | third-party event art reused as the post | 457, 705 | out of scope; never imitate another organisation's branding |

## 8. Brand layer vs slots (what is fixed vs what varies)

| fixed: brand layer (same on every image) | varies: slots (filled from the Content Agent `graphic`) |
|---|---|
| lockup file and its placement rules (B1-B5) | headline (two-tone split by line) |
| palette and contrast pairs (section 4) | subheadline (series name / event name / intro) |
| one sans-serif family, weights, size ratios (section 5) | boxes[].title / .detail |
| motif set: stripes, accent square, dot grid, chevrons, angled/hexagon panels, rounded cards (B11) | bottom_line, cta_line |
| footer: contact line format (B8) | slides[].title / .body, sections[].title / .body / .bullets |
| negative rules (section 7) | details[] (date, role/booth, venue, speaker lines) |
| | hero art subject (art-direction brief, no text) |
| | speaker photo (supplied file only) |

## 9. NEEDS DESIGNER CONFIRMATION: questions

1. **Q1 (B4)** Only the dark-on-light lockup file exists. Should a white/reversed lockup be supplied for dark designs, or must the lockup always sit on a light tab (current rule)?
2. **Q2 (B9)** What is the official typeface? Images look like Montserrat (series) and Poppins (one-pagers); the brand guide looks like Overpass.
3. **Q3 (OP6)** The violet-indigo (#433FAE-#493FCA) used in 2025-26 one-pagers is not in the brand guide. Approve it as a palette extension, or keep Indigo #263367?
4. **Q4 (C3)** Curious Blue headline text on white is 3.2:1 (all speaker series). Allow the WCAG large-text 3:1 exception at headline size (`allow_large_text_3_to_1`), or switch emphasis to #1870B8 (5.2:1, the current default)?
5. **Q5 (T7)** Minimum text size: 2.2 % of width (≈24 px at 1080) generally and 1.8 % for one-pager body. Agree?
6. **Q6 (X2)** House date format: "21st July, 2026" (comma) or "21st July 2026"? Keep the zero-padded "04th"?
7. **Q7 (3.4)** Carousel zone maps are assumed. Please supply one approved carousel (cover, content, closing) to replace the assumptions.
8. **Q8 (EV9)** Should registration QR codes be added as supplied files, never generated?
9. **Q9 (EV1)** Which series templates must the system reproduce? Currently: Agile Navigator Insights as the default variant; Growth Equation, Digital Finance and CodeMinds as later variants.
10. **Q10 (HB3)** Is the 2026 glassmorphism look the current standard for headline posts, or one campaign?
11. **Q11 (B7)** Display name "DynaTech Systems" (logo wording) is the default and "Dynatech Consultancy" is never used. Confirm with marketing.
12. **Q12 (K5)** Microsoft product icons appear on many 2025-26 posts. May the system use them if marketing supplies the official icon files, and which ones?
