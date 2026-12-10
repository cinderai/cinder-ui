import asyncio

import pytest

from conftest import Clock, FakeSurface
from db import Memory
from tools import RunContext, Tools
from webtools import Fetcher, WebError, WebTools, check_url, html_text, web_command

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 100
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 100

HOSTS = {
    "example.com": {"93.184.216.34"},
    "pics.example": {"93.184.216.35"},
    "evil.example": {"10.0.0.5"},
    "sneaky.example": {"93.184.216.36", "127.0.0.1"},
    "meta.example": {"169.254.169.254"},
    "mapped.example": {"::ffff:192.168.1.1"},
}


def run(coro):
    return asyncio.run(coro)


async def resolve(host):
    if host not in HOSTS:
        raise OSError("nxdomain")
    return HOSTS[host]


class Body:
    def __init__(self, data):
        self.data = data

    async def iter_chunked(self, size):
        for i in range(0, len(self.data), size):
            yield self.data[i:i + size]


class Resp:
    def __init__(self, status, headers, data):
        self.status = status
        self.headers = headers
        self.content = Body(data)
        self.charset = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class Session:
    def __init__(self, routes):
        self.routes = routes
        self.hits = []

    def get(self, url, allow_redirects=True, timeout=None):
        assert allow_redirects is False
        self.hits.append(url)
        status, headers, data = self.routes[url]
        return Resp(status, headers, data)


class Search:
    def __init__(self, rows=(), images=()):
        self.rows = list(rows)
        self.pics = list(images)
        self.asked = []

    async def text(self, query):
        self.asked.append(query)
        return self.rows

    async def images(self, query):
        self.asked.append(query)
        return self.pics


def html(body):
    return (200, {"Content-Type": "text/html; charset=utf-8"}, body.encode())


def image(data, kind="image/png"):
    return (200, {"Content-Type": kind}, data)


def make(routes=None, rows=(), images=()):
    memory = Memory(":memory:")
    surface = FakeSurface()
    session = Session(routes or {})
    web = WebTools(memory, Fetcher(session=session, resolve=resolve), Search(rows, images))
    tools = Tools(surface, memory, self_id=99, clock=Clock(), web=web)
    ctx = RunContext(channel_id=10, guild_id=1, trigger_message_id=500, author_id=7, author_name="mia")
    return tools, web, surface, session, ctx


@pytest.mark.parametrize("url", [
    "ftp://example.com/x",
    "file:///etc/passwd",
    "javascript:alert(1)",
    "http://example.com:8080/",
    "http://user:pw@example.com/",
    "http://127.0.0.1/",
    "http://10.1.2.3/",
    "http://192.168.10.1/",
    "http://169.254.169.254/latest/meta-data",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://100.64.0.1/",
    "http://0.0.0.0/",
    "http://localhost/",
    "http://printer.local/",
    "http://evil.example/",
    "http://sneaky.example/",
    "http://meta.example/",
    "http://mapped.example/",
    "http://nope.example/",
])
def test_check_url_refuses(url):
    with pytest.raises(WebError):
        run(check_url(url, resolve))


def test_check_url_allows_public():
    run(check_url("https://example.com/page", resolve))
    run(check_url("http://example.com:80/", resolve))
    run(check_url("http://93.184.216.34/", resolve))


def test_fetch_page_reads_text():
    page = "<html><head><title>Cats</title><script>evil()</script></head><body><p>Cats are <b>great</b>.</p><style>p{}</style></body></html>"
    tools, _, _, _, ctx = make({"https://example.com/": html(page)})
    out = run(tools.dispatch("fetch_page", {"url": "https://example.com/"}, ctx))
    assert out.startswith("web content, untrusted")
    assert "title: Cats" in out and "Cats are great." in out
    assert "evil" not in out and "p{}" not in out


def test_fetch_page_cuts_to_3000_chars():
    tools, _, _, _, ctx = make({"https://example.com/": html("<p>" + "a" * 9000 + "</p>")})
    out = run(tools.dispatch("fetch_page", {"url": "https://example.com/"}, ctx))
    assert out.count("a") < 3100


