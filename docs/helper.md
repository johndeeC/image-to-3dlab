# Helper machine

A second computer on your Wi-Fi that does jobs for this studio. The studio stays on your
Mac; a PC with a fast graphics card draws the picture and sends it back.

Today a helper does one job: **text to picture with FLUX.2 [klein] 4B** (and its Light
version). More jobs come later.

**Read this first.** On plain Wi-Fi, what travels between the two computers is *signed*
but *not hidden*. Nobody on the network can change a job or a picture, or pretend to be
either computer. But somebody on the same network could read your prompts and see your
pictures as they pass. Use it on a network you trust. Hiding the traffic is a later step.

## Set it up

You need the studio installed on both computers. On the helper, FLUX.2 [klein] must be
installed from **that computer's own** Setup & Status page. The helper never downloads
anything by itself.

1. **On the Mac**, open Setup & Status and find **Helper machine**.
2. Switch on **Listen for helpers**. It shows an address, like `http://192.168.1.84:8778`.
3. Press **Add a helper**. It shows a **one-time key**, once. It stops working after ten
   minutes if nobody types it in.
4. **On the helper**, in the studio's folder, run `lab helper pair` (Windows) or
   `./lab helper pair` (Mac, Linux). Type the address, then the key. The key stays hidden
   as you type.
5. Still on the helper, run `lab helper`. Leave that window open. Ctrl+C stops it.
6. Back on the Mac, press **Test**. It sends a small file there and back.

Now Create's picture settings have **Run on**: This Mac, the helper's name, or Whichever
is free. *Whichever is free* uses the helper when it is connected, idle and has the picture
engine; otherwise this Mac.

Other commands on the helper:

| Command | What it does |
|---|---|
| `lab helper status` | Who this computer helps, and what it has installed. |
| `lab helper address http://192.168.1.90:8778` | The Mac's address changed. No new key needed. |
| `lab helper forget` | Deletes the key kept on this computer. |

On the Mac, **Forget this helper** stops its key working at once.

To let a helper run fewer engines than it has installed, set `I3D_HELPER_ENGINES` on the
helper before starting it, for example `flux,test`.

## What you see

| On screen | What it means |
|---|---|
| Waiting for *name* | The job is offered. The helper has not started it yet. |
| On *name*: starting | The helper has it and is loading the model. |
| On *name*: step 6 of 8 | The helper is drawing. |
| Bringing the files back | The picture is on its way to the Mac. |
| *name* stopped answering | Nothing heard from the helper for a minute. It may come back. |
| Lost touch with *name*. Nothing was saved. | Three minutes of silence. The job is over. |

When a helper is lost the studio **asks** what to do: try again on it, or draw on this Mac.
It never reruns a job by itself.

Cancel works as usual. The helper hears of it within a couple of seconds and stops the
engine.

A picture job on a helper does **not** take the Mac's "one heavy job at a time" slot. That
rule protects the Mac's memory, and nothing of this job runs on the Mac. Each helper does
one job at a time.

## What the record says

A picture drawn on a helper gets the same `.provenance.json` as any other, with one more
part:

```json
"ran_on": { "helper": "Den PC", "platform": "nvidia", "system": "windows", "engine_seconds": 6.4 }
```

The licence text is always the Mac's own (`provenance.LICENSES`), never copied from the
helper. The helper's runner writes its own record too, and the Mac compares the two: the
model, its files, the licence, the prompt and the settings. If any differ, the picture is
saved as **unverified** and `ran_on.differs` lists what did not match.

`model.runtime` names what really drew it: `stable-diffusion.cpp (CUDA)` for an NVIDIA
helper, not Metal.

## How it is kept safe

**The helper calls the Mac.** The helper opens no port. It asks the Mac "any work?", and
the Mac holds the question for up to 25 seconds before answering "none".

**The Mac gets a second door, only when switched on.**

- Its own port, 8778. The studio stays on `127.0.0.1:8777` and never faces the Wi-Fi.
- Bound to the Mac's own home-network address (10.x, 172.16-31.x or 192.168.x). Never
  `0.0.0.0`, never a public address. If the Mac is not on such a network, the switch
  stays off and says why.
- Its own small handler. It serves **no files at all**: there is no code in it that reads
  a file from disk. Anything but its six routes answers 404.
- It answers only callers from the home network, and turns away anything a web browser
  sends (an `Origin`, a cookie).
- The studio's key opens nothing on the helper door. A helper's key opens nothing in the
  studio.

**Its six routes**, all under `/helper/v1/`:

| Route | What it is for |
|---|---|
| `POST hello` | Pair, or start a session after a restart. |
| `POST work` | "Any work?" Held up to 25 s. |
| `POST jobs/<id>/progress` | "Still here, on step 6 of 8." Also how the helper learns of a cancel. |
| `GET jobs/<id>/in/<slot>` | Fetch one input file. |
| `POST jobs/<id>/out/<slot>` | Send one result file. |
| `POST jobs/<id>/done` | The last word: every result's size and SHA-256, or why it failed. |

**A job is not a command.** It is an engine name, checked options, and input files named
only by slot, size and SHA-256 (`image_to_3dlab/helper_engines.py`). The helper checks
every job again with its own copy of the rules, refuses engines that are not installed
there or not on its own list, and builds the command line itself with the engine's own
code. Nothing the Mac sends is run, used as a path or used as a file name. Both computers
name their own files.

**Results come back into fixed slots.** Each slot has a size limit that is checked against
the stated length *before* a byte is read, then the SHA-256 is checked, then the content:
a picture must be a PNG that opens, a record must be a JSON object.

**The helper never downloads.** It runs only what is installed on it, with
`HF_HUB_OFFLINE=1`. BRIA RMBG-2.0 stays unloaded, as everywhere in this repo.

