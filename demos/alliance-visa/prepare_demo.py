"""Rebuild the offline extension records from the three supplied fictional scans."""
import json
import re
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.extraction.text_extractor import extract_text, _tesseract_available
from core.storage.db import get_connection, init_schema

HERE = Path(__file__).resolve().parent
EXT = HERE / "extension"
FILES = ("nadia", "samir", "ines")
LABELS = {
    "surname": "Surname", "given_names": "Given names", "dob": "Birth date",
    "sex": "Sex", "nationality": "Nationality", "document_number": "Document number",
    "expiry_date": "Expires", "issuing_country": "Issued by",
}

def read_specimen(name):
    path = EXT / "specimens" / (name + ".png")
    raw = extract_text(str(path))
    fields = {}
    for key, label in LABELS.items():
        match = re.search(r"^" + re.escape(label) + r"\s*:\s*([^\n]+)$", raw, re.M | re.I)
        if not match:
            raise ValueError(f"{path.name}: could not read {label}. Check the source scan.")
        fields[key] = match[1].strip().upper()
    if fields["given_names"] != name.upper() or not re.fullmatch(r"DEMO-70[123]", fields["document_number"]):
        raise ValueError(f"Unexpected identity in {path.name}")
    for key in ("dob", "expiry_date"):
        date.fromisoformat(fields[key])
    return fields, raw

def export_fixture():
    if not _tesseract_available():
        raise SystemExit("Install the BRUNs OCR dependencies and local Tesseract first.")
    with TemporaryDirectory() as directory:
        db = str(Path(directory) / "alliance-demo.sqlite")
        init_schema(db)
        conn = get_connection(db)
        try:
            with conn:
                family = conn.execute("INSERT INTO families(family_name, case_reference) VALUES (?, ?)", ("Mazouni", "AT-014")).lastrowid
                for name in FILES:
                    fields, raw = read_specimen(name)
                    full = fields["given_names"] + " " + fields["surname"]
                    person = conn.execute("INSERT INTO persons(family_id, full_name, normalized_name, dob, nationality, gender) VALUES(?,?,?,?,?,?)",
                                          (family, full, full.lower(), fields["dob"], fields["nationality"], fields["sex"])).lastrowid
                    doc = conn.execute("INSERT INTO documents(type, raw_text, extracted_json, source_file, module) VALUES(?,?,?,?,?)",
                                       ("PASSPORT", raw, json.dumps(fields), f"specimens/{name}.png", "travel")).lastrowid
                    conn.execute("INSERT INTO documents_travel(person_id, family_id, doc_type, doc_number, expiry_date, original_doc_id) VALUES(?,?,?,?,?,?)",
                                 (person, family, "PASSPORT", fields["document_number"], fields["expiry_date"], doc))
            rows = conn.execute("""
                SELECT f.family_name, f.case_reference, p.id, d.extracted_json, d.source_file
                FROM families f JOIN persons p ON p.family_id=f.id
                JOIN documents_travel t ON t.person_id=p.id JOIN documents d ON d.id=t.original_doc_id
                ORDER BY p.id
            """).fetchall()
        finally:
            conn.close()
    return {"family":rows[0]["family_name"], "case":rows[0]["case_reference"],
            "travelers":[{"id":r["id"], "scan":r["source_file"], **json.loads(r["extracted_json"])} for r in rows]}

if __name__ == "__main__":
    data = export_fixture()
    target = EXT / "family.json"
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"{len(data['travelers'])} fictional passport scans exported from BRUNs.")
