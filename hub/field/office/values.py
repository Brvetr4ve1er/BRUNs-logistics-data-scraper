"""What a person may type into a field, and how stored values are shown.

Dates are stored as YYYY-MM-DD and shown as DD/MM/YYYY.
"""
import re
import unicodedata
from datetime import date, timedelta

from field.fields import DATE_FIELDS, FIELDS, LABELS
from field.models import FieldValue

COUNTRIES = frozenset("""
ABW AFG AGO AIA ALA ALB AND ARE ARG ARM ASM ATA ATF ATG AUS AUT AZE BDI BEL BEN BES BFA BGD BGR BHR BHS BIH BLM
BLR BLZ BMU BOL BRA BRB BRN BTN BVT BWA CAF CAN CCK CHE CHL CHN CIV CMR COD COG COK COL COM CPV CRI CUB CUW CXR
CYM CYP CZE DEU DJI DMA DNK DOM DZA ECU EGY ERI ESH ESP EST ETH FIN FJI FLK FRA FRO FSM GAB GBR GEO GGY GHA GIB
GIN GLP GMB GNB GNQ GRC GRD GRL GTM GUF GUM GUY HKG HMD HND HRV HTI HUN IDN IMN IND IOT IRL IRN IRQ ISL ISR ITA
JAM JEY JOR JPN KAZ KEN KGZ KHM KIR KNA KOR KWT LAO LBN LBR LBY LCA LIE LKA LSO LTU LUX LVA MAC MAF MAR MCO MDA
MDG MDV MEX MHL MKD MLI MLT MMR MNE MNG MNP MOZ MRT MSR MTQ MUS MWI MYS MYT NAM NCL NER NFK NGA NIC NIU NLD NOR
NPL NRU NZL OMN PAK PAN PCN PER PHL PLW PNG POL PRI PRK PRT PRY PSE PYF QAT REU ROU RUS RWA SAU SDN SEN SGP SGS
SHN SJM SLB SLE SLV SMR SOM SPM SRB SSD STP SUR SVK SVN SWE SWZ SXM SYC SYR TCA TCD TGO THA TJK TKL TKM TLS TON
TTO TUN TUR TUV TWN TZA UGA UKR UMI URY USA UZB VAT VCT VEN VGB VIR VNM VUT WLF WSM YEM ZAF ZMB ZWE
D GBD GBN GBO GBP GBS RKS EUE UNO UNA UNK XOM XXA XXB XXC XXX""".split())  # last line: passport-only codes

ARABIC = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufefc]")
LATIN = re.compile(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]")
NOT_IN_NAMES = re.compile(r"[\d<>=@#$%&*+_{}\[\]|\\^~\"!?;:]")
ARABIC_FIELDS = {"surname_ar", "given_names_ar", "full_name_ar"}
EITHER_SCRIPT = {"father_name", "mother_name", "husband_name", "wife_name"}
IN_ORDER = (("dob", "issue_date"), ("dob", "expiry_date"), ("dob", "marriage_date"), ("issue_date", "expiry_date"))


def tidy(text: str) -> str:
    """One line, single spaces, no invisible characters that could change how it reads."""
    text = unicodedata.normalize("NFC", text)
    text = "".join("" if unicodedata.category(c) == "Cf" else " " if unicodedata.category(c) == "Cc" else c for c in text)
    return " ".join(text.split())


