# -*- coding: utf-8 -*-
"""Fonds Kinmokusei (osmante doré d'automne), Fuji (glycines au crépuscule), Ajisai (hortensias sous la pluie)."""
import math, random
from fonds_gen_lib import W, H, stars, vignette


def _hex(c):
    c = c.lstrip('#')
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _mel(a, b, t):
    ra, ga, ba = _hex(a); rb, gb, bb = _hex(b)
    r = round(ra + (rb - ra) * t); g = round(ga + (gb - ga) * t); bl = round(ba + (bb - ba) * t)
    return f"#{r:02x}{g:02x}{bl:02x}"


def pagode(cx, base, ech=1.0, op=0.93, col="#101c15"):
    g = [f'<g transform="translate({cx},{base}) scale({ech})" fill="{col}" opacity="{op}">']
    y = 0
    for (w, hh) in [(46, 20), (40, 18), (34, 17), (28, 16), (22, 15)]:
        g.append(f'<rect x="{-w / 2}" y="{y - hh}" width="{w}" height="{hh}"/>')
        rw = w + 26; y2 = y - hh
        g.append(f'<path d="M{-rw / 2 - 4},{y2 + 2} Q{-rw / 2 + 2},{y2 - 2} {-rw / 2 + 8},{y2 - 7} L{rw / 2 - 8},{y2 - 7} Q{rw / 2 - 2},{y2 - 2} {rw / 2 + 4},{y2 + 2} Z"/>')
        y = y2 - 7
    g.append(f'<rect x="-2" y="{y - 34}" width="4" height="34"/>')
    for k in range(3):
        g.append(f'<rect x="{-6 + k}" y="{y - 30 + k * 5}" width="{12 - 2 * k}" height="2.4" rx="1"/>')
    g.append('</g>')
    return "".join(g)


