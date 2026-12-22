// "This phone": who it belongs to and whether it is safe to take into the field.
import { showEnrol } from "./enrol.js";
import { showHome } from "./home.js";
import * as store from "./store.js";
import { t } from "./strings.js";
import { isInstalled, readyOffline, version } from "./system.js";
import { button, h, show } from "./ui.js";

export async function showPhone() {
  const device = await store.getDevice();
  const offline = await readyOffline();
  const safe = await navigator.storage?.persisted?.() ?? false;
  const answer = yes => t(yes ? "yes" : "no");
  const row = (label, value) => h("div", {}, h("dt", {}, label), h("dd", {}, h("bdi", {}, value)));
  show(() => ({ title: t("phoneTitle"), back: () => showHome(), content: [
    h("dl", {},
      row(t("phoneUser"), device.user), row(t("phoneName"), device.name),
      row(t("phoneOffline"), answer(offline)), row(t("phoneProtected"), answer(safe)),
      row(t("phoneInstalled"), answer(isInstalled())),
      row(t("phoneKey"), device.keyId), row(t("phoneVersion"), version)),
    h("p", {}, t("enrolAgainHelp")),
    button(t("enrolAgain"), () => showEnrol(null, showPhone)),
  ] }));
}
