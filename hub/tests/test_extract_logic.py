"""The reader's rules, without any OCR. Fast."""
import io
import json
import struct
import subprocess
import sys
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import product

import numpy as np
import pytest
from PIL import Image

from field.extract import arabic, dates, evidence, images, mrz, names, printed, reader
from field.extract.ocr import Line, Page, ZoneReading, _turn_points, box_on_photo
from field.fields import FIELDS

from .fixtures.extract import specimens

TODAY = date(2026, 12, 22)
PASSPORT = specimens.ICAO["mrz"]
CARD = ["I<UTOD231458907<<<<<<<<<<<<<<<", "7408122F1204159UTO<<<<<<<<<<<6", "ERIKSSON<<ANNA<MARIA<<<<<<<<<<"]
SMALL = ["I<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<", "D231458907UTO7408122F1204159<<<<<<<6"]


# --- the contract ------------------------------------------------------------

def test_field_names_match_the_hub():
    assert {str(k): set(v) for k, v in FIELDS.items()} == {k: set(v) for k, v in names.READS.items()}


def test_reader_never_loads_django():
    code = ("import sys, field.extract.reader as r, field.extract.child\n"
            "r.read_document([b'x'], 'OTHER')\n"
            "print([m for m in ('django', 'cv2', 'rapidocr', 'fastmrz', 'onnxruntime') if m in sys.modules])")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=reader.__file__.split("field")[0])
    assert done.stdout.strip() == "[]", done.stderr


@pytest.mark.parametrize("doc_type", ["PROOF_OF_ADDRESS", "BANK_STATEMENT", "OTHER"])
def test_pictures_only_types_are_not_even_opened(doc_type):
    assert reader.read_document([b"not a photo"], doc_type).to_json() == {"doc_type": doc_type, "fields": []}


def test_a_failing_library_cannot_leak_document_text(monkeypatch):
    def broken(*_):
        raise KeyError("BENSPECIMEN 209876543")
    monkeypatch.setattr(reader, "_read", broken)
    with pytest.raises(RuntimeError) as caught:
        reader.read_document([specimens.jpeg(Image.new("RGB", (400, 300)))], "PASSPORT")
    assert "BENSPECIMEN" not in str(caught.value) and "KeyError" in str(caught.value)
    assert caught.value.__suppress_context__


# --- photos ------------------------------------------------------------------

def fake_size(jpeg: bytes, width: int, height: int) -> bytes:
    """Change the size in a JPEG's header, as a decompression bomb would."""
    at = jpeg.index(b"\xff\xc0")
    return jpeg[:at + 5] + struct.pack(">HH", height, width) + jpeg[at + 9:]


@pytest.mark.parametrize("data", [
    b"", b"\xff\xd8\xff", b"garbage" * 100, b"\xff\xd8\xff" + bytes(5000),
    specimens.jpeg(Image.effect_noise((300, 300), 80))[:4000]])
def test_damaged_photos_give_a_clear_error(data):
    with pytest.raises(images.UnreadablePhoto, match="Page 2: "):
        images.load(data, 2)


def test_other_formats_and_bombs_are_refused():
    png = io.BytesIO()
    Image.new("RGB", (50, 50)).save(png, "PNG")
    with pytest.raises(images.UnreadablePhoto, match="not a JPEG"):
        images.load(png.getvalue())
    with pytest.raises(images.UnreadablePhoto, match="too many pixels"):
        images.load(fake_size(specimens.jpeg(Image.new("RGB", (50, 50))), 60000, 60000))
    with pytest.raises(images.UnreadablePhoto, match="too large"):
        images.load(b"\xff\xd8\xff" + bytes(images.MAX_BYTES))


def test_photos_are_turned_and_shrunk():
    picture = Image.new("RGB", (4400, 1000), "white")
    picture.paste("black", (0, 0, 2200, 1000))
    exif = Image.Exif()
    exif[0x0112] = 6  # the phone was held upright
    photo = images.load(specimens.jpeg(picture, exif=exif))
    assert photo.shape == (images.MAX_SIDE, round(1000 * images.MAX_SIDE / 4400), 3)
    assert photo[100].mean() < 10 and photo[-100].mean() > 245, "the left half is now on top"
    assert images.load(specimens.jpeg(Image.new("L", (80, 60)))).shape == (60, 80, 3)


