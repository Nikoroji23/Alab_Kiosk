"""Draws the default equipment icons and interface glyphs (flat style, theme colours).
Run:  python tools/make_icons.py     (writes into assets/equipment and assets/glyphs)
Replace any file in assets/equipment with your own photo/PNG named after the item,
e.g. basketball.png, chess_board.png - the kiosk fits it into the tile automatically."""
import math
import os
import sys
from PIL import Image, ImageDraw

OUT = sys.argv[1] if len(sys.argv) > 1 else "assets"
SS = 4                      # supersampling
MAROON, DARK, GOLD, RED = (94, 11, 28), (112, 2, 2), (241, 170, 34), (225, 3, 15)
CREAM, WHITE, GREEN = (251, 238, 208), (255, 255, 255), (51, 171, 51)


def canvas(size=256):
    im = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im), size * SS


def done(im, size, path):
    im.resize((size, size), Image.LANCZOS).save(path)


def P(v, S):               # 0..1 -> pixels
    return v * S


def ball_mask(size):
    m = Image.new("L", size, 0)
    S = size[0]
    ImageDraw.Draw(m).ellipse((P(.08, S), P(.08, S), P(.92, S), P(.92, S)), fill=255)
    return m


def clipped(im, layer):
    layer.putalpha(Image.composite(layer.getchannel("A"), Image.new("L", im.size, 0), ball_mask(im.size)))
    im.alpha_composite(layer)


def basketball(path):
    im, d, S = canvas()
    d.ellipse((P(.08, S), P(.08, S), P(.92, S), P(.92, S)), fill=(232, 118, 30))
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    lw_ = int(S * .022)
    ink = (60, 30, 10)
    ld.line((P(.5, S), P(0, S), P(.5, S), P(1, S)), fill=ink, width=lw_)
    ld.line((P(0, S), P(.5, S), P(1, S), P(.5, S)), fill=ink, width=lw_)
    ld.arc((P(-.30, S), P(.10, S), P(.36, S), P(.90, S)), -70, 70, fill=ink, width=lw_)
    ld.arc((P(.64, S), P(.10, S), P(1.30, S), P(.90, S)), 110, 250, fill=ink, width=lw_)
    clipped(im, layer)
    ImageDraw.Draw(im).ellipse((P(.08, S), P(.08, S), P(.92, S), P(.92, S)), outline=ink, width=lw_)
    done(im, 256, path)


def volleyball(path):
    im, d, S = canvas()
    d.ellipse((P(.08, S), P(.08, S), P(.92, S), P(.92, S)), fill=(250, 246, 232))
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    blue, gold = (30, 90, 170), (241, 170, 34)
    r = .5 * S
    for k in range(3):                         # three seams = three circles around the ball
        t = math.radians(90 + k * 120)
        cx, cy = S / 2 + .62 * S * math.cos(t), S / 2 - .62 * S * math.sin(t)
        ld.ellipse((cx - r, cy - r, cx + r, cy + r), outline=blue if k != 1 else gold, width=int(S * .05))
    clipped(im, layer)
    ImageDraw.Draw(im).ellipse((P(.08, S), P(.08, S), P(.92, S), P(.92, S)), outline=(40, 70, 130), width=int(S * .02))
    done(im, 256, path)


def chess_board(path):
    im, d, S = canvas()
    x0, y0, x1, y1 = P(.1, S), P(.1, S), P(.9, S), P(.9, S)
    d.rounded_rectangle((x0 - S * .02, y0 - S * .02, x1 + S * .02, y1 + S * .02), radius=S * .04, fill=DARK)
    n = 6
    cs = (x1 - x0) / n
    for r in range(n):
        for c in range(n):
            d.rectangle((x0 + c * cs, y0 + r * cs, x0 + (c + 1) * cs, y0 + (r + 1) * cs),
                        fill=CREAM if (r + c) % 2 == 0 else MAROON)
    done(im, 256, path)


