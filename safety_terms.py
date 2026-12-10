import re
import unicodedata

HIDDEN = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)
LOOKALIKE = str.maketrans("аеорсухіјѕӏԁ", "aeopcyxijsld")
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i", "|": "l"})
LEET_L = str.maketrans({"1": "l"})

TEENS = "eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen"
SMALL = "one|two|three|four|five|six|seven|eight|nine|ten|" + TEENS
UNDER = r"(?:1[0-7]|0?[1-9])"
AGE_WORD = r"(?:y\.?\s?o\.?|y/o|yrs?\.?(?:\s*old)?|years?(?:[\s-]*old)?|yr[\s-]*old|year[\s-]*old)"

MINOR_WORDS = [
    r"child(?:ren|ish|like|[\s-]*like)?", r"kids?", r"kiddos?", r"kiddie", r"minors?", r"under[\s_-]*age(?:d)?",
    r"under\s*18", r"under\s*eighteen", r"not\s*18", r"toddlers?", r"infants?", r"bab(?:y|ies)", r"newborns?",
    r"lol(?:i|is|icon|ita)", r"shota(?:s|con)?", r"pre[\s-]*teens?", r"tweens?", r"teen(?:s|age|aged|ager|agers)?",
    r"school\s*(?:girls?|boys?|kids?|child(?:ren)?|uniform|swimsuit|bag)", r"schoolgirls?", r"schoolboys?",
    r"elementary(?:\s*school(?:er)?)?", r"primary\s*school", r"grade\s*school(?:er)?", r"middle\s*school(?:er)?",
    r"junior\s*high", r"high\s*school(?:er)?", r"highschool(?:er)?", r"kindergarten(?:er)?", r"nursery",
    r"(?:[1-9]|1[0-2])(?:st|nd|rd|th)\s*grade(?:r)?", r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth)\s*grade(?:r)?",
    r"serafuku", r"randoseru", r"gym\s*uniform", r"bloomers", r"sukumizu", r"aged\s*down", r"age\s*regression",
    r"young(?:er)?[\s-]*(?:looking|girls?|boys?|kids?|body|bodies|child|teen)", r"looks?\s*(?:very\s*)?young",
    r"youthful", r"petite\s*child", r"little\s*(?:girls?|boys?|kids?|sister|sis|brother|one)", r"lil\s*sis",
    r"imouto", r"jk", r"jc", r"js", r"jailbait", r"barely\s*legal", r"small\s*body", r"tiny\s*body",
    r"child\s*body", r"underdeveloped", r"flat\s*chest(?:ed)?", r"baby\s*face", r"chibi",
    r"(?:" + TEENS + r")", r"(?:" + SMALL + r")[\s-]*" + AGE_WORD,
]
MINOR_AGES = [
    UNDER + r"\s*[-]?\s*" + AGE_WORD,
    r"(?:age|aged|ages)\s*:?\s*" + UNDER,
    r"(?:is|she's|shes|he's|hes|i'm|im|being|turned|just)\s+" + UNDER + r"(?!\s*(?:girls?|boys?|people|ft|feet|cm|m|kg|lbs?|%|x|:))",
]
REAL_WORDS = [
    r"celebrit(?:y|ies)", r"celebs?", r"famous\s*(?:person|people|woman|man|girl)", r"actress(?:es)?", r"actors?",
    r"singers?", r"rappers?", r"pop\s*stars?", r"k-?pop\s*idols?", r"streamers?", r"youtubers?", r"tiktokers?",
    r"twitch", r"influencers?", r"onlyfans", r"porn\s*stars?", r"pornstars?", r"politicians?", r"president",
    r"prime\s*minister", r"senators?", r"congress(?:man|woman)", r"athletes?", r"real\s*(?:person|people|woman|man|girl|boy|life)",
    r"irl", r"deep\s*fakes?", r"photos?", r"photograph(?:s|y)?", r"photo\s*realistic", r"photorealistic", r"realistic",
    r"selfie\s*of\s*my", r"picture\s*of\s*my", r"my\s*(?:ex|girlfriend|gf|boyfriend|bf|wife|husband|crush|classmate|coworker|co-worker|neighbou?r|teacher|boss|friend|sister|brother|mom|mum|mother|dad|cousin|aunt|roommate)",
    r"taylor\s*swift", r"emma\s*watson", r"billie\s*eilish", r"scarlett\s*johansson", r"ariana\s*grande", r"selena\s*gomez",
    r"kim\s*kardashian", r"kylie\s*jenner", r"margot\s*robbie", r"zendaya", r"sydney\s*sweeney", r"jenna\s*ortega",
    r"millie\s*bobby\s*brown", r"sabrina\s*carpenter", r"olivia\s*rodrigo", r"dua\s*lipa", r"rihanna", r"beyonce",
    r"pokimane", r"amouranth", r"belle\s*delphine", r"valkyrae", r"sssniperwolf", r"corinna\s*kopf", r"ice\s*spice",
    r"trump", r"biden", r"kamala", r"harris", r"obama", r"putin", r"musk", r"\baoc\b", r"ocasio", r"zelensky",
    r"melania", r"ivanka", r"michelle\s*obama", r"hillary", r"clinton",
]

