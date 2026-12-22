// Taking a document: form, camera, check, and sealing.
//
// Every page is sealed the moment it is accepted, and the sealed details must say how
// many pages the document has. So the number of pages is asked before the first photo.
// The alternatives are worse: keeping readable pages until the last one is taken would
// lose them if the app dies, or put them on the phone's disk. This way each page is safe
// at once and can be sent at once; if the app dies, the "draft" record remembers which
// page comes next and the home screen offers to continue. Someone who counted too many
// pages can stop early: the office then sees that pages are missing.
import { now } from "./api.js";
import { fromFile, openCamera, toJpeg } from "./camera.js";
import { seal, sha256 } from "./crypto.js";
import { showHome } from "./home.js";
import { problems } from "./quality.js";
import * as store from "./store.js";
import { t } from "./strings.js";
import { state, sync } from "./sync.js";
import { alertLine, button, h, say, show } from "./ui.js";

const TYPES = ["PASSPORT", "ID_CARD", "BIRTH_CERTIFICATE", "FAMILY_BOOK", "MARRIAGE_CERTIFICATE",
  "PROOF_OF_ADDRESS", "BANK_STATEMENT", "OTHER"];
const MAX_PAGES = 30; // the hub's limit

// Family names are kept in memory only, never stored.
const familyNames = new Map();
let lastFamily = "";

// ─── Form ────────────────────────────────────────────────────────────────────

/** Without arguments a new document; with a draft, the rest of its pages. */
export function showForm({ documentId, docType = "", pageCount, taken = 0, replaces } = {}) {
  if (state.problem === "key-changed") return showHome(); // nobody could open a photo sealed now; home explains
  const resuming = Boolean(documentId);
  if (resuming && familyNames.has(documentId)) {
    return showCamera({ documentId, docType, pageCount, taken, familyName: familyNames.get(documentId) });
  }
  const doc = { documentId: documentId ?? crypto.randomUUID(), docType, pageCount: pageCount ?? 1, taken, replaces,
    familyName: resuming ? "" : lastFamily };
  let counted = Boolean(pageCount);
  const problem = alertLine();

  const pages = () => {
    const number = h("output", { "aria-live": "polite" }, String(doc.pageCount));
    const change = step => () => {
      counted = true;
      doc.pageCount = Math.min(MAX_PAGES, Math.max(1, doc.pageCount + step));
      number.textContent = doc.pageCount;
    };
    const choose = type => {
      doc.docType = type;
      if (!counted) number.textContent = doc.pageCount = type === "ID_CARD" ? 2 : 1;
    };
    return [
      h("fieldset", {}, h("legend", {}, t("formType")), h("div", { class: "choices" }, TYPES.map(type =>
        h("label", {}, h("input", { type: "radio", name: "type", checked: doc.docType === type, onchange: () => choose(type) }),
          h("span", {}, t(type)))))),
      h("fieldset", {}, h("legend", {}, t("formPages")),
        h("div", { class: "stepper" },
          h("button", { type: "button", "aria-label": t("fewer"), onclick: change(-1) }, "−"),
          number,
          h("button", { type: "button", "aria-label": t("more"), onclick: change(1) }, "+")),
        h("p", { class: "hint" }, t("formPagesHint"))),
    ];
  };

  const start = () => {
    doc.familyName = doc.familyName.trim();
    if (!doc.docType) say(problem, "formNoType");
    else if (!doc.familyName) say(problem, "formNoFamily");
    else showCamera(doc);
  };

  show(() => {
    const [types, count] = resuming ? [] : pages();
    return { title: resuming ? t(docType) : t("formTitle"), back: () => showHome(), content: [
      h("form", { onsubmit: event => { event.preventDefault(); start(); } },
        resuming && h("p", {}, t("draftProgress", { taken, count: pageCount })),
        resuming && h("p", {}, t("resumeWhy")),
        types,
        // autocomplete="off" also stops the browser from remembering the name.
        h("label", {}, t("formFamily"), h("input", {
          value: doc.familyName, maxlength: 120, dir: "auto", autocomplete: "off", autocorrect: "off", spellcheck: "false",
          oninput: event => { doc.familyName = event.target.value; } }),
          h("span", { class: "hint" }, t("formFamilyHint"))),
        count,
        problem,
        h("button", { class: "primary big" }, t("formStart"))),
    ] };
  });
}

// ─── Camera ──────────────────────────────────────────────────────────────────

const pageTitle = doc => doc.pageCount > 1
  ? `${t(doc.docType)} · ${t("pageOf", { page: doc.taken + 1, count: doc.pageCount })}` : t(doc.docType);