@pytest.mark.parametrize("turn", range(4))
def test_boxes_follow_the_photo_as_it_was_taken(turn):
    """A mark at a known place keeps that place, whichever way the page had to be turned to read it."""
    photo = np.zeros((100, 200), np.uint8)
    photo[10:20, 30:70] = 1
    y, x = np.nonzero(np.rot90(photo, turn))
    corners = np.array([[x.min(), y.min()], [x.max() + 1, y.min()], [x.max() + 1, y.max() + 1], [x.min(), y.max() + 1]], float)
    height, width = np.rot90(photo, turn).shape
    assert box_on_photo([corners], Page([], None, turn, (width, height))) == [0.15, 0.1, 0.35, 0.2]
    assert sorted(map(tuple, _turn_points(np.array([[30., 10.], [70., 20.]]), turn, 200, 100))) == sorted(
        [tuple(corners.min(0)), tuple(corners.max(0))] if turn % 2 == 0 else
        [(corners[0][0], corners[2][1]), (corners[2][0], corners[0][1])])


# --- check digits and zones --------------------------------------------------

@pytest.mark.parametrize("text, digit", [("520727", "3"), ("AB2134<<<", "5"), ("L898902C3", "6"), ("740812", "2"),
                                         ("120415", "9"), ("ZE184226B<<<<<", "1"), ("D23145890", "7")])
def test_check_digits_from_icao_9303(text, digit):
    assert mrz.check_digit(text) == digit


def test_what_a_check_digit_can_and_cannot_see():
    """Swaps whose values differ by ten pass unseen; every other single mistake is caught."""
    value = {c: 0 if c == "<" else int(c, 36) for c in mrz.ALPHABET + "<"}
    for a, b in product(value, repeat=2):
        for weight in range(3):
            same = mrz.check_digit("1" * weight + a) == mrz.check_digit("1" * weight + b)
            assert same == ((value[a] - value[b]) % 10 == 0)
    assert all((value[a] - value[b]) % 10 == 0 for a, others in mrz.BLIND.items() for b in others)
    assert mrz.check_digit("S6L4A0K") == mrz.check_digit("8G1E0UK") == mrz.check_digit("86140A<")


@pytest.mark.parametrize("lines, layout, number", [(PASSPORT, mrz.TD3, "L898902C3"), (CARD, mrz.TD1, "D23145890"),
                                                   (SMALL, mrz.TD2, "D23145890")])
def test_icao_specimens(lines, layout, number):
    zone = mrz.parse(lines)
    assert zone.layout is layout and zone.composite_ok
    assert [zone.checked(f) for f in mrz.FIELDS] == [(number, True), ("740812", True), ("120415", True)]
    assert (zone.text("sex"), zone.text("nationality")) == ("F", "UTO")
    assert (zone.names().surname, zone.names().given, zone.names().odd) == ("ERIKSSON", "ANNA MARIA", False)


def test_a_card_number_longer_than_nine_characters():
    zone = mrz.parse(["I<UTOD23145890<7349<<<<<<<<<<<", "3407127M9507122UTO<<<<<<<<<<<2", "STEVENSON<<PETER<<<<<<<<<<<<<<"])
    assert zone.checked("document_number") == ("D23145890734", True) and zone.composite_ok


def test_every_single_wrong_digit_in_line_two_is_caught():
    for column in [*range(3, 7), *range(13, 20), *range(21, 28)]:
        for digit in "0123456789":
            if digit != PASSPORT[1][column]:
                zone = mrz.parse([PASSPORT[0], PASSPORT[1][:column] + digit + PASSPORT[1][column + 1:]])
                assert not all(zone.checked(f)[1] for f in mrz.FIELDS) and not zone.composite_ok


def test_a_shifted_line_cannot_pass_as_a_date():
    """Seen on a photo: a stray character in front moves every column, and the birth date's digit passes by luck."""
    shifted = mrz.parse([LINA[0], "2" + LINA[1].replace("<<", "<", 1)])
    assert mrz.check_digit(shifted.text("dob")) == shifted.lines[1][19] and shifted.checked("dob") == ("A16110", False)
    assert judge("dob", zone(LINA, second=shifted.lines), (0, 0, "Date de naissance : 09/11/2016")).level == "A"


