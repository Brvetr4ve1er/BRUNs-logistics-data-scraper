// The first screen: what is waiting, what needs attention, and the button to take photos.
import { showForm } from "./capture.js";
import { showEnrol } from "./enrol.js";
import { showPhone } from "./phone.js";
import { byDocument, showSent } from "./sent.js";
import * as store from "./store.js";
import { t } from "./strings.js";
import { FINAL, onChange, state, sync } from "./sync.js";
import { isInstalled, onCopyReady, readyOffline, update, updateReady } from "./system.js";
import { button, describe, h, notice, show } from "./ui.js";

let redraw = () => {}; // brings the home screen up to date while it is showing
onChange(() => redraw());
onCopyReady(() => redraw());

/** `message` is the key of a text to show on top, for example "saved". */
export function showHome(message, values) {
  const parts = { top: h("div", { role: "status" }), outbox: h("section", { class: "outbox" }), todo: h("div") };
  const start = button(t("takePhoto"), () => showForm(), "primary big");
  redraw = () => fill(parts, start, message && t(message, values));
  show(() => {
    start.textContent = t("takePhoto");
    redraw();
    return { title: t("appName"), content: [
      parts.top, parts.outbox, parts.todo,
      h("div", { class: "bottom" }, start,
        h("nav", {}, button(t("sentTitle"), showSent), button(t("phoneTitle"), showPhone))),
    ] };
  });
}

async function fill({ top, outbox, todo }, start, message) {
  const [photos, drafts, sent, offline, newVersion] =
    await Promise.all([store.getOutbox(), store.getDrafts(), store.getSent(), readyOffline(), updateReady()]);
  const open = outbox.querySelector("details")?.open || photos.some(photo => photo.problem);
  const mustRegister = ["revoked", "key-changed"].includes(state.problem);
  const retakes = byDocument(sent).filter(doc => doc.state === "retake").length;

  start.hidden = state.problem === "key-changed"; // new photos could never be opened
  const notices = h("div", {},
    message && notice("good", h("p", {}, message)),
    state.problem && notice("warn", h("p", {}, t(`problem_${state.problem}`)),
      mustRegister && button(t("enrolTitle"), () => showEnrol(null, () => showHome()))),
    newVersion && notice("", h("p", {}, t("updateReady")), button(t("updateNow"), update)),
    !offline && notice("warn", h("p", {}, t("notOfflineYet"))),
    !isInstalled() && notice("warn", h("p", {}, t("browserWarning"))));
  // Screen readers speak this part whenever it is replaced, so only do that for news.
  if (notices.textContent !== top.textContent) top.replaceChildren(...notices.childNodes);

  outbox.replaceChildren(
    h("p", { class: "count" }, h("strong", {}, String(photos.length)), " ", t("waiting", { n: photos.length })),
    h("p", {}, state.sending ? t("sending", state) : !photos.length ? t("allSent") : !state.problem && t("willSend")),
    ...(photos.length ? [
      !state.sending && button(t("sendNow"), () => sync({ byHand: true })),
      h("details", { open }, h("summary", {}, t("showWaiting")), h("ul", {}, photos.map(waitingPhoto))),
    ].filter(Boolean) : []));

  todo.replaceChildren(
    ...drafts.map(unfinished),
    ...(retakes ? [notice("warn", h("p", {}, t("retakeCount", { n: retakes })), button(t("see"), showSent))] : []));
}

function waitingPhoto(photo) {
  return h("li", {}, h("p", {}, describe(photo)),
    photo.problem && h("p", { class: "alert" }, t(`photo_${photo.problem}`)),
    FINAL.includes(photo.problem) && button(t("deletePhoto"), async () => {
      if (!confirm(t("deletePhotoSure"))) return;
      await store.deletePhoto(photo);
      showHome();
    }, "small"));
}

function unfinished(draft) {
  return notice("warn",
    h("h2", {}, t("draftTitle")), h("p", {}, describe({ ...draft, page: 0 })),
    h("p", {}, t("draftProgress", { taken: draft.taken, count: draft.pageCount })),
    h("div", { class: "pair" },
      button(t("draftStop"), async () => {
        if (!confirm(t("draftStopSure"))) return;
        await store.deleteDraft(draft.documentId);
        showHome();
      }),
      button(t("draftContinue"), () => showForm(draft), "primary")));
}
