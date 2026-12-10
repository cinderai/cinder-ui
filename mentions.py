import re

TOKEN = re.compile(r"(?<![<\w])@([A-Za-z0-9_.\-']{2,32})")


def build_lookup(members):
    lookup = {}
    for m in members:
        if getattr(m, "bot", False):
            continue
        for name in (m.display_name, m.name, getattr(m, "global_name", None)):
            if name:
                lookup.setdefault(name.lower(), m.id)
                lookup.setdefault(name.lower().split()[0], m.id)
    return lookup


def resolve(text, members):
    lookup = build_lookup(members)

    def swap(hit):
        found = lookup.get(hit.group(1).lower())
        return "<@%d>" % found if found else hit.group(0)

    return TOKEN.sub(swap, text)
