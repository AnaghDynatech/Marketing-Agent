"""Unit tests for app.source_links - pure parsing, no database and no API calls.

An uploaded file is only a way to add many links at once: every link in it becomes its own source and the
file is never stored. These tests pin what counts as a link, how the type and category are worked out, and
what is refused.
"""
from __future__ import annotations

from io import BytesIO

import openpyxl
import pytest
from docx import Document

from app.source_links import (
    UnsupportedFile,
    clean_url,
    extract_links,
    infer_source_type,
    url_key,
    urls_in_text,
)


def _xlsx(rows, hyperlinks=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    for coord, target in (hyperlinks or {}).items():
        ws[coord].hyperlink = target
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_clean_url_strips_sentence_punctuation_and_rejects_non_links():
    assert clean_url("https://a.com/x).") == "https://a.com/x"
    assert clean_url("  http://blog.example.org/post  ") == "http://blog.example.org/post"
    assert clean_url("ftp://a.com") is None
    assert clean_url("https://localhost/x") is None  # no dot in the host
    assert clean_url("not a link") is None


def test_urls_in_text_finds_every_link_in_a_paragraph():
    text = "Read https://a.com/one, then (https://b.org/two) and www.c.com is not a full link."
    assert urls_in_text(text) == ["https://a.com/one", "https://b.org/two"]


def test_url_key_ignores_case_trailing_slash_and_fragment():
    assert url_key("https://Example.com/Blog/") == url_key("https://example.com/Blog")
    assert url_key("https://a.com/x#top") == url_key("https://a.com/x")
    assert url_key("https://a.com/x?p=1") != url_key("https://a.com/x?p=2")


def test_source_type_is_worked_out_from_the_link():
    assert infer_source_type("https://www.youtube.com/watch?v=abc") == ("video", True)
    assert infer_source_type("https://youtu.be/abc") == ("video", True)
    assert infer_source_type("https://www.linkedin.com/showcase/x/") == ("ebook", False)
    assert infer_source_type("https://azure.microsoft.com/blog") == ("blog", True)


def test_text_file_gives_each_distinct_link_once():
    content = b"One https://a.com/x\nTwo https://a.com/x/\nThree https://b.com/y"
    result = extract_links("links.txt", content)
    assert [l.url for l in result.links] == ["https://a.com/x", "https://b.com/y"]


def test_csv_uses_the_category_column_and_carries_it_down():
    csv_bytes = b"Category,Link\nMicrosoft Azure,https://a.com/1\n,https://a.com/2\nFabric,https://f.com/1\n"
    result = extract_links("s.csv", csv_bytes)
    assert [(l.url, l.category) for l in result.links] == [
        ("https://a.com/1", "Microsoft Azure"),
        ("https://a.com/2", "Microsoft Azure"),
        ("https://f.com/1", "Fabric"),
    ]


def test_spreadsheet_reads_real_hyperlinks_behind_display_text():
    content = _xlsx([["Name", "Link"], ["Azure blog", "click here"]], {"B2": "https://azure.microsoft.com/blog"})
    result = extract_links("book.xlsx", content)
    assert [l.url for l in result.links] == ["https://azure.microsoft.com/blog"]


def test_spreadsheet_with_no_category_column_leaves_the_category_open():
    result = extract_links("book.xlsx", _xlsx([["https://a.com/1"], ["https://b.com/2"]]))
    assert [l.category for l in result.links] == [None, None]


def test_known_bulk_layout_keeps_its_own_types_and_categories():
    wb = openpyxl.Workbook()
    wb.active.title = "Videos"
    wb["Videos"].append([None, "Fabric", "https://www.youtube.com/watch?v=1", "a note that must not be stored"])
    wb.create_sheet("E-books").append([None, "Azure", "https://www.linkedin.com/showcase/azure/"])
    out = BytesIO()
    wb.save(out)
    links = {l.url: l for l in extract_links("repo.xlsx", out.getvalue()).links}
    video = links["https://www.youtube.com/watch?v=1"]
    assert (video.source_type, video.category, video.auto_fetchable) == ("video", "Fabric", True)
    ebook = links["https://www.linkedin.com/showcase/azure/"]
    assert (ebook.source_type, ebook.category, ebook.auto_fetchable) == ("ebook", "Azure", False)


def test_docx_reads_hyperlinks_and_table_text():
    doc = Document()
    doc.add_paragraph("See https://a.com/in-text for details.")
    table = doc.add_table(rows=1, cols=1)
    table.rows[0].cells[0].text = "https://b.com/in-table"
    out = BytesIO()
    doc.save(out)
    urls = [l.url for l in extract_links("brief.docx", out.getvalue()).links]
    assert urls == ["https://a.com/in-text", "https://b.com/in-table"]


def test_a_file_with_no_links_gives_no_links_and_the_caller_refuses_it():
    assert extract_links("notes.txt", b"just words, nothing to open").links == []


@pytest.mark.parametrize(
    "name, hint",
    [("old.xls", ".xlsx"), ("old.doc", ".docx"), ("pic.png", "Excel"), ("noext", "Excel")],
)
def test_unreadable_formats_say_what_to_do_instead(name, hint):
    with pytest.raises(UnsupportedFile) as err:
        extract_links(name, b"data")
    assert hint in str(err.value)


def test_empty_and_oversized_files_are_refused():
    with pytest.raises(UnsupportedFile):
        extract_links("a.txt", b"")
    with pytest.raises(UnsupportedFile):
        extract_links("a.txt", b"x" * (10 * 1024 * 1024 + 1))


def test_pdf_reads_clickable_links():
    from pypdf import PdfWriter
    from pypdf.annotations import Link

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_annotation(page_number=0, annotation=Link(rect=(10, 10, 100, 30), url="https://docs.example.com/guide"))
    out = BytesIO()
    writer.write(out)
    assert [l.url for l in extract_links("guide.pdf", out.getvalue()).links] == ["https://docs.example.com/guide"]


# ---- Categories come from the file itself ------------------------------------------------------


def test_spreadsheet_heading_rows_give_each_block_its_own_category():
    content = _xlsx(
        [
            ["Links"],  # a column label, not a category
            ["Microsoft Azure"],
            ["https://a.com/1"],
            ["https://a.com/2"],
            [None],
            ["Power Platform"],
            ["https://p.com/1"],
        ]
    )
    result = extract_links("book.xlsx", content)
    assert [(l.url, l.category) for l in result.links] == [
        ("https://a.com/1", "Microsoft Azure"),
        ("https://a.com/2", "Microsoft Azure"),
        ("https://p.com/1", "Power Platform"),
    ]


def test_each_sheet_name_is_the_category_for_its_links():
    wb = openpyxl.Workbook()
    wb.active.title = "Copilot"
    wb["Copilot"].append(["https://c.com/1"])
    wb.create_sheet("Fabric").append(["https://f.com/1"])
    out = BytesIO()
    wb.save(out)
    result = extract_links("book.xlsx", out.getvalue())
    assert {l.url: l.category for l in result.links} == {"https://c.com/1": "Copilot", "https://f.com/1": "Fabric"}


def test_category_column_wins_over_the_sheet_name():
    wb = openpyxl.Workbook()
    wb.active.title = "Everything"
    wb.active.append(["Topic", "Link"])
    wb.active.append(["Azure", "https://a.com/1"])
    wb.active.append(["Fabric", "https://f.com/1"])
    out = BytesIO()
    wb.save(out)
    result = extract_links("book.xlsx", out.getvalue())
    assert [l.category for l in result.links] == ["Azure", "Fabric"]


def test_text_headings_group_the_links_below_them():
    text = b"Microsoft Azure\nhttps://a.com/1\nhttps://a.com/2\n\nVideos:\nhttps://v.com/1\n"
    result = extract_links("links.txt", text)
    assert [(l.url, l.category) for l in result.links] == [
        ("https://a.com/1", "Microsoft Azure"),
        ("https://a.com/2", "Microsoft Azure"),
        ("https://v.com/1", "Videos"),
    ]


def test_sentences_are_not_taken_as_headings():
    text = b"These are the links we use every week, please read them.\nhttps://a.com/1\n"
    assert extract_links("links.txt", text).links[0].category is None


def test_docx_headings_become_categories():
    doc = Document()
    doc.add_heading("Dynamics 365", level=1)
    doc.add_paragraph("https://d.com/1")
    doc.add_heading("Case Studies", level=2)
    doc.add_paragraph("https://s.com/1")
    out = BytesIO()
    doc.save(out)
    result = extract_links("brief.docx", out.getvalue())
    assert [(l.url, l.category) for l in result.links] == [
        ("https://d.com/1", "Dynamics 365"),
        ("https://s.com/1", "Case Studies"),
    ]


def test_links_with_no_category_anywhere_are_left_without_one_to_be_filed_as_uncategorized():
    assert extract_links("l.txt", b"https://a.com/1").links[0].category is None
