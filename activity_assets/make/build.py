import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from lib import *

CIN = cinder_scene_ready()


def head_crop(scale_w):
    return CIN.crop((60, 0, 860, 800))


def background():
    w, h = 1024, 576
    img = scene(w, h, seed=11, box=(40, 40, 330, 400), panes=(2, 2))
    img2 = scene(w, h, seed=12, box=(700, 90, 990, 470), panes=(2, 3))
    a = np.array(img, float)
    b = np.array(img2, float)
    xs = np.linspace(0, 1, w)[None, :, None]
    arr = a * np.clip(1 - xs * 2, 0, 1) + b * np.clip(xs * 2 - 1, 0, 1)
    mid = np.clip(1 - np.abs(xs - 0.5) * 2, 0, 1)
    arr = arr + (a + b) * 0 + 0
    img = Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB")
    cm = radial(w, h, w / 2, h / 2, w * 0.42, h * 0.62, 0.7)
    arr = np.array(img, float) * (1 - 0.93 * cm)[:, :, None]
    arr += np.array((7, 9, 18), float) * (cm[:, :, None] * 0.9)
    img = Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB")
    ears = cinder_scene_ready()
    rng = np.random.default_rng(5)
    img = finish(img, 0.5, 2, 2)
    return img


def cover():
    w, h = 1024, 576
    img = scene(w, h, seed=21, box=(360, 50, 760, 420), panes=(3, 2))
    arr = np.array(img, float)
    xs = np.linspace(0, 1, w)[None, :, None]
    arr *= np.clip(0.35 + xs * 0.9, 0, 1)
    img = Image.fromarray(arr.astype("uint8"), "RGB")
    img = place(img, CIN, 500, 36, 0.58)
    img, tw = title(img, "Cinder", (56, 270), 130, "ls")
    d = ImageDraw.Draw(img)
    f = font(UI_FONT, 26)
    d.text((62, 322), "cat girl in your voice chat", font=f, fill=(210, 195, 175))
    d.line((62, 304, 62 + tw * 0.55, 304), fill=AMBER, width=2)
    return finish(img, 0.6, 2, 3)


def banner():
    w, h = 1920, 1080
    img = scene(w, h, seed=31, box=(640, 90, 1460, 780), panes=(4, 3))
    arr = np.array(img, float)
    xs = np.linspace(0, 1, w)[None, :, None]
    arr *= np.clip(0.3 + xs * 0.9, 0, 1)
    img = Image.fromarray(arr.astype("uint8"), "RGB")
    img = place(img, CIN, 1060, 60, 1.0)
    img, tw = title(img, "Cinder", (130, 560), 240, "ls")
    d = ImageDraw.Draw(img)
    d.line((140, 596, 140 + tw * 0.5, 596), fill=AMBER, width=3)
    d.text((140, 625), "a Discord Activity", font=font(UI_FONT, 50), fill=(225, 208, 185))
    d.text((140, 700), "see her face, share your screen, chat", font=font(UI_FONT, 32), fill=(160, 150, 150))
    return finish(img, 0.6, 2.5, 4)


def icon():
    s = 512
    img = gradient(s, s, (24, 20, 36), (7, 8, 16))
    g = radial(s, s, s * 0.5, s * 0.5, s * 0.55, s * 0.55, 1.6)
    img = add_glow(img, g, (255, 150, 50), 0.4)
    img = img.convert("RGBA")
    rng = np.random.default_rng(8)
    img.alpha_composite(rain(s, s, (0, 0, s, s), rng, 160, alpha=40))
    img = img.convert("RGB")
    sc = 0.62
    img = place(img, CIN, -95 * 0 + (s - 896 * sc) / 2, 20, sc)
    return vignette(img, 0.4)


def tile():
    w, h = 640, 360
    img = scene(w, h, seed=41, box=(300, 30, 600, 250), panes=(2, 2))
    img = place(img, CIN, 360, 30, 0.38)
    img, _ = title(img, "Cinder", (26, 215), 74, "ls", spacing=0.03)
    return finish(img, 0.55, 2, 5)


def logo_mark():
    s = 512
    img = icon()
    return img


UI_BG = (22, 26, 38)
UI_PANEL = (30, 35, 51)
UI_BORDER = (51, 58, 72)


