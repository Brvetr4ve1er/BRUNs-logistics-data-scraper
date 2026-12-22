// The phone app against a real hub, in a real browser. From the hub folder:
//     node --test --test-reporter=spec tests/e2e/phone.test.js
// Needs Node with Playwright, and the hub's .venv. SHOTS=folder also saves a picture of each screen.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { after, before, test } = require("node:test");
const hub = require("./hub.js");

const FAMILY = "Zerrouki-Test";
const say = (page, name) => page.getByRole("button", { name, exact: true });
const waiting = page => page.locator(".count strong");
const until = (page, count) => page.waitForFunction(
  n => document.querySelector(".count strong")?.textContent === String(n), count, { timeout: 15_000 });

before(hub.setUp);
after(hub.tearDown);

async function shot(page, name) {
  if (!process.env.SHOTS) return;
  await page.waitForTimeout(200);
  await page.screenshot({ path: path.join(process.env.SHOTS, `${name}.png`) });
}

async function enrolled(options) {
  const page = await hub.phone(options);
  await page.goto(hub.enrolLink().link);
  await say(page, "Enregistrer ce téléphone").click();
  await page.getByText("enregistré pour amine").waitFor();
  await page.evaluate(() => navigator.serviceWorker.ready.then(() => {}));
  return page;
}

async function openForm(page, { type = "Passeport", family = FAMILY, more = 0 } = {}) {
  await say(page, "Photographier un document").click();
  await page.getByText(type, { exact: true }).click();
  await page.getByLabel("Nom de famille").fill(family);
  for (let i = 0; i < more; i++) await say(page, "Plus").click();
  await say(page, "Ouvrir l’appareil photo").click();
}

async function takePage(page) {
  await page.locator(".camera .primary:enabled").click();
  await page.locator(".check .pair button").last().click();
}

async function takeDocument(page, options) {
  await openForm(page, options);
  for (let i = 0; i <= (options?.more ?? 0); i++) await takePage(page);
  await page.getByText("Document enregistré").waitFor();
}

async function offline(page) {
  await page.context().setOffline(true);
}

/** Everything the app has in IndexedDB; bytes come back as arrays. */
const stored = page => page.evaluate(async () => {
  const db = await new Promise(resolve => { indexedDB.open("hub-phone").onsuccess = e => resolve(e.target.result); });
  const all = {};
  for (const name of db.objectStoreNames) {
    const values = await new Promise(resolve => {
      db.transaction(name).objectStore(name).getAll().onsuccess = e => resolve(e.target.result);
    });
    all[name] = values.map(value => value instanceof Uint8Array ? { bytes: Array.from(value) } : value);
  }
  db.close();
  all.keys = all.settings.filter(s => s.privateKey).map(s => ({ extractable: s.privateKey.extractable, type: s.privateKey.type }));
  delete all.settings;
  return all;
});

/** What the hub has for one capture, opened with the real key. */
const received = id => hub.inHub(`
import io
from PIL import Image
from field import sealing
from field.models import Capture
meta, jpeg = sealing.open_capture("${id}")
image = Image.open(io.BytesIO(jpeg))
result = {"meta": meta, "size": image.size, "exif": len(image.getexif()), "jfif_only": b"Exif" not in jpeg,
          "sha256": Capture.objects.get(pk="${id}").sha256}`);
const countCaptures = () => hub.inHub("from field.models import Capture\nresult = Capture.objects.count()");

