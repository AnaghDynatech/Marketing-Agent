"""Adding, editing and deleting sources: only a Marketing Head or an Admin may, and a link typed in by hand is checked
first. No database: the role and link checks run before any query, and the routes run on a bare app with the
signed-in user stubbed.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import CurrentUser, get_current_user
from app.routers import sources
from app.source_links import new_source_link


# ---------------------------------------------------------------------------------- one link typed in by hand

def test_a_link_with_no_type_gets_the_type_its_address_gives():
    assert new_source_link("https://www.youtube.com/@MicrosoftAzure").source_type == "video"
    assert new_source_link("https://www.linkedin.com/showcase/x/").source_type == "ebook"
    link = new_source_link("  https://blog.example.com/fabric/).  ", category="  Microsoft Fabric  ")
    assert (link.url, link.source_type, link.category) == ("https://blog.example.com/fabric/", "blog", "Microsoft Fabric")


def test_an_empty_category_is_left_for_uncategorized_and_the_read_setting_follows_the_link():
    link = new_source_link("https://www.linkedin.com/showcase/x/", source_type="blog", category="   ")
    assert link.category is None  # insert_links files it under "Uncategorized"
    assert link.auto_fetchable is None  # worked out from the link when saved: LinkedIn is never read


@pytest.mark.parametrize(
    "url, source_type, message",
    [
        ("blog.example.com", None, "Enter a full web address that starts with http:// or https://."),
        ("ftp://files.example.com/x", None, "Enter a full web address that starts with http:// or https://."),
        ("https://blog.example.com", "podcast", "Choose Blog, eBook or YouTube as the type."),
        ("https://blog.example.com", "video", "Only a YouTube link can be a YouTube source."),
        ("https://youtu.be/abc", "blog", "A YouTube link can only be a YouTube source."),
    ],
)
def test_a_link_that_cant_be_a_source_is_refused_with_a_plain_sentence(url, source_type, message):
    with pytest.raises(ValueError) as exc:
        new_source_link(url, source_type)
    assert str(exc.value) == message


# ---------------------------------------------------------------------------------- who may add and delete

def _client(role: str | None) -> TestClient:
    app = FastAPI()
    app.include_router(sources.router)
    if role is not None:
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=7, email="x@y.z", name="X", role=role)
    return TestClient(app)


def test_only_a_marketing_head_or_an_admin_manages_sources():
    assert sources.SOURCE_MANAGERS == ("marketing_head", "admin")


@pytest.mark.parametrize("role", ["user", "director"])
def test_other_roles_can_not_add_import_edit_or_delete(role):
    client = _client(role)
    add = client.post("/sources", json={"industry": "IT", "url": "https://blog.example.com"})
    upload = client.post("/sources/upload", data={"industry": "IT"}, files={"file": ("a.txt", b"https://a.example.com")})
    edit = client.patch("/sources/1", json={"url": "https://blog.example.com"})
    delete = client.delete("/sources/1")
    for response in (add, upload, edit, delete):
        assert response.status_code == 403
        assert response.json()["detail"] == "You don't have permission to do this."


def test_signed_out_callers_are_asked_to_sign_in():
    client = _client(None)
    assert client.post("/sources", json={"industry": "IT", "url": "https://blog.example.com"}).status_code == 401
    assert client.patch("/sources/1", json={"url": "https://blog.example.com"}).status_code == 401
    assert client.delete("/sources/1").status_code == 401


@pytest.mark.parametrize("role", ["marketing_head", "admin"])
def test_a_manager_gets_the_reason_when_the_link_is_unusable(role):
    client = _client(role)
    add = client.post("/sources", json={"industry": "IT", "url": "not a link"})
    edit = client.patch("/sources/1", json={"url": "https://blog.example.com", "source_type": "video"})
    assert add.status_code == edit.status_code == 400
    assert add.json()["detail"] == "Enter a full web address that starts with http:// or https://."
    assert edit.json()["detail"] == "Only a YouTube link can be a YouTube source."
