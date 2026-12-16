import re

from onboarding import brand_form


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
