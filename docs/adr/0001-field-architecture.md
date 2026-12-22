# ADR 0001: Phones capture, one office PC reads

- **Status:** accepted, 2026-12-22
- **Applies to:** the new travel app in `hub/`. The current app keeps running for logistics.
- **Evidence:** `reports/Field document capture architecture.md` and `research_notes/`

## Decision

Staff photograph documents with an installable web app. The phone encrypts each
photo at once, so only the office PC can open it. When the phone reaches the
office, it uploads the photos. The office PC reads them locally, people check
the result in a browser, and nothing leaves our own machines.

```
 Phone (web app at /m/)                Office PC
 ┌────────────────────────┐   HTTPS   ┌───────┐    ┌──────────────┐    ┌─────────────┐
 │ photo → check → seal   │──────────▶│ Caddy │───▶│ web (Django) │───▶│ hub.sqlite3 │
 │ keep until receipt     │◀──receipt─│       │    │ 127.0.0.1    │    │ sealed files│
 └────────────────────────┘           └───────┘    └──────────────┘    └──────┬──────┘
                                                   ┌──────────────┐           │
                                                   │ worker       │◀──────────┘
                                                   │  └ reader (separate process)
                                                   └──────────────┘
```

| Concern | Choice | Why |
|---|---|---|
| Server | Django 6.1, Django Ninja for phones, server-rendered pages | Login, CSRF, admin and migrations are built in |
| Storage | One SQLite file, WAL, full sync | A photo and its job are saved together or not at all; one file to back up |
| Background work | Our own `Job` table with a lease | Work killed half-way starts again; Huey loses it |
| Phone | Web app, static files from the hub | No store accounts; can be wrapped with Capacitor later |
| Photo protection | `age` encryption to the hub's public key | A lost phone holds nothing readable |
| Passport zone | FastMRZ plus our own check-digit rules | |
| Latin text | PP-OCRv6 through RapidOCR | |
| Printed Arabic | PaddleOCR-VL in a local llama.cpp server, optional | Must be timed on the real PC first |
| Dropped | Flask, Huey, ChromaDB, Tesseract, PassportEye, Ollama, cloud AI | |

## Rules that hold everywhere

1. **Private by default.** Every page needs a login unless its view opts out. Phones sign every request.
2. **Never guess.** A value must come from text on the page. Anything uncertain goes to a person with the reason.
3. **Never lose a photo.** The phone deletes its copy only after a receipt with the same hash.
4. **Everything is logged, contents never are.** Opening, changing, exporting and deleting write an `AuditEntry`. No names or numbers go in logs or `detail`.
5. **Safe to repeat.** Uploads and jobs can run twice without harm.

## Contracts

**Sealed file:** `age` file for the hub's X25519 key, containing
`4-byte big-endian length | JSON metadata | JPEG`. Metadata: `capture_id`,
`document_id`, `page`, `page_count`, `doc_type`, `case_note`, `captured_at` (ISO 8601).

**Requests from phones** carry `Authorization: Device <id>.<unix seconds>.<signature>`.
The signature is ECDSA P-256 / SHA-256, raw `r||s` in base64url without padding, over
`METHOD \n PATH-WITH-QUERY \n UNIX-SECONDS \n HEX-SHA256-OF-BODY`.

| Call | Meaning |
|---|---|
| `POST /api/v1/enrol` `{code, name, public_key}` | `public_key` is base64url SPKI. Returns `device_id`, `user`, `hub_key`, `key_id`, `now`. 400 bad code, 429 too many tries |
| `GET /api/v1/hub` | `hub_key`, `key_id`, `now` |
| `PUT /api/v1/captures/{uuid}` | Body is the sealed file. Headers `X-Content-SHA256`, `X-Key-Id`. 201 new or 200 repeat, both with `{id, sha256, received_at}`. 409 `id-reused` or `key-changed`, 400 damaged, 413 over 20 MB |
| `GET /api/v1/captures` | This phone's latest 100 uploads with document status |
| 401 `clock:<unix seconds>` | Signature is right but the phone's clock is off by over 5 minutes |

**Enrolment QR code:** `https://HOST/m/#enrol=CODE&key=KEY_ID`. The part after `#` is
never sent to a server. The phone checks that the hub's key matches `KEY_ID`.

**Reader:** `field.extract.reader.read_document(pages, doc_type, llama_url) -> DocumentReading`.
Runs in its own process, never touches the database. Field names are in `field/fields.py`.

**Evidence levels:** A check digit passes and a second reading agrees; B two independent
readings agree; C one reading; D conflict, repair or doubt. Only A skips a person.
Names, nationality and sex are never A, because no check digit covers them. The rules are in
`field/extract/evidence.py`.

**Approval:** every required field filled, and every field that is not A confirmed by a person.

## Not in the first version

Police records and medical papers, face matching, handwriting, PDF or scanner uploads at
the office, remote sync, passport chip reading, logistics, and moving data from the current app.

## Known limits

- The reader is a separate process with a time limit and no secrets in its environment, but it
  runs under the same Windows account. A restricted account would be stronger.
- An administrator of the PC can rewrite the audit log. Every backup compares it with the hash on the drive.
- The hub key is tied to the PC, not to one Windows account, because setup and the services use different
  accounts. On the PC, folder permissions protect it.
- The hub key and the backup password cannot be changed after setup.
- Handwriting is not detected. Clear handwriting can be read as C like print; a person still confirms it.
- The reader was only measured on made-up documents. Its French labels come from general knowledge of the
  forms: extend `LABELS` in `field/extract/printed.py` when real ones differ.
- Printed Arabic was only tested against a stand-in server, and the installer does not install the real one.
- Not yet run on Windows, on the office PC or on real phones. `docs/hub/before-real-documents.md` lists eight tests to do first.

## Before any real document

Complete [`docs/hub/before-real-documents.md`](../hub/before-real-documents.md): ANPDP declaration, BitLocker with a
PIN, paper copies of the key, and a restore on another PC.

## Work plan

| Part | Folder |
|---|---|
| Foundation: models, sealing, signing, jobs, API, login | `hub/field/*.py`, `hub/hubsite/` |
| Phone app | `hub/field/phone/`, `hub/field/static/phone/`, `hub/phone-src/` |
| Reading | `hub/field/extract/` |
| Office pages: inbox, review, people, cases, phones, export, deletion | `hub/field/office/` |
| Windows: services, HTTPS, backup, update, guides | `hub/deploy/`, `docs/hub/` |
