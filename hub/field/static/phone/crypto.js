// Sealing photos and signing requests. The formats are fixed in docs/adr/0001.
import { Encrypter } from "./age.js";

const utf8 = new TextEncoder();
const ECDSA = { name: "ECDSA", namedCurve: "P-256" };

export async function sha256(bytes) {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
}

export async function keyId(recipient) {
  return (await sha256(utf8.encode(recipient))).slice(0, 16);
}

/** Only the hub can open the result, not even this phone. */
export async function seal(metadata, jpeg, recipient) {
  const header = utf8.encode(JSON.stringify(metadata));
  const plain = new Uint8Array(4 + header.length + jpeg.length);
  new DataView(plain.buffer).setUint32(0, header.length);
  plain.set(header, 4);
  plain.set(jpeg, 4 + header.length);
  const age = new Encrypter();
  age.addRecipient(recipient);
  return age.encrypt(plain);
}

export async function createSigningKey() {
  const { privateKey, publicKey } = await crypto.subtle.generateKey(ECDSA, false, ["sign", "verify"]);
  const spki = await crypto.subtle.exportKey("spki", publicKey);
  return { privateKey, publicKey: base64url(spki) };
}

export async function authorization(device, method, path, seconds, bodyHash) {
  const message = utf8.encode([method, path, seconds, bodyHash].join("\n"));
  const signature = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, device.privateKey, message);
  return `Device ${device.id}.${seconds}.${base64url(signature)}`;
}

function base64url(buffer) {
  return btoa(String.fromCharCode(...new Uint8Array(buffer)))
    .replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}
