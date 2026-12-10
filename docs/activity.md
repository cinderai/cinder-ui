# Watch Cinder (Discord Activity)

People in her voice channel press the Activities button, pick Cinder, and get three tabs:

- **Face**: her animated avatar, same art and code as the OBS Cinder Cam (`ui/avatar-core.js` + `ui/avatar.js`), driven by her live speech events (mood, expression, lip sync).
- **Screen**: a live view of her own desktop (`:2`), H.264 video over a WebSocket (30 fps, 16:9 up to 1280x720), with still JPEGs about once a second as the fallback. Off unless the owner allows it *and* she turns it on. Blanked whenever something private or sexual is open.
- **Chat**: what she's doing right now (from her life sim or her desktop), her mood, whether she's in voice, and the last few things she said out loud.

The frontend lives here in `ui/` (`activity.html`, `activity.css`, `activity.js`, `vendor/discord-sdk.js`). The backend is in the C# bot: `cinder-cs/src/Cinder.Web/Activity.cs` (logic), `ActivityRoutes.cs` (routes), `ActivityDev.cs` (dev stage), tests in `cinder-cs/tests/Cinder.Tests/ActivityTests.cs`. The Python bot doesn't serve it.

## What the owner has to do in the Discord developer portal

App: Cinder, application id `1500000000000000116`.

1. Open https://discord.com/developers/applications, pick Cinder.
2. **OAuth2** page: copy the **Client Secret** (Reset Secret if you never saw it). Under Redirects add `https://127.0.0.1` if the page insists on one (the activity doesn't use it; verify whether it's needed).
3. On the bot host, add two lines to `/srv/cinder/app/cinder.env` (never paste the secret in chat or a log):
   ```
   DISCORD_CLIENT_ID=1500000000000000116
   DISCORD_CLIENT_SECRET=<the secret>
   ```
4. **Activities > Settings**: turn on **Enable Activities**. This also makes the default **Entry Point command** (the "Launch" command); keep it. Her slash commands sync per guild (`copy_global_to` + guild sync), so they don't fight with that global command.
5. **Activities > URL Mappings**: Prefix `/`, Target `cinder.example.com/activity`. No other mappings are needed. All page URLs are relative, so it works at `/`, under `/.proxy/` and at `/activity/`.
6. **Activities > Settings**: set supported platforms (web, desktop, mobile all work) and the age rating. Leave it unverified/private; only people in her server can log in anyway.
7. Add the Caddy block below on your reverse proxy, then restart the C# bot.
8. In the dashboard (owner only), the activity is on by default; the **screen** is off until you allow it: `POST /cinder/api/activity/screen {"on": true}`. She (or you) then turns her stream on: `POST /cinder/api/activity/live {"on": true}`.
9. Join her voice channel, press the rocket (Activities) button, pick Cinder. To test without trust issues first, open `/activity/selftest` the same way (see "selftest" below).

## Caddy block for the reverse proxy

Back up the Caddyfile, put this inside the `example.net` site **before** the Authelia/`/cinder` handles, validate, and reload Caddy:

```
@activity path /activity /activity/*
handle @activity {
    request_header -Remote-User
    request_header -X-Cinder-Key
    reverse_proxy 198.51.100.140:8097 {
        flush_interval -1
    }
}
```

No `forward_auth` and no `X-Cinder-Key` here: Discord loads the page through its own proxy (`<id>.discordsays.com`), so the Authelia gate can't work. The activity has its own login (below). The owner controls stay under `/cinder/api/activity*`, which still need the gate and the key.

## How login works

1. The page loads the Embedded App SDK (`sdk.js`), `await sdk.ready()`, then `sdk.commands.authorize({client_id, response_type: "code", prompt: "none", scope: ["identify"]})`.
2. It POSTs the code to `api/token`. The server swaps it at `https://discord.com/api/v10/oauth2/token` (client id + secret, `grant_type=authorization_code`), reads `/users/@me`, throws the Discord access token away.
3. Member check: `GET /guilds/1400000000000000702/members/{id}` with the bot token (cached guild member first). Not a member = 403.
4. The server gives back its own short session token (15 minutes). The page sends it as `Authorization: Bearer <token>` on every call (no cookies, no tokens in URLs: cookies get dropped in the Discord iframe and URLs end up in proxy logs). The page refreshes it 2 minutes before it runs out; refresh re-checks membership.

## Session token

`<body>.<sig>`, both base64url without padding.

- `body` = JSON `{"exp":…, "gen":…, "iat":…, "name":"…", "uid":"…", "v":1}` (uid is a string snowflake, times are unix seconds).
- `sig` = HMAC-SHA256 over the bytes `"cinder-activity." + body` with the key `ACTIVITY_SIGNING_KEY` (env) or a random one stored in `gate_state.activity_key`.
- Valid when the signature matches (constant time), `v == 1`, `exp > now`, `iat <= now + 60`, `gen == gate_state.activity_gen`. Max length 1024.
- Kill switch bumps `activity_gen`, which ends every session at once.

