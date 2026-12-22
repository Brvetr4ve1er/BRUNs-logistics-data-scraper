// What the phone keeps (IndexedDB). Photos are only ever written here sealed, and
// family names are not written at all, only their first letter to tell photos apart.
//
//   settings  this phone's registration
//   outbox    one small record per photo that the hub has not confirmed yet
//   sealed    the sealed bytes of those photos, apart so that lists stay light
//   drafts    documents of which some pages are still to be taken
//   sent      what was delivered, with the latest status from the hub
import { sha256 } from "./crypto.js";

const STORES = { settings: undefined, outbox: "id", sealed: undefined, drafts: "documentId", sent: "id" };
const TIMEOUT = 10_000;
let opening;

function open() {
  return opening ??= new Promise((resolve, reject) => {
    const request = indexedDB.open("hub-phone", 1);
    request.onupgradeneeded = () => {
      for (const [name, keyPath] of Object.entries(STORES)) request.result.createObjectStore(name, { keyPath });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function attempt(db, names, mode, work) {
  return new Promise((resolve, reject) => {
    // "strict": finished means on the flash memory, not in a cache that a dead battery empties.
    const tx = db.transaction(names, mode, { durability: "strict" });
    const timer = setTimeout(() => reject(new Error("The phone's storage does not answer.")), TIMEOUT);
    const request = work(...names.map(name => tx.objectStore(name)));
    tx.oncomplete = () => { clearTimeout(timer); resolve(request?.result); };
    tx.onabort = () => { clearTimeout(timer); reject(tx.error ?? new Error("Storage refused.")); };
  });
}

/** `work` may run twice, so it only puts and deletes by key. */
async function transaction(names, mode, work) {
  try {
    return await attempt(await open(), names, mode, work);
  } catch (error) {
    if (error?.name === "QuotaExceededError") throw error;
    // iPhones drop the connection while the app sleeps. A fresh one works.
    opening = undefined;
    return attempt(await open(), names, mode, work);
  }
}

const all = name => transaction([name], "readonly", store => store.getAll());

// ─── This phone ──────────────────────────────────────────────────────────────

export const getDevice = () => transaction(["settings"], "readonly", s => s.get("device"));
export const getNewKey = () => transaction(["settings"], "readonly", s => s.get("new-key"));
export const saveNewKey = key => transaction(["settings"], "readwrite", s => s.put(key, "new-key"));
export const saveDevice = device => transaction(["settings"], "readwrite", settings => {
  settings.put(device, "device");
  settings.delete("new-key");
});

// ─── Photos waiting to be sent ───────────────────────────────────────────────

/** Store one sealed page and note how far its document is, both or neither. */
export async function savePage(photo, sealed, draft) {
  await transaction(["outbox", "sealed", "drafts"], "readwrite", (outbox, bytes, drafts) => {
    outbox.put(photo);
    bytes.put(sealed, photo.id);
    if (draft.taken < draft.pageCount) drafts.put(draft);
    else drafts.delete(draft.documentId);
  });
  const stored = await getSealed(photo.id);
  if (!stored || await sha256(stored) !== photo.sha256) throw new Error("The stored photo is not intact.");
}

export const getOutbox = async () => (await all("outbox")).sort((a, b) => a.capturedAt - b.capturedAt || a.page - b.page);
export const getSealed = id => transaction(["sealed"], "readonly", s => s.get(id));
export const updatePhoto = photo => transaction(["outbox"], "readwrite", s => {
  s.getKey(photo.id).onsuccess = event => { if (event.target.result) s.put(photo); }; // unless deleted meanwhile
});

/** Only for a receipt that matches, or for a person who confirmed it. */
export const deletePhoto = photo => transaction(["outbox", "sealed"], "readwrite", (outbox, bytes) => {
  outbox.delete(photo.id);
  bytes.delete(photo.id);
});

export const moveToSent = ({ id, documentId, docType, page, pageCount, initial, capturedAt }) =>
  transaction(["outbox", "sealed", "sent"], "readwrite", (outbox, bytes, sent) => {
    sent.put({ id, documentId, docType, page, pageCount, initial, capturedAt, state: "received" });
    outbox.delete(id);
    bytes.delete(id);
  });

// ─── Unfinished documents and delivered ones ─────────────────────────────────

export const getDrafts = () => all("drafts");
export const deleteDraft = documentId => transaction(["drafts"], "readwrite", s => { s.delete(documentId); });

export const getSent = () => all("sent");

/** Rewrites every delivered photo with what `change` returns; nothing deletes it. */
const changeSent = change => transaction(["sent"], "readwrite", store => {
  store.getAll().onsuccess = event => {
    for (const photo of event.target.result) {
      const changed = change(photo);
      if (changed) store.put(changed);
      else store.delete(photo.id);
    }
  };
});

/** Keep the same photos the hub lists: what it has deleted disappears here too. */
export const updateSent = states =>
  changeSent(photo => states.has(photo.id) && { ...photo, state: states.get(photo.id) });

export const markHandled = documentId =>
  changeSent(photo => photo.documentId === documentId ? { ...photo, handled: true } : photo);
