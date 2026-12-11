"""Turns an uploaded file into source links.

A source is one link (a blog, an eBook page, a video) with a type and a category. An uploaded file is
only a way to add many of them at once, so it is read here and then thrown away: every link found in it
becomes its own `sources` row and the file itself is never stored.

Understands spreadsheets (.xlsx, .csv), Word (.docx), PDF and plain text. Pure functions apart from
`insert_links`, which is the one place that writes rows.

Categories come from the file itself, whatever its layout: a "Category" column, a row that is just a
section heading, the sheet name, a Word heading, or a heading line in text and PDF. A link with none of
these goes under "Uncategorized". Nobody has to pick a category when uploading.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from io import BytesIO, StringIO
from urllib.parse import urlparse

import openpyxl

ALLOWED_EXTENSIONS = {"xlsx", "csv", "docx", "pdf", "txt"}
# Formats people still have but we can't read; the message tells them what to do instead.
LEGACY_EXTENSIONS = {"xls": "an Excel .xlsx file", "doc": "a Word .docx file"}
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_URL_LENGTH = 1000
MAX_CATEGORY_LENGTH = 200
UNCATEGORIZED = "Uncategorized"
MAX_HEADING_LENGTH = 80

_URL_RE = re.compile(r"https?://[^\s<>\"'\[\]{}|\\^`]+", re.IGNORECASE)
_TRAILING_PUNCTUATION = ".,;:!?)]}'\""
# A header cell like this marks the column that holds each link's category.
_CATEGORY_HEADERS = {"category", "categories", "topic", "area", "product", "group", "section", "theme", "segment"}
# Header words that label a column of links or a column of notes, never a category.
_GENERIC_HEADINGS = {
    "link", "links", "url", "urls", "source", "sources", "website", "websites", "name", "title",
    "description", "notes", "note", "no", "sr no", "s no", "sl no", "#", "s.no",
}
_GENERIC_SHEET = re.compile(r"^(sheet|table|page)\s*\d*$", re.IGNORECASE)


class UnsupportedFile(Exception):
    """The file can't be read; the message is shown to the user as is."""


@dataclass(frozen=True)
class ExtractedLink:
    url: str
    category: str | None = None
    source_type: str | None = None
    auto_fetchable: bool | None = None


@dataclass
class Extraction:
    links: list[ExtractedLink] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---- URLs -------------------------------------------------------------------------------------


def clean_url(raw: str) -> str | None:
    """A trimmed http(s) URL with sentence punctuation removed from the end, or None if it isn't one."""
    url = (raw or "").strip().rstrip(_TRAILING_PUNCTUATION)
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or "." not in parsed.netloc:
        return None
    return url


def urls_in_text(text: str) -> list[str]:
    found = (clean_url(m.group(0)) for m in _URL_RE.finditer(text or ""))
    return [u for u in found if u]


def url_key(url: str) -> str:
    """What makes two URLs the same source: host in lower case, no trailing slash, no #fragment."""
    p = urlparse(url.strip())
    path = p.path.rstrip("/")
    return f"{p.netloc.lower()}{path}{'?' + p.query if p.query else ''}"


def infer_source_type(url: str) -> tuple[str, bool]:
    """(type, auto_fetchable) for a link that came without one. YouTube is a video. LinkedIn pages are
    tracked as eBooks and never auto-fetched (the project does not scrape LinkedIn). Anything else is a blog."""
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if host in ("youtube.com", "m.youtube.com", "youtu.be"):
        return "video", True
    if host.endswith("linkedin.com"):
        return "ebook", False
    return "blog", True


SOURCE_TYPES = ("blog", "ebook", "video")


def new_source_link(url: str, source_type: str | None = None, category: str | None = None) -> ExtractedLink:
    """One link typed in by hand, checked. ValueError (a plain sentence for the user) if it can't be a source.
    No type: worked out from the link. YouTube links are always the YouTube (video) type and only they can be;
    whether the link is read automatically always follows the link (LinkedIn never is). No category: filed
    under "Uncategorized" when saved."""
    cleaned = clean_url(url)
    if cleaned is None:
        raise ValueError("Enter a full web address that starts with http:// or https://.")
    if source_type is not None and source_type not in SOURCE_TYPES:
        raise ValueError("Choose Blog, eBook or YouTube as the type.")
    inferred, _ = infer_source_type(cleaned)
    if source_type == "video" and inferred != "video":
        raise ValueError("Only a YouTube link can be a YouTube source.")
    if inferred == "video" and source_type not in (None, "video"):
        raise ValueError("A YouTube link can only be a YouTube source.")
    name = (category or "").strip()[:MAX_CATEGORY_LENGTH] or None
    return ExtractedLink(url=cleaned, category=name, source_type=source_type or inferred)


# ---- Readers ----------------------------------------------------------------------------------

