"""Zones des réponses : recalage sur l'encre, zones aberrantes, chevauchements (fonctions pures, Pillow seul)."""
import pytest

pytest.importorskip("PIL")
from PIL import Image, ImageDraw

from services import zone_fix


def page(bandes):
    """Page blanche 1000 x 1000 (1 pixel = 1 ‰) avec des lignes d'écriture noires aux ordonnées données (y_haut, y_bas)."""
    img = Image.new("RGB", (1000, 1000), "white")
    d = ImageDraw.Draw(img)
    for y0, y1 in bandes:
        d.rectangle([100, y0, 800, y1], fill="black")
    return img


def test_borner_clamps_and_rejects_degenerate():
    assert zone_fix.borner((-20, 950, 1200, 100)) == (0, 950, 1000, 50)
    assert zone_fix.borner((10, 10, 0, 50)) is None and zone_fix.borner(None) is None and zone_fix.borner(("a", 1, 2, 3)) is None
    assert zone_fix.borner((2000, 10, 50, 50)) is None                       # entièrement hors de la page


def test_plausible_rejects_page_sized_and_tiny_zones():
    assert zone_fix.plausible((50, 100, 800, 60))
    assert not zone_fix.plausible((0, 0, 1000, 900))                         # presque toute la page
    assert not zone_fix.plausible((50, 100, 10, 60)) and not zone_fix.plausible((50, 100, 800, 3))


def test_overlapping_zones_are_cut_where_the_next_one_starts():
    r = {1: {"page": 1, "zone": (50, 100, 800, 300)}, 2: {"page": 1, "zone": (50, 250, 800, 100)}, 3: {"page": 2, "zone": (50, 100, 800, 300)}}
    zone_fix.degager_chevauchements(r)
    assert r[1]["zone"] == (50, 100, 800, 150) and r[2]["zone"] == (50, 250, 800, 100) and r[3]["zone"] == (50, 100, 800, 300)


def test_side_by_side_zones_are_left_alone():
    r = [{"page": 1, "zone": (50, 100, 300, 200)}, {"page": 1, "zone": (500, 150, 300, 200)}]
    zone_fix.degager_chevauchements(r)
    assert r[0]["zone"] == (50, 100, 300, 200)


def test_answer_announced_on_blank_is_found_between_its_neighbours():
    img = page([(100, 130), (300, 330), (500, 530)])
    found = {1: {"page": 1, "texte": "a", "zone": (80, 95, 750, 45)},
             2: {"page": 1, "texte": "b", "zone": (80, 700, 750, 60)},       # tombée sur du blanc : coordonnées fausses
             3: {"page": 1, "texte": "c", "zone": (80, 495, 750, 45)}}
    zone_fix.refine_answers(found, [img])
    y, h = found[2]["zone"][1], found[2]["zone"][3]
    assert y <= 300 and y + h >= 330 and y + h < 500                          # encadre la ligne du milieu, sans mordre sur les voisines
    assert found[1]["zone"][1] <= 100 and found[3]["zone"][1] <= 500


def test_page_sized_zone_is_replaced_and_missing_zone_is_filled():
    img = page([(100, 130), (400, 430)])
    found = {1: {"page": 1, "texte": "a", "zone": (0, 0, 1000, 1000)}, 2: {"page": 1, "texte": "b", "zone": None}}
    zone_fix.refine_answers(found, [img])
    assert found[1]["zone"] is not None and found[1]["zone"][3] < 400
    assert found[2]["zone"] is not None and found[2]["zone"][1] >= found[1]["zone"][1]


def test_unknown_page_gives_no_zone_and_no_crash():
    found = {1: {"page": 5, "texte": "a", "zone": (10, 10, 500, 100)}}
    zone_fix.refine_answers(found, [page([(100, 130)])])
    assert found[1]["zone"] is None