def test_miscounted_filler_is_mended_but_nothing_else():
    assert mrz.parse([PASSPORT[0][:-2], PASSPORT[1].replace("<<<<<", "<<<<")]).lines == tuple(PASSPORT)
    assert mrz.parse([PASSPORT[0] + "<<", PASSPORT[1]]).lines == tuple(PASSPORT)
    assert mrz.parse([PASSPORT[0], PASSPORT[1].replace("L898", "L8988")[:-4]]) is None or not mrz.parse(
        [PASSPORT[0], PASSPORT[1].replace("L898", "L8988")[:-4]]).composite_ok
    assert mrz.parse([PASSPORT[0], "L898902C36UTO7408122F1204159ZE184226B12345610"]) is None, "no filler to mend"


@pytest.mark.parametrize("lines", [
    [], ["HELLO"], PASSPORT[:1], ["X" * 44, "Y" * 44], ["REPUBLIQUE ALGERIENNE", "DEMOCRATIQUE"],
    [PASSPORT[0].replace("<", "é"), PASSPORT[1]], CARD[:2], ["1<UTO" + CARD[0][5:], *CARD[1:]]])
def test_other_text_is_not_a_zone(lines):
    assert mrz.parse(lines) is None


def test_a_visa_is_not_a_passport():
    assert mrz.parse(["V" + PASSPORT[0][1:], PASSPORT[1]]).layout is mrz.VISA_A
    assert not mrz.parse(["V" + PASSPORT[0][1:], PASSPORT[1]]).composite_ok, "visas have no composite digit"


@pytest.mark.parametrize("field, surname, given, truncated, odd", [
    ("OULD<EXEMPLE<<LINA<<<<<<<", "OULD EXEMPLE", "LINA", False, False),
    ("DESSAI<<NOUR<IMAGINE<<<<<", "DESSAI", "NOUR IMAGINE", False, False),
    ("BENSPECIMEN<<ABDERRAHMANE", "BENSPECIMEN", "ABDERRAHMANE", True, False),
    ("ARKFREITH<<<<<<<<<<<<<<<<", "ARKFREITH", "", False, True),
    ("BENSPECIMEN<<YACINE<KK<K<<", "BENSPECIMEN", "YACINE KK K", False, True),
    ("BENSPECIMEN<<YACINE<<<C<<", "BENSPECIMEN", "YACINE C", False, True),
    ("BENSPECIMEN<<YAC1NE<<<<<<", "BENSPECIMEN", "YAC1NE", False, True)])
def test_names_in_the_zone(field, surname, given, truncated, odd):
    assert mrz.parse_names(field) == mrz.Names(surname, given, truncated, odd)


# --- dates -------------------------------------------------------------------

@pytest.mark.parametrize("text, day", [
    ("15 mars 1985", "1985-03-15"), ("15/03/1985", "1985-03-15"), ("15-03-1985", "1985-03-15"),
    ("15.03.1985", "1985-03-15"), ("15 03 1985", "1985-03-15"), ("1985/03/15", "1985-03-15"), ("1985.03.15", "1985-03-15"),
    ("1er juillet 2009", "2009-07-01"), ("le 27 AOÛT 1991 à SAINT-FICTIF", "1991-08-27"), ("12 AUG/AOÛT 1974", "1974-08-12"),
    ("2 déc. 2020", "2020-12-02"), ("29/02/2020", "2020-02-29"), ("1/7/2009", "2009-07-01")])
def test_printed_dates(text, day):
    assert [d.isoformat() for d, _, _ in dates.find(text)] == [day]


@pytest.mark.parametrize("text", [
    "31/02/2020", "29/02/2021", "12/13/2001", "00/05/1990", "15/03/85", "15 mars", "12 MAR/MAI 2001", "15 marz 1985",
    "01/06/20315", "115/03/1985", "5/03/1985", "1985", "119910123004560712", "1/2/3/1985", ""])
def test_impossible_or_partial_dates_are_never_completed(text):
    assert dates.find(text) == []


@pytest.mark.parametrize("field, text, day, certain", [
    ("dob", "850315", "1985-03-15", True), ("dob", "000229", "2000-02-29", True), ("dob", "270101", "1927-01-01", True),
    ("dob", "261222", "2026-12-22", False), ("dob", "261223", "1926-12-23", True), ("dob", "100601", "2010-06-01", True),
    ("dob", "200601", "2020-06-01", False), ("dob", "990230", None, False), ("dob", "45<<<<", None, False),
    ("dob", "450000", None, False), ("expiry_date", "310601", "2031-06-01", True), ("expiry_date", "120415", "2012-04-15", True),
    ("expiry_date", "991231", "1999-12-31", True), ("expiry_date", "600101", None, False), ("expiry_date", "461231", "2046-12-31", True)])
