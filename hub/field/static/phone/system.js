// What kind of phone this is, whether the app is installed, and its offline copy.
export const isIPhone = /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (navigator.userAgent.includes("Macintosh") && navigator.maxTouchPoints > 1); // iPads say "Macintosh"

export const isInstalled = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

/** Using the app without installing it is allowed until the browser tab is closed. */
export const browserAllowed = () => sessionStorage.getItem("in-browser") === "yes";
export const allowBrowser = () => sessionStorage.setItem("in-browser", "yes");

/** Chrome on Android can install by itself. It says so some time after the page has opened. */
export const installable = new Promise(resolve => {
  addEventListener("beforeinstallprompt", event => {
    event.preventDefault();
    resolve(event);
  });
});
export async function install() {
  const prompt = await installable;
  await prompt.prompt();
  return (await prompt.userChoice).outcome === "accepted";
}

export const version = document.documentElement.dataset.version;

const registration = navigator.serviceWorker?.register("/m/sw.js", { scope: "/m/", updateViaCache: "none" })
  .catch(error => console.warn("No offline copy yet.", error)); // e.g. opened without signal

export const readyOffline = async () => Boolean((await navigator.serviceWorker?.getRegistration("/m/"))?.active);

export async function checkForUpdate() {
  await (await registration)?.update().catch(() => {}); // no signal
}

/** True when a new version waits for the user's yes. */
export const updateReady = async () => Boolean((await registration)?.waiting && navigator.serviceWorker.controller);

/** Calls back when the offline copy, or a newer version of it, has become ready. */
export async function onCopyReady(callback) {
  const reg = await registration;
  const watch = worker => worker?.addEventListener("statechange", callback);
  watch(reg?.installing);
  reg?.addEventListener("updatefound", () => watch(reg.installing));
}

export async function update() {
  navigator.serviceWorker.addEventListener("controllerchange", () => location.reload());
  (await registration).waiting?.postMessage("update-now");
}