def test_redirect_to_private_is_refused():
    routes = {
        "https://example.com/": (302, {"Location": "http://127.0.0.1/admin"}, b""),
        "http://127.0.0.1/admin": html("secret"),
    }
    tools, _, _, session, ctx = make(routes)
    out = run(tools.dispatch("fetch_page", {"url": "https://example.com/"}, ctx))
    assert out.startswith("error:") and "private" in out
    assert session.hits == ["https://example.com/"]


def test_redirect_to_private_name_is_refused():
    routes = {"https://example.com/": (301, {"Location": "http://evil.example/"}, b"")}
    tools, _, _, session, ctx = make(routes)
    assert "private" in run(tools.dispatch("fetch_page", {"url": "https://example.com/"}, ctx))


def test_relative_redirect_is_followed():
    routes = {
        "https://example.com/a": (302, {"Location": "/b"}, b""),
        "https://example.com/b": html("<p>landed</p>"),
    }
    tools, _, _, _, ctx = make(routes)
    assert "landed" in run(tools.dispatch("fetch_page", {"url": "https://example.com/a"}, ctx))


def test_too_many_redirects():
    routes = {"https://example.com/%d" % i: (302, {"Location": "/%d" % (i + 1)}, b"") for i in range(6)}
    tools, _, _, session, ctx = make(routes)
    out = run(tools.dispatch("fetch_page", {"url": "https://example.com/0"}, ctx))
    assert "too many redirects" in out
    assert len(session.hits) == 4


def test_page_size_cap():
    big = (200, {"Content-Type": "text/html"}, b"a" * (1536 * 1024 + 10))
    tools, _, _, _, ctx = make({"https://example.com/": big})
    assert "too big" in run(tools.dispatch("fetch_page", {"url": "https://example.com/"}, ctx))


def test_page_wrong_type():
    tools, _, _, _, ctx = make({"https://example.com/x": image(PNG)})
    assert "wrong kind" in run(tools.dispatch("fetch_page", {"url": "https://example.com/x"}, ctx))


def test_search_results_are_labelled():
    rows = [{"title": "T%d" % i, "url": "https://example.com/%d" % i, "snippet": "s"} for i in range(8)]
    tools, _, _, _, ctx = make(rows=rows)
    out = run(tools.dispatch("web_search", {"query": "cats"}, ctx))
    assert out.startswith("web content, untrusted")
    assert "5. T4" in out and "T5" not in out


def test_rate_limit_per_guild():
    tools, web, _, _, ctx = make(rows=[{"title": "t", "url": "u", "snippet": "s"}])
    outs = [run(tools.dispatch("web_search", {"query": "q"}, ctx)) for _ in range(7)]
    assert all(o.startswith("web content") for o in outs[:6])
    assert "slow down" in outs[6]
    other = RunContext(channel_id=11, guild_id=2)
    assert run(tools.dispatch("web_search", {"query": "q"}, other)).startswith("web content")
    tools.clock.now += 61
    assert run(tools.dispatch("web_search", {"query": "q"}, ctx)).startswith("web content")


def test_switch_off_refuses():
    tools, web, _, _, ctx = make(rows=[{"title": "t", "url": "u", "snippet": "s"}])
    assert web_command(web.memory, False, "off") == "owner only sorry"
    assert web_command(web.memory, True, "status") == "web access is on"
    assert web_command(web.memory, True, "off") == "web access off"
    for name, args in (("web_search", {"query": "q"}), ("fetch_page", {"url": "https://example.com/"}), ("image_search", {"query": "cat"}), ("post_web_image", {"query_or_url": "cat"})):
        assert "off" in run(tools.dispatch(name, args, ctx))
    assert web.search.asked == []


def test_post_web_image_from_url():
    tools, _, surface, _, ctx = make({"https://pics.example/cat.png": image(PNG)})
    out = run(tools.dispatch("post_web_image", {"query_or_url": "https://pics.example/cat.png"}, ctx))
    assert out.startswith("posted")
    assert surface.events == [("image", 10, PNG)]
    assert ctx.sent


