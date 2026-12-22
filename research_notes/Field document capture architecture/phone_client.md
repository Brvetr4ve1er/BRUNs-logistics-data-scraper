# Phone client for offline document capture (as of 22 December 2026)

Labels used: **[tested]** = I ran it or read the published package code on 22 Dec 2026. **[snippet]** = seen only in a search extract, because the page blocked fetching. **[unverified]** = no reliable source found.

## Which client should be built?

### Takeaway
Build **(a) an installable PWA first**, served over trusted HTTPS from the office PC, with every photo encrypted on capture to the office PC's public key. Keep the front end as plain static files so **(d) a Capacitor wrapper for Android** can be added later without a rewrite. Choose native from day one only if NFC chip reading or hardware-backed keys are firm requirements.

### Cited Findings

| | (a) PWA | (d) Capacitor | (b) Expo/RN or Flutter | (c) Kotlin |
|---|---|---|---|---|
| Latest version | n/a | Capacitor 9.2.0, 11 Dec 2026, MIT ([npm](https://registry.npmjs.org/@capacitor%2Fcore)) | Expo 58.1.4, 16 Dec 2026, MIT ([npm](https://registry.npmjs.org/expo)); Flutter 3.50.4, 21 Dec 2026 ([release index](https://storage.googleapis.com/flutter_infra_release/releases/releases_linux.json)) | CameraX 1.7.0 stable ([Google Maven](https://dl.google.com/android/maven2/androidx/camera/camera-core/maven-metadata.xml)) |
| iPhone | Yes | Yes, needs Xcode 27 ([docs](https://capacitorjs.com/docs/updating/9-0)) | Yes, needs Xcode ([docs](https://docs.expo.dev/guides/local-app-development.md)) | No |
| Store or developer account | None | Google + Apple | Google + Apple | Google |
| Offline storage | Good if installed; whole-origin loss possible | Use native files/SQLite, not web storage | Native files | Native files |
| Key protection | Software-only, browser-dependent | Keystore/Keychain | Keystore/Keychain | Keystore |
| Native document scanner | No | Yes | Yes | Yes |
| MRZ check on phone | Yes | Yes | Yes | Yes |
| NFC chip | No | Custom plugin | Yes | Yes |
| New skills for a Python web developer | Some JavaScript | + native toolchains | New UI stack + toolchains | New language, second app for iPhone |

(Unlinked rows are sourced below; the skills row is judgement.)

### Inferences
- The PWA wins on build effort, updates and distribution. Its costs are weaker key protection, no native scanner, and dependence on a trusted HTTPS certificate.
- Old objections have eased: iOS now supports still capture (`takePhoto`), installed apps escape the 7-day wipe, and maintained in-browser MRZ readers exist.
- **Switch to (d) if a pilot shows any of:** lost unsynced photos; poor edge/glare quality that the office PC cannot correct; a policy demand for biometric-gated hardware keys.
- **Runner-up if going native from the start: Expo**, not Flutter or Kotlin. It covers both phone types and can take updates from a self-hosted server ([docs](https://docs.expo.dev/distribution/custom-updates-server/)).

### Gaps
- No head-to-head effort benchmark was found. The effort ranking is judgement.

## How reliable is a PWA in 2026?

### Takeaway
Reliable enough for short-term holding if the app is installed to the home screen and photos sync within days. Never treat the phone as the only long-term copy. HTTPS with a trusted certificate is mandatory even on the office LAN.

### Cited Findings

**Storage**
- Safari deletes all script-writable storage, including IndexedDB and service workers, after 7 days without interaction. Home-screen web apps are exempt — [WebKit](https://webkit.org/tracking-prevention/)
- Storage is "best-effort" by default. Under disk pressure the least-recently-used origin is deleted whole, never partly. Origins granted `navigator.storage.persist()` are skipped — [MDN](https://developer.mozilla.org/en-US/docs/Web/API/Storage_API/Storage_quotas_and_eviction_criteria)
- Safari and Chrome grant or refuse `persist()` silently. WebKit's heuristics include being opened as a Home Screen web app — [WebKit](https://webkit.org/blog/14403/updates-to-storage-policy/)
- Quota is up to about 60% of disk per origin in both browsers, OPFS included. An embedded iOS web view gets about 15% — [MDN](https://developer.mozilla.org/en-US/docs/Web/API/Storage_API/Storage_quotas_and_eviction_criteria)
- iOS storage has had serious bugs. In iOS 26, an installed PWA's IndexedDB writes could hang after a web-push subscription; fixed in WebKit in June 2026 — [WebKit 315804](https://bugs.webkit.org/show_bug.cgi?id=315804).

**Background sync**
- Supported in Chrome for Android and Samsung Internet; not supported on iOS through 27.3 — [caniuse](https://caniuse.com/background-sync)

**Camera**
- `ImageCapture.takePhoto()` works in iOS Safari from 18.4 and in current Chrome for Android — [caniuse](https://caniuse.com/mdn-api_imagecapture_takephoto)
- The old 1280×720 cap on iOS video streams (reported on iOS 11) was no longer seen by iOS 13.4 — [WebKit 179994](https://bugs.webkit.org/show_bug.cgi?id=179994)

**Secure context**
- Service workers register only in secure contexts. `http://192.168.x.x` is not one; `https://` is, if the certificate is trusted — [MDN](https://developer.mozilla.org/en-US/docs/Web/Security/Secure_Contexts)
- WebAuthn/passkeys cannot use an IP address as the identifier — [web.dev](https://web.dev/articles/webauthn-rp-id)
- A private certificate authority on iPhone needs a manual "enable full trust" step — [Apple](https://support.apple.com/en-ca/102390)
- Android *apps* targeting Android 7+ ignore user-added authorities unless configured, but can ship their own authority or pin a certificate inside the app — [Android](https://developer.android.com/training/articles/security-config)

**Chrome Local Network Access**
- The permission prompt launched in Chrome 142 — [Chrome](https://developer.chrome.com/blog/local-network-access). It was split into `local-network` and `loopback-network` in Chrome 145, desktop and Android — [blink-dev](https://groups.google.com/a/chromium.org/g/blink-dev/c/Zl3P6NHhMBw)
- Checks apply only when a request moves to a *more private* address space (public → local → loopback) — [Chrome guidance](https://developer.chrome.com/docs/modern-web-guidance/guides/security/local-network-access.md.txt)
- Chrome plans to extend protection to local-to-local requests later — [Chrome](https://developer.chrome.com/blog/local-network-access)

### Inferences
- An app loaded *from* the office PC and calling *back to the same* PC is local-to-local, so it should not prompt today. A page hosted on a public site that calls the office PC would. Serve the app and the API from one origin.
- Missing Background Sync matters little here: the server is reachable mainly from the office LAN, so sync can run when staff open the app there. Show a clear "N photos not yet synced" counter.
- A real domain name with a publicly trusted certificate, resolving to the LAN address, avoids touching each phone and keeps passkeys possible. A private authority costs manual setup per phone. (Server researcher's scope.)
- Use in-app capture (`getUserMedia` + `takePhoto`), not `<input capture>`. The latter hands off to the phone's camera app, which may keep a gallery copy that a cloud photo backup then uploads. [unverified; test on real phones]
- After each capture: write, read back, verify a hash, then confirm. Delete only after the server confirms the same hash.

### Gaps
- No source states outright that same-origin local-to-local requests are exempt from Local Network Access. Nor is it documented how a page started from the service-worker cache is classified. Test both.
- Actual `takePhoto()` resolution per iPhone model is unverified.

## What does on-phone encryption really protect?

### Takeaway
Browser keys resist casual export but are not guaranteed hardware protection. Native keys are clearly stronger. For either client, encrypting each photo to the office PC's *public* key removes most of the gap, because the phone then holds nothing that can decrypt.

### Cited Findings

**Browser**
- "Non-extractable" means the bytes cannot be exported, not that the key cannot be used. Malicious script in the page can still use it — [InfoQ](https://infoq.com/articles/dpop-key-storage-unsolved-problem)
- Browsers may store such keys in plaintext on disk. A Google engineer called this a valid implementation and said platform differences leave "zero effective guarantees to a Web developer" — [W3C list, 2015](https://lists.w3.org/Archives/Public/public-web-security/2015Feb/0063.html) (old; no newer vendor statement found)
- WebAuthn PRF derives an encryption key from a passkey. It works with platform passkeys on iOS 18+ (18.4+ advised, after data-loss bugs) and Android Chrome — [Corbado](https://www.corbado.com/blog/passkeys-prf-webauthn.md) (vendor blog)
- A lost passkey means lost data, and some providers silently return no PRF value — [Corbado](https://www.corbado.com/blog/passkeys-prf-webauthn.md)

**Native**
- Android Keystore keys never enter the app process and can be bound to secure hardware. If Android itself is compromised, an attacker may *use* the keys but cannot extract them. Keys can require recent biometric/PIN unlock — [Android](https://developer.android.com/privacy-and-security/keystore)
- Expo SecureStore (58.0.4) uses Android Keystore and iOS Keychain. It suits small values: some iOS versions rejected more than about 2 KB. Biometric-gated values become unreadable when fingerprints change — [Expo](https://docs.expo.dev/versions/latest/sdk/securestore/)
- Inside Capacitor, web storage must be treated as transient; use native storage — [Capacitor](https://capacitorjs.com/docs/guides/storage)

### Inferences
- **Recommended pattern:** a random AES-256-GCM key per photo, wrapped to the office PC's public key, with the plaintext key and image discarded after saving. A stolen phone then yields unreadable files. Trade-off: staff cannot reopen a photo after saving, so quality and MRZ checks must run *before* saving.
- This does not protect against a compromised phone at capture time, or against malicious script served by the office PC. Use a strict content security policy and no third-party scripts.
- Passkeys/PRF are best as an app lock and login, not as the only key to unsynced photos.
- A mandatory phone screen lock is the baseline in every option.

### Gaps
- No current Apple or Google statement was found on how browsers protect stored keys on disk.

## How good can on-phone capture guidance be?

### Takeaway
Native scanners give the best capture with little code. A browser can do live blur, glare and framing checks, and the office PC can handle final cropping and straightening.

### Cited Findings
- **Google ML Kit Document Scanner 16.0.0** needs Google Play services, which downloads the models, logic and screens before first use. Needs Android API 21+ and at least 1.7 GB RAM. Outputs JPEG/PDF and adds about 300 KB — [Google](https://developers.google.com/ml-kit/vision/doc-scanner/android)
- That download can be checked and triggered in advance through a Capacitor plugin (9.0.0, 14 Dec 2026, Apache-2.0; Android-only) — [npm](https://www.npmjs.com/package/@capacitor-mlkit/document-scanner)
- ML Kit states input is processed fully on-device and not sent to Google, but it sends usage metrics and may contact Google for updates — [ML Kit terms](https://developers.google.com/ml-kit/terms)
- Cross-platform wrappers using Apple VisionKit on iPhone and ML Kit on Android:
  - `react-native-document-scanner-plugin` 2.0.4, 2 Jan 2026, MIT [tested: code] — [npm](https://www.npmjs.com/package/react-native-document-scanner-plugin)
  - `@capgo/capacitor-document-scanner` 9.0.1, 6 Dec 2026, MPL-2.0; no web support — [npm](https://www.npmjs.com/package/@capgo/capacitor-document-scanner)
- **Browser:** `jscanify` 1.4.3 (20 Jul 2026, MIT) offers paper detection and glare suppression on OpenCV.js, and works best on a plain, contrasting background — [npm](https://www.npmjs.com/package/jscanify). OpenCV.js 4.7.0 is about 9 MB [tested] — [file](https://docs.opencv.org/4.7.0/opencv.js)
- ML Kit text recognition covers Latin, Chinese, Devanagari, Japanese and Korean, **not Arabic** — [Google](https://developers.google.com/ml-kit/vision/text-recognition/v2/android)

### Inferences
- After one online setup, the ML Kit scanner should work offline, but Google does not say so. Run each phone once on office Wi-Fi, then test in airplane mode.
- Because ML Kit has no Arabic, birth certificates and family booklets must be read on the office PC whichever client is chosen. Phone-side reading should be limited to the MRZ.
- For the PWA, begin with a framing overlay plus simple sharpness and over-exposure checks on the captured image. Add OpenCV.js only if needed. Always upload the original image, not only a processed one.

### Gaps
- No independent accuracy comparison of jscanify, ML Kit and VisionKit was found.
- Apple's VisionKit page did not load, so its offline behaviour is unconfirmed here.

## Can the phone check the MRZ at capture?

### Takeaway
Yes, offline, in every option. Check digits catch most misread document numbers and dates, so staff can re-shoot at once. They do **not** cover names.

### Cited Findings
- Check digits use repeating weights 7-3-1, modulo 10. TD1 is 3×30 characters, TD2 is 2×36, TD3 (passport) is 2×44. Number, birth date, expiry and a composite are protected; names are not — [Wikipedia](https://en.wikipedia.org/wiki/Machine-readable_passport) (ICAO's own Doc 9303 pages blocked access)

| Library | Platform | Version / licence | Verdict |
|---|---|---|---|
| [`web-mrz-reader`](https://www.npmjs.com/package/web-mrz-reader) | Browser | 2.0.6, 11 Dec 2026, ISC | Best web start. Includes a 1.3 MB MRZ-trained model; client-side; TD1/2/3 with check digits. First published Feb 2026, needs Tesseract.js 5 |
| [`mrz`](https://www.npmjs.com/package/mrz) | Any JavaScript | 5.0.2, 11 Mar 2026, MIT | Parser only. TD1/2/3 and French ID [tested] |
| [`rn-mrz-scanner`](https://www.npmjs.com/package/rn-mrz-scanner) | Expo | 2.0.3, 5 Mar 2026, MIT | Uses Apple Vision / ML Kit. **Android and iOS code matches patterns only; no check-digit arithmetic** [tested]. Pair with `mrz` |
| [`flutter_mrz_scanner`](https://pub.dev/packages/flutter_mrz_scanner) | Flutter | 2.3.0, 10 Oct 2026, MIT | Tesseract-based; its parser `mrz_parser` dates from Aug 2024 |
| [ML Kit text recognition](https://developers.google.com/ml-kit/vision/text-recognition/v2/android) | Android | bundled 16.0.1 | Bundled model is available immediately (about 4 MB); parse separately |

- **[tested]** Using ICAO-style sample lines, `mrz` 5.0.2 parsed all three formats. It flagged a single misread birth-date digit through both the field and composite checks, corrected letter O to zero in a date with `autocorrect`, and accepted Algeria's code DZA.

### Inferences
- Suggested flow: capture → read MRZ → if any check fails, ask for a re-shoot, with a "keep anyway" option for damaged documents. Show the name for the staff member to confirm by eye.
- The office PC must repeat the check.
- A pass is not proof of a perfect read. Under the check-digit arithmetic 1 and L, 6 and G, and 8 and S count the same, so those swaps in a passport number pass every check; 1/I, 8/B and 0/O swaps are caught **[tested]**.

### Gaps
- No published accuracy figures were found for these libraries on low-cost phones or Algerian documents. Pilot with real samples kept on your own machines.
- Whether every Algerian ID card in circulation carries an MRZ was not confirmed.

## Is NFC chip reading worth it?

### Takeaway
Feasible in native apps, impossible in a PWA, and not worth it for version one.

### Cited Findings
- Web NFC handles only simple NDEF messages; low-level operations are not supported — [MDN](https://developer.mozilla.org/en-US/docs/Web/API/Web_NFC_API)
- An ICAO symposium presentation describes Algeria's passport as a contactless chip using BAC — [ICAO 2016](https://www.icao.int/Meetings/TRIP-Symposium-2016/Documents/Chaya.pdf) [snippet]. The ID card has a contactless ICAO-compliant chip — [Thales](https://www.thalesgroup.com/en/node/2730319) [snippet]
- Android/Java: JMRTD 0.8.11, Dec 2026, LGPL-3.0-or-later — [Maven](https://repo1.maven.org/maven2/org/jmrtd/jmrtd/0.8.11/jmrtd-0.8.11.pom)
- React Native: `react-native-nfc-passport-reader` 0.2.5, 28 Nov 2025, MIT. Code tries PACE then BAC on Android, but pins the older JMRTD 0.7.18 [tested: code] — [npm](https://www.npmjs.com/package/react-native-nfc-passport-reader)

### Inferences
- The access key comes from the MRZ, so MRZ reading is needed first anyway. The chip would add machine-exact data and an authenticity check, but only for passports and newer ID cards, not birth certificates or family booklets.
- Reconsider if forged passports or data-entry errors become a measured problem.

### Gaps
- PACE support on newer Algerian documents, and Algeria's membership of the ICAO key directory (needed for easy authenticity checks), could not be confirmed.

## How is the app distributed without public stores?

### Takeaway
A PWA avoids every store and developer-verification rule. A sideloaded Android app still works in Algeria today, but plan to register it before Google's 2027 global rollout. iPhone distribution is the most awkward.

### Cited Findings

**Android**
- Since 30 Sep 2026, checks apply in Brazil, Indonesia, Singapore and Thailand, and only for named participating stores. Directly sideloaded apps are **not yet** affected. Global expansion is planned for "2027 and beyond" — [Google](https://developer.android.com/developer-verification), [FAQ](https://developer.android.com/developer-verification/guides/faq.md.txt)
- It covers certified devices on Android 8+, delivered through Play services — [FAQ](https://developer.android.com/developer-verification/guides/faq.md.txt)
- Options once it applies — [FAQ](https://developer.android.com/developer-verification/guides/faq.md.txt):
  - Full account: US$25; organisations need a D-U-N-S number (up to 28 days).
  - "Advanced flow" on each phone: one-time setup with a 24-hour wait; then unverified apps install with a warning.
  - USB install (ADB), or a managed company store: exempt.
- Free limited accounts allow up to 50 devices but are described for uses with "no commercial intent" — [Google](https://developer.android.com/developer-verification/guides/limited-distribution.md.txt). (A June 2026 [blog post](https://android-developers.googleblog.com/2026/06/android-developer-verification.html) said 20; the current guide and FAQ say 50.)
- Apps targeting Android 17 (API 37) must request `ACCESS_LOCAL_NETWORK` to reach a LAN server — [Android](https://developer.android.com/privacy-and-security/local-network-permission). Capacitor 9 targets API 37 — [Capacitor](https://capacitorjs.com/docs/updating/9-0)

**iPhone** (US$99/year — [Apple](https://developer.apple.com/programs/whats-included/))
- TestFlight: builds expire after 90 days; 100 internal and 10,000 external testers — [Apple](https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview)
- Ad Hoc: 100 iPhones per membership year; removing one does not free its slot until renewal — [Apple](https://developer.apple.com/help/account/devices/devices-overview)
- Unlisted App Store app: link-only, needs App Review, available in all App Store regions — [Apple](https://developer.apple.com/support/unlisted-app-distribution/)
- Custom Apps: Algeria's Apple Business entry lists device management and zero-touch deployment, but **not** "Get Apps" — [Apple](https://support.apple.com/en-ca/guide/business/feature-availability-axmef1c47twq/web)

### Inferences
- For a business, the US$25 full account is the safe Android route; the limited account does not match commercial use.
- For a few iPhones, Ad Hoc is the simplest native route, but the PWA is easier still. One codebase could serve a wrapped app on Android and the PWA on iPhones.

### Gaps
- No Algeria-specific 2027 date has been published.
- Whether Custom Apps work in Algeria is unconfirmed; the "Get Apps" label is not defined on Apple's page.
- Chrome itself may need Android's local-network permission once it targets Android 17. This would affect the PWA with a one-time prompt. [unverified]