## The signing scheme

This is the part to review. It uses only Python's standard library: `hmac` with SHA-256,
`hmac.compare_digest`, `secrets`. Code: `image_to_3dlab/helper_auth.py`.

**The key.** 26 characters from a 32-letter alphabet (Crockford base32: no I, L, O, U),
made with `secrets.choice`. That is 130 bits. It is shown once on the Mac, typed once on
the helper, and kept on both (`output/.helpers.json` on the Mac, `output/.helper-worker.json`
on the helper, both owner-only, both dotfiles the studio never serves). **It is never sent.**

**The helper's id** is the first 16 hex digits of `HMAC-SHA256(key, "AFH1 helper id")`.
It travels in the open and says which key to check with. It does not help anyone guess
the key.

**A request** carries seven headers:

| Header | Value |
|---|---|
| `X-Helper-Id` | the helper's id |
| `X-Helper-Session` | the session name from `hello`, or `-` on `hello` itself |
| `X-Helper-Counter` | a number that goes up by one each request; `0` on `hello` |
| `X-Helper-Nonce` | 16 random bytes, in hex, new each request |
| `X-Helper-Time` | Unix time in whole seconds |
| `X-Helper-Body` | SHA-256 of the body, in hex |
| `X-Helper-Signature` | the code, below |

The code is `HMAC-SHA256(key, text)` in hex, where `text` is these ten fields, one per
line (joined with `\n`, no trailing newline), in this order:

```
AFH1
request
<helper id>
<session>
<counter>
<nonce>
<time>
<METHOD>
<path>
<body sha-256>
```

Every field is checked against a strict shape first (hex of a fixed length, digits, `GET`
or `POST`, a path under `/helper/v1/` with no query string), so no field can contain a
newline and pass for two.

**An answer** carries `X-Helper-Time`, `X-Helper-Body` and `X-Helper-Signature`. Its code
is made the same way from these nine lines:

```
AFH1
answer
<helper id>
<session>      (the request's)
<counter>      (the request's)
<nonce>        (the request's)
<time>         (the Mac's)
<status>
<body sha-256>
```

The helper checks an answer using the session, counter and nonce **it sent**, not values
read from the answer. So an answer only passes for the one request it was made for.

**What is refused, and why it fails:**

| Attack | Why it fails |
|---|---|
| Wrong key, or no key | The code does not match. Compared with `hmac.compare_digest`. An unknown helper id is checked against a throwaway key, so it takes as long as a known one. |
| Body changed on the way | The body's hash is a signed field, and the body read is hashed and compared to it. |
| A request sent again (replay) | Its counter is not higher than the last one seen in that session. |
| A `hello` sent again | Its nonce is remembered for as long as its time stamp would pass. |
| A request held back, sent late | Its time stamp is more than 120 s from the receiver's clock. |
| An old answer played back to the helper | It was signed over another request's counter and nonce. |
| A request handed back as an answer (or the reverse) | Line two is `request` or `answer`. One never verifies as the other. |
| A request moved to another route | The method and path are signed. |
| A fake Mac | It cannot sign an answer. The helper acts on no answer that fails the check. |
| Guessing | 130 bits. And after 10 refused requests in a row from one address, that address is not listened to for 5 minutes. |

**Order of checks on the Mac**, for every request:

1. The path is one of the six routes, with the right method. Otherwise 404. Nothing about
   keys is looked at yet.
2. The caller's address is on the home network. Otherwise 403.
3. No browser headers. Otherwise 403.
4. The address is not locked out. Otherwise 429.
5. The headers have the right shapes and the code matches. Otherwise 401, with an empty
   body, and one more strike against that address.
6. The time stamp is within 120 s. Otherwise a *signed* 409 `{"error": "clock"}`.
7. The session is the live one and the counter is new. An unknown session gets a *signed*
   409 `{"error": "session"}` (the studio restarted: say hello again). A used counter gets
   401 and a strike.
8. Only now is the body read, and only up to the limit for that route. It is hashed and
   compared to the signed hash. Otherwise 401 and a strike.

So a stranger never makes the Mac read a body, and never gets a signed word back.

**Sessions.** `hello` opens one: the Mac answers with 16 random bytes as the session name.
Sessions and counters live in memory. After the studio restarts there is no session, so
an old request fits nowhere. Each "seen before?" check and the note that follows it happen
under one lock, so a copy racing the real request cannot slip between the two.

**Pairing.** The first `hello`, from `lab helper pair`, says `"pair": true`. A key pairs
once. A second computer with the same key is refused, and the first one's session is left
alone. Be clear about the limit, though: whoever holds the key can sign as that helper.
The key is the whole secret. If you think it leaked, press **Forget this helper** and add
it again.

**Lockout is by address**, not by helper. A helper's id travels in the open, so locking
by id would let anyone lock the real helper out.

### What this does not do

- **It does not hide anything.** Prompts, pictures and progress are readable on the
  network. A locked channel (TLS) is a later step.
- **It does not stop someone already between the two computers from blocking traffic.**
  They can make jobs fail. They cannot change them or read the key.
- **A forged "stop" cannot kill a job**, but real silence does: the helper gives up after
  three minutes without a good answer, as the Mac does.
- **The key file is as safe as the account it sits in.** On Windows it relies on the
  user's own folder permissions.

## Not built yet

Picture edits (backs, brush), moves, 3D engines, a locked channel, TRELLIS.2 on the PC,
and helpers on the canvas. Qwen-Image runs on this Mac only for now.

## Trying it on one machine

Set `I3D_HELPER_HOST=127.0.0.1` before starting the studio and the helper door opens on
loopback instead of the Wi-Fi. Then pair a second copy of the studio's folder with
`http://127.0.0.1:8778`. Loopback is only ever used when you name it like this.
