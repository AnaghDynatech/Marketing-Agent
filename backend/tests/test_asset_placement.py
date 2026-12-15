"""Which uploaded brand assets are placed on a generated image (app/routers/content.py _asset_matches_topic): a
person's photo only on a post that names that person, never because of the ordinary words of its description."""
from __future__ import annotations

import pytest

from app.routers.content import _asset_matches_topic

PERSON = {
    "name": "Mehul Thacker Dark Teal BG Wide",
    "asset_type": "person",
    "description": "Use only on LinkedIn posts that specifically feature Mehul Thacker - profile announcements, quotes, "
                   "speaker/session promos, or author bylines - where a wide image with a dark teal background is "
                   "appropriate. Do not use for other people, partner logos, or posts needing a neutral or vertical "
                   "image.",
}


@pytest.mark.parametrize("post", [
    # The post that got the photo: "that" and "feature" are words of the description.
    "OneLake Iceberg path rewriting GA. Create a shortcut to an existing Iceberg table so that readers can query it. "
    "A new feature for LinkedIn posts with partner logos and other people.",
    "Mehul joins the webinar.",  # one word of the name is not the person named
    "",
])
def test_a_person_photo_is_not_placed_on_a_post_that_does_not_name_the_person(post):
    assert _asset_matches_topic(PERSON, post) is False


@pytest.mark.parametrize("post", [
    "Meet Mehul Thacker at Convergence 2026.",
    "Join MEHUL THACKER's session on Copilot.",
])
def test_a_person_photo_is_placed_when_the_post_names_the_person(post):
    assert _asset_matches_topic(PERSON, post) is True


def test_a_one_word_person_name_must_appear():
    satya = {"name": "Satya", "asset_type": "person", "description": "Use on posts that feature Satya."}
    assert _asset_matches_topic(satya, "Satya speaks at Ignite.") is True
    assert _asset_matches_topic(satya, "Posts that feature agents.") is False


def test_other_assets_still_match_on_a_word_of_their_name_or_description():
    badge = {"name": "Solutions Partner badge", "asset_type": "badge", "description": "For Fabric announcements."}
    assert _asset_matches_topic(badge, "New in Fabric: shortcuts") is True
    assert _asset_matches_topic(badge, "Dynamics 365 Commerce update") is False
