// Sends waiting photos to the hub, oldest first, and fetches their status.
// A photo leaves the phone in one place only: after upload() has accepted the
// hub's receipt for exactly those bytes.
import * as api from "./api.js";
import * as store from "./store.js";

/** Refusals of one photo that trying again cannot cure. Only the button retries these. */
export const FINAL = ["key-changed", "id-reused", "too-large"];
const FINAL_FOR_ALL = ["key-changed", "revoked"];
const ONE_PHOTO = [...FINAL, "damaged", "receipt"];

/** What the screens show. `problem` stops all sending; see api.js for the reasons. */
export const state = { sending: false, sent: 0, total: 0, problem: "", notes: new Map() };

const listeners = new Set();
const otherTabs = new BroadcastChannel("hub-phone");
const announce = () => { for (const listener of listeners) listener(); };
otherTabs.onmessage = announce;

export function onChange(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function changed() {
  announce();
  otherTabs.postMessage("changed");
}

let running;
let again = false;
let failures = 0;
let timer;

/** Safe to call at any time and from several tabs: only one round runs at once. */
export function sync({ byHand = false } = {}) {
  if (running) {
    again = true; // a photo may have been added after this round listed the outbox
    return running;
  }
  clearTimeout(timer);
  if (byHand) failures = 0;
  running = navigator.locks.request("hub-phone-sync", { ifAvailable: true }, lock => lock && round(byHand))
    .catch(error => { console.error(error); state.problem = "phone"; })
    .finally(() => {
      running = undefined;
      state.sending = false;
      changed();
      if (again) {
        again = false;
        sync();
      }
    });
  return running;
}

async function round(byHand) {
  const device = await store.getDevice();
  if (!device) return;
  const waiting = (await store.getOutbox()).filter(photo => byHand || !FINAL.includes(photo.problem));
  Object.assign(state, { sending: waiting.length > 0, sent: 0, total: waiting.length });
  announce();
  let retry = false;
  try {
    // Asking first is cheap, and warns someone about to leave with a key that no longer works.
    if ((await api.hub(device)).key_id !== device.keyId) throw new api.Refused("key-changed");
    state.problem = "";
    for (const photo of waiting) {
      if (!await send(device, photo)) retry = true;
      changed();
    }
    await refreshStatuses(device);
  } catch (error) {
    if (!(error instanceof api.Refused)) throw error;
    state.problem = error.reason;
    retry = !FINAL_FOR_ALL.includes(error.reason);
  }
  failures = retry ? failures + 1 : 0;
  if (retry) timer = setTimeout(sync, waitTime(failures));
}

/** False when this photo should be tried again later. Problems that concern every photo are thrown. */
async function send(device, photo) {
  const sealed = await store.getSealed(photo.id);
  if (!sealed) return true; // deleted by the user since this round began
  try {
    await api.upload(device, photo, sealed);
  } catch (error) {
    const wholePhone = error.reason === "key-changed" && photo.keyId === device.keyId;
    if (wholePhone || !ONE_PHOTO.includes(error.reason)) throw error;
    await store.updatePhoto({ ...photo, problem: error.reason });
    return FINAL.includes(error.reason);
  }
  await store.moveToSent(photo);
  state.sent += 1;
  return true;
}

/** 5 s, 15 s, 45 s ... up to 10 minutes, spread out so that phones do not all come at once. */
const waitTime = failures => Math.min(600, 5 * 3 ** (failures - 1)) * 1000 * (0.8 + Math.random() * 0.4);

const PROGRESS = { "": "received", receiving: "incomplete", approved: "accepted", rejected: "retake" };

async function refreshStatuses(device) {
  const rows = await api.statuses(device);
  await store.updateSent(new Map(rows.map(row =>
    [row.id, row.error ? "retake" : PROGRESS[row.document_status] ?? "checking"])));
  // The office's remarks may name people, so they stay in memory only.
  state.notes = new Map(rows.filter(row => row.document_status === "rejected" && row.document_note)
    .map(row => [row.document_id, row.document_note]));
}
