# behaviour test

Real Cinder (core, agent, tools, decider, memory) against the real Ollama on the bot host, with a fake Discord surface, fake image/voice/screen and a throwaway DB. Not part of pytest.

Run it on cinder-host against a copy of the repo, never /srv/cinder/app:

```
rsync -a --delete --exclude 'cinder.env*' --exclude data --exclude .venv --exclude .git --exclude __pycache__ --exclude .pytest_cache --exclude voice-samples ./ cinder-host:/srv/cinder/tmp/behave/app/
ssh cinder-host 'cd /srv/cinder/tmp/behave && PYTHONPATH=app nohup venv-bot/bin/python app/tests/behavior/run.py --out /srv/cinder/tmp/behave/full.md > full.out 2>&1 &'
```

(`venv-bot` = /srv/cinder/venv-bot/bin/python.)

Flags: `--quick` (repeats, bursts, flirting, one convo, about 60 calls), `--only repeats,pushy`, `--cap 300` (hard LLM call cap), `--gap 5` (seconds between calls), `--no-reflect`, `--label`.

Load rules it keeps: one LLM call at a time, 5 s gap, stops at the cap, stops if MemAvailable < 1.5 GB, waits if any other model is loaded, never loads a model itself, no GPU manager.

What it plays: identical and near-identical repeats, bursts of 5 pings fired at once, one-word and emoji pings, four 12-turn conversations, insults and flirting in a normal channel, typo'd draw/vc/screenshot asks, long rambles, and a 60-message group chat with a ping every 4th message (the same flirty line comes back 24 messages later).

Output: `<out>.md` (metrics table, training path check, style sample check, memory reflection check, 30 sample replies, every unanswered ping with block reasons), `<out>.jsonl` (every message with replies, blocks, tool calls, LLM stats), `<out>.log`.

`offline.py` runs the training export/clean/gate and style sample checks alone, no LLM:

```
PYTHONPATH=.:tests/behavior .venv/bin/python -c "import offline; offline.main()"
```