Cell = tuple[str, str | None]  # (text, hyperlink target)
Grid = list[list[Cell]]


def _is_heading_text(text: str) -> bool:
    t = text.strip().rstrip(":").strip()
    return (
        2 <= len(t) <= MAX_HEADING_LENGTH
        and t.lower() not in _GENERIC_HEADINGS
        and not t.isdigit()
        and not urls_in_text(t)
        and not t.lower().startswith(("http", "www."))
    )


def _links_from_grid(
    grid: Grid, warnings: list[str], where: str = "", sheet_name: str | None = None
) -> list[ExtractedLink]:
    """Every link in a table of cells. The category comes from a "Category" column if there is one, else
    from a row that holds only a heading, else from the sheet name. A category carries down over the
    empty cells and rows below it, as it does in merged cells."""
    category_col: int | None = None
    for row in grid[:10]:
        for i, (text, _) in enumerate(row):
            if text.strip().lower() in _CATEGORY_HEADERS:
                category_col = i
                break
        if category_col is not None:
            break

    out: list[ExtractedLink] = []
    current: str | None = None
    if sheet_name and not _GENERIC_SHEET.match(sheet_name.strip()):
        current = sheet_name.strip()[:MAX_HEADING_LENGTH]
    for row in grid:
        if category_col is not None and category_col < len(row):
            value = row[category_col][0].strip()
            if value and value.lower() not in _CATEGORY_HEADERS:
                current = value
        elif category_col is None:
            filled = [(t, h) for t, h in row if t.strip() or h]
            if len(filled) == 1 and not filled[0][1] and _is_heading_text(filled[0][0]):
                current = filled[0][0].strip().rstrip(":").strip()
                continue
        for i, (text, target) in enumerate(row):
            if i == category_col:
                continue
            urls = ([clean_url(target)] if target else []) + urls_in_text(text)
            for url in dict.fromkeys(u for u in urls if u):
                out.append(ExtractedLink(url=url, category=current))
            if not urls and text.strip().lower().startswith(("http", "www.")):
                warnings.append(f"Skipped something that isn't a valid link{where}: {text.strip()[:80]!r}")
    return out


def _read_xlsx(content: bytes, warnings: list[str]) -> list[ExtractedLink]:
    try:
        wb = openpyxl.load_workbook(BytesIO(content), data_only=True)
    except Exception as exc:
        raise UnsupportedFile(f"Couldn't read this Excel file: {exc}") from exc

    # The Social Media Repository layout (one sheet per source type) carries its own types and categories.
    from app.sources_import import bulk_workbook_links, is_bulk_sources_workbook

    if is_bulk_sources_workbook(wb):
        return bulk_workbook_links(wb, warnings)

    links: list[ExtractedLink] = []
    for ws in wb.worksheets:
        grid: Grid = [
            [
                (
                    "" if c.value is None else str(c.value),
                    c.hyperlink.target if c.hyperlink is not None and c.hyperlink.target else None,
                )
                for c in row
            ]
            for row in ws.iter_rows()
        ]
        links += _links_from_grid(grid, warnings, f" (sheet {ws.title!r})", ws.title)
    return links


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _read_csv(content: bytes, warnings: list[str]) -> list[ExtractedLink]:
    rows = list(csv.reader(StringIO(_decode(content))))
    return _links_from_grid([[(cell, None) for cell in row] for row in rows], warnings)


