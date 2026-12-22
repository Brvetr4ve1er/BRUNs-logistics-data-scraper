"""Regression tests for identity matching, MRZ filler, validation keys,
confidence, and Parquet exports larger than one batch.

Every case here was reproduced as a failure before it was fixed.
"""
import io
import os
import tempfile

import pytest

from core.api.projections import project
from core.extraction.llm_client import _confidence
from core.extraction.mrz_extract import _clean_name
from core.normalization import name_normalize
from core.storage.db import get_connection, init_schema
from core.validation.engine import validate_extraction


@pytest.fixture
def travel_db(tmp_path):
    path = str(tmp_path / "travel.db")
    init_schema(path)
    return path


def _upload(db, data, raw_text="page text"):
    """Store a document the way the processor does, then project it."""
    import json
    conn = get_connection(db)
    doc_id = conn.execute(
        "INSERT INTO documents (type, raw_text, extracted_json, module) VALUES ('X', ?, ?, 'travel')",
        (raw_text, json.dumps(data)),
    ).lastrowid
    conn.commit()
    conn.close()
    result = project("travel", db, doc_id, dict(data))
    assert "error" not in result, result
    return result


def _count(db, table):
    conn = get_connection(db)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


# ─── Re-uploads must not multiply people ──────────────────────────────────────

def test_same_file_without_dob_reuploaded_adds_nothing(travel_db):
    cert = {"document_type": "BIRTH_CERT", "full_name": "Amine Benali"}
    _upload(travel_db, cert)
    _upload(travel_db, cert, raw_text="Cached extraction")
    _upload(travel_db, cert, raw_text="Cached extraction")
    assert (_count(travel_db, "persons"), _count(travel_db, "documents_travel")) == (1, 1)
    assert _count(travel_db, "matches") == 0


def test_same_passport_number_is_the_same_person(travel_db):
    passport = {"document_type": "PASSPORT", "full_name": "Amine Benali",
                "document_number": "123456789"}
    first = _upload(travel_db, passport, "scan one")
    # A second photo: the name was read slightly differently.
    second = _upload(travel_db, {**passport, "full_name": "Amin Benaly"}, "scan two")
    assert second["person_id"] == first["person_id"]
    assert _count(travel_db, "persons") == 1


def test_same_number_with_other_birth_date_is_not_merged(travel_db):
    base = {"document_type": "PASSPORT", "document_number": "123456789"}
    _upload(travel_db, {**base, "full_name": "Amine Benali", "dob": "1990-05-14"}, "a")
    _upload(travel_db, {**base, "full_name": "Sara Haddad", "dob": "1971-01-02"}, "b")
    assert _count(travel_db, "persons") == 2


def test_different_files_with_same_name_only_still_go_to_review(travel_db):
    """Two people can share a name; without more evidence a human decides."""
    _upload(travel_db, {"document_type": "BIRTH_CERT", "full_name": "Amine Benali"}, "file a")
    result = _upload(travel_db, {"document_type": "BIRTH_CERT", "full_name": "Amine Benali",
                                 "father_name": "Omar Benali"}, "file b")
    assert result["match"]["status"] == "REVIEW"
    assert _count(travel_db, "matches") == 1


# ─── Names ────────────────────────────────────────────────────────────────────

def test_arabic_names_survive_normalization():
    assert name_normalize("أمين بن علي") == name_normalize("اَمين  بن عــلى") != ""


def test_arabic_name_matches_itself(travel_db):
    cert = {"document_type": "BIRTH_CERT", "full_name": "أمين بن علي", "dob": "1990-05-14"}
    _upload(travel_db, cert, "a")
    _upload(travel_db, {**cert, "place_of_birth": "Alger"}, "b")
    assert _count(travel_db, "persons") == 1


def test_reversed_name_order_is_the_same_person(travel_db):
    person = {"dob": "1990-05-14", "nationality": "DZA"}
    _upload(travel_db, {**person, "document_type": "PASSPORT", "full_name": "Amine Benali",
                        "document_number": "111111111"}, "a")
    _upload(travel_db, {**person, "document_type": "ID_CARD", "full_name": "BENALI Amine",
                        "document_number": "222222222"}, "b")
    assert _count(travel_db, "persons") == 1


def test_match_is_found_behind_many_people_with_the_same_first_name(travel_db):
    conn = get_connection(travel_db)
    conn.executemany(
        "INSERT INTO persons (full_name, normalized_name, dob) VALUES (?, ?, '1950-01-01')",
        [(f"MOHAMED X{i}", f"MOHAMED X{i}") for i in range(600)])
    target = conn.execute("INSERT INTO persons (full_name, normalized_name, dob, nationality) "
                          "VALUES ('MOHAMED ZIANI', 'MOHAMED ZIANI', '1990-05-14', 'DZA')").lastrowid
    conn.commit()
    conn.close()
    result = _upload(travel_db, {"document_type": "PASSPORT", "full_name": "Mohamed Ziani",
                                 "dob": "14/05/1990", "nationality": "DZA",
                                 "document_number": "123456789"})
    assert result["person_id"] == target