def arnis(path):
    im, d, S = canvas()
    def stick(angle, color, shade):
        c = Image.new("RGBA", im.size, (0, 0, 0, 0))
        cd = ImageDraw.Draw(c)
        cd.rounded_rectangle((P(.46, S), P(.04, S), P(.54, S), P(.96, S)), radius=S * .04, fill=color)
        cd.rounded_rectangle((P(.46, S), P(.04, S), P(.54, S), P(.2, S)), radius=S * .04, fill=shade)
        cd.rounded_rectangle((P(.46, S), P(.8, S), P(.54, S), P(.96, S)), radius=S * .04, fill=shade)
        for t in (.3, .5, .7):
            cd.line((P(.46, S), P(t, S), P(.54, S), P(t, S)), fill=shade, width=int(S * .012))
        return c.rotate(angle, resample=Image.BICUBIC, center=(S / 2, S / 2))
    im.alpha_composite(stick(38, (190, 120, 52), (110, 60, 20)))
    im.alpha_composite(stick(-38, (205, 140, 70), (120, 70, 25)))
    done(im, 256, path)


def badminton(path):
    im, d, S = canvas()
    cx = S / 2
    d.polygon([(cx - S * .09, S * .64), (cx + S * .09, S * .64), (cx + S * .30, S * .14), (cx - S * .30, S * .14)],
              fill=(250, 250, 250), outline=(90, 90, 90))
    for k in range(-2, 3):
        d.line((cx + k * S * .04, S * .64, cx + k * S * .12, S * .14), fill=(150, 150, 150), width=int(S * .01))
    d.line((cx - S * .30, S * .14, cx + S * .30, S * .14), fill=RED, width=int(S * .025))
    d.line((cx - S * .24, S * .32, cx + S * .24, S * .32), fill=(120, 120, 120), width=int(S * .012))
    d.pieslice((cx - S * .13, S * .50, cx + S * .13, S * .80), 0, 180, fill=RED, outline=(120, 10, 10))
    done(im, 256, path)


def cone(path):
    im, d, S = canvas()
    cx = S / 2
    d.rounded_rectangle((P(.18, S), P(.82, S), P(.82, S), P(.92, S)), radius=S * .03, fill=(200, 80, 10))
    d.polygon([(cx, S * .08), (cx + S * .26, S * .82), (cx - S * .26, S * .82)], fill=(245, 120, 20))
    for y, hw in ((.40, .11), (.60, .175)):
        d.polygon([(cx - S * hw, S * y), (cx + S * hw, S * y), (cx + S * (hw + .035), S * (y + .09)),
                   (cx - S * (hw + .035), S * (y + .09))], fill=WHITE)
    done(im, 256, path)


def draw_glyph(name, fn, size=128):
    im = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    fn(d, size * SS)
    im.resize((size, size), Image.LANCZOS).save(os.path.join(OUT, "glyphs", name + ".png"))


def lw(S, v=.07):
    return max(2, int(S * v))


def g_borrow(d, S):      # open box with arrow going out
    d.rounded_rectangle((S*.18, S*.46, S*.82, S*.86), radius=S*.05, outline=WHITE, width=lw(S))
    d.line((S*.5, S*.62, S*.5, S*.12), fill=WHITE, width=lw(S))
    d.line((S*.3, S*.30, S*.5, S*.10, S*.7, S*.30), fill=WHITE, width=lw(S), joint="curve")


def g_return(d, S):      # open box with arrow going in
    d.rounded_rectangle((S*.18, S*.46, S*.82, S*.86), radius=S*.05, outline=WHITE, width=lw(S))
    d.line((S*.5, S*.08, S*.5, S*.58), fill=WHITE, width=lw(S))
    d.line((S*.3, S*.40, S*.5, S*.60, S*.7, S*.40), fill=WHITE, width=lw(S), joint="curve")


