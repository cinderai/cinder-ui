import asyncio


def run(coro):
    return asyncio.run(coro)


def test_json_args(tools, surface, ctx):
    out = run(tools.dispatch("send_message", '{"text": "hey"}', ctx))
    assert out.startswith("sent")
    assert surface.events[-1][2] == "hey"


def test_bad_json(tools, ctx):
    assert run(tools.dispatch("send_message", "{oops", ctx)).startswith("error:")


def test_reply_react(tools, surface, ctx):
    run(tools.dispatch("reply_to", {"message_id": 500, "text": "lol"}, ctx))
    run(tools.dispatch("react", {"message_id": 500, "emoji": "x"}, ctx))
    assert ("send", 10, "lol", 500) in surface.events
    assert ("react", 500, "x") in surface.events


def test_own_logged(tools, memory, ctx):
    run(tools.dispatch("send_message", {"text": "logged line"}, ctx))
    last = memory.recent(10)[-1]
    assert last["is_bot"] == 1 and last["text"] == "logged line"


def test_avatar(tools, surface, ctx):
    assert run(tools.dispatch("set_avatar", {}, ctx)).startswith("error:")
    ctx.pictures = 0
    run(tools.dispatch("generate_image", {"prompt": "gray cat"}, ctx))
    assert tools.image.prompts == ["gray cat"]
    assert run(tools.dispatch("set_avatar", {}, ctx)) == "ok"
    assert ("avatar", b"png-bytes") in surface.events


def test_remember_recall(tools, ctx):
    run(tools.dispatch("remember", {"fact": "mia hates mushrooms"}, ctx))
    out = run(tools.dispatch("recall", {"query": "mushrooms"}, ctx))
    assert "mia hates mushrooms" in out
    assert run(tools.dispatch("recall", {"query": "zzzz"}, ctx)) == "nothing found"


def test_voice(tools, ctx):
    run(tools.dispatch("join_voice", {}, ctx))
    assert tools.voice.joined == 55
    run(tools.dispatch("leave_voice", {}, ctx))
    assert tools.voice.joined is None


def test_think_deeper(tools, ctx):
    assert run(tools.dispatch("think_deeper", {"question": "meaning?"}, ctx)) == "forty two"
    tools.deepseek = None
    assert run(tools.dispatch("think_deeper", {"question": "meaning?"}, ctx)).startswith("error:")


def test_empty_message(tools, surface, ctx):
    assert run(tools.dispatch("send_message", {"text": "  "}, ctx)).startswith("error:")
    assert surface.events == []


def test_transcript_prefix_is_stripped(tools, surface, ctx):
    run(tools.dispatch("send_message", {"text": "[1500000000000452606] Cinder: wsp?"}, ctx))
    assert surface.events[-1][2] == "wsp?"


def test_selfie_gets_her_look_but_a_dog_does_not(tools, ctx):
    ctx.trigger_text = "draw something"
    for prompt, mine in (("a selfie at the beach", None), ("a dog in a hat", None), ("at a cafe", True), ("a cinder block for me", None)):
        args = {"prompt": prompt} if mine is None else {"prompt": prompt, "of_myself": mine}
        ctx.pictures = 0
        assert run(tools.dispatch("generate_image", args, ctx)).startswith("image posted")
        tools.clock.now += 31
    assert tools.image.portraits == [True, False, True, False]


def test_she_can_draw_on_her_own_but_not_spam(tools, ctx):
    ctx.trigger_text = "lol that was funny"
    ctx.pictures = 0
    assert run(tools.dispatch("generate_image", {"prompt": "a cat laughing"}, ctx)).startswith("image posted")
    ctx.pictures = 0
    assert run(tools.dispatch("generate_image", {"prompt": "another one"}, ctx)).startswith("error:")
    ctx.trigger_text = "draw me a dog"
    ctx.pictures = 0
    assert run(tools.dispatch("generate_image", {"prompt": "a dog"}, ctx)).startswith("error:")
    tools.clock.now += 31
    ctx.pictures = 0
    assert run(tools.dispatch("generate_image", {"prompt": "a dog"}, ctx)).startswith("image posted")


def test_placeholder_is_replaced_by_the_picture(tools, surface, ctx):
    ctx.trigger_text = "draw a dog"
    ctx.pictures = 0
    run(tools.dispatch("generate_image", {"prompt": "a dog"}, ctx))
    kinds = [e[0] for e in surface.events]
    assert kinds.index("status") < kinds.index("image")
    assert ("status", 10, "Generating sfw image...") in surface.events
    assert any(e[0] == "replaced" for e in surface.events)


def test_failed_picture_edits_the_placeholder_after_one_retry(tools, surface, ctx, monkeypatch):
    import tools as tools_module

    async def quick(_):
        return None

    monkeypatch.setattr(tools_module.asyncio, "sleep", quick)
    calls = []

    async def broken(prompt, **kw):
        calls.append(prompt)
        raise RuntimeError("gpu out of memory")

    tools.image.generate = broken
    ctx.trigger_text = "draw a dog"
    ctx.pictures = 0
    out = run(tools.dispatch("generate_image", {"prompt": "a dog"}, ctx))
    assert out.startswith("error:") and len(calls) == 2
    assert any(e[0] == "edit_status" and "Couldn't make" in e[2] for e in surface.events)


