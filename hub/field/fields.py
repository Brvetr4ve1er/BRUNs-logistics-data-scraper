"""Which fields each document type has. Shared by reading and review."""
from .models import DocType

LABELS = {
    "surname": "Surname (Latin)",
    "given_names": "Given names (Latin)",
    "surname_ar": "Surname (Arabic)",
    "given_names_ar": "Given names (Arabic)",
    "document_number": "Document number",
    "national_number": "National number (NIN)",
    "nationality": "Nationality",
    "dob": "Date of birth",
    "sex": "Sex",
    "place_of_birth": "Place of birth",
    "issue_date": "Issue date",
    "expiry_date": "Expiry date",
    "father_name": "Father's name",
    "mother_name": "Mother's name",
    "certificate_number": "Certificate number",
    "registration_year": "Registration year",
    "commune": "Commune",
    "husband_name": "Husband's name",
    "wife_name": "Wife's name",
    "marriage_date": "Marriage date",
    "marriage_place": "Place of marriage",
    "booklet_number": "Booklet number",
}

# name -> required. A required field that could not be read must be typed in
# before the document can be approved; the others may stay empty.
FIELDS: dict[str, dict[str, bool]] = {
    DocType.PASSPORT: {
        "surname": True, "given_names": True, "document_number": True, "nationality": True,
        "dob": True, "sex": True, "expiry_date": True,
        "place_of_birth": False, "issue_date": False, "national_number": False},
    DocType.ID_CARD: {
        "surname": True, "given_names": True, "document_number": True, "dob": True,
        "surname_ar": False, "given_names_ar": False, "national_number": False, "sex": False,
        "place_of_birth": False, "issue_date": False, "expiry_date": True},
    DocType.BIRTH_CERTIFICATE: {
        "surname": True, "given_names": True, "dob": True, "certificate_number": True,
        "surname_ar": False, "given_names_ar": False, "place_of_birth": True, "father_name": True,
        "mother_name": True, "registration_year": False, "commune": False, "national_number": False},
    DocType.FAMILY_BOOK: {
        "husband_name": True, "wife_name": True, "marriage_date": False, "booklet_number": False},
    DocType.MARRIAGE_CERTIFICATE: {
        "husband_name": True, "wife_name": True, "marriage_date": True,
        "marriage_place": False, "certificate_number": False},
    # Kept as pictures only; nothing is read from them.
    DocType.PROOF_OF_ADDRESS: {},
    DocType.BANK_STATEMENT: {},
    DocType.OTHER: {},
}
DATE_FIELDS = {"dob", "issue_date", "expiry_date", "marriage_date"}