@pytest.mark.parametrize("raw, expected", [
    ("BENALI KKKKKK", "BENALI"),
    ("ABDELHAKIM K KK MEBARKIA", "ABDELHAKIM MEBARKIA"),
    ("AMINE KXK", "AMINE"),
    ("CECE MARIE", "CECE MARIE"),
    ("AMINE K", "AMINE K"),
])
def test_mrz_filler(raw, expected):
    assert _clean_name(raw) == expected


# ─── Validation reads the keys extraction really produces ─────────────────────

def _rules(data, module):
    return {i["rule_id"] for i in validate_extraction(data, module)["issues"]}


def test_birth_certificate_needs_no_document_number():
    assert _rules({"document_type": "BIRTH_CERT", "full_name": "A B", "dob": "2010-01-01"}, "travel") == set()


def test_malformed_and_missing_passport_numbers_are_flagged():
    assert "document_number" in _rules({"document_type": "PASSPORT", "document_number": "!!"}, "travel")
    assert "document_number" in _rules({"document_type": "PASSPORT"}, "travel")
    assert _rules({"document_type": "PASSPORT", "document_number": "12 345 6789"}, "travel") == set()


def test_container_rules_fire_on_real_keys():
    box = {"container_number": "MSCU1234567", "size": "99 feet",
           "net_weight_kg": 200, "gross_weight_kg": 100}
    found = _rules({"containers": [box], "port_of_loading": {"code": "XX"}}, "logistics")
    assert {"container_size", "weight_sanity", "port_code_format"} <= found
    assert _rules({"containers": [{**box, "size": "40 feet HC", "gross_weight_kg": 300}],
                   "port_of_loading": {"code": "ESVLC"}}, "logistics") == set()


# ─── Confidence ───────────────────────────────────────────────────────────────

def test_complete_birth_certificate_scores_full_confidence():
    assert _confidence("travel", {"document_type": "BIRTH_CERT", "full_name": "A B",
                                  "dob": "2010-01-01", "place_of_birth": "Oran",
                                  "father_name": "C B", "mother_name": "D E"}) == 1.0


def test_pdf_confidence_is_measured_not_assumed(tmp_path, monkeypatch):
    """PDFs used to be stored at a fixed 0.95 and so skipped human review."""
    from types import SimpleNamespace
    from core.pipeline import processor as mod

    db = str(tmp_path / "travel.db")
    init_schema(db)
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    data = {"document_type": "PASSPORT", "full_name": "Amine Benali"}
    monkeypatch.setattr(mod, "chunk_pdf_text", lambda p: [{"text": "t", "pages": "1"}])
    monkeypatch.setattr(mod, "VectorSearchEngine", lambda *a: (_ for _ in ()).throw(RuntimeError()))
    proc = mod.PipelineProcessor(None, db)
    monkeypatch.setattr(proc, "_extract_with_retry", lambda *a: SimpleNamespace(data=data))
    job = proc.process_file(str(pdf), "travel", "PASSPORT")
    assert job.status == mod.JobStatus.COMPLETED, job.logs
    conn = get_connection(db)
    assert conn.execute("SELECT confidence FROM documents").fetchone()[0] == round(2 / 6, 3)
    conn.close()


# ─── Parquet ──────────────────────────────────────────────────────────────────

def test_parquet_export_beyond_one_batch(tmp_path, monkeypatch):
    """A column empty in the first 5,000 rows and filled later returned a 500."""
    import core.api.server as server
    import pyarrow.parquet as pq

    db = str(tmp_path / "logistics.db")
    init_schema(db)
    conn = get_connection(db)
    conn.execute("INSERT INTO shipments (id, tan) VALUES (1, 'TAN/0001/2025')")
    conn.execute("INSERT INTO containers (shipment_id, container_number, commentaire, montant_facture_da)"
                 " VALUES (1, 'AAAU0000000', 'oldest', 12.5)")
    conn.executemany("INSERT INTO containers (shipment_id, container_number) VALUES (1, ?)",
                     [(f"MSCU{i:07d}",) for i in range(5001)])
    conn.commit()
    conn.close()
    monkeypatch.setattr(server, "LOGISTICS_DB", db)

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    before = set(os.listdir(tmp_path))
    response = server.app.test_client().get("/api/logistics/shipments_full.parquet")
    assert response.status_code == 200
    table = pq.read_table(io.BytesIO(response.data)).to_pylist()
    response.close()
    assert len(table) == 5002
    assert (table[-1]["Commentaire"], table[-1]["Montant facturé (DA)"]) == ("oldest", 12.5)
    assert set(os.listdir(tmp_path)) == before, "export left a copy of the data on disk"