def g_person(d, S):
    d.ellipse((S*.35, S*.12, S*.65, S*.42), outline=WHITE, width=lw(S))
    d.arc((S*.14, S*.5, S*.86, S*1.3), 190, 350, fill=WHITE, width=lw(S))


def g_grid(d, S):
    for r in range(2):
        for c in range(2):
            d.rounded_rectangle((S*(.16+c*.36), S*(.16+r*.36), S*(.16+c*.36+.3), S*(.16+r*.36+.3)),
                                radius=S*.05, outline=WHITE, width=lw(S, .06))


def g_clipboard(d, S):
    d.rounded_rectangle((S*.2, S*.16, S*.8, S*.9), radius=S*.07, outline=WHITE, width=lw(S, .06))
    d.rounded_rectangle((S*.36, S*.08, S*.64, S*.26), radius=S*.04, fill=WHITE)
    d.line((S*.34, S*.55, S*.46, S*.67, S*.68, S*.42), fill=WHITE, width=lw(S, .06), joint="curve")


def g_camera(d, S):
    d.rounded_rectangle((S*.12, S*.28, S*.88, S*.8), radius=S*.07, outline=WHITE, width=lw(S, .06))
    d.polygon([(S*.34, S*.28), (S*.42, S*.16), (S*.58, S*.16), (S*.66, S*.28)], fill=WHITE)
    d.ellipse((S*.34, S*.37, S*.66, S*.71), outline=WHITE, width=lw(S, .06))


def g_key(d, S):
    d.ellipse((S*.12, S*.3, S*.46, S*.64), outline=WHITE, width=lw(S, .07))
    d.line((S*.46, S*.47, S*.9, S*.47), fill=WHITE, width=lw(S, .07))
    d.line((S*.74, S*.47, S*.74, S*.64), fill=WHITE, width=lw(S, .07))
    d.line((S*.86, S*.47, S*.86, S*.6), fill=WHITE, width=lw(S, .07))


def g_keypad(d, S):
    for r in range(3):
        for c in range(3):
            x, y = S*(.2+c*.24), S*(.2+r*.24)
            d.ellipse((x, y, x+S*.12, y+S*.12), fill=WHITE)


def g_status(d, S):
    d.line((S*.2, S*.54, S*.42, S*.76, S*.82, S*.28), fill=WHITE, width=lw(S, .09), joint="curve")


def g_check(d, S):       # big white check for the green circle
    d.line((S*.26, S*.54, S*.43, S*.72, S*.76, S*.32), fill=WHITE, width=lw(S, .11), joint="curve")


def g_bang(d, S):
    d.rounded_rectangle((S*.44, S*.18, S*.56, S*.60), radius=S*.05, fill=WHITE)
    d.ellipse((S*.43, S*.69, S*.57, S*.83), fill=WHITE)


def g_wait(d, S):        # box + down arrow (item expected)
    d.rounded_rectangle((S*.2, S*.5, S*.8, S*.86), radius=S*.05, outline=WHITE, width=lw(S, .07))
    d.line((S*.5, S*.1, S*.5, S*.56), fill=WHITE, width=lw(S, .08))
    d.line((S*.32, S*.40, S*.5, S*.58, S*.68, S*.40), fill=WHITE, width=lw(S, .08), joint="curve")


if __name__ == "__main__":
    os.makedirs(os.path.join(OUT, "equipment"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "glyphs"), exist_ok=True)
    for fn in (basketball, volleyball, chess_board, arnis, badminton, cone):
        fn(os.path.join(OUT, "equipment", fn.__name__ + ".png"))
    for name, fn in (("borrow", g_borrow), ("return", g_return), ("person", g_person), ("grid", g_grid),
                     ("clipboard", g_clipboard), ("camera", g_camera), ("key", g_key), ("keypad", g_keypad),
                     ("status", g_status), ("check", g_check), ("bang", g_bang), ("wait", g_wait)):
        draw_glyph(name, fn)
    print("icons written to", OUT)