test("French and Arabic say the same things, and nothing is missing", async () => {
  const folder = path.join(__dirname, "../../field/static/phone");
  const { languages: { fr, ar } } = await import(path.join(folder, "strings.js"));
  assert.deepEqual(Object.keys(ar).sort(), Object.keys(fr).sort());
  const names = text => (JSON.stringify(text).match(/\{\w+\}/g) ?? []).sort();
  for (const key of Object.keys(fr)) {
    if (typeof fr[key] === "string") assert.deepEqual(names(ar[key]), names(fr[key]), key);
  }
  for (const file of fs.readdirSync(folder).filter(f => f.endsWith(".js") && f !== "age.js")) {
    const code = fs.readFileSync(path.join(folder, file), "utf8");
    for (const [, key] of code.matchAll(/\b(?:t\(|say\(\w+, |showHome\()"([^"]+)"/g)) assert.ok(key in fr, `${file}: ${key}`);
  }
});

test("a photo taken without signal survives a reload and reaches the hub sealed", async () => {
  const page = await enrolled();
  assert.equal(page.url(), `${hub.url()}/m/`, "the code is no longer in the address bar");
  assert.deepEqual((await stored(page)).keys, [{ extractable: false, type: "private" }]);

  await offline(page);
  await hub.stop();
  await openForm(page);
  await page.locator(".camera .primary:enabled").click();
  await say(page, "Garder").dblclick(); // a double tap must not save two
  await page.getByText("Document enregistré").waitFor();
  assert.equal(await waiting(page).textContent(), "1");

  await page.reload();
  await until(page, 1);
  await page.getByText("Pas de liaison avec le bureau").waitFor();
  await shot(page, "home-offline");
  const before = await stored(page);
  assert.equal(before.outbox.length, 1);
  assert.equal(before.sealed.length, 1);
  const [photo] = before.outbox;

  await hub.start();
  await page.context().setOffline(false);
  await until(page, 0);
  const after = await stored(page);
  assert.deepEqual([after.outbox, after.sealed], [[], []]);
  const { meta, size, exif, sha256 } = received(photo.id);
  assert.equal(sha256, photo.sha256);
  assert.deepEqual({ ...meta, captured_at: undefined }, { capture_id: photo.id, document_id: photo.documentId, page: 1,
    page_count: 1, doc_type: "PASSPORT", case_note: FAMILY, captured_at: undefined });
  assert.ok(Math.abs(Date.parse(meta.captured_at) - Date.now()) < 60_000);
  assert.deepEqual([size, exif], [[1600, 1200], 0]);
  assert.deepEqual(page.errors.filter(e => !/Failed to load resource|ERR_/.test(e)), []);
  await page.context().close();
});

test("the phone holds nothing readable: no picture and no family name", async () => {
  const page = await enrolled();
  await offline(page);
  await takeDocument(page);
  const { sealed, ...rest } = await stored(page);
  const bytes = Buffer.from(sealed[0].bytes);
  assert.ok(bytes.length > 20_000 && bytes.subarray(0, 21).toString() === "age-encryption.org/v1");
  for (const trace of ["JFIF", "Exif", FAMILY, "PASSPORT", "\xff\xd8\xff"]) {
    assert.ok(!bytes.includes(Buffer.from(trace, "latin1")), trace);
  }
  assert.ok(!JSON.stringify(rest).includes(FAMILY));

  const folder = page.folder;
  let foundSealed = false; // proves that this search would find what is there
  await page.context().close(); // the browser has now written everything it will ever write
  for (const entry of fs.readdirSync(folder, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const file = path.join(entry.parentPath, entry.name);
    const content = fs.readFileSync(file);
    foundSealed ||= content.includes("age-encryption.org/v1");
    for (const trace of [Buffer.from("JFIF"), Buffer.from(FAMILY), Buffer.from(FAMILY, "utf16le")]) {
      assert.ok(!content.includes(trace), `${trace} found in ${file}`);
    }
  }
  assert.ok(foundSealed);
});

test("no answer but the right receipt removes a photo", async () => {
  const page = await enrolled();
  await offline(page);
  await takeDocument(page);
  await page.context().route("**/api/v1/captures/*", route => route.abort());
  await page.context().setOffline(false);
  await page.getByText("Pas de liaison avec le bureau").waitFor();
  await page.getByText("Voir les photos en attente").click();
  const [{ id }] = (await stored(page)).outbox;
  const json = (status, body) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const receipt = { id, sha256: "0".repeat(64), received_at: "2026-01-01T00:00:00Z" };
  const answers = [
    ["id reused", json(409, { detail: "id-reused" }), "Le bureau a déjà un autre envoi"],
    ["too large", { status: 413, contentType: "text/html", body: "Too large" }, "Trop lourde"],
    ["wrong hash", json(201, receipt), "Le reçu du bureau ne correspond pas"],
    ["receipt for another photo", json(200, { ...receipt, id: "x" }), "Le reçu du bureau ne correspond pas"],
    ["Wi-Fi sign-in page", { status: 200, contentType: "text/html", body: "<h1>Welcome</h1>" }, "La réponse ne vient pas du bureau"],
    ["redirect", { status: 302, headers: { Location: "/login/" } }, "La réponse ne vient pas du bureau"],
    ["empty", { status: 200, body: "" }, "La réponse ne vient pas du bureau"],
    ["key changed", json(409, { detail: "key-changed" }), "La clé du bureau a changé"],
    ["damaged", json(400, { detail: "The upload arrived damaged." }), "Abîmée pendant l’envoi"],
    ["too many", json(429, { detail: "Wait" }), "Le bureau est occupé"],
    ["revoked", json(401, { detail: "Unauthorized" }), "Le bureau n’accepte plus ce téléphone"],
    ["clock never right", json(401, { detail: "clock:1000" }), "L’heure de ce téléphone est fausse"],
    ["hub down", { status: 502, contentType: "text/html", body: "Bad gateway" }, "problème technique"],
    ["cut off", "abort", "Pas de liaison avec le bureau"],
  ];
  for (const [name, answer, message] of answers) {
    await page.context().unroute("**/api/v1/captures/*");
    let asked = false;
    await page.context().route("**/api/v1/captures/*", route => {
      asked = true;
      return answer === "abort" ? route.abort() : route.fulfill(answer);
    });
    await say(page, "Envoyer maintenant").click();
    while (!asked) await page.waitForTimeout(20);
    await say(page, "Envoyer maintenant").waitFor(); // hidden while sending
    await page.getByText(message).waitFor({ timeout: 5000 }).catch(() => assert.fail(`${name}: no explanation`));
    const { outbox, sealed } = await stored(page);
    assert.deepEqual([outbox.length, sealed.length, await waiting(page).textContent()], [1, 1, "1"], name);
    assert.equal(await say(page, "Photographier un document").isVisible(), name !== "key changed");
    if (["id reused", "revoked"].includes(name)) await shot(page, `home-${name.replace(" ", "-")}`);
  }
  await page.context().unroute("**/api/v1/captures/*");
  assert.equal(hub.inHub(`from field.models import Capture\nresult = Capture.objects.filter(pk="${id}").exists()`), false);
  await until(page, 0); // by itself: the last failure is tried again after some seconds
  assert.equal(received(id).meta.case_note, FAMILY);
  await page.context().close();
});

test("a wrong clock is corrected with the hub's own", async () => {
  const page = await enrolled({ script: () => { const real = Date.now; Date.now = () => real() - 3 * 3600_000; } });
  await takeDocument(page);
  await until(page, 0);
  const [{ id }] = (await stored(page)).sent;
  assert.ok(Math.abs(Date.parse(received(id).meta.captured_at) - Date.now()) < 60_000);
  await page.context().close();
});

test("a revoked phone keeps its photos and sends them after registering again", async () => {
  const page = await enrolled();
  await offline(page);
  await takeDocument(page);
  hub.inHub(`from field.models import Device
from django.utils import timezone
result = Device.objects.filter(revoked_at=None).update(revoked_at=timezone.now())`);
  await page.context().setOffline(false);
  await page.getByText("Le bureau n’accepte plus ce téléphone").waitFor();
  await page.reload();
  await page.getByText("Le bureau n’accepte plus ce téléphone").waitFor();
  await until(page, 1);

  await page.locator(".notice").getByRole("button", { name: "Enregistrer ce téléphone" }).click();
  await page.getByLabel("Code du bureau").fill(hub.enrolLink().code.toLowerCase().replace("-", " "));
  await say(page, "Enregistrer ce téléphone").click();
  await until(page, 0);
  assert.equal((await stored(page)).sent.length, 1);
  await page.context().close();
});

test("a hub with another key is refused", async () => {
  const page = await hub.phone();
  await page.goto(hub.enrolLink().link.replace(/key=.*/, "key=0123456789abcdef"));
  await say(page, "Enregistrer ce téléphone").click();
  await page.getByText("Refusé : la clé reçue").waitFor();
  assert.deepEqual((await stored(page)).keys.length, 1, "only the unused new key, no registration");
  await page.reload();
  await page.getByLabel("Code du bureau").waitFor();
  await say(page, "Enregistrer ce téléphone").click();
  await page.getByText("Tapez le code").waitFor();
  await page.context().close();
});

test("when the browser crashes between two pages, the document can be continued", async () => {
  let page = await enrolled();
  await offline(page);
  await openForm(page, { type: "Livret de famille", more: 1 });
  await takePage(page);
  await page.getByText("Page 1 enregistrée").waitFor();
  await shot(page, "camera-page-2");
  const crashed = new Promise(resolve => page.context().once("close", resolve));
  const browser = execFileSync("ps", ["-eo", "pid,args"], { encoding: "utf8" }).split("\n")
    .find(line => line.includes(page.folder) && !line.includes("--type="));
  process.kill(parseInt(browser), "SIGKILL");
  await crashed;
  page = await hub.phone({ folder: page.folder, offline: true });
  await page.goto(`${hub.url()}/m/`);
  await page.getByText("Document incomplet").waitFor();
  await shot(page, "home-incomplete");
  await say(page, "Continuer").click();
  await shot(page, "form-continue");
  await page.getByLabel("Nom de famille").fill(FAMILY);
  await say(page, "Ouvrir l’appareil photo").click();
  await takePage(page);
  await page.getByText("Document enregistré").waitFor();
  const { outbox, drafts } = await stored(page);
  assert.deepEqual(drafts, []);
  await page.context().setOffline(false);
  await until(page, 0);
  const pages = outbox.map(photo => received(photo.id).meta);
  assert.deepEqual(pages.map(m => m.page).sort(), [1, 2]);
  assert.ok(pages.every(m => m.page_count === 2 && m.document_id === pages[0].document_id && m.case_note === FAMILY));
  await page.context().close();
});

test("two open tabs send each photo once", async () => {
  const page = await enrolled();
  await offline(page);
  for (let i = 0; i < 3; i++) await takeDocument(page);
  const second = await page.context().newPage();
  await second.goto(`${hub.url()}/m/`);
  await until(second, 3);
  const before = countCaptures();
  const uploads = [];
  page.context().on("request", request => request.method() === "PUT" && uploads.push(request.url()));
  await page.context().setOffline(false);
  await Promise.all([until(page, 0), until(second, 0)]);
  assert.equal(new Set(uploads).size, 3);
  assert.equal(uploads.length, 3);
  assert.equal(countCaptures(), before + 3);
  await page.context().close();
});

test("a new version waits for a yes and never interrupts", async () => {
  const page = await enrolled();
  const old = await page.evaluate(() => document.documentElement.dataset.version);
  await openForm(page);
  fs.appendFileSync(path.join(hub.hubFolder, "field/static/phone/app.css"), "\n/* new version */\n");
  await page.evaluate(async () => {
    const registration = await navigator.serviceWorker.getRegistration("/m/");
    await registration.update();
    while (!registration.waiting) await new Promise(resolve => setTimeout(resolve, 50));
  });
  await takePage(page); // still works, on the old version
  await page.getByText("Document enregistré").waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.version), old);
  await say(page, "Mettre à jour").click();
  await page.waitForFunction(version => document.documentElement.dataset.version !== version, old);
  await until(page, 0);
  assert.equal(await page.evaluate(async () => (await caches.keys()).length), 1);
  await page.context().close();
});

test("installing comes first on an iPhone, after registering on Android", async () => {
  const iPhone = await hub.phone({ installed: false,
    userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.2 Mobile/15E148 Safari/604.1" });
  const { code, link } = hub.enrolLink();
  await iPhone.goto(link);
  await iPhone.getByText("Touchez « Sur l’écran d’accueil »").waitFor();
  assert.equal(await iPhone.locator("bdi.code").textContent(), code, "the code is not spent yet and is shown for typing");
  await shot(iPhone, "install-iphone");
  await say(iPhone, "Continuer sans installer").click();
  await say(iPhone, "Enregistrer ce téléphone").click();
  await iPhone.getByText("Sans installation, envoyez").waitFor();
  await iPhone.context().close();

  const android = await hub.phone({ installed: false });
  await android.goto(hub.enrolLink().link);
  await say(android, "Enregistrer ce téléphone").click();
  await android.getByText("Installez d’abord l’application").waitFor();
  await android.evaluate(() => { // what Chrome sends once it is willing to install; it never does so when automated
    const event = Object.assign(new Event("beforeinstallprompt"), { prompt: async () => {}, userChoice: Promise.resolve({ outcome: "accepted" }) });
    dispatchEvent(event);
  });
  await shot(android, "install-android");
  await say(android, "Installer").click();
  await android.getByText("C’est installé").waitFor();
  await android.reload();
  await android.getByText("Installez d’abord l’application").waitFor();
  await say(android, "Continuer sans installer").click();
  await android.reload(); // allowed for this session only, and with a warning on the home screen
  await android.getByText("Sans installation, envoyez").waitFor();
  await android.context().close();
});

for (const [name, style, warning] of [
  ["blurred", "filter: blur(6px)", "La photo semble floue"],
  ["dark", "filter: brightness(0.25)", "La photo semble trop sombre"],
  ["glare", "background: radial-gradient(circle at 60% 40%, #fff 220px, #cfcabb 260px)", "Il y a un reflet"],
]) {
  test(`a ${name} photo gets a warning`, async () => {
    const page = await enrolled({ name, style });
    await openForm(page);
    await page.locator(".camera .primary:enabled").click();
    await page.getByText(warning).waitFor();
    await shot(page, `check-${name}`);
    await say(page, "Reprendre").click();
    await page.locator(".camera .primary:enabled").click();
    await say(page, "Garder quand même").click();
    await page.getByText("Document enregistré").waitFor();
    await page.context().close();
  });
}

test("without a camera the phone's own camera app is offered, and its file is stripped", async () => {
  const page = await enrolled({ script: () => {
    navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException("", "NotAllowedError"));
  } });
  const file = path.join(page.folder, "gallery.jpg");
  hub.inHub(`
from PIL import Image
image = Image.effect_noise((4000, 3000), 60).convert("RGB")
exif = Image.Exif(); exif[0x010F] = "SecretMaker"; exif[0x0112] = 6
image.save(${JSON.stringify(file)}, exif=exif)
result = None`);
  await openForm(page);
  await page.getByText("L’appareil photo est bloqué").waitFor();
  await shot(page, "camera-blocked");
  await page.locator("input[type=file]").setInputFiles(file);
  await page.locator(".check .pair button").last().click();
  await until(page, 0);
  const [{ id }] = (await stored(page)).sent;
  const photo = received(id);
  assert.deepEqual([photo.size, photo.exif, photo.jfif_only], [[2250, 3000], 0, true], "turned upright, 3000 px, no details");
  await page.context().close();
});

test("the sent list shows what to photograph again", async () => {
  const page = await enrolled();
  await takeDocument(page);
  await takeDocument(page, { type: "Acte de naissance", family: "Benali" });
  await until(page, 0);
  const photo = (await stored(page)).sent.find(p => p.docType === "BIRTH_CERTIFICATE");
  hub.inHub(`from field import intake
from field.models import Capture, Document
for capture in Capture.objects.filter(document=None, error=""):
    intake.open_capture({"capture": str(capture.pk)})
result = Document.objects.filter(pk="${photo.documentId}").update(status="rejected", note="Le bas de la page est coupé.")`);
  await page.reload();
  await page.getByText("1 document à reprendre").waitFor();
  await shot(page, "home-retake");
  await say(page, "Voir").click();
  await page.getByText("Le bas de la page est coupé.").waitFor();
  await page.getByText("En vérification au bureau").waitFor();
  await shot(page, "sent");
  assert.ok(!JSON.stringify(await stored(page)).includes("coupé"), "remarks are not stored");
  await say(page, "Reprendre").click();
  assert.ok(await page.getByLabel("Acte de naissance").isChecked());
  await page.getByLabel("Nom de famille").fill("Benali");
  await say(page, "Ouvrir l’appareil photo").click();
  await takePage(page);
  await until(page, 0);
  assert.equal(await page.getByText("à reprendre").count(), 0);
  await page.context().close();
});

test("the phone's back button stays inside the app and never drops a photo silently", async () => {
  const page = await enrolled();
  await openForm(page);
  await page.goBack();
  await say(page, "Photographier un document").waitFor();
  await openForm(page);
  await page.locator(".camera .primary:enabled").click();
  await page.locator(".check").waitFor();
  await page.goBack();
  await page.locator(".camera .primary:enabled").waitFor();
  await page.context().close();
});

test("everything works in Arabic, right to left, without sideways scrolling", async () => {
  const page = await hub.phone();
  const fits = async name => {
    await shot(page, name);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name} is too wide`);
  };
  await page.goto(hub.enrolLink().link);
  await page.getByLabel("Code du bureau").waitFor();
  await fits("enrol");
  await say(page, "العربية").click();
  assert.deepEqual(await page.evaluate(() => [document.documentElement.dir, document.documentElement.lang]), ["rtl", "ar"]);
  await fits("enrol-ar");
  await say(page, "تسجيل هذا الهاتف").click();
  await page.getByText("تم تسجيل هذا الهاتف باسم amine").waitFor();
  await fits("home-ar");
  await say(page, "Français").click();
  await page.getByText("Ce téléphone est enregistré pour amine").waitFor();
  await fits("home");
  await say(page, "Photographier un document").click();
  await page.getByText("Carte d’identité").click();
  assert.equal(await page.locator("output").textContent(), "2", "a card has two sides");
  await page.getByLabel("Nom de famille").fill("Benali");
  await fits("form");
  await say(page, "العربية").click();
  assert.equal(await page.getByLabel("لقب العائلة").inputValue(), "Benali", "the language changes, the input stays");
  await fits("form-ar");
  await say(page, "فتح الكاميرا").click();
  await page.locator(".camera .primary:enabled").waitFor();
  await fits("camera-ar");
  await page.locator(".camera .primary").click();
  await page.locator(".check").waitFor();
  await fits("check-ar");
  await say(page, "Français").click();
  await fits("check");
  await say(page, "Agrandir").click();
  await fits("check-zoomed");
  await say(page, "Garder").click();
  await takePage(page);
  await until(page, 0);
  await say(page, "Ce téléphone").click();
  await fits("phone");
  await say(page, "العربية").click();
  await fits("phone-ar");
  await say(page, "رجوع").click();
  await say(page, "الصور المرسلة").click();
  await page.getByText("استلمها المكتب").waitFor();
  await fits("sent-ar");
  await page.context().close();
});
