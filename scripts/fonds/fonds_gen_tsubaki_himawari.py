# -*- coding: utf-8 -*-
"""Fonds Tsubaki (camélia sous la neige) et Himawari (tournesols au couchant)."""
import math, random
from fonds_gen_lib import W, H, stars, vignette


# ---------------------------------------------------------------- Tsubaki
def tsubaki():
    random.seed(202)
    h = []
    A = h.append
    A(f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="ciel" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#12080e"/><stop offset="0.32" stop-color="#261017"/>
  <stop offset="0.55" stop-color="#4c1a22"/><stop offset="0.72" stop-color="#8f2f33"/>
  <stop offset="0.79" stop-color="#c4564f"/><stop offset="0.83" stop-color="#7a2a30"/>
  <stop offset="1" stop-color="#1c0c12"/>
 </linearGradient>
 <radialGradient id="halo" cx="0.5" cy="0.5" r="0.5">
  <stop offset="0" stop-color="#f6dcd8" stop-opacity="0.3"/>
  <stop offset="0.5" stop-color="#e0a0a0" stop-opacity="0.1"/>
  <stop offset="1" stop-color="#c08080" stop-opacity="0"/>
 </radialGradient>
 <linearGradient id="neige" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#e0b0b4"/><stop offset="0.35" stop-color="#a86a74"/>
  <stop offset="0.75" stop-color="#5a2a34"/><stop offset="1" stop-color="#2a121a"/>
 </linearGradient>
 <linearGradient id="feuille" x1="0" y1="0" x2="0.4" y2="1">
  <stop offset="0" stop-color="#1f4a36"/><stop offset="1" stop-color="#0c2419"/>
 </linearGradient>
 <radialGradient id="lune" cx="0.45" cy="0.45" r="0.6">
  <stop offset="0" stop-color="#fff4f0"/><stop offset="0.75" stop-color="#f0d8d4"/>
  <stop offset="1" stop-color="#d4b4b2"/>
 </radialGradient>
 <filter id="flou2"><feGaussianBlur stdDeviation="2"/></filter>
 <filter id="flou6"><feGaussianBlur stdDeviation="6"/></filter>
</defs>''')
    A(f'<rect width="{W}" height="{H}" fill="url(#ciel)"/>')
    A(stars(90, 440, 22, "#ffeee8"))
    # lune d'hiver + halo + nuages
    A('<ellipse cx="1380" cy="228" rx="420" ry="340" fill="url(#halo)"/>')
    A('<circle cx="1380" cy="228" r="82" fill="url(#lune)"/>')
    for (cx, cy, rx, ry, op) in [(1300, 262, 230, 13, .6), (1520, 206, 260, 10, .5), (1420, 300, 300, 9, .4)]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="#3a161e" opacity="{op}"/>')

    # collines et sapins sous la neige
    A('<path d="M0,770 C180,748 340,726 520,732 C700,738 840,716 1020,712 C1220,708 1380,730 1560,738 C1740,746 1860,742 1920,738 L1920,860 L0,860 Z" fill="#3a1822"/>')
    A('<path d="M0,770 C180,748 340,726 520,732 C700,738 840,716 1020,712 C1220,708 1380,730 1560,738 C1740,746 1860,742 1920,738" fill="none" stroke="#e8c2c6" stroke-width="5" opacity="0.45"/>')
    for (px, py, s) in [(250, 752, 1.0), (310, 760, 0.7), (760, 730, 0.9), (820, 736, 0.65), (1180, 720, 1.0), (1250, 726, 0.7), (1660, 742, 0.85), (1730, 748, 0.6)]:
        A(f'<g transform="translate({px},{py}) scale({s})">'
          f'<path d="M0,-4 L0,-18" stroke="#241018" stroke-width="4"/>'
          f'<path d="M0,-66 L20,-16 L-20,-16 Z" fill="#241018"/>'
          f'<path d="M0,-54 L15,-24 L8,-30 L2,-22 L-6,-30 L-15,-24 Z" fill="#e8c2c6" opacity="0.75"/>'
          f'<path d="M0,-44 L13,-22 L0,-30 L-13,-22 Z" fill="#241018"/></g>')
    # champ de neige
    A('<rect x="0" y="848" width="1920" height="232" fill="url(#neige)"/>')
    for (cx, cy, rx, ry, op) in [(320, 902, 420, 26, .22), (1480, 934, 520, 30, .18), (900, 1004, 660, 34, .2), (1700, 1040, 380, 22, .16)]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="#ffe4e6" opacity="{op}"/>')
    A('<path d="M0,858 C200,846 420,862 640,854 C900,846 1200,862 1500,856 C1700,852 1840,858 1920,854 L1920,880 L0,880 Z" fill="#f0c8cc" opacity="0.35"/>')

    # ---- branche de camélia (haut gauche)
    def branche(d, w, col="#2a1014", op=1.0):
        return (f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w}" stroke-linecap="round" '
                f'stroke-linejoin="round" opacity="{op}"/>')
    A(branche("M-40,132 C180,146 380,196 560,268 C700,324 840,330 980,292", 21))
    A(branche("M-40,124 C180,138 380,188 560,260", 5, "#6a3432", .55))
    A(branche("M560,268 C604,330 640,398 700,470", 12))
    A(branche("M980,292 C1040,286 1090,264 1140,232", 8))
    A(branche("M380,194 C356,252 332,306 298,368", 8))
    A(branche("M700,1090 C820,1010 950,946 1060,900", 15))
    A(branche("M1060,900 C1120,880 1180,868 1240,872", 7))

    def feuille_camelia(x, y, L, ang, op=0.95, teinte=1.0):
        g = [f'<g transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f}) scale({L/100:.2f})" opacity="{op}">']
        g.append('<path d="M0,0 C26,-34 66,-40 100,-6 C70,34 26,30 0,0 Z" fill="url(#feuille)"/>')
        g.append('<path d="M0,0 C30,-8 62,-10 100,-6" fill="none" stroke="#3f7a56" stroke-width="2.2" opacity="0.7"/>')
        for vx in (25, 45, 65, 82):
            g.append(f'<path d="M{vx},-{vx*0.16:.0f} L{vx+8},-{vx*0.30:.0f}" stroke="#2f6246" stroke-width="1.4" opacity="0.5"/>')
            g.append(f'<path d="M{vx},-{vx*0.16:.0f} L{vx+8},{vx*0.06:.0f}" stroke="#2f6246" stroke-width="1.4" opacity="0.5"/>')
        g.append('<path d="M18,-10 C36,-24 60,-26 80,-14 C58,-20 36,-18 18,-10 Z" fill="#6aa884" opacity="0.28"/>')
        g.append('</g>')
        return "".join(g)

    for (x, y, L, ang) in [
        (120, 152, 118, -30), (220, 168, 126, 24), (320, 196, 112, -48), (420, 224, 132, 12),
        (520, 262, 108, 64), (640, 340, 122, 42), (672, 420, 104, 8), (960, 290, 116, -34),
        (1040, 272, 108, 18), (1110, 246, 96, -50), (340, 260, 104, 110), (306, 342, 112, 138),
        (820, 1010, 124, -32), (960, 940, 116, -58), (1090, 892, 104, 20), (1160, 868, 98, -40),
        (880, 960, 108, 26),
    ]:
        A(feuille_camelia(x, y, L, ang))

    def fleur_camelia(x, y, r, rot, graine=1):
        random.seed(graine)
        g = [f'<g transform="translate({x:.1f},{y:.1f}) rotate({rot:.0f})">']
        d = ("M0,0 C0.5,-0.1 0.86,-0.42 0.82,-0.8 C0.76,-1.12 0.28,-1.2 0,-0.98 "
             "C-0.28,-1.2 -0.76,-1.12 -0.82,-0.8 C-0.86,-0.42 -0.5,-0.1 0,0 Z")
        for k in range(7):
            col = ("#b62530", "#c72d38", "#d43a41", "#bf2a34")[k % 4]
            g.append(f'<g transform="rotate({k * 360 / 7:.1f})">'
                     f'<path d="{d}" transform="scale({r:.2f})" fill="{col}" stroke="#e87870" stroke-width="0.018" stroke-opacity="0.45"/>'
                     f'<path d="M0.0,-0.42 C0.16,-0.62 0.34,-0.82 0.56,-0.86" transform="scale({r:.2f})" fill="none" stroke="#f6a8a0" stroke-width="0.022" stroke-opacity="0.4"/>'
                     f'<path d="M-0.2,-0.5 C-0.3,-0.7 -0.2,-0.9 0,-1.0 L0.2,-0.9 C0.1,-0.8 -0.05,-0.62 -0.2,-0.5 Z" transform="scale({r:.2f})" fill="#8f1a26" opacity="0.35"/>'
                     f'</g>')
        for k in range(5):
            col = ("#e0494b", "#ec5a56", "#d63b40")[k % 3]
            g.append(f'<g transform="rotate({k * 72 + 26:.1f})">'
                     f'<path d="{d}" transform="scale({r * 0.6:.2f})" fill="{col}" stroke="#f79690" stroke-width="0.022" stroke-opacity="0.5"/></g>')
        # étamines en bouquet
        for k in range(30):
            a = math.radians(k * 360 / 30 + 3)
            rr = r * (0.16 + 0.17 * abs(math.sin(k * 12.9898)))
            g.append(f'<line x1="{math.cos(a) * r * 0.06:.1f}" y1="{math.sin(a) * r * 0.06:.1f}" '
                     f'x2="{math.cos(a) * rr:.1f}" y2="{math.sin(a) * rr:.1f}" stroke="#e8b84a" stroke-width="{max(1.2, r * 0.014):.1f}"/>')
            g.append(f'<circle cx="{math.cos(a) * rr:.1f}" cy="{math.sin(a) * rr:.1f}" r="{max(2, r * 0.035):.1f}" fill="#f8d76a"/>')
        g.append(f'<circle r="{r * 0.1:.1f}" fill="#fbe28e"/>')
        g.append('</g>')
        return "".join(g)

    def neige_sur(x, y, r, op=.9):
        return (f'<ellipse cx="{x:.0f}" cy="{y - r * 0.78:.0f}" rx="{r * 0.42:.0f}" ry="{r * 0.14:.0f}" fill="#f8ecee" opacity="{op}"/>'
                f'<ellipse cx="{x - r * 0.3:.0f}" cy="{y - r * 0.5:.0f}" rx="{r * 0.16:.0f}" ry="{r * 0.07:.0f}" fill="#f8ecee" opacity="{op * 0.8}"/>')

    A(fleur_camelia(700, 480, 92, -8, 1))
    A(neige_sur(700, 480, 92, 0.92))
    A(fleur_camelia(1140, 238, 68, 14, 2))
    A(neige_sur(1140, 238, 68, 0.9))
    A(fleur_camelia(296, 384, 56, -20, 3))
    A(fleur_camelia(1120, 858, 84, 10, 4))
    A(neige_sur(1120, 858, 84, 0.92))
    # boutons
    for (bx, by, br, brot) in [(1060, 330, 24, 30), (420, 210, 20, -44), (860, 318, 20, 12), (610, 390, 18, 60)]:
        A(f'<g transform="translate({bx},{by}) rotate({brot})">'
          f'<path d="M0,{br * 0.9} C{br * 0.86},{br * 0.3} {br * 0.64},{-br * 0.5} 0,{-br * 0.98} C{-br * 0.64},{-br * 0.5} {-br * 0.86},{br * 0.3} 0,{br * 0.9} Z" fill="#b3242f"/>'
          f'<path d="M{-br * 0.34},{br * 0.36} C{-br * 0.64},{-br * 0.1} {-br * 0.46},{-br * 0.62} 0,{-br * 0.95} C{-br * 0.74},{-br * 0.5} {-br * 0.74},{br * 0.3} {-br * 0.34},{br * 0.36} Z" fill="#e0636a" opacity="0.55"/>'
          f'<path d="M0,{br * 0.95} C{br * 0.56},{br * 0.44} {br * 0.76},{-br * 0.02} 0,{-br * 0.24} C{-br * 0.76},{-br * 0.02} {-br * 0.56},{br * 0.44} 0,{br * 0.95} Z" fill="#173826"/>'
          f'<ellipse cx="0" cy="{-br * 0.8}" rx="{br * 0.4}" ry="{br * 0.16}" fill="#f8ecee" opacity="0.92"/></g>')

    # flocons qui tombent
    for _ in range(150):
        x = random.uniform(0, W); y = random.uniform(0, H)
        r = random.uniform(1.0, 3.6); op = random.uniform(0.15, 0.65)
        fl = ' filter="url(#flou2)"' if r > 2.8 else ''
        A(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}" fill="#fff0f2" opacity="{op:.2f}"{fl}/>')
    # quelques pétales tombés
    for (px, py, s, rot) in [(420, 760, 15, 30), (980, 640, 13, 110), (1520, 520, 14, 200), (240, 520, 12, 70), (1320, 860, 14, 310)]:
        A(f'<g transform="translate({px},{py}) rotate({rot}) scale({s / 15:.2f})">'
          f'<path d="M0,0 C0.5,-0.3 0.9,-0.8 0.7,-1.1 C0.4,-1.3 0.05,-1.1 0,-0.9 C-0.1,-1.2 -0.5,-1.25 -0.7,-1.0 C-0.85,-0.6 -0.45,-0.25 0,0 Z" fill="#c22a35" opacity="0.85"/></g>')
    A(vignette(0.5))
    A('</svg>')
    return "".join(h)


# ---------------------------------------------------------------- Himawari
def himawari():
    random.seed(303)
    h = []
    A = h.append
    A(f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="ciel" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#0b2447"/><stop offset="0.22" stop-color="#1a426f"/>
  <stop offset="0.42" stop-color="#3f6f9c"/><stop offset="0.56" stop-color="#9a8a8a"/>
  <stop offset="0.66" stop-color="#e09a5a"/><stop offset="0.74" stop-color="#f7b45e"/>
  <stop offset="0.8" stop-color="#ffd47e"/><stop offset="0.84" stop-color="#e8a857"/>
  <stop offset="0.9" stop-color="#5e4424"/><stop offset="1" stop-color="#1a1409"/>
 </linearGradient>
 <radialGradient id="soleil" cx="0.5" cy="0.5" r="0.5">
  <stop offset="0" stop-color="#fffbe6" stop-opacity="0.98"/>
  <stop offset="0.22" stop-color="#ffeaa8" stop-opacity="0.85"/>
  <stop offset="0.5" stop-color="#ffc56a" stop-opacity="0.4"/>
  <stop offset="1" stop-color="#ff9a4a" stop-opacity="0"/>
 </radialGradient>
 <radialGradient id="coeur" cx="0.45" cy="0.45" r="0.6">
  <stop offset="0" stop-color="#5a3416"/><stop offset="0.6" stop-color="#3c2410"/>
  <stop offset="1" stop-color="#241407"/>
 </radialGradient>
 <linearGradient id="champ" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#5a4420"/><stop offset="0.3" stop-color="#2c2210"/>
  <stop offset="1" stop-color="#100d06"/>
 </linearGradient>
 <linearGradient id="tige" x1="0" y1="0" x2="1" y2="0">
  <stop offset="0" stop-color="#22381a"/><stop offset="0.51" stop-color="#3e6028"/>
  <stop offset="1" stop-color="#1c3014"/>
 </linearGradient>
 <filter id="flou2"><feGaussianBlur stdDeviation="2"/></filter>
 <filter id="flou10"><feGaussianBlur stdDeviation="10"/></filter>
</defs>''')
    A(f'<rect width="{W}" height="{H}" fill="url(#ciel)"/>')
    # nuages étirés du couchant
    A('<g filter="url(#flou10)">')
    for (cx, cy, rx, ry, col, op) in [
        (420, 300, 380, 26, "#2c4e7a", .55), (1500, 250, 440, 22, "#27456e", .5),
        (900, 520, 520, 20, "#f0a060", .45), (1250, 580, 420, 16, "#ffc478", .5),
        (300, 560, 380, 16, "#f2a566", .4), (1650, 620, 320, 14, "#ffcf86", .5),
        (1100, 400, 360, 12, "#5a4a6a", .4), (640, 420, 300, 12, "#c07a5e", .35),
    ]:
        A(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{col}" opacity="{op}"/>')
    A('</g>')
    # soleil bas
    A('<ellipse cx="1280" cy="700" rx="620" ry="420" fill="url(#soleil)"/>')
    A('<circle cx="1280" cy="704" r="92" fill="#fff5cc" opacity="0.96"/>')
    # oiseaux
    for (bx, by, s) in [(900, 420, 1.0), (950, 448, 0.8), (1010, 410, 0.7), (1460, 380, 0.85), (1515, 402, 0.65)]:
        A(f'<path transform="translate({bx},{by}) scale({s})" d="M-16,0 C-10,-10 -4,-10 0,-2 C4,-10 10,-10 16,0" '
          f'fill="none" stroke="#2a1c14" stroke-width="3" stroke-linecap="round" opacity="0.8"/>')
    # montagnes lointaines
    A('<path d="M0,772 C180,756 360,742 560,748 C760,754 900,726 1100,720 C1280,714 1400,742 1580,752 C1740,760 1860,758 1920,754 L1920,800 L0,800 Z" fill="#3a3a62" opacity="0.85"/>')
    A('<path d="M0,790 C240,780 460,766 700,774 C960,782 1180,760 1420,768 C1620,774 1800,786 1920,780 L1920,830 L0,830 Z" fill="#2a2c48"/>')
    # champ
    A('<rect x="0" y="812" width="1920" height="268" fill="url(#champ)"/>')
    # rangées lointaines de tournesols (petits points)
    for row in range(7):
        y = 818 + row * 9 + row * row * 0.6
        n = 60 - row * 4
        for i in range(n):
            x = 30 + i * (1860 / n) + random.uniform(-8, 8)
            rr = 2.2 + row * 0.9
            A(f'<circle cx="{x:.0f}" cy="{y + random.uniform(-3, 3):.0f}" r="{rr:.1f}" fill="#c9902a" opacity="{0.25 + row * 0.08:.2f}"/>')
            A(f'<circle cx="{x:.0f}" cy="{y + random.uniform(-3, 3):.0f}" r="{rr * 0.38:.1f}" fill="#2a1a0a" opacity="0.7"/>')
    # herbes / feuillage du bas
    for _ in range(150):
        x = random.uniform(0, W); yb = H + 10
        hgt = random.uniform(40, 130)
        le = random.uniform(-40, 40)
        A(f'<path d="M{x:.0f},{yb} C{x - le * 0.2:.0f},{yb - hgt * 0.4:.0f} {x + le * 0.6:.0f},{yb - hgt * 0.8:.0f} {x + le:.0f},{yb - hgt:.0f}" '
          f'fill="none" stroke="#131a0b" stroke-width="{random.uniform(3, 7):.1f}" stroke-linecap="round" opacity="0.9"/>')

    def tournesol(x, y, R, rot=0, tige=True, fleur_op=1.0):
        random.seed(int(x + y))
        g = []
        if tige:
            g.append(f'<path d="M{x:.0f},{y + R * 0.3:.0f} C{x - R * 0.18:.0f},{y + R * 1.1:.0f} {x + R * 0.14:.0f},{y + R * 1.8:.0f} {x + R * 0.05:.0f},{H + 40}" '
                     f'fill="none" stroke="url(#tige)" stroke-width="{max(6, R * 0.085):.0f}" stroke-linecap="round"/>')
            # feuilles en cœur le long de la tige
            for (fy, fx, fl, fa) in [(y + R * 1.05, x - R * 0.22, 0.55, 200), (y + R * 1.7, x + R * 0.2, 0.6, 350), (y + R * 2.3, x - R * 0.3, 0.5, 160)]:
                if fy > H + 40:
                    continue
                g.append(f'<g transform="translate({fx:.0f},{fy:.0f}) rotate({fa}) scale({fl * R / 100:.2f})">'
                         f'<path d="M0,0 C30,-56 110,-66 150,-10 C100,52 34,40 0,0 Z" fill="#2a4418"/>'
                         f'<path d="M0,0 L138,-6" stroke="#4c7030" stroke-width="2.5" opacity="0.7"/>'
                         f'<path d="M40,-22 L70,-30 M70,-40 L96,-44 M86,6 L112,10" stroke="#4c7030" stroke-width="1.6" opacity="0.5"/></g>')
        g.append(f'<g transform="translate({x:.0f},{y:.0f}) rotate({rot:.1f})" opacity="{fleur_op}">')
        d = "M0,-0.44 C0.12,-0.6 0.13,-0.86 0,-1.05 C-0.13,-0.86 -0.12,-0.6 0,-0.44 Z"
        # pétales arrière
        for k in range(22):
            col = ("#e8a41c", "#dc9614", "#f0b026")[k % 3]
            g.append(f'<g transform="rotate({k * 360 / 22 + 8:.1f})"><path d="{d}" transform="scale({R:.1f})" fill="{col}"/></g>')
        # pétales avant
        for k in range(18):
            col = ("#ffd23a", "#ffe066", "#f9bf28", "#ffd94a")[k % 4]
            g.append(f'<g transform="rotate({k * 360 / 18:.1f})">'
                     f'<path d="{d}" transform="scale({R * 0.94:.1f})" fill="{col}" stroke="#b97c12" stroke-width="0.012" stroke-opacity="0.35"/>'
                     f'<path d="M0,-0.6 L0,-0.95" transform="scale({R:.1f})" stroke="#b97c12" stroke-width="0.02" opacity="0.35"/></g>')
        # disque central
        g.append(f'<circle r="{R * 0.4:.1f}" fill="url(#coeur)"/>')
        for i in range(110):
            a = i * 2.39996
            rad = R * 0.385 * math.sqrt(i / 110)
            sx = math.cos(a) * rad; sy = math.sin(a) * rad
            col = "#1e1206" if i % 3 else "#6a4420"
            g.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="{max(1.2, R * 0.03):.1f}" fill="{col}" opacity="0.9"/>')
        g.append(f'<circle r="{R * 0.12:.1f}" fill="#2a1a0a"/>')
        g.append('</g>')
        return "".join(g)

    # tournesols de premier plan (gauche puis droite)
    A(tournesol(150, 890, 128, -8))
    A(tournesol(360, 690, 100, 5))
    A(tournesol(70, 620, 74, 12))
    A(tournesol(520, 900, 88, -4))
    A(tournesol(1700, 910, 118, 6))
    A(tournesol(1540, 1010, 92, -10))
    A(tournesol(1820, 760, 80, 10))
    A(tournesol(1360, 840, 66, 4))
    A(tournesol(760, 820, 58, -6))
    A(tournesol(1010, 870, 46, 8))
    A(vignette(0.42))
    A('</svg>')
    return "".join(h)