def test_centuries(field, text, day, certain):
    found, sure = dates.from_zone(text, field, TODAY)
    assert (found and found.isoformat(), sure) == (day, certain)


def test_every_two_digit_birth_year_gives_a_past_date():
    for year in range(100):
        day, _ = dates.from_zone(f"{year:02d}0615", "dob", TODAY)
        assert day.year % 100 == year and day <= TODAY and day.year >= 1911


# --- labels ------------------------------------------------------------------

def lines(*items, tilt=0.0, height=20.0, score=0.99):
    """(x, y, text) to OCR lines, as if the page lay turned by some degrees."""
    c, s = np.cos(np.radians(tilt)), np.sin(np.radians(tilt))
    out = []
    for x, y, text, *own in items:
        w = len(text) * 11
        corners = np.array([[x, y], [x + w, y], [x + w, y + height], [x, y + height]], float)
        out.append(Line(text, corners @ np.array([[c, s], [-s, c]]) + 300, own[0] if own else score))
    return out


def find(doc_type, *items, **options):
    return {k: [c.value for c in v] for k, v in printed.find(lines(*items, **options), doc_type, 1, TODAY).items()}


@pytest.mark.parametrize("tilt", [-8, 0, 3, 12])
def test_value_after_or_under_its_label(tilt):
    found = find("ID_CARD", (0, 0, "Nom : D’ESSAI"), (0, 60, "Prénom(s)"), (4, 88, "NOUR IMAGINE"), (0, 150, "Sexe :"),
                 (90, 150, "F"), (400, 60, "Né(e) le"), (400, 88, "27 août 1991"), (0, 220, "N° DE LA CARTE: 11 22 33 445"), tilt=tilt)
    assert found == {"surname": ["D'ESSAI"], "given_names": ["NOUR IMAGINE"], "sex": ["F"], "dob": ["1991-08-27"],
                     "document_number": ["112233445"]}


def test_two_languages_and_lost_spaces():
    found = find("PASSPORT", (0, 0, "Nom / Sumame"), (0, 28, "BENSPECIMEN"), (0, 80, "Datedenaissance/Date of birth"),
                 (0, 108, "15/03/1985"), (0, 160, "N° du passeport / Passport No"), (0, 188, "209876543"),
                 (0, 240, "Nationalité / Nationality"), (0, 268, "ALGÉRIENNE"))
    assert found == {"surname": ["BENSPECIMEN"], "dob": ["1985-03-15"], "document_number": ["209876543"], "nationality": ["DZA"]}


def test_arabic_that_came_out_as_latin_rubbish_is_not_a_value():
    found = find("PASSPORT", (0, 0, "Lieu de naissance / Place of birth al"), (0, 28, "EXEMPLEVILLE"),
                 (0, 80, "Prénoms / Given names"), (0, 108, "LINA"), (300, 80, "awy", 0.54))
    assert found == {"place_of_birth": ["EXEMPLEVILLE"], "given_names": ["LINA"]}


def test_a_missing_value_is_not_replaced_by_a_neighbour():
    assert find("PASSPORT", (0, 0, "Nom / Surname"), (0, 28, "Prénoms / Given names"), (0, 56, "LINA")) == {"given_names": ["LINA"]}
    assert find("PASSPORT", (0, 0, "Nom / Surname"), (0, 28, "xx", 0.4), (0, 56, "LINA")) == {}
    assert find("PASSPORT", (0, 0, "Date de naissance"), (0, 28, "ALGÉRIENNE")) == {}, "not a date"
    assert find("PASSPORT", (0, 0, "Nom"), (0, 120, "TOO FAR")) == {}


def test_similar_labels_are_kept_apart():
    found = find("BIRTH_CERTIFICATE", (0, 0, "EXTRAIT D'ACTE DE NAISSANCE"), (0, 60, "Acte N° : 00456"), (400, 60, "Année : 1991"),
                 (0, 120, "Nom : D'ESSAI"), (0, 180, "Né(e) le : 27/08/1991 à SAINT-FICTIF"), (0, 240, "Fils / Fille de : Papa Imaginaire"),
                 (0, 300, "Et de : FICTIVE Maman"), (0, 360, "Délivré le : 03/02/2025"), (0, 420, "Commune de : SAINT-FICTIF"))
    assert found == {"certificate_number": ["00456"], "registration_year": ["1991"], "surname": ["D'ESSAI"], "dob": ["1991-08-27"],
                     "place_of_birth": ["SAINT-FICTIF"], "father_name": ["Papa Imaginaire"], "mother_name": ["FICTIVE Maman"],
                     "commune": ["SAINT-FICTIF"]}
    assert "surname" not in find("BIRTH_CERTIFICATE", (0, 0, "Nom et prénoms : D'ESSAI Nour"), (0, 60, "Nom du père : ESSAI"))


