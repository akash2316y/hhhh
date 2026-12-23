# Auto Post (Approve / Deny)

Target channel par jo bhi naya post aaye, **user session** use detect karta hai, media ke hisaab se link banata hai
aur bot mein sirf do buttons ke saath bhejta hai: **✅ Approve** / **❌ Deny**.

## Flow
1. User session target channel ka new post detect karta hai (albums ko `album wait` seconds tak jama karta hai).
2. Media DB channel mein copy hota hai (copy block ho to download + re-upload fallback).
3. Link banta hai (same format jo `/genlink` aur `/batch` ka hai):
   - 1 item  -> **single** link
   - 2+ items -> **batch** link
   - Images aur files alag-alag link (split ON) ya ek mixed link (split OFF).
4. Reviewer ko card milta hai: caption + link(s) + `Approve` / `Deny`.
5. **Approve** -> publish channel mein caption + link button(s) post hote hain.
   **Deny** -> sirf status `denied`. DB channel ki files aur database record **delete nahi hote**.

## Setup (sab kuch `/settings` -> `📥 auto post` mein)
| Setting | Matlab |
|---|---|
| session | Watch karne wale account ki Pyrogram string session (message turant delete hota hai, DB mein encrypted) |
| target | Jis channel ko watch karna hai (`-100..`, `@username`, t.me link) |
| publish | Jahan approved post jayegi (bot admin ho) |
| reviewers | Approve/Deny card kisko jaye (default: owner) |
| split / images / premium / caption | on-off switches |
| image btn / file btn / footer / album wait | text aur timing |

Zaroori: user account **target channel ka member** aur **DB channel ka admin (post rights)** ho.
Pehle session, target, publish set karo, phir `auto post` ON karo.

Tests: `python tests/test_autopost.py`

## t.me links (caption + buttons)
Post ke caption/text, text-link aur inline URL buttons mein jo **sirf t.me** links hain, user session unhe "click" karta hai:
- `t.me/<bot>?start=<payload>` -> session us bot ko `/start <payload>` bhejta hai, bot jo files bheje unhe collect karta hai
  (`quiet time` tak naya file na aaye to done, ya `max wait` par stop).
- `t.me/<channel>/<id>` (ya `t.me/c/<id>/<id>`) -> us post ka media (poora album) padhta hai.
- Collected files DB channel mein copy hoti hain: **1 file = single link, 2+ files = batch link** (har t.me link ka apna link/button).
- Apne bot ke links, invite (`+`) links aur non-t.me links ignore hote hain.
- Link se koi file na mile to reviewer ko alert jata hai (post ban nahi hota, retry ho sakta hai).
Settings: `t.me links` on/off, `quiet time`, `max wait`.
Note: jo bot verify/force-join maangta hai, uski files session nahi nikal sakta, pehle us account se bot ko ek baar /start karke join kar lo.