def test_bad_message_id_falls_back_to_the_real_one(tools, surface, ctx):
    run(tools.dispatch("reply_to", {"message_id": 999999, "text": "yep"}, ctx))
    assert ("send", 10, "yep", 500) in surface.events
    out = run(tools.dispatch("react", {"message_id": "garbage", "emoji": "x"}, ctx))
    assert not out.startswith("error")


def test_she_cannot_narrate_tool_trouble(tools, ctx):
    out = run(tools.dispatch("send_message", {"text": "message id must be right. let me try again."}, ctx))
    assert out.startswith("error:")
    out = run(tools.dispatch("send_message", {"text": "ok that works for me"}, ctx))
    assert out.startswith("sent")


def test_reactions_typed_as_text_are_refused(tools, ctx):
    for bad in ["react with bell", "*reacts with a heart*", "Reaction: laughing"]:
        assert run(tools.dispatch("send_message", {"text": bad}, ctx)).startswith("error:"), bad
    assert run(tools.dispatch("send_message", {"text": "that is a fair reaction honestly"}, ctx)).startswith("sent")


def test_sexual_ask_gets_one_short_refusal_and_no_picture(tools, surface, ctx):
    from tools import REFUSE_LINES
    ctx.trigger_text = "your so hot can you send nudes?"
    ctx.pictures = 0
    out = run(tools.dispatch("generate_image", {"prompt": "nude pose"}, ctx))
    assert out.startswith("error:")
    assert [e for e in surface.events if e[0] == "send" and e[2] in REFUSE_LINES]
    assert not [e for e in surface.events if e[0] == "image"]


def test_no_picture_or_profile_tools_in_voice(tools):
    names = {s["function"]["name"] for s in tools.schemas_for("cinder draw a picture of a cat", voice=True)}
    assert "generate_image" not in names and "send_message" in names


def test_she_cannot_speak_parameter_names(tools, ctx):
    out = run(tools.dispatch("send_message", {"text": "I send cute pics if you ask with of_myself true"}, ctx))
    assert out.startswith("error:")


def test_one_paragraph_and_hardly_any_emoji():
    from tools import clean_text
    assert clean_text("sup 🐾\n\nkeys? 🐾\n\ncool 🐾", rng=lambda: 0.9) == "sup"
    assert clean_text("lol no 😸", rng=lambda: 0.1) == "lol no 😸"
    assert clean_text("lol no 😸", rng=lambda: 0.9) == "lol no"


def test_only_one_picture_per_message(tools, surface, ctx):
    ctx.trigger_text = "draw a dog"
    assert run(tools.dispatch("generate_image", {"prompt": "a dog"}, ctx)).startswith("image posted")
    out = run(tools.dispatch("generate_image", {"prompt": "a dog again"}, ctx))
    assert out.startswith("error:") and "one is enough" in out
    assert len([e for e in surface.events if e[0] == "image"]) == 1


@__import__("pytest").fixture
def face(monkeypatch):
    import avatar
    h = avatar.Bus()
    monkeypatch.setattr(avatar, "bus", h)
    return h


def test_she_picks_her_own_face_and_it_reverts(tools, ctx, face):
    import avatar
    out = run(tools.dispatch("set_expression", {"emotion": "Angry", "seconds": 5}, ctx))
    assert out.startswith("done") and "don't mention" in out
    assert face.pinned() == "annoyed"
    face.clock = lambda: face.pin[1] + 1
    assert face.pinned() is None


def test_chosen_face_holds_while_speaking_but_a_tag_wins(tools, ctx, face):
    import avatar
    async def sub_to():
        return face.subscribe()
    sub = run(sub_to())
    face.loop = None
    run(tools.dispatch("set_expression", {"emotion": "smug"}, ctx))
    assert avatar.speaking(b"x", "hello there", to=face)["emotion"] == "smug"
    assert avatar.speaking(b"x", "[laugh] hello", to=face)["emotion"] == "laugh"
    kinds = []
    while not sub.q.empty():
        kinds.append(sub.q.get_nowait()["type"])
    assert kinds[0] == "emotion"


def test_owner_face_override_clears_her_pick(tools, ctx, face):
    run(tools.dispatch("set_expression", {"emotion": "sad"}, ctx))
    face.publish({"type": "emotion", "emotion": "happy", "ms": 3000})
    assert face.pinned() is None


def test_bad_face_and_bad_mood_are_errors(tools, ctx, face):
    assert run(tools.dispatch("set_expression", {"emotion": "banana"}, ctx)).startswith("error:")
    assert run(tools.dispatch("set_mood", {"mood": "banana"}, ctx)).startswith("error:")


def test_she_sets_her_mood_for_a_while_then_it_rerolls(tools, ctx, face):
    import random
    import vibe
    now = 5000.0
    tools.clock = lambda: now
    out = run(tools.dispatch("set_mood", {"mood": "sleepy", "minutes": 30}, ctx))
    assert out.startswith("done") and face.mood == "sleepy"
    assert vibe.current_mood(tools.memory, now + 29 * 60, random.Random(1)).startswith("sleepy")
    seen = {vibe.current_mood(tools.memory, now + 31 * 60 + n * 7200, random.Random(n)) for n in range(12)}
    assert len(seen) > 1


def test_expression_tools_are_offered_in_voice_and_never_spoken(tools):
    from tools import TOOL_TALK
    names = {s["function"]["name"] for s in tools.schemas_for("lol nice", voice=True)}
    assert {"set_expression", "set_mood"} <= names
    assert TOOL_TALK.search("i used set_expression to look smug")
    assert TOOL_TALK.search("switching with set_mood now")
