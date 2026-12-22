// Starts a real hub on a temporary copy, and Chromium as a phone with a fake camera.
const { execFileSync, spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

const SOURCE = path.resolve(__dirname, "../..");
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "hub-e2e-"));
const hubFolder = path.join(temporary, "hub"); // a copy, so that a test can publish a new version of the app
const python = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const env = { ...process.env, HUB_DEV: "1", HUB_DATA: path.join(temporary, "data"), PYTHONDONTWRITEBYTECODE: "1" };
const phones = []; // and office browsers: everything to close at the end
let port;
let server;

async function start() {
  const probe = net.createServer().listen(port ?? 0, "127.0.0.1");
  await new Promise(resolve => probe.once("listening", resolve));
  port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  server = spawn(path.join(SOURCE, python), ["-m", "waitress", `--listen=127.0.0.1:${port}`, "--threads=8",
    "hubsite.wsgi:application"], { cwd: hubFolder, env, stdio: ["ignore", "ignore", fs.openSync(path.join(temporary, "server.log"), "a")] });
  for (let i = 0; i < 100; i++) {
    if (await fetch(`${url()}/m/`).then(r => r.ok, () => false)) return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error(`The hub did not start. See ${temporary}/server.log`);
}

async function stop() {
  if (!server) return;
  const ended = new Promise(resolve => server.once("exit", resolve));
  process.kill(server.pid);
  await ended;
  server = undefined;
}

const url = () => `http://localhost:${port}`;

/** Runs Python inside the hub and returns the JSON that `result` holds at the end. */
function inHub(code) {
  const out = execFileSync(path.join(SOURCE, python), ["manage.py", "shell", "--no-imports", "-c",
    `import json\n${code}\nprint("\\n" + json.dumps(result, default=str))`], { cwd: hubFolder, env, encoding: "utf8" });
  return JSON.parse(out.trim().split("\n").at(-1));
}

async function setUp() {
  const skip = [".venv", "node_modules", "__pycache__", "data", ".pytest_cache", "tests"];
  fs.cpSync(SOURCE, hubFolder, { recursive: true, filter: from => !skip.includes(path.basename(from)) });
  fs.symlinkSync(path.join(SOURCE, "..", "core"), path.join(temporary, "core"), "junction");
  execFileSync(path.join(SOURCE, python), ["manage.py", "migrate", "-v", "0"], { cwd: hubFolder, env });
  inHub(`
from field import sealing
from field.models import User
sealing.create_key()
User.objects.create_user("amine", role="field")
result = None`);
  await start();
}

async function tearDown() {
  for (const context of phones) await context.close(); // left open by a test that failed
  await stop();
  fs.rmSync(temporary, { recursive: true, force: true, maxRetries: 5 });
}

/** What the office shows as a QR code. */
const enrolLink = () => {
  const { code, key } = inHub(`
from field import devices, sealing
from field.models import User
result = {"code": devices.create_code(User.objects.get(username="amine")), "key": sealing.key_id()}`);
  return { code, key, link: `${url()}/m/#enrol=${code}&key=${key}` };
};

/** One frame of a made-up document, which the fake camera then "sees". */
async function cameraFile(name, style) {
  const file = path.join(temporary, `${name}.mjpeg`);
  if (fs.existsSync(file)) return file;
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 1200 } });
  await page.setContent(`<style>
    body { margin: 0; background: #6b5a48; font: 30px sans-serif; height: 1200px; display: grid; place-items: center }
    div { width: 1300px; height: 900px; padding: 40px; box-sizing: border-box; background: #e9e4d6; ${style} }
    pre { font: 44px monospace; margin-top: 130px }</style>
    <div><h1>SPECIMEN - PASSEPORT</h1><p>Nom / Surname: SPECIMEN</p><p>Prénoms / Given names: AMINA</p>
    <p>Date de naissance: 01.01.1990</p><p>Lieu: ALGER</p>
    <pre>P&lt;DZASPECIMEN&lt;&lt;AMINA&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;
0000000000DZA9001010F3001010&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;00</pre></div>`);
  const frame = await page.screenshot({ type: "jpeg", quality: 92 });
  await browser.close();
  fs.writeFileSync(file, Buffer.concat([frame, frame]));
  return file;
}

/** Puts one of the made-up documents in front of the fake camera: phone({ name }) then sees it. */
function specimen(name, code) {
  const frame = execFileSync(path.join(SOURCE, python), ["-c",
    `import sys\nfrom tests.fixtures.extract import specimens as s\nsys.stdout.buffer.write(${code})`],
  { cwd: SOURCE, maxBuffer: 2 ** 26 });
  fs.writeFileSync(path.join(temporary, `${name}.mjpeg`), Buffer.concat([frame, frame]));
}

/** Opens and reads everything that has arrived, with the real models, then stops. */
const work = () => execFileSync(path.join(SOURCE, python), ["manage.py", "worker", "--once"], { cwd: hubFolder, env });

/** The office PC's browser, not signed in. */
async function office() {
  const browser = await chromium.launch();
  phones.push(browser);
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.errors = [];
  page.on("console", message => message.type() === "error" && page.errors.push(message.text()));
  page.on("pageerror", error => page.errors.push(String(error)));
  return page;
}

/** A phone. With `installed` it behaves as if opened from the home screen. */
async function phone({ installed = true, name = "clear", style = "", folder, script, ...options } = {}) {
  folder ??= fs.mkdtempSync(path.join(temporary, "phone-"));
  const context = await chromium.launchPersistentContext(folder, {
    viewport: { width: 360, height: 740 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true, locale: "fr-FR",
    args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
      `--use-file-for-fake-video-capture=${await cameraFile(name, style)}`],
    ...options,
  });
  phones.push(context);
  if (installed) await context.addInitScript(() => Object.defineProperty(navigator, "standalone", { value: true }));
  if (script) await context.addInitScript(script);
  const page = context.pages()[0];
  page.folder = folder;
  page.errors = [];
  page.on("console", message => message.type() === "error" && page.errors.push(message.text()));
  page.on("pageerror", error => page.errors.push(String(error)));
  return page;
}

module.exports = { enrolLink, hubFolder, inHub, office, phone, setUp, specimen, start, stop, tearDown, url, work };