def _links_from_text(text: str) -> list[ExtractedLink]:
    """Links in running text. A short line without a link or a full stop ("Microsoft Azure", "Videos:")
    is taken as a heading, and the links below it get that category until the next heading."""
    headings: list[tuple[int, str]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip().rstrip(":").strip()
        if (
            _is_heading_text(stripped)
            and len(stripped.split()) <= 8
            and not stripped.endswith((".", ",", ";"))
        ):
            headings.append((offset, stripped))
        offset += len(line)

    out: list[ExtractedLink] = []
    for m in _URL_RE.finditer(text):
        url = clean_url(m.group(0))
        if not url:
            continue
        before = [h for pos, h in headings if pos < m.start()]
        out.append(ExtractedLink(url=url, category=before[-1] if before else None))
    return out


def _read_docx(content: bytes) -> list[ExtractedLink]:
    from docx import Document

    try:
        doc = Document(BytesIO(content))
    except Exception as exc:
        raise UnsupportedFile(f"Couldn't read this Word file: {exc}") from exc

    from docx.table import Table
    from docx.text.paragraph import Paragraph

    def is_heading(par: Paragraph) -> bool:
        style = (par.style.name or "").lower() if par.style is not None else ""
        text = par.text.strip()
        if style.startswith(("heading", "title")):
            return bool(text)
        runs = [r for r in par.runs if r.text.strip()]
        return bool(runs) and all(r.bold for r in runs) and _is_heading_text(text) and len(text.split()) <= 8

    links: list[ExtractedLink] = []
    current: str | None = None

    def add(par_or_text, hyperlinks: list[str], text: str) -> None:
        urls = [u for u in (clean_url(h) for h in hyperlinks) if u] + urls_in_text(text)
        for url in dict.fromkeys(urls):
            links.append(ExtractedLink(url=url, category=current))

    for child in doc.element.body.iterchildren():
        if child.tag.endswith("}p"):
            par = Paragraph(child, doc)
            if is_heading(par) and not urls_in_text(par.text):
                current = par.text.strip().rstrip(":").strip()[:MAX_HEADING_LENGTH]
                continue
            add(par, [h.url for h in par.hyperlinks], par.text)
        elif child.tag.endswith("}tbl"):
            for row in Table(child, doc).rows:
                for cell in row.cells:
                    add(cell, [h.url for p in cell.paragraphs for h in p.hyperlinks], cell.text)
    return links


def _read_pdf(content: bytes) -> list[ExtractedLink]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(content))
        text_parts: list[str] = []
        clickable: list[str] = []
        for page in reader.pages:
            for annot in page.get("/Annots") or []:  # clickable links
                action = annot.get_object().get("/A")
                uri = action.get("/URI") if action else None
                cleaned = clean_url(str(uri)) if uri else None
                if cleaned:
                    clickable.append(cleaned)
            text_parts.append(page.extract_text() or "")
    except Exception as exc:
        raise UnsupportedFile(f"Couldn't read this PDF: {exc}") from exc

    links = _links_from_text("\n".join(text_parts))
    seen = {url_key(l.url) for l in links}
    # Links that are only clickable (the visible text isn't the URL) have no position, so no heading.
    return links + [ExtractedLink(url=u) for u in dict.fromkeys(clickable) if url_key(u) not in seen]


def extract_links(filename: str, content: bytes) -> Extraction:
    """Every distinct link in the file. Raises UnsupportedFile with a plain-sentence reason."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension in LEGACY_EXTENSIONS:
        raise UnsupportedFile(f"Old .{extension} files can't be read. Save it as {LEGACY_EXTENSIONS[extension]} and try again.")
    if extension not in ALLOWED_EXTENSIONS:
        raise UnsupportedFile("Upload an Excel (.xlsx), CSV, Word (.docx), PDF or text file that lists the links.")
    if not content:
        raise UnsupportedFile("This file is empty.")
    if len(content) > MAX_FILE_BYTES:
        raise UnsupportedFile("Files can be up to 10 MB.")

    warnings: list[str] = []
    if extension == "xlsx":
        links = _read_xlsx(content, warnings)
    elif extension == "csv":
        links = _read_csv(content, warnings)
    elif extension == "docx":
        links = _read_docx(content)
    elif extension == "pdf":
        links = _read_pdf(content)
    else:
        links = _links_from_text(_decode(content))

    # One entry per distinct link, keeping the first one's category.
    unique: dict[str, ExtractedLink] = {}
    for link in links:
        if len(link.url) > MAX_URL_LENGTH:
            warnings.append(f"Skipped a link that is too long: {link.url[:60]}…")
            continue
        unique.setdefault(url_key(link.url), link)
    return Extraction(links=list(unique.values()), warnings=warnings)


# ---- Saving -----------------------------------------------------------------------------------


@dataclass
class InsertResult:
    added: int
    skipped_existing: int


def insert_links(industry_name: str, links: list[ExtractedLink], default_category: str | None = None) -> InsertResult:
    """Adds each link as a `sources` row, skipping any already in the list. A link keeps the category the
    file gave it; one without goes under `default_category`, or "Uncategorized"."""
    from app.db.models import Industry, Source
    from app.db.session import get_session

    fallback = (default_category or "").strip() or UNCATEGORIZED

    with get_session() as session:
        industry = session.query(Industry).filter_by(name=industry_name).one_or_none()
        if industry is None:
            industry = Industry(name=industry_name)
            session.add(industry)
            session.flush()

        existing = {url_key(s.url) for s in session.query(Source).filter_by(industry_id=industry.id).all()}
        added = skipped = 0
        for link in links:
            key = url_key(link.url)
            if key in existing:
                skipped += 1
                continue
            inferred_type, inferred_fetchable = infer_source_type(link.url)
            session.add(
                Source(
                    source_type=link.source_type or inferred_type,
                    category=(link.category or fallback)[:MAX_CATEGORY_LENGTH],
                    url=link.url,
                    industry_id=industry.id,
                    auto_fetchable=inferred_fetchable if link.auto_fetchable is None else link.auto_fetchable,
                )
            )
            existing.add(key)
            added += 1
    return InsertResult(added=added, skipped_existing=skipped)
