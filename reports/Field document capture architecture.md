# Seal on phones, read at the office

**Build one Django application on the office PC and one installable web app on the phones.** The phone photographs a document, encrypts it at once so that only the office PC can open it, and uploads it when it reaches the office. The PC does all reading, review and storage with one SQLite database, one background worker and one HTTPS proxy. This removes Huey, ChromaDB, Tesseract, Ollama and the cloud AI options from the current app, so there is less to maintain and no document leaves your machines. Expect passport numbers and dates to be read almost automatically, printed Arabic to need a person's confirmation, and handwritten Arabic to be typed by hand. Two things can stop the project, and neither is code: the Algerian data protection filing, which must come before real passports, and the speed of Arabic reading on your actual PC, which nobody has published. File the first and measure the second before building the rest.

Statements marked *(judgement)* are conclusions drawn from the evidence, not published findings.

## One office hub and one web app replace the laptop stack

The current app is a Flask server with no login. Since a fix made today (commit `1898e0d`) it listens only on its own computer, which is safe but also means no phone can reach it. Its queue, vector search and passport reader are the weak parts, and `core/api/llm_config.py` still offers OpenAI and Anthropic as AI providers, which breaks the "only our own machines" rule.

| Part | Use | Replaces today | Rejected, and why |
|---|---|---|---|
| Phone | Installable web app (PWA), static files served by the office PC | Nothing; no phone client exists | Expo, Flutter, Kotlin: new language or toolchain, plus store accounts |
| Server | [Django 6.1](https://www.djangoproject.com/download/), moving to 6.2 LTS after April 2027, with [Django Ninja](https://pypi.org/project/django-ninja/) for the phone API and the existing HTMX style for screens | Flask, flask-cors, the 2,600-line `server.py` | FastAPI and Flask: you assemble login, CSRF protection, admin and migrations yourself |
| Data | One SQLite file with full disk sync | Two SQLite files, a separate queue file | PostgreSQL: a second service to patch and back up, with no benefit at this size |
| Search | SQLite's built-in text search | ChromaDB | Its dependencies include [kubernetes and grpcio](https://pypi.org/project/chromadb/) |
| Jobs | A job table with an expiring lease, one worker process | Huey, in-memory progress tracking | Huey: jobs running at a crash ["are lost"](https://huey.readthedocs.io/en/latest/guide.html). Procrastinate: Windows is for [development only](https://procrastinate.readthedocs.io/en/stable/howto/basics/windows.html) |
| Passport zone | [FastMRZ 3.1.1 or later](https://github.com/sivakumar-mahalingam/fastmrz) | PassportEye and `mrz` | PassportEye missed about a third in a [24-document test](https://dev.to/aiengine/mrz-ocr-in-python-passporteye-vs-fastmrz-vs-an-api-57e5) |
| French and Latin text | [PP-OCRv6 small](https://github.com/PaddlePaddle/PaddleOCR) through RapidOCR | Tesseract | Has no Arabic, so it cannot stand alone |
| Arabic text | [PaddleOCR-VL-1.8](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF) in llama.cpp | Tesseract, then Llama 3 guessing from its output | GLM-OCR: Arabic score of only [21.7](https://github.com/Yuliang-Liu/MultimodalOCR/blob/main/MDPBench/README.md) |
| HTTPS | [Caddy](https://caddyserver.com/docs/automatic-https) with your own domain name | Plain HTTP | Private certificates: [manual trust step](https://support.apple.com/en-us/102390) on every iPhone |
| Packaging | uv, plus three Windows services through [WinSW](https://www.nuget.org/packages/WinSW) | `.bat` launchers | Docker Desktop: takes memory the AI models need |

**The web app wins on effort, but only because of the encryption.** Browser storage is weaker than native storage, and a browser cannot promise hardware-protected keys. Sealing each photo to the office PC's public key makes that matter much less, because the phone then holds nothing that can decrypt a saved photo. Sync engines such as PowerSync and Zero solve editing conflicts, and there are none here: a photo is created once on one phone and corrected only at the office. Move to a [Capacitor](https://capacitorjs.com/docs/updating/9-0) wrapper on Android if the pilot shows lost photos or photos too poor to read. The same front-end files carry over. Reading the passport's chip also needs a native app, and is not worth it in version one.

**Start with office Wi-Fi as the only way in.** It costs nothing, opens no router port and sends nothing outside. Add [Tailscale Standard at $8 per user per month](https://tailscale.com/pricing) only for staff who must sync from outside. The free plan is for non-commercial use. Its [relays carry only encrypted data](https://tailscale.com/blog/how-nat-traversal-works), though the company does see device names and connections. Cloudflare Tunnel is out, because [Cloudflare presents the certificate](https://developers.cloudflare.com/ssl/concepts/) and so sits inside the encrypted connection. Headscale and NetBird need a rented public server.

**Phones need one trusted web address.** Buy one domain with a neutral name and point it at the office PC's private network address. Caddy then proves ownership [through the domain's DNS records, with no open port](https://caddyserver.com/docs/automatic-https), and phones trust the site with nothing installed. If you add Tailscale later, the same address should work from outside, but nobody has tested that design on your equipment.

One detail matters on Windows. The standard python.org 3.14.11 installer bundles SQLite 3.50.4, which has a rare database corruption bug [fixed in 3.51.3](https://www.sqlite.org/wal.html). Install Python through uv and make the app refuse to start on an older SQLite.

## A photo leaves the phone only against a matching receipt

The path is short. Staff open the app from the home screen, with or without signal, and photograph the document inside the app. Blur, glare and framing are checked first, because **a sealed photo cannot be reopened on the phone**. The app then seals the photo with [age](https://www.npmjs.com/package/age-encryption), an established file encryption format, and stores it with a unique ID and a hash. A 4 MB file sealed in the JavaScript version opened correctly in the Python version in a test for this research. Client names and family details belong inside the sealed file too, leaving only the ID, hash, device and time readable *(judgement)*.

At the office the phone uploads the file. The PC checks the hash, writes the file to disk, records the document and its reading job in one database transaction, and only then replies. The phone deletes its copy only when the reply contains the same hash. Sending the same photo twice does no harm. The PC keeps the file sealed on disk and opens it in memory for reading and review.

**Phones are for days of storage, never the only long-term copy.** Safari deletes a site's data after seven days without use, but [home-screen apps are exempt](https://webkit.org/tracking-prevention/), so installing the app is mandatory. iPhones have [no background sync](https://caniuse.com/background-sync), so staff must open the app at the office. A large "12 photos not yet sent" counter is therefore a safety feature. Sealing does not protect a phone that is already compromised when the photo is taken, nor staff who use WhatsApp instead.

## Passport numbers can be near-automatic; Arabic cannot yet

The coded lines at the bottom of a passport (the MRZ) contain check digits, so arithmetic can test a reading. Nothing comparable exists for Arabic names. That difference should shape both the review screen and your promises to staff.

| Content | Realistic expectation | Time on the PC | Rule |
|---|---|---|---|
| Passport number, birth date, expiry | Aim for about 95% on usable photos. The best published figure is [95.5% of 266 passports](https://iapp.co.th/zh-CN/whitepapers/passport-ocr-benchmark-2026.pdf), from a vendor testing its own product | Seconds *(judgement)* | Accept only if check digits pass and the printed page agrees |
| Latin names | No check digit covers them | Seconds *(judgement)* | Copy the printed spelling; a person confirms |
| Printed Arabic | Usable suggestions. In an independent test, the best engine that runs on a Windows PC still got [15.7% of characters wrong on single-page photos](https://github.com/Antonhansel/arabic-ocr-bench/blob/main/results/2026-10-07-real-common/summary.md); Tesseract got 38.1% wrong. The test used books and articles, not certificates | 1 to 4 minutes per full page *(judgement)* | A person confirms every field |
| Handwritten Arabic | A general 7B model got [34.7% of characters wrong](https://arxiv.org/abs/2608.22366) | Not worth automating | A person types it beside the image |

**FastMRZ is promising, not proven.** It read all 18 complete specimens in that small test, which is still compatible with a true rate near 82%. A passing check digit is not proof either. The [official arithmetic](https://www.icao.int/sites/default/files/publications/DocSeries/9303_p3_cons_en.pdf) cannot tell S from 8, G from 6, L from 1, E from 4, or A and U from 0. That is why the printed page must agree as well. For Algerian documents, the 18-digit national number gives another check, since it [encodes the registration year and birth certificate number](https://almanach-dz.com/index.php?fiche=10238&op=fiche). Use it to detect conflicts, never to fill a missing field.

**The Arabic model is a choice to test, not a settled fact.** PaddleOCR-VL-1.8 is three weeks old, and its [Arabic score of 94.2](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8) comes from its own makers, on a mixed layout-and-text scale rather than character accuracy. Surya has the better independent evidence: version 2 had the lowest overall error of the six engines in the test cited above. Its current version is 2.5, and its [model licence is free for companies only below $5 million](https://github.com/datalab-to/surya) in funding or revenue. Both run in llama.cpp, so testing one against the other is cheap. Prefer PaddleOCR-VL if they tie, for its simpler licence.

The speed estimate rests on two similar-sized models: [53 seconds per page on four virtual cores of a modern server](https://huggingface.co/tardellirs/Escriba-OCR-1B-GGUF) and [about 260 seconds on an older i7-6700](https://huggingface.co/fabriziosalmi/GLM-OCR-ita-GGUF). A family file with ten Arabic pages would then take 10 to 40 minutes in the background, and an eight-hour day would clear roughly 120 to 480 pages. That suits a small agency, but nobody should wait at the screen. Reading only the relevant parts of a page will be faster.

Place text into fields with fixed labels and templates first. Add a small language model (Qwen3.5-4B, also in llama.cpp) only if your test set shows it beats the templates. Forcing a model to return valid JSON fixes the format, but [wrong values remain](https://arxiv.org/abs/2609.23742). Every value should therefore point to the line of text it came from, and anything not found in that text should be blank. Ollama's small default memory window does not explain today's reading errors, because `core/extraction/llm_client.py` already asks for 16,384 tokens. Tesseract is the likelier cause: it found only 32.1% of numbers in the Arabic test above.

## Legal filing and ten controls come before real passports

**Algerian law makes this a criminal matter, not only good practice.** The articles below were rechecked in the official journal for this report. Processing personal data without the prior declaration carries [two to five years in prison and a fine of DZD 200,000 to 500,000](https://www.joradp.dz/FTP/jo-francais/2018/F2018034.pdf) (Law 18-07, Art. 56). Letting unauthorised people reach the data carries the same penalty (Art. 60). If the current app already holds real passports, the declaration duty applies now, not at launch *(judgement)*.

The filing is the slowest step. The authority, ANPDP, issues a receipt within 48 hours, but has ten days to decide that full authorisation is needed (Arts. 13 and 17). Authorisation can take two months plus two more, and **silence means refusal** (Art. 20). File early and wait out the ten days before using real documents *(judgement)*. The filing must state recipients, foreign transfers, retention period and security measures, so decide those first.

The [2025 amendment](https://www.joradp.dz/FTP/JO-FRANCAIS/2025/F2025048.pdf) (Law 25-11) adds a named data protection officer, a processing register and an automatic log of who viewed, changed or sent what. It also adds an impact study for high-risk processing and notice of a breach to ANPDP within five days. Those last two sit in a part of the law aimed at crime prevention, so whether they bind a private firm is unclear. Comply anyway. Obtain express consent from each adult, and from the legal representative for each child (Arts. 7 and 8). GDPR probably does not apply unless you [target people in the EU](https://www.edpb.europa.eu/sites/default/files/files/file1/edpb_guidelines_3_2018_territorial_scope_after_public_consultation_en_1.pdf).

A local lawyer should answer six questions. Is a declaration enough, given children's data? Does giving a file to a consulate or visa centre count as a foreign transfer? Do encrypted Tailscale relays abroad count as one? How long may files be kept? May a part-time outsider be the data protection officer? May criminal-record extracts be stored at all, given that Art. 68 restricts them? **Leave police records and medical papers out of version one**, and avoid face matching, which would create biometric data.

| Control required before field use | What it stops |
|---|---|
| 1. Named accounts, [passphrases of 15 or more characters](https://pages.nist.gov/800-63-4/sp800-63b.html), every page closed by default | Strangers on the network |
| 2. Three roles: field, reviewer, admin; log in again to export or delete | Staff browsing files they do not need |
| 3. Phones enrolled by a one-time QR code, each with its own key, revocable in one click | Lost phones, former employees |
| 4. Photos sealed at capture; phone screen lock required; messaging apps banned for documents | Lost phones, cloud photo copies |
| 5. HTTPS everywhere; only Caddy accepts network connections; no third-party scripts in the web app, enforced by a content security policy | Untrusted Wi-Fi, and tampered pages that could bypass sealing |
| 6. BitLocker with a start-up PIN; PC shut down at night; recovery key on paper | A stolen PC. [Without a PIN, BitLocker can be bypassed](https://learn.microsoft.com/en-us/windows/security/operating-system-security/data-protection/bitlocker/countermeasures) |
| 7. Two encrypted [restic](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html) backup drives, rotated, unplugged and kept apart | Ransomware, which [seeks out connected backups](https://www.cisa.gov/stopransomware/ransomware-guide) |
| 8. The key that opens photos backed up offline before the first real photo | Losing every photo with one failed disk |
| 9. JPEG only from phones; PDFs only at the office; files opened in a separate restricted process; image libraries kept current | Booby-trapped files |
| 10. An append-only access log, with its latest fingerprint copied off the PC daily because an administrator could otherwise rewrite it; automatic deletion at the declared date | Hidden misuse, illegal retention |

Two of these change daily work. A PIN means someone must be present when the PC starts, so overnight reading is not available; the daytime estimate suggests it is not needed. BitLocker with these settings also needs a [Pro, Enterprise or Education edition of Windows](https://learn.microsoft.com/en-us/windows/security/operating-system-security/data-protection/bitlocker/). Remove the cloud AI settings and revoke any API key saved there, since the app stores keys in plain text. Treat being on the VPN as no proof of identity: Tailscale's protection against rogue devices is [missing from the Standard plan](https://tailscale.com/kb/1226/tailnet-lock), so login still applies.

## Eight tests on real equipment decide the design

No part of this stack has been run on your PC or phones. The pass marks below are proposals. Until the legal filing is settled, use invented documents that you print, fold and photograph. Test 2 needs real ones, so it waits.

| Test | Pass mark | If it fails |
|---|---|---|
| 1. Arabic reading on the office PC, whole pages and cut-outs, while someone uses the review screen | Under 4 minutes a page, no memory exhaustion | Cut-outs only, a smaller model file, or a 12 to 16 GB graphics card |
| 2. Accuracy on 50 passports and 50 of each other type, at least a third poor photos, PaddleOCR-VL against Surya | No wrong value accepted automatically | Keep human review on every field |
| 3. Each phone model: photo sharpness, no copy in the gallery, 30 photos held three days in airplane mode, then a restart | Zero photos lost | Capacitor wrapper on Android; avoid iPhones for field work |
| 4. Wi-Fi cut during upload, app killed, PC power pulled | No photo lost or duplicated | Fix before going further |
| 5. One web address inside the office on iPhone and Android, including with the internet down | Loads without warnings | Change router DNS settings |
| 6. The same address through Tailscale with two or three phones | Uploads finish on mobile data | Stay on office Wi-Fi |
| 7. Windows 11, its edition, security chip, PIN, services after a restart and after sleep | Everything returns without help after the PIN | Windows Pro upgrade or another PC |
| 8. Full restore on a different PC using only the drive and the paper keys; one phone revoked | Every photo opens; the revoked phone is refused | No real documents until it passes |

**Fifty clean results are not a licence to skip review.** Zero errors in 50 readings only shows the error rate is below about 6%. Showing it is below 1% takes about 300, for each important field. No public test set covers Algerian civil-status documents, so reviewer corrections will become your most valuable data. Two facts remain unknown: whether every Algerian ID card in circulation has an MRZ, and what Algerian passports put in the MRZ's optional field. Check real specimens.

## Conclusion

The order of work follows from the risks. File the declaration and time the Arabic model this month, because either can change the plan and neither needs new code. Then build the hub with login, backups and the job table, and use it at the office with uploaded files. Add phones on office Wi-Fi next, and remote sync last. Logistics can stay on the current app, reachable only from its own computer, until travel has run on real cases. It can then join as a second module in the same hub. How to migrate the existing travel data was not researched and needs its own small plan.

The main lesson is that the hard part is not AI. A small, well-tested path for photos and an honest review screen will matter more than the choice of model. With your own test set, a better model is a measured swap; without one, every change is a guess. Reconsider this design if you open a second office, pass about 50 active users, or need staff to edit records on their phones.