def show(name: str, value: str) -> str:
    if name in DATE_FIELDS and (found := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", value)):
        return "/".join(reversed(found.groups()))
    return value


def clean(name: str, text: str) -> str:
    """The value to store. Raises ValueError with a sentence for the person typing."""
    text = tidy(text)
    if len(text) > 200:
        raise ValueError("This is too long.")
    return _RULES.get(name, str)(text) if text else ""


def _date(text: str) -> date:
    iso = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", text)
    typed = re.fullmatch(r"(\d\d?)[ /.-](\d\d?)[ /.-](\d{4})", text) or re.fullmatch(r"(\d\d)(\d\d)(\d{4})", text)
    if not iso and not typed:
        raise ValueError("Type the date as DD/MM/YYYY.")
    year, month, day = map(int, iso.groups() if iso else reversed(typed.groups()))
    try:
        return date(year, month, day)
    except ValueError:
        raise ValueError("This date does not exist. Type it as DD/MM/YYYY.") from None


def _past(text: str) -> str:
    found = _date(text)
    if found > date.today():
        raise ValueError("This date is in the future.")
    if found.year < 1900:
        raise ValueError("This date is before 1900.")
    return found.isoformat()


def _expiry(text: str) -> str:
    found = _date(text)
    if not 1950 <= found.year <= date.today().year + 30:
        raise ValueError("Check the year.")
    return found.isoformat()


def _sex(text: str) -> str:
    if text.upper() not in ("M", "F"):
        raise ValueError("Type M or F.")
    return text.upper()


def _nationality(text: str) -> str:
    if text.upper() not in COUNTRIES:
        raise ValueError("Type the three-letter country code, for example DZA or FRA.")
    return text.upper()


def _latin_name(text: str) -> str:
    if ARABIC.search(text) or not LATIN.search(text):
        raise ValueError("Type this one in Latin letters.")
    return _name(text)


def _arabic_name(text: str) -> str:
    if LATIN.search(text) or not ARABIC.search(text):
        raise ValueError("Type this one in Arabic letters.")
    return _name(text)


def _name(text: str) -> str:
    if NOT_IN_NAMES.search(text):
        raise ValueError("A name cannot contain digits or symbols.")
    return text


def _number(text: str) -> str:
    text = text.upper().replace(" ", "")
    if not re.fullmatch(r"[A-Z0-9/-]{4,24}", text) or not re.search(r"\d", text):
        raise ValueError("Type the number with digits and Latin letters only.")
    return text


def _national_number(text: str) -> str:
    text = text.replace(" ", "")
    if not re.fullmatch(r"[0-9]{18}", text):
        raise ValueError(f"The national number has 18 digits; this has {len(text)} characters.")
    return text


def _year(text: str) -> str:
    if not re.fullmatch(r"[0-9]{4}", text) or not 1850 <= int(text) <= date.today().year:
        raise ValueError("Type a year with four digits.")
    return text


_RULES = {
    "surname": _latin_name, "given_names": _latin_name, "full_name": _latin_name,
    **dict.fromkeys(ARABIC_FIELDS, _arabic_name), **dict.fromkeys(EITHER_SCRIPT, _name),
    "document_number": _number, "national_number": _national_number,
    "nationality": _nationality, "sex": _sex,
    "dob": _past, "issue_date": _past, "marriage_date": _past, "expiry_date": _expiry,
    "registration_year": _year,
}


def out_of_order(name: str, values: dict[str, str]) -> str:
    """Why `name` cannot be right next to the other values, or ""."""
    for early, late in IN_ORDER:
        if name in (early, late) and values.get(early) and values.get(late) and values[early] >= values[late]:
            return (f"{LABELS[late]} ({show(late, values[late])}) must come after "
                    f"{LABELS[early].lower()} ({show(early, values[early])}).")
    if name in ("dob", "registration_year") and values.get("dob") and values.get("registration_year"):
        if values["registration_year"] < values["dob"][:4]:
            return "The registration year is before the year of birth."
    return ""


def blocking(doc_type: str, fields: dict[str, FieldValue]) -> dict[str, str]:
    """What still stops approval: field name -> reason. Empty when the document can be approved."""
    found = {name: f.value for name, f in fields.items()}
    reasons = {}
    for name, required in FIELDS[doc_type].items():
        field = fields.get(name)
        if required and not found.get(name):
            reasons[name] = "Required, but empty."
        elif field is None or field.needs_check:
            reasons[name] = "Not checked yet."
        else:
            try:
                clean(name, field.value)
            except ValueError as error:
                reasons[name] = str(error)
            else:
                if problem := out_of_order(name, found):
                    reasons[name] = problem
    return reasons


def expiry_note(value: str) -> str:
    """Worth knowing for a visa file: most countries ask for six more months."""
    try:
        expires = date.fromisoformat(value)
    except ValueError:
        return ""
    if expires < date.today():
        return f"expired {show('expiry_date', value)}"
    if expires < date.today() + timedelta(days=183):
        return f"expires {show('expiry_date', value)}, in under 6 months"
    return ""
