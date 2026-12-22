"""Reading documents.

`read_document` runs in a throw-away child process (see isolated.py), because
image parsers are the most likely way a hostile file attacks the hub. Nothing
in this package may import Django models or touch the database.
"""
from dataclasses import asdict, dataclass, field


@dataclass
class Reading:
    name: str                       # a key of field.fields.LABELS
    value: str                      # dates as YYYY-MM-DD
    level: str = "C"                # A, B, C or D; see FieldValue.Level
    source_text: str = ""           # text on the page the value came from
    page: int | None = None         # 1-based
    box: list[float] | None = None  # [x0, y0, x1, y1] as fractions of the page
    note: str = ""                  # why a person should look


@dataclass
class DocumentReading:
    doc_type: str
    fields: list[Reading] = field(default_factory=list)

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "DocumentReading":
        return cls(data["doc_type"], [Reading(**f) for f in data["fields"]])
