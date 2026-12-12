# Chat between sponsors and creators (+ Studio brief)

A sponsor (role `brand`) and a creator (role `partner`) talk before any video work starts. The **Studio** button
in a conversation opens the brief: the sponsor's requirements and product photos, and the creator's finished
video. The AI placement step (Nano Banana, later) will read the brief; until then its button is disabled.

| Piece | Where |
|---|---|
| API (`/chat/*`) | `app/chat_routes.py`, mounted in `app/main.py` (platform API, port 8002) |
| Encryption (browser) | `web/src/lib/e2e.ts`; login/sign-up in `web/src/context/AuthContext.tsx` |
| Pages | `web/src/pages/MessagesPage.tsx` (`/mesaje`, `/mesaje/:id`, `/mesaje?cu=<user id>`), `web/src/components/chat/StudioBrief.tsx` |
| Tests | `app/test_chat.py` (API + account security), `web/src/__tests__/e2e.test.ts` (crypto) |

## Data model

- One conversation = one `Project` with `brand_id` and `partner_id` set. `POST /chat/conversations` returns the
  existing one for that pair (the oldest; two requests at once still end in one conversation).
- Messages reuse `Message`: `kind` = `text` | `brief` | `asset` | `video`, `attachment_url` for files.
- `Project.brief` (JSON): `product`, `placement`, `requirements`, `assets[]`, `video`.
- Read markers: `Project.brand_read_id` / `partner_read_id` (last message id seen) → `unread` counts, navbar badge.
- The browser polls: thread every 3 s, inbox every 10 s, navbar badge every 20 s.

## Notifications

`web/src/lib/notifications.tsx` (`NotificationsProvider`, mounted once in `App.tsx`) polls `/chat/conversations`
every 10 s while someone is logged in, on any page. For each new message, brief update, photo or video **from the
other side**:
- an in-app toast (bottom right, 8 s, click opens the chat), skipped if that chat is already open and visible;
- the unread count in the navbar badge and in the tab title, e.g. `(2) Seamly`;
- a **system notification** (Windows / Android) when the tab is in the background, if the person allowed it with
  "Activează notificările" on `/mesaje`. It goes through `web/public/sw.js`, a service worker that only shows
  notifications and focuses/opens the chat on click (no fetch handler, so it never caches the site).

Notifications say who and what kind ("Mesaj nou de la Ana"), **never the message text**: it is end-to-end
encrypted and the OS notification centre must not get a readable copy.

Limits: works only while Seamly is open in some tab (no Web Push server yet), so nothing arrives when the browser
is closed. iPhone shows web notifications only for a site added to the home screen. No email notifications.

## Security

**Chat text is end-to-end encrypted.** The server stores and relays only `e2e1:<iv>:<ciphertext>` and refuses
anything else (422), or any message to someone who has no key yet (409).

1. **The password never leaves the browser.** `PBKDF2-SHA256(password, "seamly-v1:"+email, 600 000)` → HKDF →
   a *login key* (sent as the "password"; the server hashes it again with PBKDF2) and a *wrap key*.
2. Each account has an **ECDH P-256 key pair**, made in the browser at sign-up / first login. The server keeps the
   public key and the private key **encrypted with the wrap key** (`PUT /auth/keys`, set once, 409 on change).
3. After login the private key is unwrapped and stored in IndexedDB as a **non-extractable** key. Logout clears it.
4. Conversation key = ECDH(my private, their public) → HKDF (salt `conversation:<id>`) → AES-256-GCM.
5. **Safety code**: clicking "criptat end-to-end" in the chat header shows a code from both public keys. If both
   people see the same code, the server did not swap a key.

**Accounts made before this change** (raw password hashed on the server, e.g. the seeded demo accounts) switch
over on their next login: the browser first tries the login key, gets 401, and retries with the raw password plus
`upgrade_to`; the server checks the old password once and stores the new one.

**Not end-to-end encrypted, on purpose:** the Studio brief, product photos and the video. The AI step must read
them. The panel says so. Files are stored in `chat_files/` (git-ignored, *not* under the public `/storage` mount)
and served only by `GET /chat/files/...?exp=&sig=`: HMAC-signed links, valid for 6–7 h, issued only to the two
people in the conversation.

**Account hardening around it** (`app/auth.py`, `app/platform_routes.py`, `app/main.py`):
- Token signing key from `SEAMLY_SECRET_KEY`, else a random key in `.seamly_secret` (git-ignored), never a default.
- Login lockout: 5 wrong attempts per email in 15 min → 429 (in memory; resets when the API restarts).
- Emails are never shown in listings, only to the account owner.
- Profile, socials, campaign and proposal changes need the owner / a party to be logged in (401/403).
- Old `/projects` endpoints: projects that have a sponsor or creator are visible only to those two; ownerless
  demo projects stay open for the Studio demo.

**What does not leave this laptop:** `seamly.db` (all accounts, `*.db`), `.seamly_secret`, `chat_files/`,
`logs/` are all git-ignored. Account data has never been committed.

## Using it from other devices (tailnet HTTPS)

Web Crypto only runs on HTTPS or `localhost`, so a plain `http://<ip>` will not let anyone log in. On Radu's laptop:

```
tailscale serve --bg --https=8443 http://127.0.0.1:5173     # undo: tailscale serve --https=8443 off
```

→ `https://radulaptop.tail147130.ts.net:8443` (tailnet only, not public). Port 443 on that name is already used
by something else; Tailscale serves HTTPS only on 443, 8443 and 10000. Over HTTPS the site calls the API at
`/api` on the same address and Vite forwards it to `127.0.0.1:8002` (`web/vite.config.ts`; `.ts.net` is in
`allowedHosts`). Plain `http://localhost:5173` still talks to `:8002` directly. Each device must be on the tailnet
(Tailscale app signed in, or the machine shared to that person). The Vite dev server (5173) and the API (8002)
must be running; the serve entry survives reboots, they do not.

## Known limits

- **Web Crypto needs HTTPS** (or `localhost`): use the tailnet address above, not a plain IP.
- The encryption key lives per address: logging in on `localhost` and on the tailnet address are separate
  browser storages, so each needs its own login (the key is recovered from the password each time).
- **Forgotten password = old messages lost.** Keys come from the password; there is no reset flow yet.
- **No forward secrecy**: one static key per account. A stolen password + database reads all past messages.
- **One device at a time is fine, many too**: each login unwraps the same key, so every device reads everything.
- The session token is in `localStorage` (an XSS bug could use it, but could not read the non-extractable key).
- Imported (unclaimed) creators have no key, so sponsors can prepare a brief but not message them until a claim flow exists.
- Demo accounts use the seeded public password: fine for the jury demo, never for real data.