## Endpoints

All under `/activity`. Everything is read only except the two login POSTs. Errors are `{"error": "..."}`; 429s carry `Retry-After`.

| method | path | auth | answer |
|---|---|---|---|
| GET | `/activity/`, `/activity` | none | the page (HTML, nonce CSP) |
| GET | `/activity/selftest` | none | same page, runs checks after login |
| GET | `/activity/sdk.js` | none | vendored Embedded App SDK |
| POST | `/activity/api/token` | none | body `{"code": "..."}` -> `{"token", "exp", "now", "user": {"id", "name"}}`. 400 no code, 401 bad code / mock code outside dev, 403 not a member, 415 not json, 413 > 4 KB, 429 over 30 logins a minute (whole server), 503 off or no secret |
| POST | `/activity/api/refresh` | bearer | same answer, membership checked again, 10 a minute |
| GET | `/activity/api/status` | bearer | `{"in_voice", "talking", "mood", "doing", "screen", "said": [{"t", "text"}], "now"}`. `screen` is `locked` (owner off), `off` (she's off), `hidden` (something private open), `live` |
| WS | `/activity/api/stream` | first message `{"token": "<bearer>"}` | binary messages: 1 flag byte (1 = keyframe) + one Annex B access unit (AUD first, SPS/PPS before every IDR). Text messages `{"state": "live"|"hidden"|"locked"|"off"|"starting"|"error"}`. Close 4401 = log in again, 4403 = refused, 4429 = full/too many, 4000 = restart. 3 sockets per person, 10 total, 12 connects per minute |
| GET | `/activity/api/frame` | bearer | `image/jpeg` (max 960 px wide, max 600 KB, header `X-Stage: live`) or `{"state": "locked"|"off"|"hidden"}`. One per 0.4 s per person |
| GET | `/activity/api/events` | bearer | SSE: `event: hello` `{"now", "exp", "name"}`, `event: status` (same as api/status, sent on change), plain `data:` lines are avatar events exactly like `/avatar/events`. Ends when the token runs out or is revoked, max 3 streams a person, 30 viewers total |
| GET | `/activity/api/face/{name}` | bearer | avatar art from `atlas.json`'s whitelist |

Every authed call also counts toward 240 a minute per person.

Owner routes (dashboard key + CSRF + owner, same as other `/cinder/api/*`): `GET /cinder/api/activity` (board: enabled, ready, client_id, dev, screen_switch, live, screen, viewers, block words), `POST /cinder/api/activity/live {"on"}`, `/screen {"on"}`, `/enabled {"on"}`, `/kill`.

Headers on everything under `/activity`: CSP `default-src 'none'; script-src 'self' 'nonce-…'; style-src 'nonce-…'; img-src 'self' data: blob:; connect-src 'self' wss://<host> ws://<host>; frame-ancestors https://discord.com https://*.discord.com https://*.discordsays.com`, no `X-Frame-Options`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`. The dashboard and OBS pages keep `DENY` / `frame-ancestors 'none'`.

## Screen stream

- One shared ffmpeg for everybody (`Cinder.Web/VideoStream.cs`). It starts when the first socket opens and stops 4 s after the last one leaves. It also stops the moment the screen is locked or she turns it off.
- It runs as its own transient unit `cinder-vstream` (`sudo -n systemd-run --pipe --wait`, same sandbox as her games: user `cinder`, GPU devices opened like `SandboxHost.Props(true)`, no game lease). ffmpeg grabs `:2` with `XAUTHORITY=/run/cinder-x/auth2`, scales to 1280x720 (1080 with `ACTIVITY_STREAM_HEIGHT=1080`), and writes Annex B H.264 to stdout, which the bot reads through the pipe. Nothing listens on the network.
- Encoder: `h264_nvenc -preset p1 -tune ll -zerolatency 1 -rc cbr -b:v 4000k -bf 0 -g 30 -profile:v baseline`. If it gives no data within 4 s it switches to `libx264 -preset ultrafast -tune zerolatency` and tries NVENC again after 10 minutes. Knobs: `ACTIVITY_STREAM=0` (off, still frames only), `ACTIVITY_STREAM_HEIGHT`, `ACTIVITY_STREAM_FPS`, `ACTIVITY_STREAM_KBPS`.
- A new viewer gets the last keyframe plus the frames since it, so it starts at once without forcing a keyframe (GOP is 1 s).
- Privacy: the window list is scanned every 0.3 s while anyone watches. A frame is sent only after a scan that started after it arrived came back clean. On hidden the queue and the cached GOP are thrown away, viewers get `{"state":"hidden"}` and nothing is sent until the next keyframe after the screen is clear again.
- The page decodes with WebCodecs `VideoDecoder` into a canvas and falls back to still frames when it isn't there, the socket fails 4 times in a row, or the decoder errors. It closes the socket when the tab isn't Screen or the page is hidden.
- ffmpeg stderr first lines go to the bot log (`vstream: ...`). Check NVENC by hand on cinder-host: `sudo systemd-run --pipe --wait --collect -p User=cinder -p Group=cinder -p "InaccessiblePaths=-/dev/nvidia-uvm-tools -/dev/dri/card0" /usr/bin/env DISPLAY=:2 XAUTHORITY=/run/cinder-x/auth2 ffmpeg -loglevel error -f x11grab -framerate 30 -i :2 -t 5 -c:v h264_nvenc -preset p1 -tune ll -bf 0 -f null -`.

## Screen safety

- Two switches: `activity_screen_on` (the owner's, default off) and `activity_live` (hers or the owner's). Both have to be `1`. `kill` turns both off and logs everyone out.
- Frames are grabbed only when someone asks for one, at most one grab every 0.7 s shared by everyone (`ffmpeg -f x11grab ... -f image2pipe -vcodec mjpeg`).
- Before and after each grab the window list (`wmctrl -lx`, class + title) is checked. The frame is dropped if either check hits a blocked word, the list changed during the grab, wmctrl fails, or the bytes aren't a JPEG. Viewers only see "hidden for a moment", never the window name.
- Blocked: sexual words, the web block list, private/password/login/bank/incognito words, key and token patterns, minor terms, plus the block list. Default block list: `vesktop`, `discord`, `cinder.env` (her Discord client can show age-restricted channels and viewers aren't age checked). Add more with `ACTIVITY_BLOCK=a,b` or one per line in `data/activity_block.txt` next to her DB; a line `-vesktop` removes a default.
- The said lines and the "doing" line skip anything sexual or minor related and run through the secret redactor.

## Dev mode and selftest

- `ACTIVITY_DEV=1` lets the server take fake `mock:<id>:<name>` codes. Never set it on the bot host.
- Plain browser test: `CINDER_UI=../cinder/ui AVATAR_DIR=../cinder/tests/fixtures/avatar ./cinder activity-dev 8098`, then open `http://127.0.0.1:8098/activity/?mock=1` (fake SDK, fake desktop, fake speech every 6 s). `&user=666` logs in as a non member.
- `/activity/selftest?mock=1` (or launched from Discord as `/activity/selftest` via a second URL mapping) logs in and checks: token, status, forged token refused, frame without a token refused, frame endpoint, face art, event stream hello, CSP blocks eval, framed or not.
- Rebuild the SDK bundle: `scripts/build_discord_sdk.sh` (pins `@discord/embedded-app-sdk@2.5.0`, bundles with esbuild into `ui/vendor/discord-sdk.js`).

## Needs a live check

- The URL mapping target and whether Discord keeps or drops the trailing slash (both work, check the page loads).
- `authorize` with `prompt: "none"` on first launch (Discord shows the consent popup once).
- Lip sync timing through Discord's proxy and Cloudflare (SSE must not be buffered; Caddy `flush_interval -1`).
- Frames through the proxy on phones.
- Whether every server member can launch it while the app is unverified.
- The bot token's member lookup on cinder-host (needs the Server Members intent, which she already uses).

## Phone and desktop layout

- `body[data-mode]` is set by `ActivityPure.layoutMode` (top of `ui/activity.js`, unit tests in `tests/activity_pure.test.js`): `stack` (header, content, tab bar at the bottom), `rail` (landscape phone, height 480 or less: tab bar is a column on the right), `pip` (height or width 240 or less: no header, compact 32px tabs).
- Tabs are 44px (32px in pip). Safe-area insets on all sides. `100dvh`. Inside a frame (Discord) pinch zoom is off.
- Face: the stage is fitted to its tab by JS, the canvas buffer is `css height x min(devicePixelRatio, 2)` and capped at 1M pixels. The avatar loop (`AvatarApp.pause`) only runs on the Face tab while the page is visible. fps 60 desktop, 30 phone or pip, 15 with reduced motion (which also turns avatar motion off).
- Screen: the video (or still frames) only runs while the Screen tab is open and the page is visible. The picture is 16:9, full width, letterboxed, at the top of the tab on portrait phones. Tap the picture or the 44px corner button to fill the page (header and tabs hide; on a portrait phone it turns sideways), tap again or Esc to leave.
- `/activity/selftest` also measures the layout here and in iframes at 10 sizes (320x568 up to 1920x1080, landscape, pip). The iframes need `frame-src 'self'` and `frame-ancestors 'self'` in the activity CSP on the selftest page; without them it says so and only checks the current window.
- Files are unchanged (`activity.html`, `activity.css`, `avatar-core.js`, `avatar.js`, `activity.js`); no new file, so `pageFiles` in `ActivityRoutes.cs` stays. `avatar.js` gained `AvatarApp.pause(on)`.