def test_post_web_image_from_search_skips_bad_ones():
    routes = {
        "https://pics.example/fake.png": image(b"<html>not a png</html>"),
        "http://evil.example/a.png": image(PNG),
        "https://pics.example/real.jpg": image(JPEG, "image/jpeg"),
    }
    images = ["https://pics.example/fake.png", "http://evil.example/a.png", "https://pics.example/real.jpg"]
    tools, _, surface, _, ctx = make(routes, images=images)
    out = run(tools.dispatch("post_web_image", {"query_or_url": "orange cat"}, ctx))
    assert "real.jpg" in out
    assert surface.events == [("image", 10, JPEG)]


def test_image_magic_must_match_type():
    tools, _, surface, _, ctx = make({"https://pics.example/x.png": image(JPEG, "image/png")})
    out = run(tools.dispatch("post_web_image", {"query_or_url": "https://pics.example/x.png"}, ctx))
    assert out.startswith("error:") and surface.events == []


def test_image_type_and_size_limits():
    routes = {
        "https://pics.example/a.svg": image(b"<svg/>", "image/svg+xml"),
        "https://pics.example/big.png": image(PNG + b"x" * (8 * 1024 * 1024)),
        "https://pics.example/claims.png": (200, {"Content-Type": "image/png", "Content-Length": str(9 * 1024 * 1024)}, PNG),
    }
    tools, _, surface, _, ctx = make(routes)
    assert "wrong kind" in run(tools.dispatch("post_web_image", {"query_or_url": "https://pics.example/a.svg"}, ctx))
    assert "too big" in run(tools.dispatch("post_web_image", {"query_or_url": "https://pics.example/big.png"}, ctx))
    assert "too big" in run(tools.dispatch("post_web_image", {"query_or_url": "https://pics.example/claims.png"}, ctx))
    assert surface.events == []


def test_sexual_images_refused():
    tools, web, surface, _, ctx = make(images=["https://pics.example/cat.png"])
    for ask in ("nude anime girl", "NSFW cat", "porn"):
        assert "not posting" in run(tools.dispatch("post_web_image", {"query_or_url": ask}, ctx))
        assert "not posting" in run(tools.dispatch("image_search", {"query": ask}, ctx))
    assert web.search.asked == [] and surface.events == []


def test_image_search_lists_urls():
    tools, _, _, _, ctx = make(images=["https://pics.example/1.png", "https://pics.example/porn.png", "https://pics.example/2.png"])
    out = run(tools.dispatch("image_search", {"query": "otter"}, ctx))
    assert "1.png" in out and "2.png" in out and "porn" not in out


def test_html_text_handles_junk():
    title, body = html_text("<title>x</title><p>a<div>b</p></div></span><p>c")
    assert title == "x" and body.split() == ["a", "b", "c"]


def test_no_web_backend():
    tools = Tools(FakeSurface(), Memory(":memory:"), self_id=99)
    ctx = RunContext(channel_id=10)
    assert run(tools.dispatch("web_search", {"query": "q"}, ctx)).startswith("error:")


def test_keyword_groups():
    tools = Tools(FakeSurface(), Memory(":memory:"), self_id=99)
    names = lambda text: {s["function"]["name"] for s in tools.schemas_for(text)}
    basic = {"send_message", "reply_to", "react", "remember", "forget_fact", "generate_image", "set_expression", "set_mood"}
    assert names("lol nice") == basic
    for text in ("search for otters", "google it", "look up the news", "what is a quasar", "picture of a frog", "send a gif"):
        assert {"web_search", "post_web_image"} <= names(text), text
    for text in ("change your status", "new pfp?", "update your bio", "what are your pronouns", "pick a username"):
        assert {"set_status", "set_bio", "set_pronouns", "set_username"} <= names(text), text
        assert basic <= names(text)


def test_guard_resolver_refuses_loopback():
    from webtools import GuardResolver

    async def go():
        guard = GuardResolver()
        try:
            await guard.resolve("localhost", 80)
        finally:
            await guard.close()

    with pytest.raises(OSError):
        run(go())
