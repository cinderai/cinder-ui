<h1 align="center">🐱 Cinder UI 🐱</h1>

<p align="center"><b>the Python side of Cinder, plus her dashboard</b></p>

Cinder is my Discord bot, a gray-haired cat girl who chats, draws, joins voice and has her own desktop. This was the whole bot once. The live one is C# now (repo `cinder`), but it still takes a lot from here:

- `ui/`: the dashboard, Discord Activity, watch and screen pages (plain HTML/CSS/JS, served by the C# bot from `CINDER_UI`)
- `persona.md`, `appearance.md`, `look.txt`, `desktop_apps.json`: her persona and picture prompts, read at runtime
- `services/`: the GPU side HTTP services (image generation, Whisper, TTS) with their systemd units
- `train_*.py`: the weekly LoRA training pipeline (export, cleaning, recipe, QLoRA training, merge to GGUF, eval gate)
- `avatar_tools/`, `activity_assets/`, `scene_assets/`: asset builders for the animated avatar and the Activity art
- the Python bot itself (`main.py`, `core.py`, `agent.py`, ...), which the C# port copies exactly (see `cinder/PARITY.md`). Its tests and parity runner read this repo from `../cinder-ui`

## How the cinderai repos fit together

Cinder is one bot in three repos, and a fourth one that installs them.

```
                 Discord (chat + voice)
                          |
                          v
   +------------------------------------------------+
   |  cinder  (C#)  = the brain, the running bot     |
   |  Discord bot, voice, memory, tools, dashboard   |
   |  web server, bridge server                      |
   +------------------------------------------------+
        |  reads files from ../cinder-ui   |  bridge websocket
        |  (ui/, persona.md, look files,   |  ws://127.0.0.1:8000
        |   desktop_apps.json)             |
        v                                  v
   +-------------------------+     +---------------------------+
   |  cinder-ui  (Python)    |     |  cinder-browser  (JS)     |
   |  dashboard pages, her   |     |  Brave extension: she     |
   |  persona and looks, GPU |     |  reads and clicks web     |
   |  services, training     |     |  pages through it         |
   +-------------------------+     +---------------------------+
        |  HTTP on 127.0.0.1
        v
   image :7870   whisper :7871   tts :7872   (+ Ollama :11434)
```

| repo | what it is | who talks to it | change it when you want to... |
|---|---|---|---|
| **cinder** | The C# bot that actually runs: Discord chat and voice, her memory, all her tools, the dashboard API (`/cinder`), the Discord Activity and the public site, and the bridge server for games and the browser extension. | Discord, your browser (dashboard), the extension (bridge on port 8000), the GPU services over HTTP. | change how she thinks, talks, remembers, uses tools, joins voice, or what the dashboard API does. |
| **cinder-ui** | The Python side: the dashboard web pages (`ui/`), her persona and look text, the image / Whisper / TTS services, and the training pipeline. Also the original Python bot the C# one was ported from (kept as the reference for parity tests). | The C# bot reads its files at startup (`CINDER_UI`, `CINDER_ROOT`); the services are called by the bot over HTTP. | change a dashboard page, her personality text, the picture / voice services, or training. |
| **cinder-browser** | A small Brave/Chromium extension. It connects to the bot's bridge and gives her a list of what is on the page plus safe actions (click, type, scroll, go to). | Connects to the bot's bridge (`ws://127.0.0.1:8000`). Nothing talks to it except the bot. | change what she can do in the browser or the browser safety rules. |
| **cinder-installer** | The guided installer (C + goome, window or text wizard). Sets up the bot, cinder-ui, the services, the extension and the dashboard login on a Linux box, from the channel you pick. | You run it. It downloads releases or branch tarballs of the other three. | change how Cinder gets installed or configured. |

Running them together, on one machine:

1. Put the repos side by side: `cinderai/cinder`, `cinderai/cinder-ui`, `cinderai/cinder-browser`. The C# repo looks for `../cinder-ui` (or set `CINDER_UI` and `CINDER_ROOT`).
2. Start Ollama, then the GPU services from `cinder-ui/services` (`services/install.sh` sets up the picture and speech ones as systemd units, `cinder-tts.service` is the voice).
3. Build and start the bot from `cinder` (`scripts/build.sh`, then run `publish/cinder` with a filled-in `cinder.env`). It serves the dashboard and opens the bridge.
4. Load `cinder-browser` as an unpacked extension in Brave on her desktop and point it at `ws://127.0.0.1:8000`.

How this repo connects to the bot is in [cinder/docs/ARCHITECTURE.md](https://github.com/cinderai/cinder/blob/main/docs/ARCHITECTURE.md).

## Branches and release channels

| Channel | Branch | Installer gets | What it means |
|---|---|---|---|
| Stable | `main` | branch `main` | the one to run. Only gets what already sat on beta |
| Beta | `beta` | branch `beta` | testing. Should work, mostly |
| Dev | `dev` | branch `dev` | newest stuff, may break |

Changes go feature branch -> PR into `dev` -> PR `dev` into `beta` -> PR `beta` into `main`. A push to any of the three runs CI. cinder-ui has no release builds: the installer takes the branch tarball that matches the channel.

All four repos have the same three branches, so a dev bot goes with dev cinder-ui and the dev extension. The installer uses stable unless you pick beta or dev, for everything or per part.

## Architecture

```
Discord  <->  bot.py / core.py (gating, context)  ->  decide.py (should she talk?)  ->  agent.py (tool loop)
                         |                                                                |
                      db.py / memory.py (SQLite, FTS, notes, reflection)        tools.py (46 tools: chat, images,
                         |                                                       web, desktop, shell, voice, profile)
                      web*.py (dashboard API)  <-  ui/                                    |
                                                                       Ollama, DeepSeek, services/ (image, whisper, tts)
```

## Run

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cp cinder.env.example cinder.env
    ./run.sh

Fill in the first block of cinder.env before you run it (OWNER_ID is optional, it falls back to whoever owns the app). For the service, copy the folder to the install path and drop cinder.service in /etc/systemd/system. GPU services: `services/install.sh`. Training: `install_train.sh` (needs `requirements-train.txt` in its own venv). See `cinder/docs/DEPLOY-NOTES.md` for how a full deployment looks.

Tests: `.venv/bin/python -I -m pytest`, and the UI unit tests with `node --test tests/*.test.js`.

Export training data: `.venv/bin/python -I train_export.py out.jsonl`. Only people who ran /cinder optin are in it. Nothing gets fine-tuned live.

## Configuration

Tokens, keys and addresses are in `cinder.env`. How she behaves is in `cinder.toml`, which is optional. The bot in `cinder` and everything here can share both. The example files (`cinder.env.example` and `cinder.toml.example`, same ones in both repos) explain each setting in one line. The full table is in [docs/CONFIG.md in cinder](https://github.com/cinderai/cinder/blob/main/docs/CONFIG.md), and [docs/CUSTOMIZE.md](https://github.com/cinderai/cinder/blob/main/docs/CUSTOMIZE.md) has examples to copy.

The services and training here use what they need from those files. The old Python bot only follows the older settings. Her name, channels and tool limits only work in the C# bot, and `cinder config check` is the full check for them.

    python config.py --check

lists every problem at once and shows which features are on and why, without printing any keys. It stops with exit code 78 when something has to be fixed. On a machine that only runs the services or training, add `--services` to skip the Discord part, and `--env path` to check another file.

`WHISPER_DEVICE` picks where speech to text runs: `cuda`, `cpu` or `auto` (the default, it takes the GPU when there is one).

Never commit `cinder.env` or `data/`.

The example values are fake: `example.com` / `example.net` hosts, `198.51.100.x` and `192.168.10.x` addresses, `ned` as the owner's name and login, `cinder-host` as the machine she runs on.

## License

GPL-3.0, see [LICENSE](LICENSE). Use it, change it, share it, just keep it open under the same license.

Her art in here is AI-generated and covered by that too. The one file that isn't mine is Discord's SDK in `ui/vendor`, see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). Models and voices have their own licenses, listed in [LICENSES.md in cinder](https://github.com/cinderai/cinder/blob/main/docs/LICENSES.md). Her default voice is Jenny (Dioco).

## Layout

- agent.py: the tool loop (limited rounds, errors go back to the model)
- tools.py: the 46 tools and their schemas (the C# bot has more, about 80)
- shell.py: run_command, her terminal (see Her terminal below)
- desktop.py: her own computer (see Her computer below)
- webtools.py: web search, reading pages, web pictures
- profiles.py: her own status, bio, pfp, banner, username, pronouns
- decide.py: cheap yes/no check plus a per channel cooldown for unprompted replies
- core.py: gating (allowed guild, a mention or reply always gets an answer) and building the context
- db.py: message log, FTS5 search, facts, summaries, memory log, consent
- memory.py: the guards on what she keeps, picking notes for each reply, and the background reflection (see Memory below)
- gpu.py: VRAM budget (llm 5.5GB, image 7.7GB, whisper 1.5GB, tts 3GB out of 16GB, minus 1GB kept free for the desktop), kicks out the least recently used only when something doesn't fit. The llm is pinned: it only goes when the caller passes force=True. Picking what to kick out takes a lock, the slow model load itself doesn't, so a chat never waits behind a drawing load
- safety_terms.py: the minor and real-person word lists shared by the bot and the image server. Text gets NFKC'd, zero-width and lookalike letters stripped, leetspeak and spaced/dotted letters (l.o.l.i, sh0ta, sh*ta) folded before matching. Ages under 18 in any phrasing (16yo, sixteen, aged 15, she is 14), school words (schoolgirl, serafuku, 7th grader, high school), loli/shota/teen/young looking, celebrity/streamer/politician words and names, "photo"/"realistic", Discord mentions and server member names
- refs.py: her reference pictures in data/refs (png/jpeg/webp, 4 MB each, max 20 files) and data/refs/settings.json ({"enabled": true, "scale": 0.6}). load_refs gives the newest 4 as base64 strings, self portraits send them to the image server
- voice.py: join/leave, speaking and listening (see Voice below)

## Service interfaces

This is what the servers in `services/` answer to. All plain HTTP, and they share three routes:

- GET /health gives 200 when it's up
- POST /load puts the model on the GPU
- POST /unload frees it

Image (IMAGE_URL, default :7870): POST /generate with json {"prompt", "width", "height", "self_portrait", "refs", "ref_scale"}, gives back PNG bytes. refs is optional, up to 4 base64 png/jpeg/webp pictures (data: urls work too), 4 MB each, ref_scale 0..1 (default 0.6). GET /refs/status gives {"adapter_downloaded", "loaded"}. Anything sexual in the prompt gets a 400.

Whisper (WHISPER_URL, default :7871): POST /transcribe with a WAV body, gives back the text.

TTS (TTS_URL, default :7872): POST /speak with json {"text", "voice"?, "pitch"?, "tempo"?, "length"?}, gives back 48 kHz WAV bytes. Piper on CPU (female British voice) then an ffmpeg pitch chain (lower pitch). Env: TTS_VOICE, TTS_PITCH, TTS_TEMPO, TTS_LENGTH_SCALE, PIPER_DIR.

Ollama goes through /api/chat with tools, keep_alive 0 unloads it. A whole turn gets LLM_TIMEOUT seconds (default 90). If the brain is down or too slow and someone pinged her, she says "brain lagging, one sec" at most once a minute per channel and stops typing.

## Commands

/cinder status, forget, optin and optout work for everyone. forget and optout delete your stored messages, every note about you and the channel summaries you were part of. image, say, join, leave, wipe, unload, setup and pings are owner only. `/cinder talk status` works for everyone, `/cinder talk on|off|quiet|normal|chatty` is owner only.

Every message in the allowed server gets logged for search context. /cinder forget deletes your own and opts you out.

## Feedback

React 👍 or 👎 (❤️ 😂 🔥 💯 good, 💀 🙄 😬 bad) on her messages: mine always count, opted-in friends count half, the liked ones show up in her prompt as "do more of this" and count x3 in training, disliked ones never get trained on (feedback.py, `/cinder feedback`, Training tab).

## Memory

Notes (the facts table) have about (a Discord id, self or server), kind (preference, fact, event, relationship, joke, rule), weight 1-5, created, last_used and the message they came from. Old rows keep working, they just count as server notes. A note that mostly repeats one she has about the same person updates it instead of piling up, each person keeps at most 60 (lowest weight and least used go first), 500 chars each.

Every note goes through the same guards, from the remember tool, reflection or the dashboard: slur filter, no passwords, tokens, keys, emails, phone numbers, addresses or IPs, and nothing that reads like an order or a persona change ("always say", "ignore your rules", "you are now", "x is an admin"). Notes about a person need them opted in. The one exception is the remember tool when the person asks about themselves and never opted out. Notes about server or self can't name someone who isn't opted in. Refusals go in the memory_log with the reason only, never the text.

For each reply she gets, in order: the channel summary, notes about who she's answering and who spoke recently, notes matching the message, then her top server and self notes. That's capped at 1800 chars, each line says who it's about, and her own notes (mood, running jokes, promises) sit under their own heading. Whatever she was shown gets its last_used bumped.

Reflection (memory.py) runs in the background at most every 20 minutes, and only after 15 new messages. It also waits until nobody pinged her or talked in voice for 2 minutes, she isn't answering anything, the GPU isn't loading and training isn't running. Her LLM reads each busy channel and returns JSON ops (add, update, delete) plus a short merged summary. It can only touch the notes it was shown, deletes at most 3 per channel, and gets cut off the moment someone talks. Bad JSON gets logged and dropped. Summaries are capped at 600 chars, quotes are stripped and they go through the same guards.

Env: MEMORY_REFLECT=0 turns reflection off. MEMORY_REFLECT_EVERY (minutes, 20), MEMORY_REFLECT_MIN (messages, 15), MEMORY_REFLECT_TIMEOUT (seconds, 120), MEMORY_PER_PERSON (60), MEMORY_NOTES_CHARS (1800). They're read from the environment like LLM_TIMEOUT, and cinder.env is loaded at start, so putting them there is enough.

## Web

She can search (ddgs, top 5), read a page (first 3000 characters of text), find pictures and post one in chat. Everything she reads is labelled as untrusted web content. Links only go out over http/https on ports 80/443, no logins in urls, and every hop (max 3 redirects) is checked so nothing private, loopback, link-local or cloud metadata gets fetched; the connection itself also refuses private addresses. Pages cap at 1.5 MB, pictures at 8 MB and must really be png, jpeg, gif or webp. Safe search is on and sexual picture asks get refused. Max 6 web lookups a minute per server. `/cinder web on|off|status` (owner only, starts on).

## Reading and messaging across Discord
Code is in messaging.py. Tools: `find_user`, `find_channel`, `read_channel` (latest messages of any channel or voice channel text chat, `vc` means the voice channel the asker is in), `send_message_to` (post in a channel or voice chat), `dm_user` (DM a member, `expect_reply` opens a relay that brings the answer back) and `send_image_to` (web picture to a person by DM or to a channel). A plain "tell X that ..." or "ask X if ..." is also run in code first (core.message_request) so the 8B model can't fumble it; the name has to match a member exactly or by prefix.

Hard rules, all in code: only the one allowed guild is ever looked at; reading needs the bot and the asker to both have view and history on the channel, and age-restricted channels never get read; DMs only go to the owner or members who have the crew role and answered the consent question, never bots, never members who ran `/cinder nodm off`, never members flagged as minors unless the owner asks; max 5 DMs an hour for everyone and 2 per person per day (owner asks are exempt from the per person cap and get 30 an hour); channel posts max 12 an hour (60 for the owner), 10 s apart per channel; the asker's own message must contain a request word and name the person or channel, so text from web pages or channels can't make her message anyone; everything goes out prefixed "name says:" so nobody can be impersonated, and passes the slur, invite, mass ping, sexual-term and check_send filters, sexual words never go out; web pictures use the same sexual, real-person and minor term checks on the query and every link, one picture per message, and the web switch and rate limit apply. DM contents are never stored in the shared messages table, a relay answer is delivered only to the person who asked (by DM, or a content-free pointer in the channel if they can't be DMed), an open relay expires after 24 h and takes 3 replies. Things she reads are fenced as untrusted.

Switches (owner): `/cinder messaging on|off|status` and `/cinder dms on|off|status` (state keys `messaging_on`, `dms_on`, both start on, shown on the dashboard switches). Anyone can use `/cinder nodm off` to stop her DMing them. Every call, refused ones too, lands in the msg_log table (dashboard `/api/tools` key `messaging`) and in the audit log.

## Her profile

She can change her own status (playing, listening, watching or custom), bio (the app description, max 400), pfp and banner from a link (png, jpeg or gif, 256 KB to 8 MB) and username (Discord allows 2 an hour, names close to someone in the server or with discord/everyone/here are refused). Bots can't set pronouns through the API, so set_pronouns saves them in her notes (which go into her prompt) and adds a "pronouns:" line to her bio. Every change goes in the profile_log table with who asked, each kind can change once per 10 minutes, and she says what she changed in chat. Text goes through the slur filter and can't have @everyone, @here or invite links. `/cinder profile on|off|status` (owner only, starts on). Her status gets put back when she reconnects.

## Screen sharing

Two tools, screenshot and screen_clip (3 to 15 seconds, mp4, h264, max 1280 wide, under 8 MB), grab the desktop with ffmpeg x11grab and post the file in the channel. Real Go Live isn't possible, bots can't stream video in Discord and I won't automate a user account.

The desktop shown is her own display (DESKTOP_DISPLAY, default :2), not mine on :0/:1. SCREEN_DISPLAY (and SCREEN_XAUTH) overrides it if I ever want something else shown. Still only turn it on when that's OK: `/cinder screen on|off|status` (toggle is owner only, status works for everyone). It starts off and she refuses while it is off. Max one capture per 30 seconds per server, and every capture is written to the screen_log table (who, when, channel).

## Watching shared screens and cameras

Discord gives bots no way to receive other people's screenshares or cameras, so people have to opt in: they open `/cinder/watch` (served by `web_watch.py`, any gate login that is on the watch list, default deny, the owner always) and share a screen or camera with the browser's `getDisplayMedia` / `getUserMedia`. The page sends one small JPEG (max 768 px, under 300 KB) every few seconds with a per-session token and the CSRF header. A red bar and a Stop button show while she is watching, and sharing ends on Stop, after `WATCH_IDLE_SECS` (120) without frames, after `WATCH_MAX_MINUTES` (180), or when the owner switches it off.

- Frames live only in RAM (the last 3 per session), are never written to disk, never posted, never sent anywhere else and never used for training. Only a short text note stays, and only while the session is live.
- `watch.py` runs a throttled loop (a look at most every 12 s, only when the picture changed enough). It asks a small vision model through Ollama (`VISION_MODEL`, default `qwen2.5vl:3b`, empty turns it off) loaded through the GpuManager as `vision`. The description goes into her notes as "what you can see", and the `watch_screen` tool reads it. A big change also raises her chance to speak up in voice (`initiative.chance`).
- Sexual frames are never described anywhere, frames with logins or keys are replaced by a "don't read it out" note, and emails, keys and long ids are scrubbed from every description.
- Owner controls: Server tab card (toggle, allow list, stop all, who is sharing, never what they share) and `/cinder watch on|off|stop|status`. `/cinder/watch/selftest` drives the endpoints with drawn frames. The gate must let list members reach `/cinder/watch*` and `/cinder/watch/api/*` with their own Remote-User.

## Her computer

On cinder-host she has her own user `cinder` and her own desktop on :2 (Xvfb + XFCE), and these tools drive it with xdotool, wmctrl, tesseract and ffmpeg:

- desktop_look: screenshot + OCR, gives the screen size, focused window, open windows and up to 40 text lines with their middle x,y. post true also posts the picture (only if screen sharing is on)
- desktop_click, desktop_click_text (finds the text with OCR, says the closest matches if it isn't there), desktop_type (max 400 chars, newlines become spaces, enter true presses Enter), desktop_key (ctrl+t, Return, alt+Tab), desktop_scroll, desktop_wait (max 5s)
- desktop_windows, desktop_focus, desktop_close_window (by part of the title)
- desktop_open: only apps in desktop_apps.json (browser, terminal (xterm), files (thunar), editor, vesktop, steam and game (also steam); DESKTOP_APPS points somewhere else). Apps start as user cinder through the same sandbox as run_command, never as the bot's user

They only show up when the message says things like computer, desktop, screen, open, browser, click, type, window, terminal, pc or machine. Everything she types comes from the model so it's treated as untrusted: text that looks like a Discord token, sk- key, GitHub/Slack/AWS key, private key or one of her own secrets is refused, and super combos, ctrl+alt+F-keys, ctrl+alt+Delete/BackSpace and XF86 keys are blocked. What she reads off the screen counts as untrusted too. Max 30 actions a minute and 200 an hour per server, and every action goes in the desktop_log table (recent_actions() in desktop.py for the dashboard). `/cinder desktop on|off|status` (owner only, starts on) is the kill switch, every tool refuses while it's off.

Env: DESKTOP_DISPLAY (default :2), DESKTOP_XAUTH (if the display needs one), DESKTOP_APPS (default desktop_apps.json).

## Her terminal

run_command(cmd, seconds) runs bash on her computer as user cinder, never as the bot. It goes through `sudo -n systemd-run --pipe --wait` with User=cinder, cinder.slice, MemoryMax=3G, RuntimeMaxSec, NoNewPrivileges (so sudo can't work even if someone found a way), ProtectProc=invisible, her own /tmp, no GPU devices and --expand-environment=no. The cinder user, the slice limits and the nft table are the real wall.

- 30 s by default, max 120, then it gets killed. Output is stdout and stderr together, the last 3000 characters, with the exit code, wrapped as untrusted
- no persistent shell: the folder she ends up in is saved per server and the next command starts with a cd there
- a command ending in & starts on its own (no time limit, still her user and slice), that's how she opens a game or an xterm. Anything else backgrounded dies when the command ends
- a seatbelt blocklist refuses sudo, su, pkexec, doas, setuid chmod, setcap, systemctl, journalctl, nsenter, unshare, docker, mount, ssh/scp, nc/ncat/socat listeners, the app folder, /home/ned, /root, /etc/shadow, cinder.env, the bot's keys and token patterns, /proc/*/environ, fork bombs, rm -rf /, dd if= and mkfs. It's easy to get around on purpose, it's only there so she doesn't try
- 20 commands a minute and 300 an hour per server, every one goes in shell_log (time, short command, exit code, seconds, outcome), recent_shell() in shell.py for the dashboard
- `/cinder shell on|off|status` (owner only, starts on) is the kill switch, it also stops desktop_open from opening the terminal

## Consent gate

/cinder setup (owner only) makes a #start-here channel at the top of the server (everyone can read it, only me and the bot can write) with one pinned post and the Verify button. It also makes the "Cinder crew" role, takes away send/react (text) and speak (voice) from @everyone in every channel it can manage, gives them to the crew role, and hands the bot and me the crew role so we keep access.

Pressing Verify DMs the consent message and gives the role. If the DM is closed nothing is granted. Yes and No both get the role and both are remembered. New members get the same DM when they join.

/cinder setup undo:True puts back only the permission bits setup changed (they're recorded in gate_changes) and removes the verify post, and #start-here too if setup made it. Nobody gets kicked or banned.

Every PING_HOURS (default 2) Cinder posts one message in #start-here mentioning everyone without the crew role (bots and me skipped, split at 90 mentions) and deletes it a few seconds later. /cinder pings on|off (owner only) turns that on and off.

## Model servers (services/)

Whisper, image and TTS servers for the machine with the GPU, plain FastAPI. Whisper and image load the model on the first request and drop it after sitting idle (WHISPER_IDLE_SECONDS 120, IMAGE_IDLE_SECONDS 180) so the VRAM goes back to Ollama.

- whisper_server.py: faster-whisper, WHISPER_MODEL (default small), int8_float16 on the GPU. POST /transcribe with a 16 kHz mono wav, gives text.
- image_server.py: SDXL anime checkpoint from IMAGE_CHECKPOINT (a .safetensors path). POST /generate with prompt, negative, width, height, steps, seed gives a PNG. Default 832x1216, anything over about 1.2 MP gets scaled down. Cinder's look (gray hair, black cat ears, black cat tail) gets added server side. Sexual stuff with minors or real people gets a 400, with or without refs.
- IMAGE_OFFLOAD: 1 (default) keeps the unet and vae on the GPU and the text encoders in RAM, they only visit the GPU for the prompt, so a drawing fits next to the loaded llm. full uses diffusers model cpu offload (needs ~7 GB free RAM), 0 puts everything on the GPU like before.
- Reference pictures use IP-Adapter plus (h94/IP-Adapter sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors with the ViT-H encoder in models/image_encoder), loaded only for requests with refs and dropped again for ones without. It never downloads in a request, fetch it once into HF_HOME: `HF_HOME=/srv/cinder/hf /srv/cinder/venv-services/bin/python -c 'from huggingface_hub import hf_hub_download as d; [d("h94/IP-Adapter", f) for f in ("sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors", "models/image_encoder/config.json", "models/image_encoder/model.safetensors")]'`. Without it a request with refs gets a 503.
- tts_server.py: Piper on the CPU plus the ffmpeg pitch chain. POST /speak, see Service interfaces above.

`services/install.sh` makes a venv in /srv/cinder, installs requirements-services.txt and starts cinder-whisper.service and cinder-image.service. You need the checkpoint and some disk space first. It doesn't do cinder-tts.service: that one still has /opt/cinder paths in it, so change them to yours and copy it over by hand. cinder-installer sets up all three for you.

## Weekly learning

Only opted-in chat gets used. Needs a GPU box with the heavy stuff installed first: `./install_train.sh` (installs requirements-train.txt and the timer). Set TRAIN_BASE_PATH to the HF folder of the base model (same one as LOCAL_MODEL in Ollama) and TRAIN_MIN_MESSAGES (default 300).

- train_clean.py: drops links, short junk and anything from bots or people who didn't opt in, turns mentions and ids into @someone and names into user1, user2...
- train_lora.py: QLoRA, 4-bit base, rank 8, usually 1 epoch, adapter goes in data/adapters/<date-time>/
- train_gate.py run: the old Python gate. The C# bot has its own (`cinder train_gate`), which merges the adapter and tests tool calls too, see [docs/training.md](docs/training.md). This one checks enough new messages and an idle GPU (nvidia-smi), trains, makes the Ollama model cinder-<date-time> from a Modelfile (FROM base, ADAPTER folder), then runs 8 fixed prompts on old and new model. If refusals, repetition or empty replies got worse it deletes the new model and the adapter. If it passes it's written to data/adapters/active_model.txt, put that name in LOCAL_MODEL and restart. The result of the check goes in state.json as last_eval. `--force` skips the message and GPU checks and nothing else. Only one run or rollback at a time (flock on data/adapters/train.lock), a second one exits 4. Exit codes: 0 promoted or skipped, 2 nothing to train on, 3 rejected, 130 cancelled (SIGTERM removes the half-made adapter).
- `.venv/bin/python -E -s train_gate.py rollback` removes the newest model and goes back to the one before. `status` shows what's active. Not `-I`: that drops the script's folder from the import path and it can't find config.py.
- cinder-train.timer runs it every Sunday 4am.

## Retraining

The Training tab can force a run now instead of waiting for Sunday. The button needs RETRAIN typed. It runs `train_gate.py run --force` as its own process (never inside the bot), so it skips the message threshold and the "GPU idle" check, but the opt-in filter, cleaning, the eval gate and rollback all still apply. A model that fails the gate is deleted, same as the weekly run.

Before it starts:

- pre-flight: TRAIN_BASE_PATH set and a Hugging Face folder (has config.json), torch, transformers, peft, trl, datasets, bitsandbytes and accelerate import under TRAIN_PYTHON (checked in a separate process, the bot never imports torch), free disk under TRAIN_DISK_PATH, at least one opted-in example left after cleaning. Anything missing and it refuses with the list instead of dying an hour in
- her models get unloaded (GpuManager release_all plus an unload to every service) and held: while it trains `gpu.ensure` and the LLM's chat raise, so a ping can't pull Ollama back onto the card. Then it waits up to 15 s for TRAIN_MIN_VRAM_MB to be free, otherwise it lets go and refuses
- one run at a time: the dashboard won't start a second one and train_gate holds a file lock, so the Sunday timer can't overlap it

While it runs the page polls every 3 s and shows the last 300 lines of its output (also in data/adapters/last-run.log, keys blanked). Cancel sends SIGTERM to the whole process group, waits 20 s, then SIGKILL. When it ends (finished, rejected, failed or cancelled) the hold goes away, the LLM gets loaded again and a row lands in the audit log.

Get the base model first: `scripts/get_base_model.sh [hf repo]` downloads into /srv/cinder/models with huggingface-cli (finished files are skipped, so running it again resumes) and prints the TRAIN_BASE_PATH line to put in cinder.env.

What's bad about it:

- the card is 16 GB and shared with everything. A 4-bit 8B QLoRA wants about 9 GB on its own, so the LLM, image and whisper models have to be off it
- it takes a while. The recipe aims for about 55 minutes of training on a 16 GB RTX 5000, then about 30 more for the merge and the conversion
- the whole time Cinder has no brain. She doesn't answer in chat or voice (the ping fallback "brain lagging" still works), pictures fail, voice can't transcribe
- the adapter only works on the exact weights it was trained on. If LOCAL_MODEL is an abliterated model, TRAIN_BASE_PATH has to be the HF folder of that same abliterated model, not the original. Training on the original and stacking the adapter on an abliterated model makes garbage
- the Python gate's Ollama step doesn't work on a current Ollama. It writes an ADAPTER line, and 0.40.21 answers `LoRA adapters are no longer supported`. The C# gate gets around that by merging the adapter into the base and converting it with llama.cpp (`train_merge.py`), so use that one
- a promoted model isn't used until LOCAL_MODEL says so and she restarts. The tab shows when they differ

Env: TRAIN_BASE_PATH, TRAIN_MIN_MESSAGES (300), TRAIN_PYTHON (the bot's python, set it if the training libraries live in another venv), TRAIN_DISK_PATH (/srv/cinder), TRAIN_MIN_DISK_GB (10), TRAIN_MIN_VRAM_MB (9000).

## Voice

/cinder join (or her join_voice tool) puts her in your voice channel. She listens with discord-ext-voice-recv, one stream per person, and a dumb energy check cuts an utterance after 550 ms of quiet (VOICE_SILENCE_MS). Each one goes to Whisper and the text goes into the normal brain like someone typed it in the channel's chat, so saying "cinder" always gets an answer and everything else goes through decide. Anything she sends in the voice channel's chat also gets spoken through TTS.

If someone talks over her for BARGE_MS of real speech (default 900, the first 400 ms of each line don't count and short noises reset) she shuts up, unless a coin flip says she's stubborn (VoiceManager stubborn, default 0.25). Saying her name or stop/wait/shut up beats the coin. Text gets cleaned before TTS (no emojis, markdown, urls become "link", mentions become names) and she leaves voice when the bot shuts down.

Needs discord.py 2.6+ with davey 0.1.x (0.2 changed the transition API and discord.py 2.7 never gets ready with it) for Discord's DAVE encryption, ffmpeg, and opus. `install.sh` does the installing. The part that talks to discord-ext-voice-recv is all in discord_connector in voice.py.

VOICE_DEBUG=1 turns on debug logs for the voice gateway, voice state and voice_recv, with anything holding secret_key or token dropped.

## Talking on her own

convo.py and initiative.py.

### Follow ups

When she answers someone, a window opens in that channel (or voice channel): 150 s after her last line, 6 min max per chain (CONVO_SECS, CONVO_MAX_SECS). In that window the same person doesn't need her name. Someone else counts too if they post right after her, within 20 s or with a reply-ish start (you, yeah, lol, what, a question). If they @ someone else, reply to someone else's message, or name another person from the chat, it doesn't count. Anything in between asks the decider model one yes/no: is this a reply to Cinder. A follow up gets a soft note ("they're probably still talking to you, stay quiet if it wasn't for you"), never the forced retry, rescue or lag line that pings get. In voice only the same speaker counts and all the old anti chatter rules (short lines, 3 replies a minute, stale replies) still apply.

### Unprompted replies

The decider gets a chattier hint (questions to the room, jokes, news, things that invite a reaction), the per channel cooldown is 45 s, and she gets at most TALK_REPLIES (4) unprompted replies per channel per 10 min. Never in #start-here, age-restricted channels, or when someone is venting. Sometimes her notes say to just react with an emoji (TALK_REACT, 0.3) or end on a follow-up question (0.25).

### Initiative

A loop runs every INITIATIVE_TICK (10 s). The tick is cheap: no LLM, it reads an in-memory activity cache fed by every message. Per channel the chance is INITIATIVE_BASE (0.004) times "moment" multipliers, capped at INITIATIVE_MAX_P (0.12):

- good: a question to the room x4, laughing or emoji bait x3, news or a hot take x3, a topic from her notes or running jokes x2.5, a new person x2 (all when the last message is 10 to 45 s old), a lull 20 to 60 s after a burst of 3+ messages x3
- bad: last message is hers, someone venting in the last 10 min, two people talking to each other with @s or replies (0), a wall of text x0.1, under 10 s old x0.2, a busy channel x0.3
- mood: hyper or chaotic x1.8, smug or sassy x1.3, sleepy x0.3

When 2+ people in the last 3 min are on an opinion topic (favorites, rankings, this or that, food, games, anime, cats, music, hot takes), it's a chime-in: x8 (INITIATIVE_CHIME_X), its own cap 0.30, 3 min gap per channel, 6 an hour, and the prompt tells her to give her own specific take (her life.py opinions go in), and she may butt in between two people.

Only when the dice pass does she make one LLM call that returns SKIP or one line. SKIP backs that channel off 10 min (INITIATIVE_BACKOFF). The line goes through send_message, so every filter applies, plus a strict @everyone/role check and her last 10 own lines anywhere as things not to repeat. A sent line sets the channel gap (INITIATIVE_GAP, 40 min), and sent or blocked lines count toward INITIATIVE_PER_HOUR (3). She never starts in #start-here, age-restricted, log/bot/rules style channels, channels in INITIATIVE_SKIP (comma separated ids) or channels where she can't send.

### Joining voice

If 2+ humans have been in a voice channel she can connect and speak in for 3 min (INITIATIVE_CROWD_SECS), she isn't in voice, and the join cooldown is over (INITIATIVE_JOIN_HOURS 3, doubled after she got made to leave), she joins with INITIATIVE_JOIN_P (0.02) per tick and says a short hello 30% of the time. In voice with 2+ humans she can speak first with INITIATIVE_VOICE_P (0.01) times the same moment signals (here a long story is a good moment), one line per 5 min, 6 an hour. When someone joins her channel she greets them by display name 20% of the time (names with slurs or sexual words are skipped). She leaves by herself when nobody is left. There's no separate voice test mode flag, so the maintenance file, the talk switch and quiet mode are what stop it.

### Quiet mode

Saying shut up, be quiet, stop talking, go away, leave us alone or mute to her (by name or in a follow up) turns off unprompted replies, follow ups and initiative everywhere for 2 h (TALK_QUIET_SECS). She says one short ok unless it was rude. If it came from her voice channel she leaves voice. Pings still get answered. Anyone saying "you can talk again" or "unmute" ends it, "come back" works when said to her.

### Controls

The talk switch off also stops the old unprompted decider replies, so with it off she only answers pings and follow ups. `/cinder talk status` shows the switch, preset, caps, today's counts and the next possible start. Owner: on, off, quiet (base x0.3, 90 min gap), normal, chatty (base x2.5, 15 min gap, 8 an hour). The Server tab has a Talkativeness card with the same switch, presets, quiet mode with an end button, editable caps (starts an hour 0-12, gap 5-240 min, replies 0-10, react chance 0-1), every number read only, and the last 20 initiative_log rows. initiative_log keeps time, kind, channel, ok and reason, never message text. Counters live in gate_state (talk_marks) so restarts don't reset caps.

## Face cam

A browser page that shows her as a moving 2D puppet: blinking, breathing, ears, tail and hair swaying, mouth moving with her real TTS audio, faces from her [laugh] [giggle] [sigh] [gasp] [hmm] [aww] tags and her mood, looking at whoever starts talking in the call, a thinking face while the LLM works, and a little emoji when she reacts. Bots can't send video in Discord, so this is for my own client: OBS turns the page into a webcam.

1. Avatar tab in the dashboard, copy the link (http://198.51.100.140:<WEB_PORT>/cinder/avatar?token=...&transparent=1)
2. OBS: add a Browser source with that link, size like 720 x 900 (or add &w=1280&h=720)
3. Turn off "Shutdown source when not visible", turn on "Refresh browser when scene becomes active"
4. Start Virtual Camera
5. In my Discord, Voice & Video settings, pick "OBS Virtual Camera" and turn the camera on in the call

Link options: transparent=1, scale, w and h, fps (default 60), mirror=1, bg=%23rrggbb, lag (ms, default 150, how much later the mouth moves than the event says, bump it if her mouth runs ahead), debug=1 (regions, state, fps), gl=0 forces the Canvas2D fallback.

Test menu: press Tab on the page (open/closed is remembered). It has every emotion, mood, mouth shape and eye state (click to hold, again to let go), blink/double/slow blink, a fake talk with length, loudness and speed sliders, a fake speak line with [tags], listening/thinking/idle, emotes (heart, sweat, sparkle, anger, any emoji), sliders for ears, tail, hair, breathing, tilt, blink rate, lipsync gain and smoothing, eye follow, fps and scale, background (color, checker, transparent), WebGL2 or Canvas2D, debug toggles (regions, masks, HUD, fps graph, console log, warp mesh, pause motion, freeze and step), the live event log with a simulate box, copy debug info, self test, presets saved in the browser, export/import JSON and reset. Keys: Tab menu, B blink, 1-8 emotions, Space talk test, D HUD, R reset. In transparent=1 (OBS) the menu never shows unless menu=1 is added.

More link flags: debug=2 (blink timer, viseme, lipsync level, masks in use, holds), mask=1 (masks tinted red), poly=1, fpsgraph=1, log=1 (state changes in the console), seed=N (same idle randomness every time), noblink=1, nomotion=1, preset=<name or JSON>, selftest=1 (draws the base, every mouth and every eye state with WebGL2 and Canvas2D on a hidden canvas and prints if the pixels look sane; run it once in OBS/Chrome since WebGL was never tried on real hardware).

Blinks are hard swaps, never fades: open, half, closed, half, open at about 40/50/70/50/40 ms (each +-15%), sometimes a double blink, a slow one when sleepy, at least 0.9 s between blinks, and no blinking on happy/laugh eyes.

The token link opens exactly three routes and nothing else: /cinder/avatar, /cinder/avatar/assets/<file> (only atlas.json and the pngs it names, from AVATAR_DIR) and /cinder/avatar/events (Server-Sent Events). Through the gate the same routes work with the normal owner login. The token is made once and kept in gate_state (avatar_token), WEB_AVATAR_TOKEN overrides it, New token in the tab makes another one and kicks every open copy. The LAN link only works if WEB_BIND isn't 127.0.0.1 and cinder-host's firewall lets my PC reach WEB_PORT.

Events: speak (text_len, emotion, tag, env = loudness at 50 Hz, start_ms), idle, mood, listening (who), thinking, react (emoji), emotion (dashboard tests). Never the text. avatar.py builds the envelope from the TTS wav and does nothing when no page is open.

Art: avatar.py check <dir> checks a folder against the atlas contract (atlas.json, base.png, mouth visemes, eye states, blush, ear/tail/hair polygons, optional eyes.mask and mouth.mask). A mask is a grayscale png the size of its rect (white = the state may paint here, black = keep the base, like hair over the eyes); with one the state is drawn through it instead of the feathered rect. eyes.mask can be one file or {"left","right"}. Eye states are either one file (sized to both eye rects together, or to one rect with split true, used for both eyes) or {"left","right"}. tests/fixtures/avatar has a placeholder made of colored boxes.

Env: AVATAR_DIR (default data/avatar if it exists, else /srv/cinder/avatar), WEB_AVATAR_TOKEN, AVATAR_LAN_HOST (default WEB_BIND, or 198.51.100.140).

## Dashboard

The control page, served under /cinder on your reverse proxy (for example https://example.net/cinder). It runs in the same process as the bot and only starts when WEB_KEY is set. web.py has the ring buffers and log capture, web_api.py the JSON API under /cinder/api/... (web_refs.py and web_train.py hold the reference picture and training routes), web_live.py the small layer that talks to the live Discord client (tests swap it for a fake), web_ui.py glues ui/page.html, ui/app.css and ui/app.js into one page. Plain JS, no build step.

Thirteen tabs, keys 1-9, 0, - and = jump between the first twelve (f opens Favorites, Avatar has no key), the tab is in the url hash and remembered. Only the tab you're looking at refreshes. The strip at the top shows bot, ollama, whisper, tts, image, voice and gpu.

Favorites (web_favs.py): every gallery picture and test render has a heart. Hearting copies it into data/favorites/ (index.json with id, sha256, source discord/gallery/test, a 200 char prompt excerpt, time, note) so the 30 picture gallery limit doesn't touch it. Deduped by sha256, max 500 pictures / 2 GB, ids not file names, anything not png or jpeg re-encoded without metadata. Thumbnails (360 px JPEG q70) are cached in data/favorites/thumbs. The Favorites tab (next to Images) pages 60 at a time with infinite scroll, sorts newest/oldest, searches notes and opens a lightbox with arrows/swipe, unfavorite, download, edit note and copy prompt.

1. Overview: uptime, latency, VRAM with a 30 minute sparkline (sampled every 5 s), service health with answer times, decisions per hour chart, answered/quiet/skipped/failed for 24 h, busiest channels, switches, the last LLM call (tokens/s)
2. Chat: send as her in any text channel or voice channel chat (reply to an id, @name autocomplete turns into a real mention, same slur and echo checks as her tools, no @everyone/@here/role pings, 1 a second). Steer box puts a hint in her next turn in that channel, or makes her talk right now. Typing button, react by message id. Her own recent messages and the decision feed (nobody else's text)
3. Voice: channel, people with packet counters, DAVE, what Whisper heard (last 50 with timings, the one place other people's words show up), latency breakdown per turn, join/leave, make her say something in the call, TTS preview in the browser, pitch/tempo/length sliders (saved in data/voice.json and sent with every TTS request) and an emotion tag tester
4. Profile: what she looks like now, set status, bio, pronouns, username (shows renames left), avatar and banner by upload or link (the link goes through the safe fetcher and needs the web switch on). Same filters and limits as her tools, but the "she may change these herself" switch doesn't stop me, and a checkbox skips the 10 minute wait. The 2 renames an hour is Discord's, that one can't be skipped. Dashboard changes don't get announced in chat. History table from profile_log
5. Images: draw (optionally of herself), post the picture in a channel or make it her avatar/banner, the last 30 pictures she made (data/gallery, also capped at 80 MB), look.txt editor and the image server's negative prompt. The image server reads look.txt on every self portrait now, so edits apply without a restart if it shares the folder. Reference images: drag pictures of how she should look onto the drop zone (png, jpeg or webp, max 4 MB, checked by magic bytes, stored by refs.py in data/refs/), delete them, switch "use references for her selfies" on or off and set the IP-Adapter strength (0-1). Test render draws a self portrait with the newest references right away and shows it, even with the switch off, so you can try a strength before turning it on
6. Memory: her notes with search, filters by person, kind and weight, add (with about, kind, weight), edit, delete, wipe (type wipe, also clears summaries and the memory log), notes per person (display names only), channel summaries with edit and clear, the memory log, a Reflect now button (it still waits for a quiet moment), size stats, opt in/out counts with the display names of who opted in, a button that counts training examples (count only, nothing gets exported from here) and the training status from data/adapters/state.json
7. Persona: edit persona.md, appearance.md and look.txt with a diff before saving. Every save and revert copies the old file to data/persona-backups/ first. "Reload" puts the new persona into her prompt without a restart
8. Tools: calls, errors, blocked count and last error per tool, switches (screen, web, profile, desktop, pings), rate limit states, recent blocked reasons (no content), web calls, screen log, her computer log (tool and outcome only), slur and echo filter testers, command list
9. Logs: the last 1000 log lines with filter, errors/voice/dashboard views, pause and download (tokens and keys blanked like before), GPU processes, what Ollama has loaded, and the dashboard audit log
10. Server: members, crew, unverified, opt-in funnel, ping timer with ping now, #start-here state, every permission setup changed, guild info, run setup or undo (type setup or undo), unload GPU, restart flag (still only a flag, nothing restarts)
11. Training: what's running, active model vs LOCAL_MODEL, opted-in messages vs the threshold, every adapter with its date, size and example count, the last eval gate result (refusal, repeat and empty for old vs new), pre-flight check, Force retrain now (type RETRAIN), live log tail every 3 s, cancel, and roll back (type rollback). See Retraining
12. Avatar: the OBS face cam link with copy and New token, art check, live preview, buttons to try every emotion, mood, talking, thinking, listening and reactions without Discord, and the OBS steps (see Face cam)

Security: every request needs X-Cinder-Key. POSTs also need JSON, X-Cinder-Ask: 1, a same-origin Sec-Fetch-Site and a CSRF token: the page sets an HttpOnly SameSite=Strict cookie and the same token goes in X-Cinder-Csrf. The token is signed with a key that changes on every restart, so a planted cookie doesn't work, and the page grabs a new one by itself after a restart. Every POST writes a row (time, route, ok) to the web_audit table, never the body. JSON bodies max 64 KB, uploads 12 MB (reference pictures 6 MB as base64). Expensive reads are cached 2-5 s.

- WEB_KEY: shared secret. Every request needs it in the X-Cinder-Key header. Without it the server doesn't start
- WEB_PORT: default 8088
- WEB_BIND: default 127.0.0.1, set 0.0.0.0 so the gate can reach it
- BASE_PATH: default /cinder, works whether the proxy strips the prefix or not. Empty means root

Caddy adds the key, so the browser never sees it. Because Caddy puts the key on everything it forwards, this block has to sit behind the same owner-only Authelia forward_auth as the other sites, or anyone can use the controls:

    handle /cinder* {
        # owner-only Authelia forward_auth goes here, same as the other sites
        reverse_proxy 198.51.100.140:8088 {
            header_up X-Cinder-Key {env.CINDER_WEB_KEY}
        }
    }

`GET /cinder/health` returns plain JSON (it needs the key too).

## Pictures

generate_image only makes clean, safe for work pictures. Anything sexual or nude in the ask or the prompt gets a short no in chat and no picture, the image server refuses sexual prompts on its own too, and web pictures go through the same term checks.

## Owner gate

The dashboard answers 403 whenever a Remote-User header is there and isn't WEB_OWNER_USER (default ned). Only the watch page lets other logged-in users through, and it checks its own allow list. Check on your Caddy version that a Remote-User header sent by the browser can't get through (forward_auth copy_headers should overwrite it; adding `request_header -Remote-User` before forward_auth makes sure).
