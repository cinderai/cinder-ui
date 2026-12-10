import atexit
import json
import os
import re

OUT = os.environ.get("RE_HARVEST_OUT", "re_vectors.json")
CAP = 80
KEEP = re.I | re.M | re.S | re.X
seen = {}
rows = []
real_compile = re.compile
real_funcs = {name: getattr(re, name) for name in ("search", "match", "fullmatch", "findall", "finditer", "sub", "subn", "split")}


def span(m):
    if m is None:
        return None
    return [m.start(), m.end(), m.group(0), list(m.groups())]


def note(pattern, flags, op, text, extra, result):
    if not isinstance(pattern, str) or not isinstance(text, str) or len(text) > 3000:
        return
    if flags & ~(KEEP | re.U):
        return
    key = (pattern, flags & KEEP)
    bucket = seen.setdefault(key, set())
    ident = (op, text, json.dumps(extra, ensure_ascii=True))
    if ident in bucket or len(bucket) >= CAP:
        return
    bucket.add(ident)
    rows.append({"pattern": pattern, "flags": flags & KEEP, "op": op, "text": text, "extra": extra, "result": result})


class Proxy:
    def __init__(self, inner):
        self.inner = inner
        self.pattern = inner.pattern
        self.flags = inner.flags
        self.groups = inner.groups
        self.groupindex = inner.groupindex

    def search(self, text, *a):
        m = self.inner.search(text, *a)
        if not a:
            note(self.pattern, self.flags, "search", text, None, span(m))
        return m

    def match(self, text, *a):
        m = self.inner.match(text, *a)
        if not a:
            note(self.pattern, self.flags, "match", text, None, span(m))
        return m

    def fullmatch(self, text, *a):
        m = self.inner.fullmatch(text, *a)
        if not a:
            note(self.pattern, self.flags, "fullmatch", text, None, span(m))
        return m

    def findall(self, text, *a):
        out = self.inner.findall(text, *a)
        if not a:
            note(self.pattern, self.flags, "findall", text, None, [list(x) if isinstance(x, tuple) else x for x in out])
        return out

    def finditer(self, text, *a):
        out = list(self.inner.finditer(text, *a))
        if not a:
            note(self.pattern, self.flags, "finditer", text, None, [span(m) for m in out])
        return iter(out)

    def sub(self, repl, text, count=0):
        out = self.inner.sub(repl, text, count)
        if isinstance(repl, str):
            note(self.pattern, self.flags, "sub", text, [repl, count], out)
        return out

    def subn(self, repl, text, count=0):
        out = self.inner.subn(repl, text, count)
        if isinstance(repl, str):
            note(self.pattern, self.flags, "sub", text, [repl, count], out[0])
        return out

    def split(self, text, maxsplit=0):
        out = self.inner.split(text, maxsplit)
        note(self.pattern, self.flags, "split", text, [maxsplit], out)
        return out

    def __getattr__(self, name):
        return getattr(self.inner, name)


def compile(pattern, flags=0):
    inner = real_compile(pattern, flags)
    return Proxy(inner) if isinstance(pattern, str) else inner


def wrap(name):
    def fn(pattern, *a, **k):
        if isinstance(pattern, Proxy):
            pattern = pattern.inner
        flags = k.get("flags", 0)
        if name in ("search", "match", "fullmatch", "findall", "finditer") and len(a) > 1:
            flags = a[1]
        if name in ("sub", "subn") and len(a) > 3:
            flags = a[3]
        if name == "split" and len(a) > 2:
            flags = a[2]
        compiled = real_compile(pattern, flags) if isinstance(pattern, str) else pattern
        proxy = Proxy(compiled)
        if name in ("search", "match", "fullmatch", "findall", "finditer"):
            return getattr(proxy, name)(a[0])
        if name in ("sub", "subn"):
            count = k.get("count", a[2] if len(a) > 2 else 0)
            return getattr(proxy, name)(a[0], a[1], count)
        if name == "split":
            return proxy.split(a[0], k.get("maxsplit", a[1] if len(a) > 1 else 0))
    return fn


re.compile = compile
for _name in real_funcs:
    setattr(re, _name, wrap(_name))


@atexit.register
def dump():
    with open(OUT, "w") as f:
        json.dump(rows, f, ensure_ascii=True)