# ---------------------------------------------------------------- Kinmokusei
def kinmokusei():
    random.seed(404)
    h = []
    A = h.append
    A(f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="ciel" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#040d09"/><stop offset="0.28" stop-color="#091b13"/>
  <stop offset="0.5" stop-color="#12291c"/><stop offset="0.64" stop-color="#26371f"/>
  <stop offset="0.73" stop-color="#5e5426"/><stop offset="0.79" stop-color="#a87c3c"/>
  <stop offset="0.83" stop-color="#dfa458"/><stop offset="0.87" stop-color="#8a6636"/>
  <stop offset="0.93" stop-color="#2c2411"/><stop offset="1" stop-color="#0b0b06"/>
 </linearGradient>
 <radialGradient id="halo" cx="0.5" cy="0.5" r="0.5">
  <stop offset="0" stop-color="#fff0c0" stop-opacity="0.4"/>
  <stop offset="0.45" stop-color="#f0c070" stop-opacity="0.15"/>
  <stop offset="1" stop-color="#d0a040" stop-opacity="0"/>
 </radialGradient>
 <radialGradient id="lune" cx="0.42" cy="0.4" r="0.62">
  <stop offset="0" stop-color="#fffbe8"/><stop offset="0.7" stop-color="#f7e6b4"/>
  <stop offset="1" stop-color="#dcc084"/>
 </radialGradient>
 <linearGradient id="pre" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#1c2c1c"/><stop offset="0.4" stop-color="#101c12"/>
  <stop offset="1" stop-color="#050a06"/>
 </linearGradient>
 <linearGradient id="feuille" x1="0" y1="0" x2="0.3" y2="1">
  <stop offset="0" stop-color="#20442c"/><stop offset="1" stop-color="#0b1d13"/>
 </linearGradient>
 <filter id="flou6"><feGaussianBlur stdDeviation="6"/></filter>
</defs>''')
    A(f'<rect width="{W}" height="{H}" fill="url(#ciel)"/>')
    A(stars(120, 470, 33, "#fff3d4"))
    # lune d'automne
    A('<ellipse cx="470" cy="290" rx="560" ry="470" fill="url(#halo)"/>')
    A('<circle cx="470" cy="290" r="122" fill="url(#lune)"/>')
    for (cx, cy, rx, ry, op) in [(400, 344, 250, 14, .28), (640, 246, 280, 11, .24), (500, 232, 180, 8, .2)]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="#132318" opacity="{op}"/>')
    # collines + pagode + torii
    A('<path d="M0,768 C200,750 380,732 560,738 C760,744 900,722 1080,716 C1280,710 1440,736 1620,746 C1780,754 1880,750 1920,748 L1920,850 L0,850 Z" fill="#18291d"/>')
    A('<path d="M0,806 C240,796 460,784 700,792 C940,800 1160,780 1400,788 C1620,794 1800,802 1920,798 L1920,860 L0,860 Z" fill="#0e1b12"/>')
    A(pagode(1500, 800, 1.05, 0.95, "#0b1510"))
    A('<g transform="translate(300,800) scale(1.42)" fill="#0b1510" opacity="0.95">'
      '<path d="M-30,-2 L-25,-2 L-22,-56 L-26,-56 Z"/><path d="M30,-2 L25,-2 L22,-56 L26,-56 Z"/>'
      '<path d="M-40,-60 Q0,-66 40,-60 L38,-53 Q0,-59 -38,-53 Z"/><rect x="-28" y="-44" width="56" height="5"/></g>')
    # pré d'automne et brume dorée
    A('<rect x="0" y="846" width="1920" height="234" fill="url(#pre)"/>')
    A('<rect x="0" y="760" width="1920" height="150" fill="#f0c070" opacity="0.08"/>')
    for _ in range(90):
        x = random.uniform(0, W); y = random.uniform(870, 1070)
        hgt = random.uniform(14, 46)
        A(f'<path d="M{x:.0f},{y + hgt:.0f} L{x + random.uniform(-8, 8):.0f},{y:.0f} L{x + random.uniform(4, 12):.0f},{y + hgt:.0f} Z" fill="#16240f" opacity="0.75"/>')

    # ---- branche d'osmante (haut droit)
    def branche(d, w, col="#16110c", op=1.0):
        return (f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w}" stroke-linecap="round" '
                f'stroke-linejoin="round" opacity="{op}"/>')
    A(branche("M1970,86 C1820,118 1650,168 1500,218 C1390,256 1290,298 1200,340", 19))
    A(branche("M1970,78 C1820,110 1650,160 1500,210", 5, "#5a4630", .5))
    A(branche("M1500,218 C1452,282 1408,354 1372,430", 10))
    A(branche("M1690,152 C1672,222 1682,286 1712,340", 7))
    A(branche("M1850,102 C1868,168 1890,222 1924,262", 6))
    A(branche("M1200,340 C1160,360 1130,388 1104,414", 5))
    A(branche("M1372,430 C1360,462 1356,486 1358,510", 3))
    A(branche("M-30,586 C120,556 250,520 380,470 C440,448 486,430 528,404", 13))
    A(branche("M250,520 C300,548 344,584 380,624", 6))
    A(branche("M380,470 C410,436 440,414 482,392", 4))

    def feuille_osmante(x, y, L, ang, op=0.96):
        g = [f'<g transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f}) scale({L / 100:.2f})" opacity="{op}">']
        g.append('<path d="M0,0 C22,-24 58,-30 100,-6 C62,26 22,22 0,0 Z" fill="url(#feuille)"/>')
        g.append('<path d="M4,-1 C34,-10 66,-12 96,-6" fill="none" stroke="#5a8a4a" stroke-width="2" opacity="0.55"/>')
        g.append('<path d="M20,-8 C34,-20 54,-24 72,-18 C54,-18 36,-14 20,-8 Z" fill="#7aa860" opacity="0.22"/>')
        g.append('</g>')
        return "".join(g)

    for (x, y, L, ang) in [
        # le long de la branche haute droite (1970,86 -> 1500,218 -> 1200,340)
        (1900, 108, 108, 34), (1820, 126, 102, -28), (1730, 150, 110, 38), (1640, 176, 104, -30),
        (1560, 200, 112, 32), (1490, 222, 98, -36), (1410, 254, 104, 30), (1330, 288, 108, -32),
        (1250, 320, 100, 36), (1200, 340, 92, -30),
        # rameau 1500,218 -> 1372,430
        (1468, 272, 96, 36), (1436, 336, 94, -34), (1396, 396, 92, 30), (1372, 440, 84, -30),
        # rameau 1690,152 -> 1712,340
        (1668, 216, 96, 26), (1688, 286, 92, -28), (1700, 336, 86, 26),
        # rameau 1850,102 -> 1924,262
        (1862, 168, 96, 34), (1886, 226, 92, -30), (1826, 140, 86, -20),
        # rameau 1200,340 -> 1104,414
        (1160, 362, 92, 30), (1116, 398, 86, -28),
        # branche gauche (-30,586 -> 380,470 -> 528,404)
        (50, 568, 104, 28), (140, 542, 98, -28), (236, 516, 104, 32), (326, 488, 98, -28),
        (414, 460, 100, 28), (496, 418, 90, -32),
        # rameaux secondaires
        (296, 552, 92, 36), (346, 594, 88, -28), (430, 424, 88, 30), (454, 402, 80, -26),
    ]:
        A(feuille_osmante(x, y, L, ang))

    def mini_fleur(x, y, r, rot=0, op=0.96, col=None, centre="#c96a12"):
        c = col or random.choice(["#f8ad42", "#ffc76e", "#f49a30", "#ffd684", "#f6b24f"])
        g = [f'<g transform="translate({x:.1f},{y:.1f}) rotate({rot:.0f})" opacity="{op}">']
        for k in range(4):
            a = k * 90 + 45
            g.append(f'<ellipse cx="0" cy="{-r * 0.62:.2f}" rx="{r * 0.44:.2f}" ry="{r * 0.62:.2f}" transform="rotate({k * 90:.0f})" fill="{c}"/>')
        g.append(f'<circle r="{r * 0.3:.2f}" fill="{centre}"/>')
        g.append('</g>')
        return "".join(g)

    def grappe(x, y, n=14, ecart=30, r=6.2, graine=1):
        random.seed(graine)
        g = []
        for _ in range(n):
            a = random.uniform(0, math.tau); d = abs(random.gauss(0, ecart * 0.5))
            px = x + math.cos(a) * d * 1.25; py = y + math.sin(a) * d * 0.8
            g.append(mini_fleur(px, py, r * random.uniform(0.8, 1.25), random.uniform(0, 90)))
        # quelques boutons plus foncés
        for _ in range(max(3, n // 4)):
            px = x + random.uniform(-ecart, ecart); py = y + random.uniform(-ecart * 0.7, ecart * 0.7)
            g.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r * 0.42:.1f}" fill="#d98a22"/>')
        return "".join(g)

    grappes = [
        (1340, 190, 20, 34, 6.6), (1450, 230, 16, 30, 6.2), (1540, 240, 14, 26, 5.8), (1620, 196, 16, 28, 6.0),
        (1700, 180, 14, 26, 5.8), (1790, 140, 16, 30, 6.2), (1860, 136, 12, 24, 5.6), (1900, 220, 12, 24, 5.6),
        (1420, 320, 14, 28, 6.0), (1382, 420, 12, 26, 5.8), (1682, 300, 14, 26, 6.0), (1720, 344, 10, 22, 5.4),
        (1210, 350, 12, 26, 5.8), (1120, 408, 10, 22, 5.4), (1500, 150, 10, 22, 5.4),
        (160, 556, 16, 30, 6.2), (260, 532, 14, 26, 5.8), (340, 502, 14, 26, 5.8), (420, 462, 12, 24, 5.6),
        (386, 600, 10, 22, 5.2), (500, 412, 10, 22, 5.2), (60, 590, 12, 24, 5.6), (300, 556, 10, 20, 5.0),
    ]
    for i, (gx, gy, n, ec, r) in enumerate(grappes):
        A(grappe(gx, gy, n, ec, r, 500 + i))

    # brise dorée : minuscules fleurs emportées
    def bez(t, p0, p1, p2):
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
        return x, y
    for i in range(80):
        t = random.uniform(0, 1)
        x, y = bez(t, (1780, 170), (1080, 330), (360, 820))
        x += random.gauss(0, 70) * (0.4 + t); y += random.gauss(0, 70) * (0.4 + t)
        if random.random() < 0.45:
            A(mini_fleur(x, y, random.uniform(2.6, 5.2), random.uniform(0, 90), random.uniform(0.45, 0.9)))
        else:
            A(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{random.uniform(1.2, 2.6):.1f}" fill="#ffd27a" opacity="{random.uniform(0.3, 0.85):.2f}"/>')
    A(vignette(0.5))
    A('</svg>')
    return "".join(h)


# ---------------------------------------------------------------- Fuji (glycines)
def fuji():
    random.seed(505)
    h = []
    A = h.append
    A(f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="ciel" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#06041a"/><stop offset="0.26" stop-color="#130e30"/>
  <stop offset="0.48" stop-color="#2e1e58"/><stop offset="0.64" stop-color="#553878"/>
  <stop offset="0.75" stop-color="#87578e"/><stop offset="0.8" stop-color="#c58fa4"/>
  <stop offset="0.85" stop-color="#7a4a7e"/><stop offset="0.92" stop-color="#2a1a44"/>
  <stop offset="1" stop-color="#0d0820"/>
 </linearGradient>
 <radialGradient id="halo" cx="0.5" cy="0.5" r="0.5">
  <stop offset="0" stop-color="#f2e6ff" stop-opacity="0.36"/>
  <stop offset="0.45" stop-color="#c9a8f0" stop-opacity="0.14"/>
  <stop offset="1" stop-color="#a080e0" stop-opacity="0"/>
 </radialGradient>
 <radialGradient id="lune" cx="0.42" cy="0.4" r="0.62">
  <stop offset="0" stop-color="#fdfaff"/><stop offset="0.7" stop-color="#ece0fb"/>
  <stop offset="1" stop-color="#cbb8ee"/>
 </radialGradient>
 <linearGradient id="eau" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#b184b4"/><stop offset="0.16" stop-color="#7a5590"/>
  <stop offset="0.5" stop-color="#3e2a66"/><stop offset="1" stop-color="#140e2c"/>
 </linearGradient>
 <radialGradient id="lanterne" cx="0.5" cy="0.5" r="0.5">
  <stop offset="0" stop-color="#fff0c8" stop-opacity="0.9"/><stop offset="0.5" stop-color="#ffcf80" stop-opacity="0.35"/>
  <stop offset="1" stop-color="#ffb060" stop-opacity="0"/>
 </radialGradient>
 <filter id="flou2"><feGaussianBlur stdDeviation="2"/></filter>
 <filter id="flou8"><feGaussianBlur stdDeviation="8"/></filter>
</defs>''')
    A(f'<rect width="{W}" height="{H}" fill="url(#ciel)"/>')
    A(stars(140, 500, 44, "#efe6ff"))
    A('<ellipse cx="1452" cy="248" rx="480" ry="400" fill="url(#halo)"/>')
    A('<circle cx="1452" cy="248" r="100" fill="url(#lune)"/>')
    for (cx, cy, rx, ry, op) in [(1380, 300, 240, 12, .35), (1580, 226, 260, 10, .3)]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="#2a1a4c" opacity="{op}"/>')
    # collines et eau
    A('<path d="M0,776 C200,758 380,740 560,746 C760,752 900,730 1080,724 C1280,718 1440,744 1620,754 C1780,760 1880,758 1920,754 L1920,830 L0,830 Z" fill="#291b48"/>')
    A('<path d="M0,810 C240,798 460,788 700,796 C940,804 1160,784 1400,792 C1620,798 1800,806 1920,802 L1920,840 L0,840 Z" fill="#1d1436"/>')
    A('<rect x="0" y="824" width="1920" height="256" fill="url(#eau)"/>')
    for k in range(40):
        y = 830 + k * 6.1 + random.uniform(-1, 1)
        w = random.uniform(16, 100) * (1 - k / 46)
        A(f'<ellipse cx="{1452 + random.uniform(-10, 10):.0f}" cy="{y:.1f}" rx="{w:.0f}" ry="{random.uniform(1.5, 3):.1f}" fill="#e6d4ff" opacity="{random.uniform(0.12, 0.4) * (1 - k / 44):.2f}"/>')
    for _ in range(46):
        y = random.uniform(834, 1080)
        x = random.uniform(30 + (y - 830) * 0.3, 1890 - (y - 830) * 0.3)
        A(f'<ellipse cx="{x:.0f}" cy="{y:.0f}" rx="{random.uniform(20, 130):.0f}" ry="{random.uniform(1.1, 2.4):.1f}" fill="#c9a8f0" opacity="{random.uniform(0.04, 0.14):.2f}"/>')
    # pont arqué (silhouette) à droite
    x0p, x1p, yb, hb = 1360, 1900, 830, 84
    def _pont(t, dy=0):
        return x0p + (x1p - x0p) * t, yb - hb * math.sin(math.pi * t) + dy
    pts_d = [_pont(i / 48) for i in range(49)]
    pts_r = [_pont(i / 48, -40) for i in range(49)]
    A('<g fill="none" stroke="#190f30" stroke-linecap="round">')
    # piles dans l'eau
    for t in (0.2, 0.5, 0.8):
        px, py = _pont(t)
        A(f'<line x1="{px:.0f}" y1="{py:.0f}" x2="{px:.0f}" y2="900" stroke-width="13"/>')
    A('<path d="M' + " L".join(f"{x:.0f},{y:.0f}" for x, y in pts_d) + '" stroke-width="17"/>')
    A('<path d="M' + " L".join(f"{x:.0f},{y:.0f}" for x, y in pts_r) + '" stroke-width="6"/>')
    for i in range(2, 48, 4):
        xd, yd = pts_d[i]; xr, yr = pts_r[i]
        A(f'<line x1="{xd:.0f}" y1="{yd:.0f}" x2="{xr:.0f}" y2="{yr:.0f}" stroke-width="4.5"/>')
    A('</g>')
    # reflet du pont dans l'eau
    A('<path d="M' + " L".join(f"{x:.0f},{2 * yb - y + 4:.0f}" for x, y in pts_d[::4]) + '" fill="none" stroke="#3a2a5e" stroke-width="10" opacity="0.35"/>')

    # ---- tonnelle + glycines
    A('<rect x="0" y="58" width="1920" height="40" fill="#120c28"/>')
    A('<rect x="0" y="86" width="1920" height="10" fill="#1c1438"/>')
    for px in (40, 1870):
        A(f'<rect x="{px}" y="90" width="26" height="200" fill="#120c28"/>')

    def raceme(x, ytop, L, w, sway, ctop, ctip, op=0.95, n=None, seed=1):
        random.seed(seed)
        n = n or int(L / (w * 0.30))
        g = [f'<g opacity="{op}">']
        for k in range(n):
            t = k / max(1, n - 1)
            yk = ytop + t * L
            xk = x + sway * math.sin(t * math.pi * 1.15) + random.uniform(-1.5, 1.5)
            wk = w * (1 - 0.55 * t)
            col = _mel(ctop, ctip, t)
            rx = wk / 2; ry = max(wk * 0.30, (L / n) * 0.72)
            # petits étages irréguliers : 2-3 lobes par rangée
            g.append(f'<ellipse cx="{xk:.1f}" cy="{yk:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{col}"/>')
            if k % 2 == 0 and t < 0.9:
                ox = rx * 0.62 * (1 if random.random() < 0.5 else -1)
                g.append(f'<ellipse cx="{xk + ox:.1f}" cy="{yk + ry * 0.5:.1f}" rx="{rx * 0.62:.1f}" ry="{ry * 0.8:.1f}" fill="{_mel(ctop, ctip, min(1, t + 0.06))}"/>')
            g.append(f'<ellipse cx="{xk - rx * 0.3:.1f}" cy="{yk - ry * 0.25:.1f}" rx="{rx * 0.3:.1f}" ry="{ry * 0.4:.1f}" fill="#ffffff" opacity="0.12"/>')
        g.append('</g>')
        return "".join(g)

    # couche arrière
    for i, (x, L, w, sw) in enumerate([(180, 190, 26, 12), (320, 230, 28, -14), (470, 170, 24, 10), (620, 210, 26, -12), (770, 180, 24, 14),
                                        (900, 220, 28, -10), (1190, 200, 26, 12), (1320, 180, 24, -12), (1600, 210, 26, 10), (1720, 180, 24, -14), (1830, 220, 28, 12)]):
        A(raceme(x, 92, L, w, sw, "#6a55ad", "#8f7cd0", 0.8, seed=600 + i))
    # couche moyenne
    for i, (x, L, w, sw) in enumerate([(120, 260, 38, 16), (270, 310, 42, -18), (420, 250, 36, 14), (690, 280, 38, -16), (840, 320, 42, 18),
                                        (990, 260, 36, -14), (1130, 340, 44, 16), (1590, 280, 38, -16), (1710, 320, 42, 18), (1840, 270, 36, -14)]):
        A(raceme(x, 96, L, w, sw, "#a58ce4", "#cdb9f8", 0.93, seed=700 + i))
    # couche avant
    for i, (x, L, w, sw) in enumerate([(230, 380, 54, 20), (560, 330, 48, -18), (960, 360, 52, 16), (1210, 300, 46, -16), (1660, 400, 56, 20)]):
        A(raceme(x, 100, L, w, sw, "#c3adf6", "#eee5ff", 0.97, seed=800 + i))

    # lanternes
    for (lx, ly) in [(640, 232), (1500, 196)]:
        A(f'<ellipse cx="{lx}" cy="{ly + 26}" rx="170" ry="170" fill="url(#lanterne)"/>')
        A(f'<line x1="{lx}" y1="96" x2="{lx}" y2="{ly - 22}" stroke="#120c28" stroke-width="3"/>')
        A(f'<rect x="{lx - 17}" y="{ly - 22}" width="34" height="46" rx="14" fill="#ffe2a8" opacity="0.95"/>')
        A(f'<rect x="{lx - 19}" y="{ly - 26}" width="38" height="7" rx="3" fill="#2a1a40"/>')
        A(f'<rect x="{lx - 19}" y="{ly + 22}" width="38" height="7" rx="3" fill="#2a1a40"/>')

    # pétales de glycine portés par le vent
    for _ in range(30):
        x = random.uniform(100, 1750); y = random.uniform(380, 860)
        s = random.uniform(7, 15); rot = random.uniform(0, 360); op = random.uniform(0.3, 0.75)
        col = random.choice(["#cdb9f8", "#b79cf0", "#e6d8ff", "#a488e6"])
        A(f'<g transform="translate({x:.0f},{y:.0f}) rotate({rot:.0f}) scale({s / 12:.2f})" opacity="{op:.2f}">'
          f'<path d="M0,0 C6,-5 15,-4 18,2 C13,8 4,7 0,0 Z" fill="{col}"/></g>')
    A(vignette(0.5))
    A('</svg>')
    return "".join(h)


