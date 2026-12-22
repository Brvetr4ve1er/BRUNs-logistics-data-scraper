# Security design and legal duties (as of 22 December 2026)

Legend: "JO" = official French text read directly. "My test" = run on 22 Dec 2026. Recommendations are under Inferences. NIST and OWASP are good practice, not Algerian law. MSRC entries were read through Microsoft's API.

## 1. Threats and the prioritised control set

### Takeaway
Close the login-free server, seal photos on the phone to the hub's public key, turn on BitLocker with a PIN, and keep unplugged encrypted backups. Under Algerian law, "no login" is also a criminal exposure.

### Cited Findings
- Letting unauthorised people access personal data: 2–5 years' prison and DZD 200,000–500,000 (Law 18-07 Art. 60). Enabling misuse "même par négligence": 1–5 years (Art. 69) — [JO 34/2018](https://www.joradp.dz/FTP/jo-francais/2018/F2018034.pdf)
- Many ransomware variants look for and delete or encrypt reachable backups. CISA advises offline, encrypted, regularly tested backups — [CISA](https://www.cisa.gov/stopransomware/ransomware-guide)

### Inferences

**Threat model**

| Threat | Cheapest effective control | What remains |
|---|---|---|
| Lost phone | Seal each photo to the hub key; revoke the device at the hub | The photo being taken; an unlocked phone with a live session |
| Stolen office PC | BitLocker TPM+PIN, shut down at night | PC stolen while running |
| Untrusted Wi-Fi | TLS with the hub identity pinned from the QR code; sealed payload | Metadata, blocked sync |
| Hostile image/PDF | Type allowlist, current parsers, separate low-privilege process with limits | Unknown parser bugs |
| Prompt injection | No tools, fixed output schema, human review | A wrong field a reviewer misses |
| Ex-employee | Named accounts, one-click disable that kills sessions and devices | Data already copied |
| Ransomware | Two rotated USB backups, unplugged | Work since the last backup |
| Insider snooping | Roles, re-authentication for exports, read-logging | Photographing the screen |

**A. Before any field use**
1. Today: bind the existing app to 127.0.0.1; block inbound traffic in Windows Firewall.
2. Named accounts, server-side sessions, CSRF defence, deny-by-default routes (section 2).
3. TLS only; phones enrolled by one-time QR code; per-device key; revoke button.
4. Seal on capture; delete the local copy only after a signed hub receipt with matching hash.
5. BitLocker TPM+PIN; recovery key on paper in a safe.
6. Pillow 13.0.0, current PyMuPDF, isolated parsing (section 6).
7. API keys out of plain JSON into DPAPI; rotate the exposed ones.
8. Two offline encrypted backups; one restore test.
9. Append-only access log (section 7; also a legal duty).
10. ANPDP declaration receipt, DPO, consent form, retention period (section 8).

**B. Next:** passkeys for office users, database encryption, automatic retention deletion, log-head export, post-quantum sealing key.

**C. Not worth doing:** antivirus as the main upload defence, blockchain timestamping, a full certificate authority with revocation, SIEM, StrongBox-only keys, prompt-injection detector models, periodic password changes, face matching (it creates biometric data).

### Gaps
- No Algerian incident data was sought; the ranking is judgement.

## 2. Authentication and sessions

### Takeaway
Use one-time QR enrolment with a per-device key for phones, and long passphrases for the office. Passkeys work only with a real domain name and a trusted certificate, never a bare IP address.

### Cited Findings
- WebAuthn Level 3 became a W3C Recommendation on 25 Aug 2026. Only domain-format hosts are allowed; IP hosts raise `SecurityError` — [W3C](https://www.w3.org/TR/webauthn-3/)
- Chrome has refused WebAuthn on pages with TLS certificate errors since version 110 — [W3C list, Google engineer](https://lists.w3.org/Archives/Public/public-webauthn/2022Nov/0135.html)
- Android apps targeting API 24+ do not trust user-installed CAs by default; the app must configure a private CA — [Android](https://developer.android.com/privacy-and-security/security-config)
- Native Android passkeys need a [publicly accessible](https://developers.google.com/digital-asset-links/v1/getting-started) `assetlinks.json` on the sign-in domain — [Android](https://developer.android.com/identity/credential-manager/prerequisites)
- NIST SP 800-63B-4: 15-character minimum when the password is the only factor, 8 with MFA; no composition rules or periodic changes; blocklist; at most 100 consecutive failures. Sessions: AAL1 ≤30 days; AAL2 ≤24 hours and ≤1 hour idle — [NIST](https://pages.nist.gov/800-63-4/sp800-63b.html)
- ASVS 5.0.0: short-lived random activation codes (6.4.1), tokens ≥128 bits (7.2.3), disabling a user ends all sessions (7.4.2), cross-origin requests validated (3.5.1–3.5.3) are Level 1. MFA (6.3.3) is Level 2. An extra factor before highly sensitive operations (7.5.3) is Level 3 — [OWASP CSV](https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.csv)
- Argon2id minimum: 19 MiB, 2 iterations, parallelism 1 — [OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)

### Inferences
- **Enrolment:** an admin shows a QR code containing hub address, hub key fingerprint and a single-use code (10-minute life). The phone generates a key pair and sends the public key; the admin confirms the device name on screen. Requests are then signed. Device key plus phone PIN or biometric gives two factors. Revoking means deleting one row.
- **Sessions:** field upload up to 30 days, bound to the device key. Office review: 1 hour idle, 12 hours maximum. Re-enter a factor for export, bulk download, user or device changes, deletion.
- **CSRF:** `__Host-` cookie with Secure, HttpOnly and SameSite=Strict; reject unexpected `Origin` or `Host` (this also blunts DNS rebinding).
- **Certificates:** simplest browser route is a real domain whose DNS name points to the hub's LAN address, with a [DNS-01](https://letsencrypt.org/docs/challenge-types/) certificate and no inbound internet port. Renewal needs internet. A native app can instead pin the hub key from the QR code and need no CA.

### Gaps
- Unverified: whether Chrome on Android accepts WebAuthn on a page trusted only through a user-installed CA. Test on the real phones.

## 3. Phone data at rest

### Takeaway
Native apps get hardware-backed keys and private storage. A web app is acceptable only if photos are sealed before they reach browser storage.

### Cited Findings
- MASVS requires secure storage (STORAGE-1) and no leaks through APIs, backups or logs (STORAGE-2) — [S-1](https://mas.owasp.org/MASVS/controls/MASVS-STORAGE-1/), [S-2](https://mas.owasp.org/MASVS/controls/MASVS-STORAGE-2/)
- Android Keystore keys can be bound to secure hardware and require user authentication. An attacker controlling the OS may use but not extract them — [Android](https://developer.android.com/privacy-and-security/keystore)
- ASVS 14.3.3 (L2): browser storage must hold no sensitive data except session tokens — [OWASP CSV](https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.csv)
- WebKit deletes script-written storage after seven days of Safari use without visiting the site; home-screen web apps have their own counter, reset by use — [WebKit, 2020](https://webkit.org/blog/10218/full-third-party-cookie-blocking-and-more/)

### Inferences
- **Native:** use the in-app camera, write only to app-private storage, never the shared gallery; disable app backup; block screenshots on document screens.
- **Web app:** capture inside the page, not the system camera or file picker, which may leave a gallery copy that syncs to a photo cloud. On iPhones, install it to the home screen.
- Delete after a verified receipt, not after an HTTP 200. Flash storage cannot be reliably wiped, so sealing matters more than deletion.
- Require a screen lock; ban WhatsApp or email for document photos (section 8).

### Gaps
- Current iOS storage behaviour was not re-tested.

## 4. Hub data at rest and backups

### Takeaway
BitLocker with a PIN is the best single control for theft, but it does nothing while the PC is running. Keep the sealed photo files sealed on disk, and make unplugged backups.

### Cited Findings
- BitLocker enablement covers Pro, Enterprise and Education. "Device encryption" exists on all editions, but on a standalone PC it uploads the recovery key to a Microsoft account. With only local accounts the device "remains unprotected" — [Microsoft, Nov 2026](https://learn.microsoft.com/en-us/windows/security/operating-system-security/data-protection/bitlocker/)
- TPM-only can be bypassed "for a reasonable cost". For skilled attackers Microsoft recommends TPM+PIN, no standby, and shutdown or hibernate — [Microsoft, Oct 2026](https://learn.microsoft.com/en-us/windows/security/operating-system-security/data-protection/bitlocker/countermeasures)
- "YellowKey" (CVE-2026-45585) bypassed BitLocker with a public exploit. Microsoft says it is not exploitable with TPM+PIN and lists it as fixed (revised 9 June) — [MSRC](https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-45585). Others were published in June and July, e.g. [CVE-2026-50661](https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-50661)
- DPAPI encrypts for one user account, or for any account on the PC — [Microsoft](https://learn.microsoft.com/en-us/dotnet/standard/security/how-to-use-data-protection)
- Encrypted SQLite from Python with Windows wheels: [sqlcipher3 0.7.0](https://pypi.org/project/sqlcipher3/) (20 Dec 2026) and [apsw-sqlite3mc 3.54.1.1](https://pypi.org/project/apsw-sqlite3mc/) (11 Dec 2026)

### Inferences
- Full-disk encryption does not stop malware, ransomware, logged-in insiders, or files copied to USB.
- Store each photo as the sealed blob that arrived; decrypt in memory for OCR and review. This gives file encryption with no second scheme.
- Protect the hub private key with current-user DPAPI under a dedicated Windows account. This makes copied files unreadable but does not stop malware in that account. Back the key up offline: losing it loses every sealed photo.
- Encrypt backups to a second public key whose private half never touches the PC. A thief or ransomware then cannot read them.
- Database encryption can wait: BitLocker and encrypted backups already cover theft.

### Gaps
- Office PC's Windows edition and TPM state are unknown; Home would need an upgrade.

## 5. Sealing photos to the hub's public key

### Takeaway
Yes: it sharply cuts lost-phone and network risk. It does not prove who sent the photo, and in a web app it is only as trustworthy as the page served.

### Cited Findings
- libsodium sealed boxes erase the ephemeral secret after encryption, so the sender cannot decrypt later. They do not identify the sender, and use X25519, "not post-quantum secure" — [libsodium](https://doc.libsodium.org/public-key_cryptography/sealed_boxes)
- HPKE has no forward secrecy against recipient-key compromise and no replay prevention — [RFC 9180](https://www.rfc-editor.org/rfc/rfc9180.html)
- age's authors now say files encrypted to X25519 keys could become decryptable "sooner than most of us anticipated" and tell users to move to post-quantum keys — [age](https://age-encryption.org/pq-warning)

| Option | Browser | Android | Python |
|---|---|---|---|
| **age** | [age-encryption 0.4.0](https://www.npmjs.com/package/age-encryption), Dec 2026 | [kage 0.8.0](https://github.com/android-password-store/kage), Sep 2026 | [pyrage 1.4.0](https://pypi.org/project/pyrage/), Aug 2026 |
| HPKE | [@hpke/core 1.10.1](https://www.npmjs.com/package/@hpke/core), Nov 2026 | [Tink 1.24.0](https://repo1.maven.org/maven2/com/google/crypto/tink/tink-android/maven-metadata.xml), Oct 2026 | [pyhpke 0.6.5](https://pypi.org/project/pyhpke/), Jul 2026 |

- libsodium also works, but its [Android wrapper](https://repo1.maven.org/maven2/com/goterl/lazysodium-android/maven-metadata.xml) last shipped in May 2025
- **My test:** a 4 MB file sealed with age-encryption 0.4.0 (Node 22, 60 ms) opened correctly in pyrage 1.4.0 using X25519. The [pyrage README](https://github.com/woodruffw/pyrage) shows a post-quantum `pq` module, but the released 1.4.0 package lacks it. A post-quantum recipient string is 1,959 characters, against 62 for X25519.

### Inferences
- **Choose age:** a complete file format, so there is less to get wrong. Start with X25519, record a key ID on every file, and switch when Python support ships. Put the key's fingerprint, not the full key, in the QR code.
- Sign each upload with the device key, and give each capture a unique ID so the hub can reject replays.
- Once sealed, the phone cannot reopen the photo. Do quality checks before sealing.
- TLS is still needed for tokens, metadata and web-app code.

### Gaps
- Post-quantum support in kage was not verified. No browser-on-phone timing was run.

## 6. Untrusted files and prompt injection

### Takeaway
The currently pinned Pillow 12.2.0 has many known flaws, including one in ordinary JPEG downscaling. Upgrade, accept few formats, and parse in a disposable process.

### Cited Findings
- Pillow 13.0.0 (16 Oct 2026) fixes a heap overflow in JPEG decoding (libjpeg-turbo 3.x builds) reachable through `thumbnail()` or `draft()` — [CVE-2026-112403](https://osv.dev/vulnerability/CVE-2026-112403); EXIF memory exhaustion that bypasses pixel limits — [CVE-2026-128066](https://osv.dev/vulnerability/CVE-2026-128066); and Ghostscript argument injection — [CVE-2026-112900](https://osv.dev/vulnerability/CVE-2026-112900)
- MuPDF: a crafted PDF image can cause a heap write and possible code execution in 1.27.0 — [CVE-2026-3308](https://osv.dev/vulnerability/CVE-2026-3308); a double free with a public exploit affects versions up to 1.28.5 — [CVE-2026-112036](https://nvd.nist.gov/vuln/detail/CVE-2026-112036). The pinned PyMuPDF 1.27.2.2 dates from March 2026; [2.3](https://pypi.org/project/PyMuPDF/) is current
- libheif (iPhone HEIC): a batch disclosed on 2 Dec 2026 needs 1.23.4–1.23.6, e.g. [CVE-2026-142504](https://nvd.nist.gov/vuln/detail/CVE-2026-142504)
- ASVS 5.0: check type and content (5.2.2), pixel limits (5.2.6), generated file names (5.3.2), isolate risky components (15.2.5) — [OWASP CSV](https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.csv)
- OWASP: prompt wording is not "an enforcement boundary"; hidden document text still reaches the model — [OWASP](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html)

### Inferences
- Phones send JPEG only. Accept PDF on the office upload page only; reject HEIC, TIFF, PSD, EPS and archives. Pass Pillow an explicit `formats=` list.
- Parse in a child process: separate low-privilege account, no network, memory and time limits. Save a re-encoded JPEG for viewing.
- With no tools, injection can still cause wrong fields or script in the review page. Use a fixed schema, check passport MRZ check digits, escape all output, set a CSP, and require human approval. Never let extracted text choose a file, link, recipient or approval.
- Check dependencies weekly.

### Gaps
- Which MuPDF build each PyMuPDF version bundles, and so exposure to CVE-2026-3308 and the double-free fix, was not confirmed.

## 7. Audit log, roles, retention

### Takeaway
Access logging is a legal duty here. A hash chain is cheap but helps only if its latest hash is regularly copied off the PC.

### Cited Findings
- Law 25-11 Art. 41 bis 3: controllers keep an **automated log** of collection, modification, consultation, communication, encryption and erasure, with reason, date and time and, as far as possible, the user and recipients — [JO 48/2025](https://www.joradp.dz/FTP/JO-FRANCAIS/2025/F2025048.pdf)
- ASVS: logs cannot be modified (16.4.2) and go to a separate system (16.4.3) — [OWASP CSV](https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.csv)
- Keeping data beyond the declared period: DZD 200,000–500,000 (Art. 65) — [JO 34/2018](https://www.joradp.dz/FTP/jo-francais/2018/F2018034.pdf)

### Inferences
- One append-only table: time (UTC), user, device, action, record ID, reason, recipient, previous hash, hash. No passport numbers in it.
- An administrator can rewrite the whole chain. Write the daily head hash to the offline backup or a printed register.
- Three roles are enough: **field** (capture, see own recent items), **reviewer** (assigned files), **admin** (users, export, delete).
- Set one retention period, state it in the declaration, delete automatically, and let backups expire on the same clock.

### Gaps
- No official retention period for visa files was found.

## 8. Algerian law and GDPR

### Takeaway
File an ANPDP declaration and obtain the receipt before field use. Appoint a DPO, get signed consent (a legal representative's for children), and settle the transfer question with a lawyer. GDPR probably does not apply unless the business targets people in the EU.

### Cited Findings
From Law 18-07 — [JO 34/2018](https://www.joradp.dz/FTP/jo-francais/2018/F2018034.pdf):
- **Declaration:** every processing operation needs a prior declaration or authorisation (Art. 12). A receipt issues within 48 hours and processing may then start (Art. 13). The filing states recipients, planned foreign transfers, retention and security (Art. 14). ANPDP may require authorisation within 10 days (Art. 17); it decides in 2 months, extendable by 2, and silence means refusal (Art. 20). Skipping this: 2–5 years and DZD 200,000–500,000 (Art. 56).
- **Consent:** express, with exceptions including a contract with that person; disclosure to third parties also needs prior consent, subject to the same exceptions (Art. 7).
- **Children:** consent of the legal representative, or a judge's authorisation (Art. 8).
- **Sensitive data:** ethnic origin, political, religious or philosophical views, union membership, health, genetics (Art. 3). Prohibited subject to exceptions such as express consent (Art. 18).
- **Rights:** notice before collection (Art. 32); correction within 10 days (Art. 35).
- **Transfers:** ANPDP authorisation plus adequate protection in the destination (Art. 44). Derogations include express consent, or a contract with or for the person (Art. 45). Breach: 1–5 years and DZD 500,000–1,000,000 (Art. 67).
- **Criminal records:** storing data on offences or convictions electronically outside legal cases: 6 months–3 years (Art. 68).
- In application since Aug 2023, one year after ANPDP's installation (Art. 75), per [CMS](https://cms.law/en/int/expert-guides/cms-expert-guide-to-data-protection-and-cyber-security-laws/algeria2), whose page also gives a conflicting date

From Law 25-11 of 24 July 2025 — [JO 48/2025](https://www.joradp.dz/FTP/JO-FRANCAIS/2025/F2025048.pdf):
- **DPO** (Art. 41 bis): the controller designates one and gives ANPDP the contact details. No small-business exemption appears; one DPO may serve several controllers.
- **Processing register** (41 bis 2), automated log (41 bis 3), **impact study** before high-risk processing (45 bis 6).
- **Breach:** notify ANPDP within **5 days** of awareness (45 bis 8), document all breaches (45 bis 9), tell people when risk is high (45 bis 10).
- **Biometric data** means data from specific technical processing that enables unique identification (Art. 3).
- The text contains no transition period. One tracker gives entry into force as 24 July 2025 — [Digital Policy Alert](https://digitalpolicyalert.org/event/32469-law-law-no-25-11-amending-data-protection-law-no-18-07-entered-into-force)

ANPDP practice:
- Decision No. 01 of 24 Dec 2025 covers DPOs; three more followed by May 2026 — [Gide, Jul 2026](https://www.gide.com/en/news-insights/protection-of-personal-data-focus-on-algerian-regulations/)
- A July 2026 deliberation reportedly treats posting identifiable images on foreign-run social networks as a transfer abroad — [La Nation](https://lanation.net/transfert-de-donnees-a-letranger-algerie/). In Nov 2026 ANPDP praised a housing office for seeking transfer authorisation for its Facebook page — [APS](https://www.aps.dz/fr/algerie/actualite-nationale/mwwiags3-l-anpdp-salue-l-initiative-de-l-opgi-de-chlef-sollicitant-une-autorisation-prealable-pour-le-transfert-de-donnees-a-l-etranger)

GDPR — [EDPB Guidelines 3/2018](https://www.edpb.europa.eu/sites/default/files/files/file1/edpb_guidelines_3_2018_territorial_scope_after_public_consultation_en_1.pdf):
- For a business outside the EU, processing data of someone in the EU "alone is not sufficient"; it must target people there. Nationality is irrelevant. EU consulates abroad are themselves covered.

### Inferences
- **A wrinkle in the text:** the impact-study and breach articles sit in Title V bis, headed as covering crime prevention and prosecution. Their wording is general, and [CMS](https://cms.law/en/int/expert-guides/cms-expert-guide-to-data-protection-and-cyber-security-laws/algeria2) presents them as duties of all controllers. Comply as if they apply. DPO, register and log sit in the general Title V.
- Likewise, new transfer Articles 45 bis 13–14 address law-enforcement bodies ("autorité compétente"). A private firm should look to Arts. 44–45.
- Passport photos become "biometric data" only if technically processed to identify someone. Avoid face matching.
- Sending passports by WhatsApp, Gmail or a photo cloud probably counts as a foreign transfer.
- Each adult relative should sign, since the contract exception covers only the contracting person.
- Exclude police records and medical documents from version 1 until a lawyer clears them.
- GDPR triggers: an EU office, or marketing to relatives and sponsors living in France or Belgium.

**Needs a local lawyer**
1. Declaration or authorisation, given children's data and foreign recipients?
2. Is handing a file to a consulate or visa centre in Algeria a "transfer"? Who is the exporter if the client submits it?
3. Does the Art. 45 consent or contract route remove the need for ANPDP authorisation?
4. Do Arts. 45 bis 6–11 bind private firms?
5. May an outside or part-time DPO serve? What qualifications?
6. Retention period, and consent wording in Arabic and French.
7. May criminal-record extracts or medical papers be stored at all?

### Gaps
- anpdp.dz was unreachable (connection reset, then 503). Forms and the text of its decisions were not read.
- No ANPDP guidance for travel or visa agencies, and no published sanctions, were found.
