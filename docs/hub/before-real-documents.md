# Before real documents

No real passport goes into the hub until every box is ticked. Until then, use invented documents that you print, fold and photograph.

This page is a summary of our research from December 2026. **It is not legal advice.** A lawyer in Algeria must confirm it.

If the old app already holds real passports, the declaration is due now, not when the new hub starts.

## 1. The law

**Declaration to ANPDP** (Law 18-07)

- [ ] We decided and wrote down: who receives the data, what goes abroad, how long files are kept, and how they are protected. The declaration asks for all four (Art. 14).
- [ ] Declaration filed (Art. 12). Date: ____________
- [ ] Receipt received (Art. 13, within 48 hours). Number: ____________
- [ ] Ten days passed without a demand for full authorisation (Art. 17). If ANPDP demands it: the decision takes two months, perhaps two more, and **silence means refusal** (Art. 20).
- [ ] The number of days in the hub is the number in the declaration. To change it: `install.ps1 -RetentionDays NUMBER`. Backup drives keep deleted families about two months longer, so say that in the declaration too.

Without a declaration the law provides two to five years in prison and a fine of DZD 200,000 to 500,000 (Art. 56). The same penalty applies to letting unauthorised people reach the data (Art. 60). Keeping data longer than declared: DZD 200,000 to 500,000 (Art. 65).

**People**

- [ ] A data protection officer is named, and ANPDP has the contact details (Law 25-11, Art. 41 bis).
- [ ] The processing register exists (Art. 41 bis 2). The hub keeps the access log (Art. 41 bis 3).
- [ ] An impact study is written (Art. 45 bis 6). It is not certain that this binds a private firm. Do it anyway.
- [ ] A consent form in Arabic and French is ready. Each adult signs. For a child, the legal representative signs (Law 18-07, Arts. 7 and 8).
- [ ] The form says who we are, why we need the data, who receives it, and that people may have it corrected. We correct within 10 days (Arts. 32 and 35).

**Kept out**

- [ ] No criminal-record extracts. Storing them electronically is restricted: six months to three years in prison (Art. 68).
- [ ] No medical papers. Health data is prohibited, with exceptions (Art. 18).
- [ ] No face matching. It would create biometric data.

**Questions for the lawyer**

- [ ] Is a declaration enough, given children's data and foreign recipients?
- [ ] Is giving a file to a consulate or visa centre a transfer abroad (Arts. 44 and 45)? Does consent or the contract remove the need for an authorisation? The penalty for a wrong transfer is one to five years in prison and DZD 500,000 to 1,000,000 (Art. 67).
- [ ] If phones later send from outside through Tailscale: do its encrypted relays abroad count as a transfer?
- [ ] How long may we keep files? We found no official period for visa files.
- [ ] May the data protection officer be a part-time outsider?
- [ ] May we store criminal-record extracts or medical papers at all?
- [ ] Do the breach and impact-study articles (45 bis 6 to 11) bind a private firm?
- [ ] Is our consent form correct in both languages?

## 2. Protection

- [ ] BitLocker is on, with a PIN. The recovery key is on paper, away from the PC.
- [ ] The hub key and the backup password are on two papers in two locked places.
- [ ] Two backup drives work, each unplugged, one outside the office.
- [ ] Everyone has their own account and a password of at least 15 characters.
- [ ] Every phone has a screen lock, and automatic updates are on.
- [ ] Everyone has read [daily-use](daily-use.md) and knows whom to call.
- [ ] The router forwards no port to the PC.
- [ ] In the old app, the cloud AI settings are removed and every API key saved there is revoked at its provider. The app stores those keys as plain text.
- [ ] "Check the field hub" finds nothing wrong.

## 3. Tests on your own equipment

Nothing here was proven on your PC or your phones. The pass marks are proposals. Test 2 needs real documents, so do it last, when section 1 is complete.

| | Test | Pass mark | If it fails |
|---|---|---|---|
| [ ] 1 | Printed Arabic is read on the office PC while someone uses the review page | Under 4 minutes a page, and memory does not run out | People type the Arabic fields. **This is how it works today:** the installer does not include the Arabic reader |
| [ ] 2 | 50 passports and 50 of each other document, at least a third of them poor photos | No wrong value accepted automatically | People check every field |
| [ ] 3 | Each phone model: sharp photos, no copy in the gallery, 30 photos kept three days in airplane mode, then a restart | Zero photos lost | Do not use that model in the field |
| [ ] 4 | Cut the Wi-Fi during sending, close the app by force, pull the PC's power cable | No photo lost or doubled | Stop and have it repaired |
| [ ] 5 | Open the hub on iPhone and Android in the office, also with the internet cable out of the router | Opens without a warning | "Phones cannot find the hub" in [install.md](install.md) |
| [ ] 6 | The same from outside, through Tailscale | Sending finishes on mobile data | Send only on the office Wi-Fi. **Not set up yet** |
| [ ] 7 | Restart the PC. Also let it sleep and wake it | After the PIN, everything works without help | Read `C:\FieldHub\logs`, or use another PC |
| [ ] 8 | Full restore on a **different** PC with only a drive and a paper. Shut out one phone | Every photo opens (`hub.ps1 restore_check --all`). The phone is refused | **No real documents until this passes** |

After test 8, delete the data from the test PC.

Fifty correct readings do not mean that checking can stop. They only show that fewer than about 6 in 100 are wrong. A person confirms the fields, always.

## 4. The first month

- [ ] Start with one family and one phone.
- [ ] Rehearse a restore again after a month, then every three months.
- [ ] Compare the hub with the paper files once a week.

Signed: ____________________  Date: ____________