def test_husband_and_wife_side_by_side_and_one_above_the_other():
    left = [(0, 0, "ÉPOUX"), (0, 40, "Nom : BENSPECIMEN"), (0, 80, "Prénoms : Yacine")]
    for x, y in ((600, 0), (0, 200)):
        wife = [(x, y, "ÉPOUSE"), (x, y + 40, "Nom : D'ESSAI"), (x, y + 80, "Prénoms : Nour")]
        assert find("FAMILY_BOOK", *left, *wife) == {"husband_name": ["BENSPECIMEN Yacine"], "wife_name": ["D'ESSAI Nour"]}
    assert find("FAMILY_BOOK", *left[:2], (600, 0, "ÉPOUSE")) == {}, "half a name is no name"
    assert find("MARRIAGE_CERTIFICATE", (0, 0, "Nom et prénoms de l'époux : BENSPECIMEN Yacine"),
                (0, 60, "Date du mariage : 1er juillet 2009"), (0, 120, "Lieu du mariage : SAINT-FICTIF")) == {
        "husband_name": ["BENSPECIMEN Yacine"], "marriage_date": ["2009-07-01"], "marriage_place": ["SAINT-FICTIF"]}


@pytest.mark.parametrize("name, text", [
    ("surname", "BENSPEC1MEN"), ("surname", "B"), ("surname", "محمد"), ("document_number", "PASSEPORT"),
    ("document_number", "12345"), ("national_number", "11991012300456071"), ("national_number", "1199101230045607123"),
    ("dob", "15/03/2085"), ("dob", "15/03/1985 16/03/1985"), ("expiry_date", "01/06/2131"), ("sex", "X"), ("sex", "MF"),
    ("nationality", "XYZ"), ("certificate_number", "00456A"), ("registration_year", "2085"), ("registration_year", "991")])
def test_text_of_the_wrong_kind_is_no_value(name, text):
    assert printed.value_of(name, text, TODAY) is None


# --- how much to believe -----------------------------------------------------

BOX = np.array([[0, 0], [440, 0], [440, 20], [0, 20]], float)


def zone(first, repaired=None, second="same", doubts=None):
    """What both engines said. By default they agree and nothing had to be repaired."""
    parsed = mrz.parse(first) if first else None
    return ZoneReading(parsed, mrz.parse(repaired) if repaired else parsed,
                       parsed if second == "same" else mrz.parse(second) if second else None, doubts or {}, [BOX] * 3)


def judge(name, zone, *items, doc_type="PASSPORT"):
    text = lines(*items)
    page = Page(text, zone, 0, (2000, 1000))
    candidates = printed.find(text, doc_type, 1, TODAY).get(name, [])
    if name in mrz.FIELDS:
        return evidence.checked_field(name, zone, 1, candidates, [page], [list(range(len(text)))], TODAY)
    return (evidence.name_field if "name" in name else evidence.coded_field)(name, zone, 1, candidates, [page])


YACINE = specimens.YACINE["mrz"]
LINA = specimens.LINA["mrz"]
NUMBER = (0, 0, "N° du passeport : 209876543")
DOB = (0, 40, "Date de naissance : 15/03/1985")


@pytest.mark.parametrize("name, item, value", [
    ("document_number", NUMBER, "209876543"), ("dob", DOB, "1985-03-15"),
    ("expiry_date", (0, 80, "Date d'expiration : 01/06/2031"), "2031-06-01")])
def test_level_a_needs_check_digit_and_print(name, item, value):
    got = judge(name, zone(YACINE), item)
    assert (got.value, got.level) == (value, "A") and got.source_text in item[2] and got.page == 1 and len(got.box) == 4
    alone = judge(name, zone(YACINE))
    assert alone.value == value and alone.level in "BC" and alone.note
    assert judge(name, zone(YACINE, second=None)).level == "C", "one engine is one reading"


