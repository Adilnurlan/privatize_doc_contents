// The engine's proof that it holds the token (engine/api/security.py, server_proof):
// HMAC-SHA256 of a context and the client's nonce, keyed with the token, in hex.
// WebCrypto, in Node 20+ and in a browser's secure context.

const CONTEXT = "privacy-engine handshake v1\n";
const encoder = new TextEncoder();

function subtle(): SubtleCrypto {
  const crypto = globalThis.crypto;
  if (!crypto?.subtle) {
    throw new Error("WebCrypto is not available here (a secure context is needed)");
  }
  return crypto.subtle;
}

export async function serverProof(token: string, nonce: string): Promise<string> {
  const key = await subtle().importKey(
    "raw",
    encoder.encode(token),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const mac = new Uint8Array(await subtle().sign("HMAC", key, encoder.encode(CONTEXT + nonce)));
  return Array.from(mac, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** A random nonce: 32 bytes as base64url, 43 characters. */
export function newNonce(): string {
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(32));
  let text = "";
  for (const byte of bytes) text += String.fromCharCode(byte);
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Equal strings, compared without stopping at the first difference. */
export function sameText(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let difference = 0;
  for (let i = 0; i < a.length; i++) difference |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return difference === 0;
}
