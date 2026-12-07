"""ALAB kiosk look & feel.

The design (red swooshes, cream cards, gold / red buttons, Anton + Roboto lettering) is drawn
with Pillow and shown on a Tk Canvas. Everything is laid out in a 1440 x 810 "design space"
(the size of the original design file) and scaled to whatever screen the kiosk runs on, so the
same coordinates work on 1280x800, 1366x768, 1920x1080 ...

Fonts and artwork live in the assets/ folder - nothing has to be installed on the PC.
"""
import math
import os
import re
import time
import tkinter as tk
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageTk

BASE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(BASE, "assets")
DW, DH = 1440, 810                      # design space

RS = getattr(Image, "Resampling", Image)         # Pillow 9 / 10+ compatibility
TR = getattr(Image, "Transform", Image)

MAROON = (94, 11, 28)
DARK = (112, 2, 2)
RED = (225, 3, 15)
GOLD = (241, 170, 34)
GOLD_LIGHT = (254, 223, 156)
GOLD_EDGE = (236, 172, 46)
CREAM = (251, 238, 208)
GREEN = (51, 171, 51)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
TAN = (240, 224, 186)
GRAY_FILL = (214, 205, 186)
GRAY_TEXT = (150, 140, 120)
AMBER = (241, 170, 34)


# ======================================================================
# Fonts and text
# ======================================================================
_fonts = {}


def font(kind, px, weight=400):
    px = max(1, int(round(px)))
    key = (kind, px, weight)
    f = _fonts.get(key)
    if f is None:
        folder = os.path.join(ASSETS, "fonts")
        if kind == "anton":
            f = ImageFont.truetype(os.path.join(folder, "Anton-Regular.ttf"), px)
        else:
            name = "Roboto-var.ttf" if kind == "roboto" else "OpenSans-var.ttf"
            f = ImageFont.truetype(os.path.join(folder, name), px)
            try:
                f.set_variation_by_axes([weight, 100])      # axes: weight, width
            except Exception:
                pass
        _fonts[key] = f
    return f


def _wrap(text, f, max_px):
    lines = []
    for para in text.split("\n"):
        words, cur = para.split(" "), ""
        for w in words:
            trial = (cur + " " + w).strip()
            if cur and f.getlength(trial) > max_px:
                lines.append(cur)
                cur = w
            else:
                cur = trial
        lines.append(cur)
    return lines