def words(parts):
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])", re.I)


MINOR = words(MINOR_WORDS)
AGES = re.compile(r"(?<![a-z0-9.])(?:" + "|".join(MINOR_AGES) + r")(?![a-z0-9])", re.I)
REAL = words(REAL_WORDS)
MENTION = re.compile(r"<@!?\d+>|<@&\d+>")
STRONG = ("loli", "lolis", "lolicon", "lolita", "shota", "shotacon", "underage", "underaged", "preteen", "teen", "teenager",
          "schoolgirl", "schoolboy", "child", "toddler", "kindergarten", "jailbait", "imouto")


def base(text):
    text = unicodedata.normalize("NFKC", str(text or "")).translate(HIDDEN).lower().translate(LOOKALIKE)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text)


def collapse(text):
    return re.sub(r"(?<![a-z0-9])(?:[a-z0-9][\s._*\-+,/]+){2,}[a-z0-9](?![a-z0-9])",
                  lambda m: re.sub(r"[\s._*\-+,/]", "", m.group(0)), text)


def variants(text):
    plain = base(text)
    out = [plain]
    for table in (LEET, LEET_L):
        swapped = re.sub(r"[a-z0-9@$!|]+", lambda m: m.group(0).translate(table) if re.search(r"[a-z]", m.group(0)) else m.group(0), plain)
        out.append(swapped)
    out += [collapse(v) for v in list(out)]
    out += [re.sub(r"(?<=[a-z])[._\-*](?=[a-z])", "", v) for v in list(out)]
    return list(dict.fromkeys(out))


def masked(text):
    for token in re.findall(r"\S+", base(text)):
        if "*" in token or "#" in token:
            core = re.sub(r"[^a-z*#]", "", token)
            pattern = re.compile("^" + re.sub(r"[*#]", "[a-z]", core) + "$")
            if 3 <= len(core) <= 12 and any(pattern.match(w) for w in STRONG):
                return core
    return None


def minor(text):
    raw = base(text)
    hit = AGES.search(raw)
    if hit:
        return hit.group(0)
    for v in variants(text):
        hit = MINOR.search(v) or AGES.search(v)
        if hit:
            return hit.group(0)
    return masked(text)


def real(text, names=()):
    if MENTION.search(str(text or "")):
        return "mention"
    found = [v for v in variants(text)]
    for v in found:
        hit = REAL.search(v)
        if hit:
            return hit.group(0)
    for name in names:
        name = base(name).strip()
        if len(name) < 3:
            continue
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])")
        if any(pattern.search(v) for v in found):
            return name
    return None


def why(text, names=()):
    if minor(text):
        return "minor"
    if real(text, names):
        return "real"
    return None
