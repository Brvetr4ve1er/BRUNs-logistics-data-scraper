// Starts the app: registration link, offline copy, sending, and the first screen.
import { showEnrol, showInstall } from "./enrol.js";
import { showHome } from "./home.js";
import * as store from "./store.js";
import { sync } from "./sync.js";
import { browserAllowed, checkForUpdate, isInstalled, isIPhone } from "./system.js";
import { t } from "./strings.js";

/** Reads #enrol=CODE&key=KEY_ID and removes it, so the code does not stay in the history. */
function takeLink() {
  const link = new URLSearchParams(location.hash.slice(1));
  if (location.hash) history.replaceState(history.state, "", location.pathname);
  return link.get("enrol") ? { code: link.get("enrol"), keyId: link.get("key") } : null;
}

async function start() {
  navigator.storage?.persist?.();
  const link = takeLink();
  const device = await store.getDevice();
  if (link || !device) {
    // An installed iPhone app has its own storage, so a registration made in Safari would be
    // lost to it. There: install first, then type the code inside the app.
    if (isIPhone && !isInstalled()) showInstall(() => showEnrol(link), link?.code);
    else showEnrol(link, device && (() => showHome()));
  } else if (!isInstalled() && !browserAllowed()) {
    showInstall(showHome);
  } else {
    showHome();
  }
}

addEventListener("hashchange", () => {
  const link = takeLink();
  if (link && !document.querySelector(".camera, .check")) showEnrol(link);
});
addEventListener("online", () => sync());
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    sync();
    checkForUpdate();
  }
});
addEventListener("unhandledrejection", event => {
  console.error(event.reason);
  alert(t("unexpected"));
});

start();
sync();