def frame(tab, w=1280, h=720):
    img = scene(w, h, seed=51, box=(70, 60, 560, 420), panes=(3, 2))
    arr = np.array(img, float) * 0.22
    img = Image.fromarray(arr.astype("uint8"), "RGB").filter(ImageFilter.GaussianBlur(5))
    img = img.convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    pad = 70
    d.rounded_rectangle((pad, 52, w - pad, h - 52), 22, fill=UI_BG + (240,), outline=UI_BORDER, width=2)
    d.ellipse((pad + 28, 82, pad + 42, 96), fill=(240, 140, 0))
    d.text((pad + 54, 89), "Cinder", font=font(UI_BOLD, 24), fill=(235, 235, 245), anchor="lm")
    d.text((w - pad - 28, 89), "in voice: Late Night Lounge", font=font(UI_FONT, 20), fill=(139, 148, 168), anchor="rm")
    names = ["Face", "Screen", "Chat"]
    tw = (w - 2 * pad - 56 - 16) // 3
    for i, n in enumerate(names):
        x = pad + 28 + i * (tw + 8)
        on = n == tab
        d.rounded_rectangle((x, h - 52 - 20 - 54, x + tw, h - 52 - 20), 10, fill=(59, 91, 219) if on else (31, 36, 48), outline=(92, 124, 250) if on else UI_BORDER, width=2)
        d.text((x + tw / 2, h - 52 - 20 - 27), n, font=font(UI_BOLD if on else UI_FONT, 24), fill=(255, 255, 255) if on else (220, 222, 232), anchor="mm")
    box = (pad + 28, 120, w - pad - 28, h - 52 - 20 - 54 - 18)
    return img, d, box


def shot_face():
    img, d, box = frame("Face")
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    inner = scene(bw, bh, seed=61, box=(int(bw * 0.1), 20, int(bw * 0.9), int(bh * 0.7)), panes=(4, 2))
    inner = Image.fromarray((np.array(inner, float) * 0.6).astype("uint8"), "RGB")
    sc = bh * 1.05 / 1152
    inner = place(inner, CIN, (bw - 896 * sc) / 2, bh * 0.0 + 6, sc)
    m = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, bw, bh), 16, fill=255)
    img.paste(inner.convert("RGBA"), (x0, y0), m)
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((x0 + 18, y1 - 62, x0 + 18 + 300, y1 - 18), 12, fill=(0, 0, 0, 150))
    d.text((x0 + 34, y1 - 40), "listening...", font=font(UI_FONT, 22), fill=(255, 200, 110), anchor="lm")
    return finish(img.convert("RGB"), 0.4, 1.5, 7)