def test_print_without_a_label_counts_when_it_says_the_same():
    assert judge("document_number", zone(YACINE), (0, 0, "XX 209876543")).level == "A"
    assert judge("dob", zone(YACINE), (0, 0, "15 mars 1985")).level == "A"
    assert judge("document_number", zone(YACINE), (0, 0, "2098765431")).level == "C", "only part of a longer number"


@pytest.mark.parametrize("name, item", [
    ("document_number", (0, 0, "N° du passeport : 209876548")), ("document_number", (0, 0, "N° du passeport : 2O9876543")),
    ("dob", (0, 0, "Date de naissance : 16/03/1985"))])
def test_disagreement_is_always_a_conflict(name, item):
    got = judge(name, zone(YACINE), item)
    assert got.level == "D" and "Check the photo" in got.note


@pytest.mark.parametrize("wrong", ["KI4G68E0L", "K14G6SE0L", "K1468E0L8"])
def test_look_alikes_that_fool_the_check_digit(wrong):
    """The zone was misread, its check digits still pass. Only the printed page can tell."""
    good = LINA[1]
    for a, b in (("G", "6"), ("8", "S"), ("E", "4"), ("0", "A"), ("L", "1")):
        at = good.index(a)
        misread = [LINA[0], good[:at] + b + good[at + 1:]]
        assert mrz.parse(misread).composite_ok
        got = judge("document_number", zone(misread), (0, 0, f"N° du passeport : {specimens.LINA['number']}"))
        assert got.level == "D"
        assert judge("document_number", zone(misread)).level == "C", "never better than one reading without the print"
        assert judge("document_number", zone(misread, second=LINA)).level == "D", "the engines differ, both pass"
        assert judge("document_number", zone(misread, doubts={(1, at): a})).level == "D"
    assert judge("document_number", zone(LINA), (0, 0, f"N° du passeport : {wrong}")).level == "D"


def test_repaired_characters_are_never_trusted():
    raw = [YACINE[0], YACINE[1].replace("209", "2O9")]
    got = judge("document_number", zone(raw, repaired=YACINE, second=None))
    assert (got.value, got.level) == ("209876543", "D") and "worked out" in got.note and got.source_text == "2O9876543"
    assert judge("document_number", zone(raw, repaired=YACINE, second=None), NUMBER).level == "D"
    assert judge("document_number", zone(raw, repaired=YACINE, second=YACINE), NUMBER).level == "A", "the other engine read it"


def test_a_failed_check_digit_gives_way_to_the_print():
    bad = [YACINE[0], "209876544" + YACINE[1][9:]]
    got = judge("document_number", zone(bad), NUMBER)
    assert (got.value, got.level) == ("209876543", "D")
    assert judge("document_number", zone(bad)).level == "D"


def test_a_failed_composite_digit_is_not_enough_for_a():
    odd = [YACINE[0], YACINE[1][:-1] + str((int(YACINE[1][-1]) + 1) % 10)]
    assert judge("document_number", zone(odd), NUMBER).level == "B"


def test_century_is_only_a_guess_until_the_page_says_it():
    child = specimens.td3("OULD<EXEMPLE", "LINA", "209876543", "200305", "F", "300119")
    alone = judge("dob", zone(child))
    assert (alone.value, alone.level) == ("2020-03-05", "D") and "century" in alone.note
    old = judge("dob", zone(child), (0, 0, "Date de naissance : 05/03/1920"))
    assert (old.value, old.level) == ("1920-03-05", "A")


def test_unknown_birthday():
    presumed = specimens.td3("BENSPECIMEN", "YACINE", "209876543", "45<<<<", "M", "310601")
    got = judge("dob", zone(presumed))
    assert (got.value, got.level) == ("", "D") and got.note


@pytest.mark.parametrize("lines_, print_, value, level", [
    (LINA, "OULD-EXEMPLE", "OULD-EXEMPLE", "B"), (LINA, "OULD EXEMPLE", "OULD EXEMPLE", "B"), (LINA, "OULDEXEMPLE", "OULDEXEMPLE", "D"),
    (LINA, "OULD-EXEMPLI", "OULD-EXEMPLI", "D"), (YACINE, "BENSPÉCIMEN", "BENSPÉCIMEN", "B"), (YACINE, "BEN SPECIMEN", "BEN SPECIMEN", "D")])
def test_printed_surname_wins(lines_, print_, value, level):
    got = judge("surname", zone(lines_), (0, 0, f"Nom : {print_}"))
    assert (got.value, got.level) == (value, level) and bool(got.note) == (level == "D")


