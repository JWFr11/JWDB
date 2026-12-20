# -*- coding: utf-8 -*-
"""Générateur des fonds d'écran des thèmes JWDB (SVG 1920x1080)."""
import math, random

W, H = 1920, 1080


def stars(n, ymax, seed, col="#f4f0ff", y0=0):
    random.seed(seed)
    out = []
    for _ in range(n):
        x = random.uniform(0, W); y = random.uniform(y0, ymax)
        r = random.uniform(0.5, 1.6); op = random.uniform(0.1, 0.6) * (1 - y / (ymax * 1.25))
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.2f}" fill="{col}" opacity="{op:.2f}"/>')
    return "".join(out)


def vignette(op=0.55):
    return (f'<defs><radialGradient id="vignette" cx="0.5" cy="0.45" r="0.75">'
            f'<stop offset="0.55" stop-color="#07060c" stop-opacity="0"/>'
            f'<stop offset="1" stop-color="#07060c" stop-opacity="{op}"/></radialGradient></defs>'
            f'<rect width="{W}" height="{H}" fill="url(#vignette)"/>')


def html(svg):
    return ("<!doctype html><html><head><meta charset='utf-8'><style>"
            "html,body{margin:0;padding:0;background:#000;overflow:hidden}svg{display:block}"
            f"</style></head><body>{svg}</body></html>")