def shot_screen():
    img, d, box = frame("Screen")
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, 16, fill=(18, 22, 34), outline=UI_BORDER, width=2)
    d.rectangle((x0 + 2, y0 + 2, x1 - 2, y0 + 40), fill=(28, 33, 48))
    for i, c in enumerate([(235, 90, 90), (235, 190, 80), (110, 200, 120)]):
        d.ellipse((x0 + 18 + i * 24, y0 + 14, x0 + 32 + i * 24, y0 + 28), fill=c)
    d.text((x0 + 130, y0 + 21), "her desktop", font=font(UI_FONT, 18), fill=(139, 148, 168), anchor="lm")
    wx0, wy0, wx1, wy1 = x0 + 40, y0 + 80, x0 + 520, y0 + 330
    d.rounded_rectangle((wx0, wy0, wx1, wy1), 10, fill=(14, 17, 26), outline=(60, 68, 90), width=2)
    d.rectangle((wx0 + 2, wy0 + 2, wx1 - 2, wy0 + 30), fill=(34, 40, 58))
    d.text((wx0 + 14, wy0 + 16), "terminal", font=font(UI_FONT, 16), fill=(180, 186, 205), anchor="lm")
    lines = ["$ ls ~/songs", "midnight.mp3  rain.wav", "$ play rain-loop.wav", "now playing: rain-loop", "$ _"]
    for i, t in enumerate(lines):
        d.text((wx0 + 18, wy0 + 56 + i * 34), t, font=font("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 18), fill=(130, 220, 150) if i % 2 == 0 else (200, 205, 220))
    wx0, wy0, wx1, wy1 = x0 + 330, y0 + 170, x1 - 60, y1 - 50
    d.rounded_rectangle((wx0, wy0, wx1, wy1), 10, fill=(24, 20, 30), outline=(110, 90, 70), width=2)
    d.rectangle((wx0 + 2, wy0 + 2, wx1 - 2, wy0 + 30), fill=(44, 34, 40))
    d.text((wx0 + 14, wy0 + 16), "browser", font=font(UI_FONT, 16), fill=(220, 190, 160), anchor="lm")
    d.rounded_rectangle((wx0 + 20, wy0 + 46, wx1 - 20, wy0 + 78), 8, fill=(14, 12, 18))
    d.text((wx0 + 34, wy0 + 62), "lofi rain for studying", font=font(UI_FONT, 18), fill=(190, 180, 170), anchor="lm")
    for i in range(3):
        yy = wy0 + 102 + i * 70
        d.rounded_rectangle((wx0 + 20, yy, wx0 + 160, yy + 54), 6, fill=(60, 44, 40))
        d.rectangle((wx0 + 178, yy + 6, wx0 + 178 + 300 - i * 50, yy + 18), fill=(200, 190, 180))
        d.rectangle((wx0 + 178, yy + 30, wx0 + 178 + 200 - i * 30, yy + 40), fill=(110, 105, 105))
    c = tone(cinder(), 1.0).crop((60, 0, 860, 820)).resize((200, 205), Image.LANCZOS)
    mk = Image.new("L", c.size, 0)
    ImageDraw.Draw(mk).rounded_rectangle((0, 0, c.width, c.height), 16, fill=255)
    d.rounded_rectangle((x1 - 244, y0 + 56, x1 - 36, y0 + 270), 20, fill=(0, 0, 0, 160), outline=AMBER + (255,), width=3)
    img.alpha_composite(c.resize((196, 200)), (x1 - 240, y0 + 62))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((x0 + 18, y1 - 10 - 0, x0 + 18, y1 - 10), 1)
    return finish(img.convert("RGB"), 0.4, 1.5, 8)


def shot_chat():
    img, d, box = frame("Chat")
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, 16, fill=(24, 28, 40), outline=UI_BORDER, width=2)
    msgs = [
        ("12:41", "ok but who left the window open, it's pouring"),
        ("12:42", "i'm fine, i have a hoodie and a very warm monitor"),
        ("12:44", "play me that rain song again? i'll hum along"),
        ("12:47", "nya. you're up way too late, you know that"),
    ]
    yy = y0 + 24
    for t, m in msgs:
        f = font(UI_FONT, 24)
        wdt = int(f.getlength(m)) + 40
        d.rounded_rectangle((x0 + 28, yy, x0 + 28 + wdt, yy + 78), 14, fill=(35, 39, 51))
        d.text((x0 + 48, yy + 26), m, font=f, fill=(232, 232, 238), anchor="lm")
        d.text((x0 + 48, yy + 58), t, font=font(UI_FONT, 15), fill=(139, 148, 168), anchor="lm")
        yy += 96
    c = tone(cinder(), 1.0).crop((60, 0, 860, 800))
    c = c.resize((int(c.width * 0.36), int(c.height * 0.36)), Image.LANCZOS)
    cx, cy = x1 - c.width - 30, y1 - c.height - 20
    gl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).ellipse((cx - 20, cy + 40, cx + c.width + 20, cy + c.height + 30), fill=(255, 150, 50, 40))
    img.alpha_composite(gl.filter(ImageFilter.GaussianBlur(30)))
    img.alpha_composite(rim(c, radius=8, strength=0.35), (cx, cy))
    return finish(img.convert("RGB"), 0.4, 1.5, 9)


def shot_banner_frame():
    img, d, box = frame("Face")
    return img


if __name__ == "__main__":
    save(background(), "background_1024x576.png")
    save(cover(), "cover_art_1024x576.png")
    save(icon(), "app_icon_512.png")
    save(tile(), "tile_640x360.png")
    save(banner(), "banner_1920x1080.png")
    save(shot_face(), "screenshot_1_face_1280x720.png")
    save(shot_screen(), "screenshot_2_screen_1280x720.png")
    save(shot_chat(), "screenshot_3_chat_1280x720.png")