# ---------------------------------------------------------------- Ajisai (hortensias sous la pluie)
def ajisai():
    random.seed(606)
    h = []
    A = h.append
    A(f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="ciel" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#040a12"/><stop offset="0.26" stop-color="#081726"/>
  <stop offset="0.5" stop-color="#102c40"/><stop offset="0.68" stop-color="#1e465e"/>
  <stop offset="0.78" stop-color="#2f5d78"/><stop offset="0.84" stop-color="#3d6e85"/>
  <stop offset="0.9" stop-color="#1c3446"/><stop offset="1" stop-color="#080f18"/>
 </linearGradient>
 <linearGradient id="sol" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#22394a"/><stop offset="0.45" stop-color="#12202c"/>
  <stop offset="1" stop-color="#060c12"/>
 </linearGradient>
 <linearGradient id="feuille" x1="0" y1="0" x2="0.3" y2="1">
  <stop offset="0" stop-color="#1a4a42"/><stop offset="1" stop-color="#0a2622"/>
 </linearGradient>
 <radialGradient id="lueur" cx="0.5" cy="0.5" r="0.5">
  <stop offset="0" stop-color="#ffe0a8" stop-opacity="0.75"/><stop offset="0.45" stop-color="#ffc070" stop-opacity="0.28"/>
  <stop offset="1" stop-color="#ff9c50" stop-opacity="0"/>
 </radialGradient>
 <filter id="flou2"><feGaussianBlur stdDeviation="2"/></filter>
 <filter id="flou10"><feGaussianBlur stdDeviation="10"/></filter>
 <filter id="flou24"><feGaussianBlur stdDeviation="24"/></filter>
</defs>''')
    A(f'<rect width="{W}" height="{H}" fill="url(#ciel)"/>')
    # nuages bas de pluie
    for (cx, cy, rx, ry, col, op) in [(400, 230, 480, 90, "#183448", .55), (1250, 170, 560, 80, "#16303f", .5),
                                       (800, 340, 520, 70, "#1b3b50", .45), (1600, 380, 420, 60, "#20445a", .4)]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{col}" opacity="{op}" filter="url(#flou24)"/>')
    # collines noyées de brume
    A('<path d="M0,776 C220,760 420,748 640,756 C860,764 1040,740 1260,738 C1480,736 1700,758 1920,760 L1920,860 L0,860 Z" fill="#16303f" opacity="0.9"/>')
    A('<path d="M0,812 C260,802 500,792 760,800 C1020,808 1240,790 1500,796 C1700,800 1840,808 1920,806 L1920,880 L0,880 Z" fill="#0e202c"/>')
    A('<rect x="0" y="750" width="1920" height="160" fill="#b8d8e8" opacity="0.07"/>')

    # lanterne de pierre (tôrô) avec lueur chaude, à gauche au loin
    lx, ly = 360, 792
    A(f'<ellipse cx="{lx}" cy="{ly - 96}" rx="190" ry="190" fill="url(#lueur)"/>')
    A(f'<g transform="translate({lx},{ly})" fill="#0d1c26">'
      f'<rect x="-40" y="-14" width="80" height="14" rx="4"/>'
      f'<rect x="-14" y="-58" width="28" height="46"/>'
      f'<rect x="-32" y="-74" width="64" height="18" rx="4"/>'
      f'<rect x="-22" y="-112" width="44" height="40"/>'
      f'<path d="M-46,-112 Q0,-144 46,-112 Z"/>'
      f'<rect x="-6" y="-152" width="12" height="12" rx="4"/></g>')
    A(f'<rect x="{lx - 13}" y="{ly - 106}" width="26" height="26" rx="4" fill="#ffd998" opacity="0.95"/>')
    A(f'<rect x="{lx - 16}" y="{ly - 110}" width="32" height="4" fill="#0d1c26"/><rect x="{lx - 16}" y="{ly - 82}" width="32" height="4" fill="#0d1c26"/>')

    # sol mouillé + flaques
    A('<rect x="0" y="856" width="1920" height="224" fill="url(#sol)"/>')
    for (cx, cy, rx, ry) in [(620, 930, 260, 26), (1250, 1000, 330, 30), (160, 1010, 200, 22), (1760, 918, 180, 20)]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="#3f6f88" opacity="0.3"/>')
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx * 0.7}" ry="{ry * 0.55}" fill="#7fb8d0" opacity="0.14"/>')
    # reflet de la lanterne dans une flaque
    A(f'<ellipse cx="{lx}" cy="930" rx="70" ry="8" fill="#ffcf88" opacity="0.3"/>')
    # ondulations de pluie
    for _ in range(34):
        cx = random.uniform(60, 1860); cy = random.uniform(890, 1060)
        rx = random.uniform(14, 44)
        A(f'<ellipse cx="{cx:.0f}" cy="{cy:.0f}" rx="{rx:.0f}" ry="{rx * 0.22:.1f}" fill="none" stroke="#b8dcf0" stroke-width="1.4" opacity="{random.uniform(0.15, 0.4):.2f}"/>')

    # ---- hortensias
    def feuille_ajisai(x, y, L, ang, op=0.97):
        g = [f'<g transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f}) scale({L / 100:.2f})" opacity="{op}">']
        g.append('<path d="M0,0 C22,-28 62,-34 100,-8 C64,30 22,26 0,0 Z" fill="url(#feuille)"/>')
        g.append('<path d="M2,-1 C34,-10 66,-12 98,-7" fill="none" stroke="#4a8a78" stroke-width="2.2" opacity="0.55"/>')
        for vx in (24, 44, 64, 82):
            g.append(f'<path d="M{vx},-{vx * 0.16:.0f} L{vx + 9},-{vx * 0.34:.0f}" stroke="#3a7a68" stroke-width="1.6" opacity="0.45"/>')
            g.append(f'<path d="M{vx},-{vx * 0.16:.0f} L{vx + 9},{vx * 0.02:.0f}" stroke="#3a7a68" stroke-width="1.6" opacity="0.45"/>')
        g.append('</g>')
        return "".join(g)

    def floret(x, y, r, col, colc="#e8f2ff"):
        g = [f'<g transform="translate({x:.1f},{y:.1f})">']
        for k in range(4):
            g.append(f'<ellipse cx="0" cy="{-r * 0.55:.2f}" rx="{r * 0.46:.2f}" ry="{r * 0.58:.2f}" transform="rotate({k * 90:.0f})" fill="{col}" stroke="#dce9f8" stroke-width="0.7" stroke-opacity="0.35"/>')
        g.append(f'<circle r="{r * 0.22:.2f}" fill="{colc}" opacity="0.9"/>')
        g.append('</g>')
        return "".join(g)

    def tete(x, y, R, palette, seed=1, op=1.0):
        random.seed(seed)
        g = [f'<g transform="translate({x:.1f},{y:.1f})" opacity="{op}">']
        # masse sombre sous les fleurons (volume)
        g.append(f'<circle r="{R * 0.96:.0f}" fill="{palette[len(palette) // 2]}" opacity="0.55"/>')
        N = int(46 + R * 0.16)
        for i in range(N):
            a = i * 2.39996 + seed
            rad = R * 0.94 * math.sqrt(i / N)
            px = math.cos(a) * rad; py = math.sin(a) * rad
            # éclairage : haut légèrement plus clair
            col = palette[int(random.random() * len(palette))]
            r = R * random.uniform(0.15, 0.20)
            g.append(floret(px, py, r, col))
        # gouttes d'eau sur la tête
        for _ in range(int(R * 0.14)):
            a = random.uniform(0, math.tau); rad = R * 0.86 * math.sqrt(random.random())
            g.append(f'<circle cx="{math.cos(a) * rad:.0f}" cy="{math.sin(a) * rad:.0f}" r="{random.uniform(1.4, 3):.1f}" fill="#eaf6ff" opacity="0.75"/>')
        g.append('</g>')
        return "".join(g)

    BLEUS = ["#6fa8e8", "#7fb8f0", "#8fbef2", "#6a9ee0", "#93b6ec", "#a2c4f4"]
    LILAS = ["#9a8fe0", "#a89ae8", "#8e86d8", "#b2a4ec", "#c8a0dc", "#a794e4"]
    ROSES = ["#c8a0dc", "#d4a8d8", "#b894e0", "#d8b0e0", "#bfa2e8", "#c9a6e4"]

    # tiges et feuilles d'abord (derrière les têtes)
    for (sx, sy, tx, ty) in [(200, 880, 190, 1090), (470, 950, 520, 1090), (60, 1000, 30, 1090),
                              (1620, 900, 1660, 1090), (1800, 970, 1830, 1090), (1420, 1010, 1400, 1090)]:
        A(f'<path d="M{sx},{sy} C{(sx + tx) / 2 - 20},{sy + 60} {(sx + tx) / 2 + 20},{ty - 60} {tx},{ty}" '
          f'fill="none" stroke="#123430" stroke-width="11" stroke-linecap="round"/>')

    for (x, y, L, ang) in [
        (110, 880, 130, 200), (300, 900, 140, 20), (170, 960, 120, 150), (380, 990, 130, -30),
        (560, 1000, 120, 60), (30, 930, 110, 240), (250, 1010, 120, 100),
        (1500, 900, 130, 160), (1700, 930, 140, 30), (1880, 920, 130, 200), (1560, 1000, 120, 120),
        (1760, 1000, 130, -20), (1400, 1000, 110, 170), (1830, 1000, 110, 40),
    ]:
        A(feuille_ajisai(x, y, L, ang))

    A(tete(250, 800, 138, BLEUS, 11))
    A(tete(470, 892, 114, LILAS, 12))
    A(tete(92, 930, 104, BLEUS, 13))
    A(tete(330, 1010, 92, ROSES, 14, 0.96))
    A(tete(1608, 818, 128, BLEUS, 15))
    A(tete(1790, 902, 108, LILAS, 16))
    A(tete(1420, 952, 94, ROSES, 17))
    A(tete(1690, 1004, 88, BLEUS, 18, 0.96))

    # pluie : longues hachures obliques
    for _ in range(260):
        x = random.uniform(-100, W + 60); y = random.uniform(-60, H - 40)
        L = random.uniform(30, 130)
        w = random.uniform(1.0, 2.2); op = random.uniform(0.06, 0.22)
        A(f'<line x1="{x:.0f}" y1="{y:.0f}" x2="{x - L * 0.26:.0f}" y2="{y + L:.0f}" stroke="#cfe8ff" stroke-width="{w:.1f}" opacity="{op:.2f}" stroke-linecap="round"/>')
    # quelques gouttes proches, plus épaisses et floues
    for _ in range(18):
        x = random.uniform(0, W); y = random.uniform(0, H - 60)
        L = random.uniform(90, 170)
        A(f'<line x1="{x:.0f}" y1="{y:.0f}" x2="{x - L * 0.26:.0f}" y2="{y + L:.0f}" stroke="#dcefff" stroke-width="4" opacity="0.12" filter="url(#flou2)" stroke-linecap="round"/>')
    # éclaboussures (petits traits en V) sur le sol
    for _ in range(26):
        cx = random.uniform(80, 1840); cy = random.uniform(880, 1050)
        A(f'<path d="M{cx - 8:.0f},{cy - 6:.0f} L{cx:.0f},{cy:.0f} L{cx + 8:.0f},{cy - 7:.0f}" fill="none" stroke="#bfe0f2" stroke-width="1.6" opacity="0.35" stroke-linecap="round"/>')
    A(vignette(0.45))
    A('</svg>')
    return "".join(h)
