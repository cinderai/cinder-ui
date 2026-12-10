# Initiative / follow-up changes for the C# port

New files (port whole): `convo.py`, `initiative.py`, `web_talk.py`, `tests/test_initiative.py`.

## core.py
- imports: added `import convo` and `from initiative import Initiative`.
- `Incoming`: new field `replied_other: bool = False` (a Discord reply to someone who isn't her).
- `Cinder.__init__`: after `self.voice_decider = ...` added `self.convo = convo.Convo(decider.llm, gpu=decider.gpu)` and `self.initiative = Initiative(memory)`.
- `Cinder.handle`, right after the `print("msg from ...")` line: `hushed = await convo.hush(self, msg, direct, recent, transcript, info)`, return it when set. This runs before the `listen_only` return. It feeds the activity cache, handles quiet mode, and sets `info["follow"]` and `info["talk"]`.
- `Cinder.handle` decider branch: `follow = info.get("follow")`. The voice decider branch is now `if not direct and not follow and msg.via_voice`. The text branch is `elif not direct and not follow and not await convo.chime(self, msg, transcript, info)` (it used to be `self.decider.should_speak(channel, transcript)` directly).
- `Cinder.handle` notes: after the `if force:` ping note, `if info.get("talk"):` appends `info["talk"]` to notes.
- `Cinder.handle`, after the `if result.sent:` mark_spoke block: `convo.sent(self, msg, info, result)`. It opens or extends the window, records her own line in the activity cache, and logs `reply` when it was a chime.
- `force`, retry, rescue and lag line are unchanged and still only fire for real pings.

## config.py
- `Config.cooldown_seconds` default 120.0 -> 45.0 (it was never read from env).

## bot.py
- import `from initiative import TICK, Drive, talk_command`.
- `CinderClient.__init__`: `self.drive = Drive(self)` and `self.talk_loop = tasks.loop(seconds=TICK)(self.drive.tick)`.
- `on_ready`: starts `talk_loop` the same way as `ping_loop`.
- `on_message`: `Incoming(..., replied_other=isinstance(ref, discord.Message) and not replied)`.
- new `on_voice_state_update(member, before, after)`: checks the guild, then `await self.drive.moved(member, before, after)` (greeting, and leaving when nobody is left).
- new slash command `/cinder talk mode:<status|on|off|quiet|normal|chatty>` calls `talk_command(self.core.initiative, is_owner, mode)`, ephemeral.

## web_api.py
- import `from web_talk import TalkRoutes`. `Dash` now also inherits `TalkRoutes`.
- GET `/api/talk` -> `talk_tab`. POST `/api/talk/set` -> `talk_set` (`on`, `preset`, `caps`) and POST `/api/talk/unquiet` -> `talk_unquiet`. Same key, CSRF and audit middleware as every other route.

## ui/page.html, ui/app.js
- Server tab: a new "Talkativeness" section before "Danger zone" (ids `sv-talk`, `sv-talktoggle`, `sv-preset`, `sv-unquiet`, `sv-perhour`, `sv-gap`, `sv-replies`, `sv-react`, `sv-caps`, `sv-talklog`).
- app.js: `loaders.server` also fetches `/api/talk` -> new `views.talk`, plus four click/change listeners next to the other `sv-*` ones.

## voice.py
- No change. The voice follow-up window lives in convo.py (`voice_follows`), called from `convo.hush` for `via_voice` messages.

## DB
- New table `initiative_log(id, ts, kind, channel_id, ok, reason)`, created by `Initiative.__init__` (db.py itself is untouched). Rows are trimmed to the last 2000.
- New gate_state keys:
  - `talk` (on/off)
  - `talk_preset`
  - `talk_caps` (JSON)
  - `talk_marks` (JSON counters: start, back, join, left, greet, chime maps and hour, voice, reply, chimes lists)
  - `quiet_until`

## Tests touched
- `tests/test_core.py::test_decider_yes_cooldown`: the second message is now `@bo anyone?` from joe, because a same-author follow-up is a follow now and no longer hits the cooldown.
- `tests/test_dash_tabs.py`: `/api/talk` added to `GETS`.
- Parity goldens: a non-direct message in an open window can now make one extra LLM call (the follow classifier), and the unprompted decider call carries the `convo.LEAN` hint in its system prompt. Re-record any scenario that has a non-ping message after one of her replies.

## Chime-ins (the owner's second change)
- `initiative.TAKE` flags opinion topics. `Initiative.chiming(channel)` is true when 2+ humans in the last 3 min hit it.
- Chime-ins use their own kind `chime`: x`INITIATIVE_CHIME_X` (8), cap `INITIATIVE_CHIME_MAX_P` (0.30), gap `INITIATIVE_CHIME_GAP` (180 s), `INITIATIVE_CHIME_PER_HOUR` (6). While chiming, the "two people talking to each other" zero is skipped.
- The chime prompt is `CHIME`, and `life.note(memory, last_text, force=True)` is added to the notes for that one LLM call.