@lru_cache(maxsize=1500)
def text_image(text, kind, px, color, weight=400, shear=0.0, align="left", max_px=0, line_gap=1.12):
    """Returns (image, pad, cap_top, baseline) - cap_top/baseline are measured from the image top."""
    f = font(kind, px, weight)
    lines = _wrap(text, f, max_px) if max_px else text.split("\n")
    asc, desc = f.getmetrics()
    lh = int(round((asc + desc) * (line_gap if len(lines) > 1 else 1.0)))
    widths = [int(math.ceil(f.getlength(l))) for l in lines]
    w, pad = max(max(widths), 1), 3
    im = Image.new("RGBA", (w + 2 * pad, lh * len(lines) + 2 * pad), color + (0,))
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        x = pad + ((w - widths[i]) // 2 if align == "center" else (w - widths[i]) if align == "right" else 0)
        d.text((x, pad + i * lh), l, font=f, fill=color + (255,))
    if shear:
        extra = int(math.ceil(abs(shear) * im.height))
        im = im.transform((im.width + extra, im.height), TR.AFFINE, (1, shear, -shear * im.height, 0, 1, 0),
                          resample=RS.BICUBIC)
    cap = f.getbbox("H")
    return im, pad, pad + cap[1], pad + cap[3]


# ======================================================================
# Shapes, gradients, artwork
# ======================================================================
@lru_cache(maxsize=600)
def rrect(w, h, r, fill, outline=None, ow=0, ss=3):
    """Anti-aliased rounded rectangle. fill / outline are RGB tuples (fill may be None)."""
    w, h = max(1, int(w)), max(1, int(h))
    W, H, R = w * ss, h * ss, int(r * ss)
    outer = Image.new("L", (W, H), 0)
    ImageDraw.Draw(outer).rounded_rectangle((0, 0, W - 1, H - 1), R, fill=255)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if outline and ow:
        inner = Image.new("L", (W, H), 0)
        o = int(ow * ss)
        ImageDraw.Draw(inner).rounded_rectangle((o, o, W - 1 - o, H - 1 - o), max(0, R - o), fill=255)
        ring = ImageChops.subtract(outer, inner)
        if fill:
            im.paste(Image.new("RGBA", (W, H), fill + (255,)), mask=inner)
        im.paste(Image.new("RGBA", (W, H), outline + (255,)), mask=ring)
    else:
        im.paste(Image.new("RGBA", (W, H), (fill or WHITE) + (255,)), mask=outer)
    return im.resize((w, h), RS.LANCZOS)


@lru_cache(maxsize=16)
def gold_panel(w, h, r):
    g = Image.radial_gradient("L").resize((w, h), RS.BICUBIC)
    col = ImageOps.colorize(g, black=GOLD_LIGHT, white=GOLD_EDGE).convert("RGBA")
    mask = rrect(w, h, r, WHITE).getchannel("A")
    col.putalpha(mask)
    return col


@lru_cache(maxsize=64)
def disc(d, color, glyph_name=None, ring=True):
    ss = 4
    S = d * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.ellipse((0, 0, S - 1, S - 1), fill=color + (255,))
    if ring:
        dr.ellipse((S * .055, S * .055, S * .945, S * .945), outline=WHITE + (255,), width=max(2, int(S * .03)))
    im = im.resize((d, d), RS.LANCZOS)
    if glyph_name:
        g = glyph(glyph_name, int(d * .62))
        im.alpha_composite(g, ((d - g.width) // 2, (d - g.height) // 2))
    return im


@lru_cache(maxsize=128)
def glyph(name, px, color=WHITE):
    im = Image.open(os.path.join(ASSETS, "glyphs", name + ".png")).convert("RGBA").resize((px, px), RS.LANCZOS)
    if color != WHITE:
        solid = Image.new("RGBA", im.size, color + (255,))
        solid.putalpha(im.getchannel("A"))
        return solid
    return im


@lru_cache(maxsize=64)
def equipment_icon(name, px, dim=False):
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    im = None
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        p = os.path.join(ASSETS, "equipment", slug + ext)
        if os.path.exists(p):
            im = Image.open(p).convert("RGBA")
            break
    if im is None:                                           # no artwork for this item yet: monogram
        base = rrect(px, px, px // 6, GOLD)
        t, pad, ct, bl = text_image((name[:1] or "?").upper(), "anton", int(px * .6), MAROON)
        base = base.copy()
        base.alpha_composite(t, ((px - t.width) // 2, int(px / 2 - (ct + bl) / 2)))
        im = base
    im.thumbnail((px, px), RS.LANCZOS)
    out = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    out.alpha_composite(im, ((px - im.width) // 2, (px - im.height) // 2))
    if dim:
        a = out.getchannel("A").point(lambda v: int(v * .35))
        out.putalpha(a)
    return out


_bg_cache = {}


def background(name, W, H):
    key = (name, W, H)
    if key not in _bg_cache:
        im = Image.open(os.path.join(ASSETS, f"bg_{name}.png")).convert("RGB")
        scale = max(W / im.width, H / im.height)                      # "cover"
        im = im.resize((max(W, int(im.width * scale)), max(H, int(im.height * scale))), RS.LANCZOS)
        left, top = (im.width - W) // 2, (im.height - H) // 2
        _bg_cache[key] = im.crop((left, top, left + W, top + H))
    return _bg_cache[key]


def asset(name):
    return Image.open(os.path.join(ASSETS, name)).convert("RGBA")


def darker(color, k=.80):
    return tuple(int(c * k) for c in color)


# ======================================================================
# Stage: one Tk canvas + design-space helpers
# ======================================================================
class Stage:
    TAP_GAP = 0.18                                  # seconds - ignores accidental double taps

    def __init__(self, parent, W, H, bg="main"):
        self.W, self.H = W, H
        self.f = min(W / DW, H / DH)
        self.ox, self.oy = (W - DW * self.f) / 2, (H - DH * self.f) / 2
        self.c = tk.Canvas(parent, width=W, height=H, highlightthickness=0, bd=0, bg="white")
        self.c.pack(fill="both", expand=True)
        self._refs = []
        self._lref = {}                 # canvas item -> PhotoImage of a Label (so it is never garbage-collected)
        self._last_tap = 0.0
        self.photo(background(bg, W, H), 0, 0)

    # ---- coordinates ----
    def X(self, v):
        return int(round(self.ox + v * self.f))

    def Y(self, v):
        return int(round(self.oy + v * self.f))

    def S(self, v):
        return max(1, int(round(v * self.f)))

    def rect_px(self, x0, y0, x1, y1):
        X0, Y0, X1, Y1 = self.X(x0), self.Y(y0), self.X(x1), self.Y(y1)
        return X0, Y0, max(1, X1 - X0), max(1, Y1 - Y0)

    # ---- basic items ----
    def photo(self, pil, x, y, anchor="nw", tags=()):
        ph = ImageTk.PhotoImage(pil)
        self._refs.append(ph)
        return self.c.create_image(x, y, image=ph, anchor=anchor, tags=tags)

    def place(self, pil, x, y, tags=()):
        """Place a PIL image with its top-left at design coords (x, y), scaled to the screen."""
        w, h = max(1, round(pil.width * self.f)), max(1, round(pil.height * self.f))
        return self.photo(pil.resize((w, h), RS.LANCZOS), self.X(x), self.Y(y), tags=tags)

    def set_state(self, tag, visible):
        self.c.itemconfigure(tag, state="normal" if visible else "hidden")

    # ---- static decoration ----
    def card(self, x0, y0, x1, y1, r=58):
        X, Y, w, h = self.rect_px(x0, y0, x1, y1)
        return self.photo(rrect(w, h, self.S(r), CREAM), X, Y)

    def rect(self, x0, y0, x1, y1, r=14, fill=WHITE, outline=None, ow=0, tags=()):
        X, Y, w, h = self.rect_px(x0, y0, x1, y1)
        return self.photo(rrect(w, h, self.S(r), fill, outline, self.S(ow) if ow else 0), X, Y, tags=tags)

    def gold(self, x0, y0, x1, y1, r=16):
        X, Y, w, h = self.rect_px(x0, y0, x1, y1)
        return self.photo(gold_panel(w, h, self.S(r)), X, Y)

    def header(self):
        """Small logo, top-left of every content page."""
        em = asset("emblem.png").resize((self.S(94.5), self.S(94.5)), RS.LANCZOS)
        self.photo(em, self.X(45), self.Y(43))
        wm = asset("wordmark.png")
        k = 0.7244 / 5.0                                   # wordmark.png is a 5x render of the home lockup
        wm = wm.resize((self.S(wm.width * k), self.S(wm.height * k)), RS.LANCZOS)
        self.photo(wm, self.X(143.3), self.Y(25))

    def home_logo(self):
        em = asset("emblem.png").resize((self.S(171), self.S(171)), RS.LANCZOS)
        self.photo(em, self.X(468.6), self.Y(77.3))
        wm = asset("wordmark.png")
        wm = wm.resize((self.S(wm.width / 5), self.S(wm.height / 5)), RS.LANCZOS)
        self.photo(wm, self.X(628), self.Y(98))

    def title(self, text, cy=240, glyph_name=None):
        """Dark rounded square + big italic heading, as in the design."""
        self.rect(144, cy - 35, 210, cy + 35, r=15, fill=DARK)
        if glyph_name:
            g = glyph(glyph_name, self.S(44))
            self.photo(g, self.X(177) - g.width // 2, self.Y(cy) - g.height // 2)
        return Label(self, 225, cy + 3, text, kind="anton", size=39, color=MAROON, shear=0.2, v="mid")

    def status_disc(self, cx, cy, d, color, glyph_name):
        im = disc(self.S(d), color, glyph_name)
        return self.photo(im, self.X(cx) - im.width // 2, self.Y(cy) - im.height // 2)

    # ---- interaction ----
    def tap(self, command):
        now = time.time()
        if now - self._last_tap < self.TAP_GAP or command is None:
            return
        self._last_tap = now
        self.c.after(8, command)


class Label:
    """Text that can be changed later. (x, y) in design space.
    h: left | center | right      v: top | mid (centre of capital letters) | base"""

    def __init__(self, stage, x, y, text="", kind="roboto", size=16, color=MAROON, weight=400, shear=0.0,
                 h="left", v="mid", max_w=0, align=None, tags=()):
        self.s, self.x, self.y = stage, x, y
        self.kind, self.size, self.color, self.weight = kind, size, color, weight
        self.shear, self.h, self.v, self.max_w = shear, h, v, max_w
        self.align = align or {"left": "left", "center": "center", "right": "right"}[h]
        self.item = stage.c.create_image(0, 0, anchor="nw", tags=tags)
        self._ref = None
        self.set(text)

    def set(self, text, color=None):
        if color:
            self.color = color
        s = self.s
        img, pad, cap_top, base = text_image(text or " ", self.kind, s.S(self.size) if self.size else 12,
                                             self.color, self.weight, self.shear, self.align,
                                             s.S(self.max_w) if self.max_w else 0)
        self._ref = ImageTk.PhotoImage(img)
        s._lref[self.item] = self._ref
        X, Y = s.X(self.x), s.Y(self.y)
        left = X - pad if self.h == "left" else X - img.width // 2 if self.h == "center" else X - img.width + pad
        top = (Y - pad if self.v == "top" else Y - int((cap_top + base) / 2) if self.v == "mid" else Y - base)
        s.c.coords(self.item, left, top)
        s.c.itemconfigure(self.item, image=self._ref)

    def hide(self, hidden=True):
        self.s.c.itemconfigure(self.item, state="hidden" if hidden else "normal")


# ======================================================================
# Buttons, fields, keys
# ======================================================================
_STYLE = {   # fill, outline, outline_w, text colour
    "gold": (GOLD, None, 0, MAROON),
    "red": (RED, None, 0, WHITE),
    "white": (WHITE, BLACK, 3, MAROON),
    "key": (WHITE, MAROON, 2, MAROON),
    "func": (TAN, BLACK, 2, MAROON),
    "sel": (GOLD, MAROON, 4, MAROON),
    "plain": (WHITE, None, 0, MAROON),
}


class Button:
    """A tappable rounded button. `render(state)` may be supplied for fully custom looks
    (state is 'normal', 'pressed' or 'disabled' and it must return an RGBA image of w x h px)."""

    def __init__(self, stage, x0, y0, x1, y1, text="", kind="gold", command=None, size=21, r=14, weight=700,
                 glyph_name=None, enabled=True, render=None, tags=()):
        self.s, self.command, self.kind = stage, command, kind
        self.text, self.size, self.r, self.weight, self.glyph_name = text, size, r, weight, glyph_name
        self.enabled, self.render = enabled, render
        self.X, self.Y, self.w, self.h = stage.rect_px(x0, y0, x1, y1)
        self.item = stage.c.create_image(self.X, self.Y, anchor="nw", tags=tags)
        self._ph = {}
        self._down = False
        self.refresh()
        stage.c.tag_bind(self.item, "<ButtonPress-1>", self._press)
        stage.c.tag_bind(self.item, "<ButtonRelease-1>", self._release)

    # ---- rendering ----
    def _image(self, state):
        if self.render:
            return self.render(state, self.w, self.h)
        fill, outline, ow, fg = _STYLE[self.kind]
        if state == "disabled":
            fill, outline, fg = GRAY_FILL, (GRAY_TEXT if outline else None), GRAY_TEXT
        elif state == "pressed":
            fill = darker(fill)
        base = rrect(self.w, self.h, self.s.S(self.r), fill, outline, self.s.S(ow) if ow else 0).copy()
        if self.text:
            lines = self.text
            t, pad, ct, bl = text_image(lines, "roboto", self.s.S(self.size), fg, self.weight, 0.0, "center")
            gx = 0
            if self.glyph_name:
                g = glyph(self.glyph_name, int(self.h * .55), fg)
                total = g.width + 10 + t.width
                gx = (self.w - total) // 2
                base.alpha_composite(g, (gx, (self.h - g.height) // 2))
                tx = gx + g.width + 10
            else:
                tx = (self.w - t.width) // 2
            base.alpha_composite(t, (tx, int(self.h / 2 - (ct + bl) / 2)))
        elif self.glyph_name:
            g = glyph(self.glyph_name, int(self.h * .6), _STYLE[self.kind][3])
            base.alpha_composite(g, ((self.w - g.width) // 2, (self.h - g.height) // 2))
        return base

    def refresh(self):
        self._ph = {}
        self._show("normal" if self.enabled else "disabled")

    def _show(self, state):
        if state not in self._ph:
            self._ph[state] = ImageTk.PhotoImage(self._image(state))
        self.s.c.itemconfigure(self.item, image=self._ph[state])

    # ---- changes ----
    def set_text(self, text):
        self.text = text
        self.refresh()

    def set_enabled(self, on):
        self.enabled = bool(on)
        self._show("normal" if self.enabled else "disabled")

    def show(self, visible=True):
        self.s.c.itemconfigure(self.item, state="normal" if visible else "hidden")

    def set_kind(self, kind):
        if kind != self.kind:
            self.kind = kind
            self.refresh()

    # ---- events ----
    def _press(self, _e):
        if self.enabled:
            self._down = True
            self._show("pressed")

    def _release(self, e):
        if not self._down:
            return
        self._down = False
        self._show("normal" if self.enabled else "disabled")
        x0, y0, x1, y1 = self.X, self.Y, self.X + self.w, self.Y + self.h
        if x0 <= e.x <= x1 and y0 <= e.y <= y1:
            self.s.tap(self.command)


class Field:
    """White input box (design: rounded, black outline). Text is set from code; tapping focuses it."""

    def __init__(self, stage, x0, y0, x1, y1, placeholder="", on_tap=None, size=24, r=16, tags=()):
        self.s, self.placeholder, self.focused = stage, placeholder, False
        self.X, self.Y, self.w, self.h = stage.rect_px(x0, y0, x1, y1)
        self.r = stage.S(r)
        self.item = stage.c.create_image(self.X, self.Y, anchor="nw", tags=tags)
        self._ph = {}
        self.label = Label(stage, x0 + 22, (y0 + y1) / 2, "", kind="roboto", size=size, weight=500, h="left", v="mid",
                           tags=tags)
        self.text = ""
        self._draw()
        if on_tap:
            stage.c.tag_bind(self.item, "<ButtonRelease-1>", lambda e: stage.tap(on_tap))
            stage.c.tag_bind(self.label.item, "<ButtonRelease-1>", lambda e: stage.tap(on_tap))

    def _draw(self):
        key = self.focused
        if key not in self._ph:
            im = rrect(self.w, self.h, self.r, WHITE, RED if key else BLACK, self.s.S(5 if key else 3))
            self._ph[key] = ImageTk.PhotoImage(im)
        self.s.c.itemconfigure(self.item, image=self._ph[key])
        if self.text:
            self.label.set(self.text, MAROON)
        else:
            self.label.set(self.placeholder, (170, 150, 150))

    def set(self, text):
        self.text = text
        self._draw()

    def focus(self, on=True):
        self.focused = on
        self._draw()


# ---- on-screen keyboards -------------------------------------------------
def qwerty(stage, x0, y0, x1, y1, on_key, on_back, on_clear, tags=()):
    """Roomy, staggered 75%-style touchscreen keyboard for name entry."""
    rows = ["QWERTYUIOP", "ASDFGHJKL" + chr(209), "ZXCVBNM.-'"]
    gap = 10
    width = x1 - x0
    unit = (width - 11 * gap) / 12
    kh = (y1 - y0 - 3 * gap) / 4
    keys = []
    for r, row in enumerate(rows):
        total = len(row) * unit + (len(row) - 1) * gap
        start = x0 + (width - total) / 2
        for c, ch in enumerate(row):
            kx, ky = start + c * (unit + gap), y0 + r * (kh + gap)
            keys.append(Button(stage, kx, ky, kx + unit, ky + kh, ch, "key", lambda k=ch: on_key(k),
                               size=24, r=15, weight=600, tags=tags))
    ky = y0 + 3 * (kh + gap)
    space_w, del_w, clear_w = unit * 6, unit * 2, unit * 2
    total = space_w + del_w + clear_w + gap * 2
    start = x0 + (width - total) / 2
    keys.append(Button(stage, start, ky, start + space_w, ky + kh, "SPACE", "key", lambda: on_key(" "),
                       size=18, r=15, tags=tags))
    start += space_w + gap
    keys.append(Button(stage, start, ky, start + del_w, ky + kh, chr(9003) + "  DEL", "func", on_back,
                       size=18, r=15, tags=tags))
    start += del_w + gap
    keys.append(Button(stage, start, ky, start + clear_w, ky + kh, "CLEAR", "func", on_clear,
                       size=17, r=15, tags=tags))
    return keys

def numpad_wide(stage, x0, y0, x1, y1, on_key, on_back, on_clear, tags=()):
    """Two rows of 6 big keys: 1-6 / 7-0 + backspace + clear (for the student number)."""
    gap = 10
    kw = (x1 - x0 - 5 * gap) / 6
    kh = (y1 - y0 - gap) / 2
    labels = [["1", "2", "3", "4", "5", "6"], ["7", "8", "9", "0", "DEL", "CLR"]]
    keys = []
    for r, row in enumerate(labels):
        for c, ch in enumerate(row):
            kx, ky = x0 + c * (kw + gap), y0 + r * (kh + gap)
            func = ch in ("DEL", "CLR")
            cmd = on_back if ch == "DEL" else on_clear if ch == "CLR" else (lambda k=ch: on_key(k))
            keys.append(Button(stage, kx, ky, kx + kw, ky + kh, ch, "func" if func else "key", cmd,
                               size=34 if not func else 24, r=14, weight=500, tags=tags))
    return keys


def numpad_dial(stage, x0, y0, x1, y1, on_key, on_back, on_clear, tags=()):
    """Circular 3 x 4 telephone-style pad, themed for ALAB numeric entry."""
    labels = [("1", ""), ("2", "ABC"), ("3", "DEF"),
              ("4", "GHI"), ("5", "JKL"), ("6", "MNO"),
              ("7", "PQRS"), ("8", "TUV"), ("9", "WXYZ"),
              ("DEL", ""), ("0", "+"), ("CLR", "")]
    gap = 10
    diameter = min((x1 - x0 - 2 * gap) / 3, (y1 - y0 - 3 * gap) / 4)
    total_w, total_h = diameter * 3 + gap * 2, diameter * 4 + gap * 3
    left, top = x0 + (x1 - x0 - total_w) / 2, y0 + (y1 - y0 - total_h) / 2
    keys = []

    def render(label, sublabel):
        def draw(state, w, h):
            fill = GOLD if state == "pressed" else CREAM
            im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.ellipse((2, 2, w - 3, h - 3), fill=fill + (255,), outline=MAROON + (255,), width=max(2, int(w * .045)))
            main_size = int(w * (.36 if len(label) == 1 else .22))
            main, _, _, _ = text_image(label, "roboto", main_size, MAROON, 600, 0, "center")
            if sublabel:
                sub, _, _, _ = text_image(sublabel, "roboto", max(8, int(w * .12)), MAROON, 500, 0, "center")
                y = int(h * .22)
                im.alpha_composite(main, ((w - main.width) // 2, y))
                im.alpha_composite(sub, ((w - sub.width) // 2, int(h * .58)))
            else:
                im.alpha_composite(main, ((w - main.width) // 2, (h - main.height) // 2))
            return im
        return draw

    for i, (label, sublabel) in enumerate(labels):
        row, col = divmod(i, 3)
        x = left + col * (diameter + gap)
        y = top + row * (diameter + gap)
        if label == "DEL":
            command = on_back
        elif label == "CLR":
            command = on_clear
        else:
            command = lambda value=label: on_key(value)
        keys.append(Button(stage, x, y, x + diameter, y + diameter, "", "key", command,
                           render=render(label, sublabel), tags=tags))
    return keys


def numpad_accessible(stage, x0, y0, x1, y1, on_key, on_back, on_clear, tags=()):
    """Large 3 x 4 phone-style number pad with broad ALAB-themed touch targets."""
    labels = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "DELETE", "0", "CLEAR"]
    columns, rows = 3, 4
    gap_x, gap_y = 16, 10
    grid_w = min(x1 - x0, 780)
    key_w = (grid_w - gap_x * (columns - 1)) / columns
    key_h = (y1 - y0 - gap_y * (rows - 1)) / rows
    left = x0 + (x1 - x0 - grid_w) / 2

    keys = []
    for i, label in enumerate(labels):
        row, col = divmod(i, columns)
        x, y = left + col * (key_w + gap_x), y0 + row * (key_h + gap_y)
        command = on_back if label == "DELETE" else on_clear if label == "CLEAR" else (lambda value=label: on_key(value))
        size = 32 if len(label) == 1 else 20
        keys.append(Button(stage, x, y, x + key_w, y + key_h, label, "key", command,
                           size=size, r=18, weight=700, tags=tags))
    return keys


def numpad_small(stage, cx, y0, key_w, key_h, gap, on_key, on_back, on_clear, tags=()):
    """3 x 4 pad centred on cx (used on the return screen)."""
    labels = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "CLR", "0", "DEL"]
    total_w = key_w * 3 + gap * 2
    keys = []
    for i, ch in enumerate(labels):
        r, c = divmod(i, 3)
        kx, ky = cx - total_w / 2 + c * (key_w + gap), y0 + r * (key_h + gap)
        func = ch in ("DEL", "CLR")
        cmd = on_back if ch == "DEL" else on_clear if ch == "CLR" else (lambda k=ch: on_key(k))
        keys.append(Button(stage, kx, ky, kx + key_w, ky + key_h, ch, "func" if func else "key", cmd,
                           size=26 if not func else 18, r=12, weight=500, tags=tags))
    return keys


def home_button(stage, x, y, lines, glyph_name, command, sq_dx=33.6, text_dx=171.6):
    """The big gold pill from the design (gradient artwork + dark icon square + two-line Anton label)."""
    btn = asset("btn_gold.png")                       # 2047 x 1083 artwork, 491 x 260 design px
    k = 491 / btn.width
    bw, bh = stage.S(491), stage.S(btn.height * k)
    base = btn.resize((bw, bh), RS.LANCZOS)
    sq_x, sq_y, sq_w, sq_h = sq_dx, 397 - 329, 108, 101
    sq = rrect(stage.S(sq_w), stage.S(sq_h), stage.S(20), DARK)
    base.alpha_composite(sq, (stage.S(sq_x), stage.S(sq_y)))
    g = glyph(glyph_name, stage.S(64))
    base.alpha_composite(g, (stage.S(sq_x + sq_w / 2) - g.width // 2, stage.S(sq_y + sq_h / 2) - g.height // 2))
    tx = stage.S(text_dx)
    for i, line in enumerate(lines):
        t, pad, ct, bl = text_image(line, "anton", stage.S(52), MAROON)
        base.alpha_composite(t, (tx - pad, stage.S(373 - 329 + i * 73) - pad))
    pressed = Image.merge("RGBA", (*[ch.point(lambda v: int(v * .85)) for ch in base.split()[:3]], base.getchannel("A")))
    normal_ph, pressed_ph = ImageTk.PhotoImage(base), ImageTk.PhotoImage(pressed)
    stage._refs += [normal_ph, pressed_ph]
    item = stage.c.create_image(stage.X(x), stage.Y(y), image=normal_ph, anchor="nw")
    state = {"down": False}

    def press(_e):
        state["down"] = True
        stage.c.itemconfigure(item, image=pressed_ph)

    def release(e):
        if not state["down"]:
            return
        state["down"] = False
        stage.c.itemconfigure(item, image=normal_ph)
        X0, Y0 = stage.X(x), stage.Y(y)
        if X0 <= e.x <= X0 + bw and Y0 <= e.y <= Y0 + bh:
            stage.tap(command)

    stage.c.tag_bind(item, "<ButtonPress-1>", press)
    stage.c.tag_bind(item, "<ButtonRelease-1>", release)
    return item


class Preview:
    """Live camera picture inside the design's photo frame."""

    def __init__(self, stage, x0, y0, x1, y1):
        self.s = stage
        self.X, self.Y, self.w, self.h = stage.rect_px(x0, y0, x1, y1)
        blank = Image.new("RGB", (self.w, self.h), (36, 30, 30))
        self._ph = ImageTk.PhotoImage(blank)
        self.item = stage.c.create_image(self.X, self.Y, anchor="nw", image=self._ph)

    def show(self, pil_rgb):
        im = ImageOps.fit(pil_rgb, (self.w, self.h), RS.BILINEAR)
        self._ph = ImageTk.PhotoImage(im)
        self.s.c.itemconfigure(self.item, image=self._ph)

    def message(self, text):
        im = Image.new("RGB", (self.w, self.h), (36, 30, 30))
        t, pad, ct, bl = text_image(text, "roboto", self.s.S(20), WHITE, 500, 0.0, "center", self.w - 40)
        im = im.convert("RGBA")
        im.alpha_composite(t, ((self.w - t.width) // 2, (self.h - t.height) // 2))
        self.show(im.convert("RGB"))
