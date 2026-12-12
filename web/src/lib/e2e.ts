// End-to-end encryption for the creator <-> sponsor chat, all in the browser (Web Crypto).
//
// - The password never leaves the browser: PBKDF2 (600k) turns it into a master secret, HKDF splits that into
//   the login key sent to the server (which hashes it again) and the key that wraps the chat private key.
// - Each account has an ECDH P-256 key pair. The server keeps the public key and the wrapped private key.
// - A conversation key = ECDH(my private, their public) -> HKDF bound to the conversation id -> AES-256-GCM.
//   Messages travel and are stored as "e2e1:<iv>:<ciphertext>"; the server cannot read them.
// - The unwrapped private key stays in this browser's IndexedDB as a non-extractable key until logout.
// Web Crypto only exists on secure origins (https, or localhost), so the site must be served over HTTPS
// (e.g. Tailscale) for other devices.

const subtle = () => {
  if (!globalThis.crypto?.subtle) throw new Error('INSECURE_CONTEXT');
  return globalThis.crypto.subtle;
};
const te = new TextEncoder();
const td = new TextDecoder();

const b64 = (buf: ArrayBuffer | Uint8Array) => {
  const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let s = '';
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
  return btoa(s);
};
const unb64 = (s: string) => Uint8Array.from(atob(s), c => c.charCodeAt(0));

export const e2eAvailable = () => Boolean(globalThis.crypto?.subtle);

async function seal(key: CryptoKey, data: BufferSource): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  return `${b64(iv)}:${b64(await subtle().encrypt({ name: 'AES-GCM', iv }, key, data))}`;
}
async function open(key: CryptoKey, sealed: string): Promise<ArrayBuffer> {
  const [iv, ct] = sealed.split(':');
  return subtle().decrypt({ name: 'AES-GCM', iv: unb64(iv) }, key, unb64(ct));
}

const hkdf = (info: string, salt = '') => ({ name: 'HKDF', hash: 'SHA-256', salt: te.encode(salt), info: te.encode(info) });

/** Login key for the server + the key that wraps the chat private key, both from the password. */
export async function deriveSecrets(email: string, password: string): Promise<{ loginKey: string; wrapKey: CryptoKey }> {
  const pw = await subtle().importKey('raw', te.encode(password), 'PBKDF2', false, ['deriveBits']);
  const master = await subtle().deriveBits(
    { name: 'PBKDF2', hash: 'SHA-256', salt: te.encode(`seamly-v1:${email.trim().toLowerCase()}`), iterations: 600_000 }, pw, 256);
  const base = await subtle().importKey('raw', master, 'HKDF', false, ['deriveBits', 'deriveKey']);
  const loginKey = b64(await subtle().deriveBits(hkdf('seamly-login'), base, 256));
  const wrapKey = await subtle().deriveKey(hkdf('seamly-wrap'), base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  return { loginKey, wrapKey };
}

const EC = { name: 'ECDH', namedCurve: 'P-256' } as const;

/** New key pair for an account: public key + private key wrapped for the server, and the usable private key. */
export async function createKeys(wrapKey: CryptoKey) {
  const pair = await subtle().generateKey(EC, true, ['deriveBits']);
  const pkcs8 = await subtle().exportKey('pkcs8', pair.privateKey);
  return {
    publicKey: b64(await subtle().exportKey('spki', pair.publicKey)),
    encryptedPrivateKey: await seal(wrapKey, pkcs8),
    privateKey: await subtle().importKey('pkcs8', pkcs8, EC, false, ['deriveBits']),
  };
}

/** Unwrap the private key the server stores (fails if the password-derived key is wrong). */
export async function openPrivateKey(wrapKey: CryptoKey, encrypted: string): Promise<CryptoKey> {
  return subtle().importKey('pkcs8', await open(wrapKey, encrypted), EC, false, ['deriveBits']);
}

// ---- private key kept in IndexedDB (non-extractable: scripts can use it but never read it out) ----
const DB = 'seamly-e2e';
const db = () => new Promise<IDBDatabase>((resolve, reject) => {
  const r = indexedDB.open(DB, 1);
  r.onupgradeneeded = () => r.result.createObjectStore('keys');
  r.onsuccess = () => resolve(r.result);
  r.onerror = () => reject(r.error);
});
const tx = async <T,>(mode: IDBTransactionMode, run: (s: IDBObjectStore) => IDBRequest): Promise<T> => {
  const d = await db();
  return new Promise<T>((resolve, reject) => {
    const req = run(d.transaction('keys', mode).objectStore('keys'));
    req.onsuccess = () => resolve(req.result as T);
    req.onerror = () => reject(req.error);
  });
};
export const savePrivateKey = (userId: string, key: CryptoKey) => tx<void>('readwrite', s => s.put(key, userId));
export const loadPrivateKey = (userId: string) => tx<CryptoKey | undefined>('readonly', s => s.get(userId));
export const clearPrivateKeys = () => tx<void>('readwrite', s => s.clear());

// ---- per-conversation encryption ----
// cached per private key too: another account logging in on this browser must never get the previous one's keys
const convKeys = new WeakMap<CryptoKey, Map<string, Promise<CryptoKey>>>();

export function conversationKey(myPrivate: CryptoKey, theirPublic: string, conversationId: number): Promise<CryptoKey> {
  const id = `${conversationId}:${theirPublic}`;
  if (!convKeys.has(myPrivate)) convKeys.set(myPrivate, new Map());
  const mine = convKeys.get(myPrivate)!;
  if (!mine.has(id)) {
    mine.set(id, (async () => {
      const pub = await subtle().importKey('spki', unb64(theirPublic), EC, false, []);
      const shared = await subtle().deriveBits({ name: 'ECDH', public: pub }, myPrivate, 256);
      const base = await subtle().importKey('raw', shared, 'HKDF', false, ['deriveKey']);
      return subtle().deriveKey(hkdf('seamly-chat', `conversation:${conversationId}`), base,
        { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
    })());
  }
  return mine.get(id)!;
}

export const encryptText = async (key: CryptoKey, text: string) => `e2e1:${await seal(key, te.encode(text))}`;

/** null when the message is not ours to read (tampered, or encrypted to a different key). */
export async function decryptText(key: CryptoKey, content: string): Promise<string | null> {
  if (!content.startsWith('e2e1:')) return null;
  try {
    return td.decode(await open(key, content.slice(5)));
  } catch {
    return null;
  }
}

/** Short code both people can compare (in person / by phone) to be sure no one swapped a key in between. */
export async function safetyCode(publicKeyA: string, publicKeyB: string): Promise<string> {
  const digest = new Uint8Array(await subtle().digest('SHA-256', te.encode([publicKeyA, publicKeyB].sort().join('|'))));
  return Array.from(digest.slice(0, 10), b => b.toString(16).padStart(2, '0')).join('').toUpperCase().match(/.{4}/g)!.join(' ');
}
