# Neuro-sama notes

What's public about how Neuro-sama works, and where Cinder lines up with it. Vedal has never published how her model works, so most of this is pieced together. Each point says how solid it is.

Sources: [Wikipedia](https://en.wikipedia.org/wiki/Neuro-sama), [lin-guanguo's research notes](https://lin-guanguo.github.io/llm-memory-research/neuro-sama.research/), [Ye et al. 2025, "My Favorite Streamer is an LLM"](https://arxiv.org/html/2509.10427v1), [Open-LLM-VTuber](https://github.com/Open-LLM-VTuber), [Project AIRI](https://github.com/moeru-ai/airi).

## What's known

- **Personality lives in the weights.** Confirmed: after the January 2023 trouble Vedal said he started hand-curating her training data (Wikipedia, from his Kotaku interview). Inference: that her personality comes mostly from a fine-tuned open model (from about mid 2023, maybe LoRA) and not from a prompt. The research notes say so, citing stream remarks and a Threads post. Model size (the "2B q2_k" story) is unverified fan lore.
- **Fast beats smart.** Confirmed: she's low latency, fast enough for quick back and forth (Wikipedia). Inference: that Vedal picks a small model on purpose to answer in about 1-3 s. The research notes frame that as "if true".
- **A separate action layer.** Confirmed from code: Vedal's public neuro-sdk is a websocket protocol. The game registers actions with JSON schemas, she sends back an action name plus JSON, and the game validates and runs it. Per-game integrations use solvers and other models for the actual playing. How it hooks into her brain internally is inference.
- **Output filter and curated data after incidents.** Confirmed: she got a two-week Twitch ban in January 2023 (Holocaust denial among the reasons). Vedal said he strengthened the filters, curated the training data and moderated chat. Filtered lines come out as "filtered", and he can switch filters off.
- **Memory is small and imperfect.** Inference: the research notes say there's no confirmed long-term memory, only the session context, and that Vedal calls memory an ongoing problem (no quote). None of the sources actually documents fans finding the forgetting charming. The paper only finds that fans like how consistent her persona is.
- **The audience shapes her.** Confirmed as observed behaviour: chat and SuperChats try to steer her stream far more than with human streamers (85% "proactive" SuperChats, Ye et al.), and fans read technical updates as her growing up. Inference: that recorded stream chat ends up in retraining.
- **Voice and body.** Confirmed: LLM text goes to TTS with a Live2D avatar, later Unity and a 3D model (Wikipedia). The Azure "Ashley" voice pitched up is from the research notes, with no source.
- **Open clones.** Open-LLM-VTuber and AIRI both say they're out to recreate her. Both get personality from a prompt, not weights. Open-LLM-VTuber has its long-term memory removed for now, and AIRI's memory is still early.

## How Cinder maps to it

- Weights from curated data: train_export.py, train_clean.py and train_lora.py make a weekly LoRA from opted-in chat. feedback.py is the curation part: replies the owner and friends react 👍 to count x3, and 👎 ones never get trained on.
- Latency: a small local Ollama model, DeepSeek only for hard questions, and decide.py's cheap yes/no before a full turn.
- Action layer: tools.py has typed tool schemas, and every tool checks its own arguments, switches and rate limits before it does anything (desktop.py, shell.py, webtools.py, profiles.py).
- Output filter: check_send (slurs, AI tells, echoes) plus safety_terms.py for pictures. Feedback snapshots go through the same filters before they can reach her prompt.
- Memory: notes with weights and limits (memory.py), plus a summary per channel. It's limited on purpose and forgets the least used notes.
- Audience: feedback.py puts liked and disliked replies into her prompt now, and the weekly training picks them up later.