function showCamera(doc, message = "") {
  const video = h("video", { playsinline: true, "aria-hidden": "true" });
  const problem = alertLine();
  const help = h("div", { class: "help" });
  const retry = () => { say(problem); help.replaceChildren(); return start(); };
  const shoot = button(t("shoot"), async () => {
    const canvas = await camera.take();
    camera.close();
    if (video.isConnected) showCheck(doc, canvas); // else the user went back meanwhile
  }, "primary big");
  shoot.disabled = true;
  let camera;

  async function start() {
    try {
      const opened = await openCamera(video);
      camera?.close(); // two may be opening when the app was left and reopened meanwhile
      camera = opened;
      if (video.isConnected && document.visibilityState === "visible") shoot.disabled = false;
      else camera.close();
    } catch (error) {
      console.warn(error);
      say(problem, error.name === "NotAllowedError" ? "cameraDenied" : "cameraMissing");
      help.replaceChildren(button(t("tryAgain"), retry), fallback(doc, problem));
    }
  }

  // Phones cut the camera when the app is in the background, and leaving it on wastes the battery.
  const pause = () => {
    if (!video.isConnected) document.removeEventListener("visibilitychange", pause);
    else if (document.visibilityState === "hidden") { shoot.disabled = true; camera?.close(); }
    else retry();
  };
  document.addEventListener("visibilitychange", pause);

  show(() => ({ title: pageTitle(doc), look: "camera", back: () => { camera?.close(); showHome(); }, content: [
    message && h("p", { role: "status" }, message), video, problem, help,
    h("p", { class: "hint" }, t("cameraHint")), shoot,
  ].filter(Boolean) }));
  start();
}

/** The phone's own camera app may leave a readable copy in the gallery, hence last and with a warning. */
function fallback(doc, problem) {
  return h("div", { class: "notice warn" }, h("p", {}, t("fallbackWarning")),
    h("label", { class: "button" }, t("fallback"), h("input", {
      type: "file", accept: "image/*", capture: "environment", class: "hidden", onchange: async event => {
        try {
          showCheck(doc, await fromFile(event.target.files[0]));
        } catch (error) {
          console.warn(error);
          say(problem, "fileUnreadable");
        }
      } })));
}

// ─── Check and seal ──────────────────────────────────────────────────────────

const warnBeforeClosing = event => event.preventDefault();

function showCheck(doc, canvas) {
  const capturedAt = Math.round(now());
  const warnings = problems(canvas);
  const problem = alertLine();
  let ready; // kept, so that trying to save again stores the same photo and not a second one
  let saving = false; // while it is true, no other button may act on this photo
  let zoomed = false;
  addEventListener("beforeunload", warnBeforeClosing);
  const leave = next => {
    removeEventListener("beforeunload", warnBeforeClosing);
    canvas.width = canvas.height = 0; // frees the memory now, phones have little
    return next();
  };
  const again = () => {
    if (!saving) leave(() => showCamera(doc));
    else history.pushState({ inside: true }, ""); // undo the phone's back button
  };

  const keep = async () => {
    if (saving) return;
    saving = true;
    say(problem);
    try {
      ready ??= await prepare(doc, canvas, capturedAt);
      await store.savePage(...ready);
    } catch (error) {
      console.error(error);
      say(problem, error?.name === "QuotaExceededError" ? "notSavedFull" : "notSaved");
      saving = false;
      return;
    }
    // Only now is the photo safe, and only now may the screen say so.
    leave(() => pageSaved(doc));
  };

  show(() => {
    const frame = h("div", { class: "photo", tabindex: "0", role: "img", "aria-label": t("photoLabel") }, canvas);
    const zoom = h("button", { type: "button", onclick: () => {
      zoomed = !zoomed;
      frame.classList.toggle("zoomed", zoomed);
      zoom.textContent = t(zoomed ? "zoomOut" : "zoomIn");
    } }, t(zoomed ? "zoomOut" : "zoomIn"));
    frame.classList.toggle("zoomed", zoomed);
    return { title: t("checkTitle"), look: "check", back: again, content: [
      frame, zoom,
      ...(warnings.length ? [h("div", { class: "notice warn", role: "alert" }, warnings.map(w => h("p", {}, t(`warn_${w}`))))] : []),
      h("p", {}, t("checkHelp")),
      problem,
      h("div", { class: "pair" },
        button(t("retake"), again, warnings.length ? "primary" : ""),
        button(t(warnings.length ? "keepAnyway" : "keep"), keep, warnings.length ? "" : "primary")),
    ] };
  });
}

/** The readable photo goes in, only sealed bytes and a neutral record come out. */
async function prepare(doc, canvas, capturedAt) {
  const { hubKey, keyId } = await store.getDevice();
  const { documentId, docType, pageCount, familyName } = doc;
  const id = crypto.randomUUID();
  const page = doc.taken + 1;
  const initial = [...familyName][0];
  const sealed = await seal({
    capture_id: id, document_id: documentId, page, page_count: pageCount, doc_type: docType,
    case_note: familyName, captured_at: new Date(capturedAt).toISOString(),
  }, await toJpeg(canvas), hubKey);
  const photo = { id, documentId, docType, page, pageCount, initial, capturedAt, keyId,
    sha256: await sha256(sealed), problem: "" };
  return [photo, sealed, { documentId, docType, pageCount, initial, capturedAt, taken: page }];
}

async function pageSaved(doc) {
  doc.taken += 1;
  lastFamily = doc.familyName;
  familyNames.set(doc.documentId, doc.familyName);
  sync();
  if (doc.taken < doc.pageCount) {
    showCamera(doc, t("pageSaved", { page: doc.taken }));
    return;
  }
  if (doc.replaces) await store.markHandled(doc.replaces);
  showHome("saved");
}