def test_apostrophes_accents_and_names_that_were_cut():
    for written in ("DESSAI", "D<ESSAI"):
        assert judge("surname", zone(specimens.td3(written, "NOUR", "209876543", "850315", "F", "310601")), (0, 0, "Nom : D'ESSAI")).level == "B"
    cut = specimens.td3("BENSPECIMEN<OULD<EXEMPLE", "ABDERRAHMANE<TESTI", "209876543", "850315", "M", "310601")
    got = judge("given_names", zone(cut), (0, 0, "Prénoms : ABDERRAHMANE TESTI"))
    assert (got.value, got.level) == ("ABDERRAHMANE TESTI", "C")
    assert judge("given_names", zone(cut)).level == "D"


def test_names_from_the_zone_alone():
    assert judge("surname", zone(YACINE)).level == "C"
    noisy = [YACINE[0].replace("TESTI<<<<", "TESTI<KK<"), YACINE[1]]
    assert judge("given_names", zone(noisy)).level == "D"


def test_names_sex_and_nationality_are_never_a():
    items = [(0, 0, "Nom : BENSPECIMEN"), (0, 40, "Prénoms : YACINE TESTI"), (0, 80, "Sexe : M"), (0, 120, "Nationalité : ALGÉRIENNE")]
    assert [judge(n, zone(YACINE), *items).level for n in ("surname", "given_names", "sex", "nationality")] == ["B"] * 4
    assert judge("sex", zone(YACINE), (0, 0, "Sexe : F")).level == "D"
    assert judge("nationality", zone([YACINE[0], YACINE[1].replace("DZA", "D2A")])).value == "", "no such country"


def test_printed_values_without_a_zone():
    def level(*items, **options):
        found = printed.find(lines(*items, **options), "ID_CARD", 1, TODAY)["surname"]
        return evidence.from_printed("surname", found, [Page([], None, 0, (2000, 1000))]).level
    assert level((0, 0, "Nom : D'ESSAI")) == "C"
    assert level((0, 0, "Nom : D'ESSAI"), (0, 300, "Nom : D'ESSAI")) == "B"
    assert level((0, 0, "Nom : D'ESSAI"), (0, 300, "Nom : D'ESSAL")) == "D"
    assert level((0, 0, "Nom : D'ESSAI"), score=0.8) == "D"
    assert level((0, 0, "Nom : FICTIVEMaman")) == level((0, 0, "Nom : NomFICTIVE")) == "D", "a space was lost"


# --- the national number -----------------------------------------------------

def readings(**values):
    out = {name: reader.Reading(name, value, "C", value) for name, value in values.items()}
    evidence.cross_check(out, TODAY)
    return {name: (r.value, r.level) for name, r in out.items()}


def test_national_number_only_finds_conflicts():
    number = "119910123004560712"
    good = readings(national_number=number, dob="1991-08-27", registration_year="1991", certificate_number="456")
    assert {level for _, level in good.values()} == {"C"}, "agreement raises nothing"
    bad = readings(national_number=number, dob="1990-08-27", registration_year="1991", certificate_number="00457")
    assert bad == {"national_number": (number, "D"), "dob": ("1990-08-27", "D"), "registration_year": ("1991", "C"),
                   "certificate_number": ("00457", "D")}, "values are never changed"
    assert readings(national_number=number) == {"national_number": (number, "C")}, "nothing is filled in from it"
    assert evidence.national_number_conflicts("100050123004560712", 2005, today=TODAY) == []


def test_a_conflict_replaces_a_harmless_note_but_not_an_earlier_doubt():
    out = {"dob": reader.Reading("dob", "1990-08-27", "B", note="Read from the bottom lines only."),
           "national_number": reader.Reading("national_number", "119910123004560712", "D", note="Hard to read.")}
    evidence.cross_check(out, TODAY)
    assert out["dob"].level == "D" and "national number" in out["dob"].note
    assert out["national_number"].note == "Hard to read."


def test_dates_in_the_wrong_order():
    assert readings(dob="2020-01-01", expiry_date="2019-01-01")["dob"][1] == "D"
    assert readings(dob="1985-01-01", issue_date="2021-01-01", expiry_date="2031-01-01")["issue_date"][1] == "C"


