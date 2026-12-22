"""The reader with its real OCR models on made-up photos. Run only the quick tests with -m "not ocr"."""
import socket
from functools import cache

import numpy as np
import pytest
from PIL import Image

from field.extract import isolated, reader

from .fixtures.extract import specimens as s

pytestmark = pytest.mark.ocr

PASSPORT = {"document_number": ("K14G68E0L", "A"), "dob": ("2016-11-09", "A"), "expiry_date": ("2030-01-19", "A"),
            "surname": ("OULD-EXEMPLE", "B"), "given_names": ("LINA", "B"), "nationality": ("DZA", "B"), "sex": ("F", "B"),
            "place_of_birth": ("SAINT-FICTIF", "C"), "issue_date": ("2025-01-20", "C")}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """The office PC may be offline: nothing may be fetched while reading."""
    def refuse(*_):
        raise AssertionError("The reader tried to use the network")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def read(doc_type, *photos, **options):
    return {f.name: f for f in reader.read_document(list(photos), doc_type, **options).fields}


@cache
def passport(variant):
    return read("PASSPORT", s.photo(s.passport(s.LINA), variant))


def values(fields):
    return {name: (f.value, f.level) for name, f in fields.items() if f.value}


def assert_print_only(fields, expected):
    """All values right. Print alone is never better than C, and D where a line was a little hard to read."""
    assert {name: f.value for name, f in fields.items() if f.value} == expected
    assert all(f.level == "C" or f.level == "D" and "hard to read" in f.note for f in fields.values())


@pytest.mark.parametrize("variant", ["clean", "turned -7", "turned 90", "turned 180", "blurred", "dark", "low resolution", "perspective"])
def test_passport(variant):
    got = passport(variant)
    assert values(got) == PASSPORT
    for f in got.values():
        assert f.source_text and f.page == 1
        x0, y0, x1, y1 = f.box
        assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1


def test_boxes_point_at_the_value_on_the_photo_as_taken():
    """The passport number stands at the top right of the page. Turn the photo and the box turns with it."""
    def centre(variant):
        x0, y0, x1, y1 = passport(variant)["document_number"].box
        return (x0 + x1) / 2, (y0 + y1) / 2
    x, y = centre("clean")
    assert x > 0.65 and y < 0.3
    assert centre("turned 180") == pytest.approx((1 - x, 1 - y), abs=0.02)
    assert centre("turned 90") == pytest.approx((y, 1 - x), abs=0.02)


def test_a_photo_too_bad_to_read_gives_no_confident_values():
    got = passport("very blurred")
    assert all(f.value == PASSPORT[name][0] for name, f in got.items() if f.level == "A")
    assert got["document_number"].level in "CD"


def test_icao_specimen_with_arabic_print_beside_the_latin():
    got = values(read("PASSPORT", s.photo(s.passport(s.ICAO, arabic=True), "turned 3")))
    assert got["document_number"] == ("L898902C3", "A") and got["dob"] == ("1974-08-12", "A")
    assert (got["surname"], got["given_names"], got["expiry_date"]) == (("ERIKSSON", "B"), ("ANNA MARIA", "B"), ("2012-04-15", "A"))


def test_print_that_contradicts_the_zone_goes_to_a_person():
    changed = {"number": "K14G6BE0L", "dob_print": "09/11/2015", "surname": "OULD-MODELE"}
    got = read("PASSPORT", s.photo(s.passport(s.LINA, printed=changed)))
    for field in ("document_number", "dob", "surname"):
        assert got[field].level == "D" and "Check the photo" in got[field].note
    assert got["expiry_date"].level == "A"


def test_passport_without_its_bottom_lines():
    assert_print_only(read("PASSPORT", s.photo(s.passport(s.LINA, mrz=False))), {name: v for name, (v, _) in PASSPORT.items()})


def test_id_card_on_two_photos():
    got = read("ID_CARD", s.photo(s.id_card_front(s.CARD)), s.photo(s.id_card_back(s.CARD), "turned 3"))
    assert values(got) == {
        "surname": ("D'ESSAI", "B"), "given_names": ("NOUR IMAGINE", "B"), "document_number": ("112233445", "A"),
        "dob": ("1991-08-27", "A"), "expiry_date": ("2030-02-13", "A"), "sex": ("F", "B"), "issue_date": ("2020-02-14", "C"),
        "place_of_birth": ("EXEMPLEVILLE", "C"), "national_number": ("119910123004560712", "C")}
    assert (got["dob"].page, got["national_number"].page) == (1, 2)
    assert not got["surname_ar"].value and got["surname_ar"].note


def test_wrong_document_type_is_kept_and_pointed_out():
    got = read("PASSPORT", s.photo(s.id_card_back(s.CARD)))
    assert got["document_number"].level == "D" and "ID card" in got["document_number"].note
    got = read("BIRTH_CERTIFICATE", s.photo(s.passport(s.LINA)))
    assert got["surname"].level == "D" and "document type" in got["surname"].note


def test_certificates():
    assert_print_only(read("BIRTH_CERTIFICATE", s.photo(s.birth_certificate(s.BIRTH), "turned 3")), {
        "surname": "D'ESSAI", "given_names": "Nour Imagine", "dob": "1991-08-27", "certificate_number": "00456",
        "place_of_birth": "SAINT-FICTIF", "father_name": "Papa Imaginaire", "mother_name": "FICTIVE Maman",
        "registration_year": "1991", "commune": "SAINT-FICTIF", "national_number": "119910123004560712"})
    assert_print_only(read("MARRIAGE_CERTIFICATE", s.photo(s.marriage_certificate(s.MARRIAGE))), {
        "husband_name": "BENSPECIMEN Yacine Testi", "wife_name": "D'ESSAI Nour Imagine", "marriage_date": "2009-07-01",
        "marriage_place": "SAINT-FICTIF", "certificate_number": "00078"})
    assert_print_only(read("FAMILY_BOOK", s.photo(s.family_book(s.BOOKLET))), {
        "husband_name": "BENSPECIMEN Yacine Testi", "wife_name": "D'ESSAI Nour Imagine", "marriage_date": "2009-07-01",
        "booklet_number": "004512"})


def test_photos_without_a_document():
    noise = Image.fromarray(np.random.default_rng(3).integers(0, 255, (900, 1200, 3), np.uint8))
    for picture in (Image.new("RGB", (60, 40), "white"), Image.new("RGB", (1200, 900), "white"), noise):
        assert values(read("PASSPORT", s.jpeg(picture))) == {}


def test_in_its_own_process(monkeypatch):
    monkeypatch.undo()  # the ban on sockets above does not reach the child process
    page = s.photo(s.passport(s.LINA))
    got = isolated.read_isolated([page], "PASSPORT")
    assert {f.name: (f.value, f.level) for f in got.fields} == PASSPORT
    with pytest.raises(isolated.ReadError, match="Page 2: this is not a JPEG"):
        isolated.read_isolated([page, b"garbage"], "PASSPORT")