# ---------------------------------------------------------------- Yorugao
def yorugao():
    random.seed(101)
    h = []
    A = h.append
    A(f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="ciel" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#030c14"/><stop offset="0.3" stop-color="#061c28"/>
  <stop offset="0.55" stop-color="#0b303c"/><stop offset="0.72" stop-color="#12454e"/>
  <stop offset="0.8" stop-color="#1a5a5e"/><stop offset="0.84" stop-color="#0f3a44"/>
  <stop offset="1" stop-color="#061620"/>
 </linearGradient>
 <radialGradient id="halo" cx="0.5" cy="0.5" r="0.5">
  <stop offset="0" stop-color="#d9fff4" stop-opacity="0.42"/>
  <stop offset="0.45" stop-color="#9fe8d8" stop-opacity="0.16"/>
  <stop offset="1" stop-color="#7fd4c8" stop-opacity="0"/>
 </radialGradient>
 <radialGradient id="lune" cx="0.42" cy="0.4" r="0.62">
  <stop offset="0" stop-color="#fbfffd"/><stop offset="0.7" stop-color="#e2f4ec"/>
  <stop offset="1" stop-color="#bfe0d8"/>
 </radialGradient>
 <linearGradient id="eau" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#1a5c64"/><stop offset="0.3" stop-color="#0d3a46"/>
  <stop offset="1" stop-color="#04121a"/>
 </linearGradient>
 <filter id="flou2"><feGaussianBlur stdDeviation="2"/></filter>
 <filter id="flou8"><feGaussianBlur stdDeviation="8"/></filter>
 <filter id="flou20"><feGaussianBlur stdDeviation="20"/></filter>
</defs>''')
    A(f'<rect width="{W}" height="{H}" fill="url(#ciel)"/>')
    A(stars(150, 520, 11, "#eafff8"))

    # lune + halo + nuages fins
    A('<ellipse cx="540" cy="300" rx="560" ry="480" fill="url(#halo)"/>')
    A('<circle cx="540" cy="300" r="118" fill="url(#lune)"/>')
    A('<circle cx="540" cy="300" r="118" fill="none" stroke="#f2fffb" stroke-width="2" opacity="0.5"/>')
    for (cx, cy, rx, ry, op) in [(420, 352, 240, 16, .35), (700, 250, 280, 12, .28), (600, 392, 340, 11, .22)]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="#0a2430" opacity="{op}"/>')

    # collines lointaines
    A('<path d="M0,742 C200,720 380,700 560,706 C760,712 900,690 1080,684 C1280,678 1420,704 1620,712 C1760,718 1860,716 1920,712 L1920,850 L0,850 Z" fill="#0d3a44" opacity="0.9"/>')
    A('<path d="M0,800 C220,786 420,772 640,780 C880,788 1060,764 1280,770 C1500,776 1700,792 1920,786 L1920,860 L0,860 Z" fill="#08262f"/>')
    # petits pins sur la rive
    for (px, py, s) in [(190, 790, 1.0), (240, 794, 0.7), (880, 776, 0.9), (930, 780, 0.65), (1560, 792, 0.8), (1620, 796, 0.55)]:
        A(f'<g transform="translate({px},{py}) scale({s})" fill="#05191f">'
          f'<rect x="-2" y="-16" width="4" height="16"/>'
          f'<path d="M0,-52 L18,-16 L-18,-16 Z"/><path d="M0,-40 L14,-8 L-14,-8 Z"/></g>')

    # brume sur la ligne d'eau
    A('<rect x="0" y="740" width="1920" height="150" fill="#bfeee2" opacity="0.07"/>')

    # miroir d'eau
    A('<rect x="0" y="838" width="1920" height="242" fill="url(#eau)"/>')
    for k in range(40):
        y = 846 + k * 5.6 + random.uniform(-1, 1)
        w = random.uniform(18, 110) * (1 - k / 48)
        A(f'<ellipse cx="{540 + random.uniform(-10, 10):.0f}" cy="{y:.1f}" rx="{w:.0f}" ry="{random.uniform(1.5, 3):.1f}" fill="#d9fff4" opacity="{random.uniform(0.12, 0.42) * (1 - k / 46):.2f}"/>')
    for _ in range(50):
        y = random.uniform(850, 1070)
        x = random.uniform(30 + (y - 850) * 0.25, 1890 - (y - 850) * 0.25)
        A(f'<ellipse cx="{x:.0f}" cy="{y:.0f}" rx="{random.uniform(20, 130):.0f}" ry="{random.uniform(1.1, 2.6):.1f}" fill="#9fe8d8" opacity="{random.uniform(0.04, 0.16):.2f}"/>')

    # ---- plante : tige et fleurs de nuit (belle-de-nuit / 月下美人)
    def pétale_long(x, y, r, ang, col, op=1.0, w=0.34):
        return (f'<path transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f}) scale({r/100:.3f})" '
                f'd="M0,0 C{w*100:.0f},-28 {w*100*0.86:.0f},-70 0,-128 C-{w*100*0.86:.0f},-70 -{w*100:.0f},-28 0,0 Z" '
                f'fill="{col}" opacity="{op}"/>')
    def fleur_de_nuit(x, y, r, rot0=0, op=1.0):
        g = [f'<g transform="translate({x:.1f},{y:.1f}) rotate({rot0:.0f})" opacity="{op}">']
        # pétales extérieurs (14, longs, effilés, vert-laid)
        for k in range(14):
            ang = k * 360 / 14
            col = '#bfe6d6' if k % 2 else '#d6f3e4'
            g.append(f'<g transform="rotate({ang:.1f})">{pétale_long(0, 0, r * 1.0, 0, col, 0.9)}</g>')
        # pétales intermédiaires (12)
        for k in range(12):
            ang = k * 360 / 12 + 15
            col = '#e8fbf1' if k % 2 else '#f6fffa'
            g.append(f'<g transform="rotate({ang:.1f})">{pétale_long(0, 0, r * 0.78, 0, col, 0.96)}</g>')
        # pétales intérieurs (10)
        for k in range(10):
            ang = k * 360 / 10 + 8
            g.append(f'<g transform="rotate({ang:.1f})">{pétale_long(0, 0, r * 0.56, 0, "#ffffff", 0.98, 0.4)}</g>')
        # étamines : bouquet central jaune pâle
        for k in range(26):
            a = math.radians(k * 360 / 26 + 4)
            rr = r * (0.30 + 0.1 * math.sin(k * 1.7))
            g.append(f'<line x1="0" y1="0" x2="{math.cos(a) * rr:.1f}" y2="{math.sin(a) * rr:.1f}" stroke="#e9dc9a" stroke-width="{max(1, r * 0.012):.1f}" opacity="0.9"/>')
            g.append(f'<circle cx="{math.cos(a) * rr:.1f}" cy="{math.sin(a) * rr:.1f}" r="{max(1.6, r * 0.03):.1f}" fill="#f8ecb0"/>')
        g.append(f'<circle r="{r * 0.12:.1f}" fill="#f2e2a0" opacity="0.9"/>')
        g.append('</g>')
        return "".join(g)

    def feuille_longue(x, y, r, ang, col="#0d3a36", op=0.9):
        return (f'<path transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f}) scale({r/100:.2f})" '
                f'd="M0,0 C22,-30 18,-92 0,-130 C-18,-92 -22,-30 0,0 Z" fill="{col}" opacity="{op}"/>')

    # tige principale venant du coin bas droit
    A('<g fill="none" stroke-linecap="round">')
    A('<path d="M1970,1075 C1830,1010 1680,930 1560,840 C1470,772 1400,720 1340,660" stroke="#0a2a26" stroke-width="22"/>')
    A('<path d="M1970,1075 C1830,1010 1680,930 1560,840" stroke="#1a4a44" stroke-width="5" opacity="0.55"/>')
    A('<path d="M1560,840 C1500,760 1440,720 1330,690 C1240,668 1180,640 1120,600" stroke="#0a2a26" stroke-width="14"/>')
    A('<path d="M1680,932 C1700,860 1730,790 1760,730" stroke="#0a2a26" stroke-width="10"/>')
    A('<path d="M1700,940 C1760,890 1850,860 1930,850" stroke="#0a2a26" stroke-width="9"/>')
    A('</g>')
    # feuilles / tiges aplaties
    for (x, y, r, ang) in [(1760, 1010, 150, 40), (1600, 880, 130, 20), (1850, 900, 120, 70), (1300, 640, 110, 30), (1880, 980, 100, 110)]:
        A(feuille_longue(x, y, r, ang, "#0b2f2c", 0.92))
    A(f'<ellipse cx="1760" cy="730" rx="22" ry="70" transform="rotate(12 1760 730)" fill="#dff6ea" opacity="0.9"/>')
    A(f'<ellipse cx="1760" cy="730" rx="10" ry="52" transform="rotate(12 1760 730)" fill="#b9e2d0" opacity="0.6"/>')
    A(f'<g transform="translate(1760,790)"><path d="M-16,0 C-22,-26 -8,-40 0,-44 C8,-40 22,-26 16,0 Z" fill="#123c34"/></g>')
    A(f'<ellipse cx="1120" cy="596" rx="18" ry="54" transform="rotate(-32 1120 596)" fill="#e4f8ee" opacity="0.85"/>')

    # fleurs : grande + moyenne + petite
    A(fleur_de_nuit(1450, 700, 178, -12))
    A(fleur_de_nuit(1150, 566, 96, 20, 0.92))
    A(fleur_de_nuit(1910, 800, 70, 10, 0.8))

    # lucioles
    for _ in range(22):
        x = random.uniform(120, 1150); y = random.uniform(430, 940)
        r = random.uniform(1.6, 3.2)
        A(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r * 4:.1f}" fill="#d9ff9e" opacity="0.1"/>')
        A(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}" fill="#eaffb8" opacity="0.9"/>')

    A(vignette(0.5))
    A('</svg>')
    return "".join(h)
