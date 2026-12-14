import pytest
from anpr_ml.plate_groups import GREEN, OTHER, RED, WHITE, YELLOW, plate_group, rarity_weights
from PIL import Image, ImageDraw


def _plate(body: tuple[int, int, int], ink: tuple[int, int, int]) -> Image.Image:
    picture = Image.new("RGB", (160, 48), body)
    draw = ImageDraw.Draw(picture)
    for x in range(20, 140, 24):
        draw.rectangle((x, 10, x + 10, 38), fill=ink)
    return picture


@pytest.mark.parametrize(
    ("body", "ink", "kind"),
    [
        ((190, 30, 50), (250, 250, 250), RED),
        ((235, 235, 235), (30, 30, 30), WHITE),
        ((20, 160, 120), (250, 250, 250), GREEN),
        ((230, 190, 30), (20, 20, 20), YELLOW),
        ((30, 60, 190), (250, 250, 250), OTHER),
    ],
)
def test_a_plate_is_named_by_its_body_colour(
    body: tuple[int, int, int], ink: tuple[int, int, int], kind: str
) -> None:
    assert plate_group(_plate(body, ink)) == kind


def test_a_plate_of_any_size_or_mode_is_named() -> None:
    assert (
        plate_group(_plate((190, 30, 50), (250, 250, 250)).resize((320, 96)).convert("L")) == WHITE
    )


def test_rare_kinds_get_more_turns_when_balancing_and_all_alike_when_not() -> None:
    kinds = ["red"] * 100 + ["green"] * 20
    even = rarity_weights(kinds, 0.0)
    assert len(set(even)) == 1
    balanced = rarity_weights(kinds, 0.5)
    assert balanced[-1] > balanced[0]
    share = sum(balanced[100:]) / sum(balanced)
    assert 20 / 120 < share < 0.5  # more than their share of the plates, never more than half


def test_a_handful_of_plates_is_not_shown_over_and_over() -> None:
    weights = rarity_weights(["red"] * 100 + ["odd"], 1.0, floor=10)
    assert weights[-1] == weights[0] * 10  # as if there were 10 of them, not 1
