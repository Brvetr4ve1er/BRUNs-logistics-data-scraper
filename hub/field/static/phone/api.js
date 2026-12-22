// Calls to the hub. A call either returns the hub's JSON or throws Refused with
// a reason from the list below; strings.js explains each one to the user.
//   network  portal  server  busy  clock  revoked        nothing can be sent now
//   key-changed  id-reused  damaged  too-large  receipt  this photo was not accepted
import { authorization, sha256 } from "./crypto.js";

const API = "/api/v1/";
const NOTHING = new Uint8Array();
let clockOffset = 0; // seconds this phone is behind the hub, once the hub has told us

export class Refused extends Error {
  constructor(reason) {
    super(reason);
    this.reason = reason;
  }
}

export const now = () => Date.now() + clockOffset * 1000;

async function request(path, options, seconds) {
  try {
    const response = await fetch(path, {
      cache: "no-store", credentials: "omit", redirect: "manual", signal: AbortSignal.timeout(seconds * 1000), ...options });
    return { status: response.status, reply: parse(await response.text()) };
  } catch {
    throw new Refused("network");
  }
}

function parse(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function reasonFor(status, reply) {
  if (status === 413) return "too-large";
  if (status === 429) return "busy";
  if (status >= 500) return "server";
  if (!reply) return "portal"; // a Wi-Fi sign-in page or a redirect to one, not our hub
  const detail = String(reply.detail);
  if (status === 401) return detail.startsWith("clock:") ? "clock" : "revoked";
  if (status === 409 && ["key-changed", "id-reused"].includes(detail)) return detail;
  return status === 400 ? "damaged" : "server";
}

async function signed(device, method, path, { body = NOTHING, headers, seconds = 20 } = {}) {
  const hash = await sha256(body);
  for (let firstTry = true; ; firstTry = false) {
    const Authorization = await authorization(device, method, path, Math.floor(now() / 1000), hash);
    const { status, reply } = await request(path, {
      method, headers: { ...headers, Authorization }, body: method === "PUT" ? body : undefined }, seconds);
    if (reply && (status === 200 || status === 201)) return reply;
    const reason = reasonFor(status, reply);
    if (reason !== "clock" || !firstTry) throw new Refused(reason);
    clockOffset = Number(reply.detail.slice("clock:".length)) - Math.floor(Date.now() / 1000);
  }
}

/** 400 here means the code is wrong, used or expired. */
export async function enrol(code, name, publicKey) {
  const { status, reply } = await request(`${API}enrol`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, name, public_key: publicKey }) }, 20);
  if (status === 200 && reply?.device_id && reply.hub_key) return reply;
  const reason = reasonFor(status, reply);
  throw new Refused(reason === "damaged" ? "bad-code" : reason);
}

export const hub = device => signed(device, "GET", `${API}hub`);
export const statuses = device => signed(device, "GET", `${API}captures`);

/** Returns only when the hub has confirmed exactly these bytes. */
export async function upload(device, photo, sealed) {
  const receipt = await signed(device, "PUT", `${API}captures/${photo.id}`, {
    body: sealed, seconds: 300,
    headers: { "Content-Type": "application/octet-stream", "X-Content-SHA256": photo.sha256, "X-Key-Id": photo.keyId } });
  if (receipt.id !== photo.id || receipt.sha256 !== photo.sha256) throw new Refused("receipt");
}
