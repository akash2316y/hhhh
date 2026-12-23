# Shortener + Verify + Premium

## Owner + admins: `/settings`
**Shortener settings** – on/off, domain, api key (never shown, stored encrypted), verification time
(1 min – 30 days, or `0` = no verify time: users verify on every link), default tutorial video link,
up to 5 shorteners (failover / rotate), clear (with confirm).
In **🧩 shorteners** every shortener has a **🎥** button: set its own tutorial video. In rotate (and failover) mode the
`TUTORIAL •` button shows the video of the shortener that made that verify link; shorteners without a video use the default one.
**Plan settings** – UPI id, contact (@username / t.me link / user id), free trial length,
premium plans (`7d 49`, `30d 129` …, max 6).

## Protect link (masked verification links)
Owner + admins, `/settings` → shortener settings:
* **🛡 protect** – ON/OFF. ON: verification links (and `/short`) are masked through your Protect API. It switches shortener mode OFF
  (and turning shortener ON switches protect OFF). Your shorteners are still used, but called *through* the Protect API.
* **🛠 protect url** – host of the Protect API, e.g. `https://guard.example.com` (`/protect` is added automatically).
* **🔑 protect api key** – the `mk_...` key made in the Protect admin dashboard. Sent as the `X-API-Key` header, stored encrypted,
  never shown, your message is deleted. Keys expire or can be revoked there: the bot then shows the API's message
  (`API key expired`, `API key revoked`...) in the owner alert and in `/short`.
* Protect can be turned ON only when a shortener (domain + api key), the protect url and the protect api key are all set.
  Removing the url or key (send `0`) switches protect OFF.
* If the Protect API fails for every shortener, users get the file without verification and the owner is alerted (same as a failing shortener).
* `/short <link>` (owner + admins, or reply to a message with a link): protected link when protect is ON, else a normal short link.
* Env (optional, `/settings` wins): `PROTECT_API_URL`, `PROTECT_API_KEY`.
* Clear (in shortener settings) also removes the protect url and api key.

## Links
| Command | Link type | Who can open |
|---|---|---|
| `/genlink`, `/batch` | normal | everyone (non-premium users verify when the shortener is on) |
| `/pgenlink`, `/pbatch` | 💎 premium | premium users, admins, owner only. Others see Buy Premium + Contact |

## Verify flow
1. Shortener ON + a usable shortener → a normal link shows: photo, `Download Link` + `TUTORIAL •`, `💸 BUY PREMIUM 💸`.
2. Verify link = shortened `t.me/<bot>?start=verify_<token>` (token works once).
3. After verifying, the file they asked for is sent automatically.
4. Not asked to verify: owner, admins, premium users, already-verified users (within the verification time).
5. If every shortener fails the user gets the file without verification and the owner is alerted (max once / 30 min).

## Premium (skips verification)
* Users: `/plan` (`/premium`), `/myplan`, `/trial`. Pay by UPI QR → **I paid** → send screenshot. `📞 contact` button on plans.
* Owner and every admin get the screenshot with **Approve / Reject** (decided only once).
* Admins: `/addpremium <user id> <duration>`, `/rempremium <user id>`, `/premiumusers`.

## Env
`ENCRYPTION_KEY` (set once, never change) · `DEFAULT_VERIFY_TIME` (seconds, default 86400).
`pip install -r requirements.txt` (adds `cryptography`, `qrcode[pil]`, `python-dotenv`).
