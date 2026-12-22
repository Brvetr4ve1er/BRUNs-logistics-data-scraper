// What the office received from this phone, with the documents to photograph again on top.
import { showForm } from "./capture.js";
import { showHome } from "./home.js";
import * as store from "./store.js";
import { t } from "./strings.js";
import { onChange, state } from "./sync.js";
import { button, describe, h, notice, show } from "./ui.js";

/** One entry per document, newest first. A document needs retaking when any page does. */
export function byDocument(sent) {
  const documents = new Map();
  for (const photo of sent.sort((a, b) => b.capturedAt - a.capturedAt)) {
    const doc = documents.get(photo.documentId);
    if (!doc) documents.set(photo.documentId, { ...photo, page: 0, received: 1 });
    else {
      doc.received += 1;
      if (photo.state === "retake") doc.state = "retake";
    }
  }
  return [...documents.values()].filter(doc => !(doc.handled && doc.state === "retake"));
}

export function showSent() {
  const list = h("div");
  const fill = async () => {
    const documents = byDocument(await store.getSent());
    const retake = documents.filter(doc => doc.state === "retake");
    const others = documents.filter(doc => doc.state !== "retake");
    list.replaceChildren(
      ...(state.problem ? [notice("", h("p", {}, t("sentOffline")))] : []),
      ...retake.map(needsRetake),
      others.length || retake.length ? h("ul", {}, others.map(entry)) : h("p", {}, t("sentEmpty")));
  };
  const stop = onChange(() => list.isConnected ? fill() : stop());
  show(() => {
    fill();
    return { title: t("sentTitle"), back: () => showHome(), content: [list] };
  });
}

function entry(doc) {
  return h("li", {}, h("p", {}, describe(doc)),
    h("p", { class: `state ${doc.state}` }, t(`state_${doc.state}`),
      doc.pageCount > 1 && ` · ${t("pages", { n: doc.received })}`));
}

function needsRetake(doc) {
  return notice("bad",
    h("h2", {}, t("state_retake")), h("p", {}, describe(doc)),
    h("p", { dir: "auto" }, state.notes.get(doc.documentId) ?? t("retakeUnread")),
    h("div", { class: "pair" },
      button(t("retakeDone"), async () => {
        await store.markHandled(doc.documentId);
        showSent();
      }),
      button(t("retakeNow"), () => showForm({
        docType: doc.docType, pageCount: doc.pageCount, replaces: doc.documentId }), "primary")));
}
