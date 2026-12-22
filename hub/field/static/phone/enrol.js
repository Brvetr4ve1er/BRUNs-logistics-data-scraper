// Installing the app and registering this phone with a code from the office.
import * as api from "./api.js";
import { createSigningKey, keyId } from "./crypto.js";
import { showHome } from "./home.js";
import * as store from "./store.js";
import { t } from "./strings.js";
import { sync } from "./sync.js";
import { allowBrowser, browserAllowed, install, installable, isInstalled, isIPhone } from "./system.js";
import { alertLine, button, h, notice, say, show } from "./ui.js";

/** Asks to install first. `next` is what follows when the user insists on the browser. */
export function showInstall(next, code) {
  const phone = isIPhone ? "IPhone" : "Android";
  show(() => {
    const result = h("p", { role: "status" });
    const byChrome = button(t("installNow"), async () => {
      if (await install()) say(result, "installDone");
      byChrome.hidden = true; // Chrome asks only once
    }, "primary");
    byChrome.hidden = true;
    installable.then(() => { byChrome.hidden = false; });
    return { title: t("installTitle"), content: [
      h("p", {}, t("installWhy")), byChrome, result,
      h("ol", { class: "steps" },
        [1, 2, 3].map(n => h("li", {}, t(`install${phone}${n}`))),
        h("li", {}, t("installThenOpen")),
        isIPhone && h("li", {}, code ? t("installThenCode") : t("installNoCode"),
          code && h("bdi", { class: "code", dir: "ltr" }, code))),
      notice("warn", h("p", {}, t("browserWarning")), isIPhone && h("p", {}, t("browserWarningIPhone"))),
      button(t("browserContinue"), () => {
        allowBrowser();
        return next();
      }),
    ] };
  });
}

export function showEnrol(link, back) {
  const typed = { code: link?.code ?? "", name: isIPhone ? "iPhone" : "Android" };
  const problem = alertLine();
  const register = async () => {
    say(problem);
    const code = readCode(typed.code, link);
    say(problem, code.code ? await enrol(code, typed.name) : "enrolMissing");
  };
  show(() => {
    const submit = button(t("enrolButton"), register, "primary");
    return { title: t("enrolTitle"), back, content: [
      h("form", { onsubmit: event => { event.preventDefault(); submit.click(); } },
        h("p", {}, t("enrolHelp")),
        h("label", {}, t("enrolCode"), h("input", {
          class: "code", dir: "ltr", value: typed.code, autocomplete: "off", autocapitalize: "characters",
          autocorrect: "off", spellcheck: "false", enterkeyhint: "done",
          oninput: event => { typed.code = event.target.value; } })),
        h("label", {}, t("enrolName"), h("input", {
          value: typed.name, maxlength: 80, autocomplete: "off",
          oninput: event => { typed.name = event.target.value; } })),
        problem,
        submit),
    ] };
  });
}

/** The user may also paste the whole link, which includes the id of the hub's key. */
function readCode(text, link) {
  const pasted = new URLSearchParams(text.split("#")[1] ?? "");
  if (pasted.get("enrol")) return { code: pasted.get("enrol"), keyId: pasted.get("key") };
  return { code: text.trim(), keyId: link?.keyId };
}

/** Returns the key of the text that explains what went wrong, or nothing after moving on. */
async function enrol({ code, keyId: expected }, name) {
  // Stored before the code is spent: a phone that cannot keep its key should fail here.
  const key = await store.getNewKey() ?? await createSigningKey();
  await store.saveNewKey(key);
  let reply;
  try {
    reply = await api.enrol(code, name, key.publicKey);
  } catch (error) {
    if (!(error instanceof api.Refused)) throw error;
    return { "bad-code": "enrolBadCode", busy: "enrolBusy" }[error.reason] ?? `problem_${error.reason}`;
  }
  // Everything is sealed to this key from now on, so work out its id here instead of believing
  // the reply. A code typed by hand has no id to compare with; HTTPS then vouches for the hub.
  const id = await keyId(reply.hub_key);
  if (id !== reply.key_id || (expected && id !== expected.toLowerCase())) return "enrolWrongKey";
  await store.saveDevice({ id: reply.device_id, privateKey: key.privateKey, user: reply.user, name,
    hubKey: reply.hub_key, keyId: id });
  await navigator.storage?.persist?.();
  sync();
  const done = () => showHome("enrolDone", { user: reply.user });
  if (isInstalled() || browserAllowed()) done();
  else showInstall(done);
}
