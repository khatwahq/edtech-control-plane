import re

import pytest

from onboarding import brand_form, brand_rules


def test_white_on_main_colour_requires_seven_to_one():
    problems = brand_form.contrast_problems({"color_primary": "#2563eb"})

    (message,) = problems["color_primary"]
    assert "white on your main colour" in message.lower()
    assert re.search(r"\b5\.\d to 1\b", message)
    assert "7 to 1" in message


def test_accent_on_main_colour_requires_four_and_a_half_to_one():
    problems = brand_form.contrast_problems({"color_accent": "#203b89"})

    message = next(text for text in problems["color_accent"] if "accent on main colour" in text.lower())
    assert "1.0 to 1" in message
    assert "4.5 to 1" in message


def test_default_colours_pass_contrast_checks():
    assert brand_form.contrast_problems(brand_form.defaults()) == {}


@pytest.mark.parametrize(
    ("colour", "shade"),
    [  # what the platform's own function gives for each
        ("#194e6b", "#30607a"),
        ("#000", "#666666"),
        ("#FFFFFF", "#8c8c8c"),
        ("#f2b01e", "#b68417"),
        ("#1f3a8a", "#41589c"),
        ("#6c5534", "#735e3e"),
        ("#64748B", "#64748b"),
    ],
)
def test_the_shade_for_a_video_player_is_the_platforms(colour, shade):
    assert brand_form.on_dark_bar(colour) == shade
    assert brand_rules.contrast(shade, "#000000") >= 3 and brand_rules.contrast(shade, "#ffffff") >= 3