# --- Arabic ------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "http://192.168.1.20:8080", "http://example.com/v1", "https://127.0.0.1.example.com", "http://localhost.example.com:80",
    "http://127.0.0.1@example.com", "http://user@127.0.0.1:8080", "file:///etc/passwd", "http://[2001:db8::1]:80", "127.0.0.1:8080", "http://0.0.0.0:80"])
def test_documents_never_leave_this_computer(url):
    with pytest.raises(arabic.NotLocal):
        arabic.address(url)
    got = arabic.read([np.zeros((50, 50, 3), np.uint8)], url)
    assert all(not r.value and "this computer" in r.note for r in got.values())


def test_local_addresses():
    assert arabic.address("http://localhost:8080/v1/") == ("127.0.0.1", 8080, "/v1")
    assert arabic.address("http://[::1]:9000") == ("::1", 9000, "")


ARABIC_PAGE = "الجمهورية الجزائرية\nاللقب: مثال\nالاسم : نور خيال\nتاريخ الميلاد: 1991"


@pytest.mark.parametrize("text, surname, given", [
    (ARABIC_PAGE, "مثال", "نور خيال"), ("اللقب\nمثال\nالإسم\nنور", "مثال", "نور"), ("**اللقب:** مثال الاسم: نور", "مثال", "نور"),
    ("لقب الأب: خيال\nاسم الأم: نور", None, None), ("اللقب:\nالاسم: نور", None, "نور"), ("اللقب: EXEMPLE", None, None), ("", None, None)])
def test_arabic_names_by_label(text, surname, given):
    found = arabic.find(text)
    assert [v for v, _ in found.get("surname_ar", [])] == ([surname] if surname else [])
    assert [v for v, _ in found.get("given_names_ar", [])] == ([given] if given else [])
    assert all(value in source for values in found.values() for value, source in values)


@pytest.fixture
def llama():
    """A stand-in for llama.cpp. Set `answer` to (status, headers, body bytes)."""
    class Stub(BaseHTTPRequestHandler):
        requests, answer, delay = [], None, 0

        def do_POST(self):
            Stub.requests.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            time.sleep(Stub.delay)
            status, headers, body = Stub.answer
            self.send_response(status)
            for item in headers.items():
                self.send_header(*item)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Stub.url = f"http://127.0.0.1:{server.server_port}"
    yield Stub
    server.shutdown()
    server.server_close()


def answer(text):
    return 200, {}, json.dumps({"choices": [{"message": {"content": text}}]}).encode()


PHOTO = [np.full((400, 600, 3), 200, np.uint8)]


def test_arabic_server(llama):
    llama.answer = answer(ARABIC_PAGE)
    got = arabic.read(PHOTO, llama.url + "/v1")
    assert (got["surname_ar"].value, got["surname_ar"].level) == ("مثال", "C")
    assert got["given_names_ar"].source_text == "الاسم : نور خيال" and got["given_names_ar"].page == 1
    path, body = llama.requests[0]
    assert path == "/v1/chat/completions"
    assert body["messages"][0]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,/9j/")
    two = arabic.read(PHOTO, llama.url)
    assert two["surname_ar"].value == "مثال"


def test_arabic_conflict_between_pages(llama):
    llama.answer = answer("اللقب: مثال\nاللقب: خيال")
    assert arabic.read(PHOTO, llama.url)["surname_ar"].level == "D"


@pytest.mark.parametrize("reply", [
    (500, {}, b"boom"), (200, {}, b"not json"), (200, {}, b'{"choices": []}'), (302, {"Location": "http://example.com/"}, b"")])
def test_arabic_server_trouble_leaves_the_fields_empty(llama, reply):
    llama.answer = reply
    got = arabic.read(PHOTO, llama.url)
    assert [(r.value, r.level, r.note) for r in got.values()] == [("", "C", "The Arabic reader did not answer.")] * 2
    assert len(llama.requests) == 1


def test_arabic_server_absent_or_slow(llama, monkeypatch):
    assert not arabic.read(PHOTO, "http://127.0.0.1:9")["surname_ar"].value
    monkeypatch.setattr(arabic, "BUDGET", 5.5)
    llama.delay, llama.answer = 1.2, answer(ARABIC_PAGE)
    start = time.monotonic()
    assert not arabic.read(PHOTO * 2, llama.url)["surname_ar"].value, "the second page no longer fits the time"
    assert time.monotonic() - start < 4
    assert "too long" in arabic.read(PHOTO * 2, llama.url)["surname_ar"].note
