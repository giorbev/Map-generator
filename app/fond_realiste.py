# -*- coding: utf-8 -*-
"""
fond_realiste.py — Fond de la carte du jeu (topo) au style « satellite réaliste »

Vue satellite dessinée par-dessus la satmap du projet (prototype validé par Jordi le 11/11/2026,
à 2 m/px) :

  sol        satmap la plus fine du projet (champs compris), tons moyens légèrement éclaircis
  eau        mer, lacs et rivières à la couleur de la mer du jeu (fond_topo.colorer_eau)
  routes     courbe et largeur de chaque route exportées par le Workbench (carte_workbench.py), revêtement
             d'après la famille du générateur : asphalte gris foncé, béton (pavés compris) gris clair, terre beige ;
             terre dessinée d'abord, asphalte par-dessus
  quais      objets de port des .layer (layer_port, quais.py) vus d'avion : l'eau sous les quais rendue à la
             terre, dalles et murs de quai en béton gris clair, escaliers et cales plus clairs, digues en blocs
             gris-brun, pontons en bois ; berges bétonnées (murs de soutènement au bord de l'eau) en liseré béton
  arbres     un arbre par arbre des .layer : ombre portée au sud-est puis couronne éclairée au nord-ouest
             (conifère, feuillu, buisson = petit arbre), taille et teinte légèrement variées
  toits      rectangles des bâtiments exportés par le Workbench (carte_workbench.py, sans murs ni ponts) : maisons en
             une couleur par catégorie (TOITS : habitat en tuiles rouges, commercial, industriel, agricole, culturel,
             transport, services, militaire, communications, électrique ; catégorie du prefab, carte_workbench.classer,
             à défaut plus de 300 m² = industriel), deux pans clair / sombre, faîtage, ombre portée
             (hauteur fixe de 6 m)

Rendu par tuiles en double résolution puis réduit (une couronne de 2 à 4 px reste ronde à 2 m/px) ;
le hasard est tiré une fois pour toute la carte, les tuiles se raccordent sans couture.
"""

import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

# couleurs des toits par catégorie (carte_workbench.CATEGORIES), 4 tons tirés au hasard par bâtiment
TOITS = {
    "habitat": ((158, 66, 50), (140, 58, 45), (170, 82, 60), (128, 60, 48)),            # tuiles rouges
    "commercial": ((186, 182, 172), (170, 168, 160), (198, 192, 180), (160, 158, 152)),  # toits plats clairs
    "industriel": ((120, 120, 122), (100, 102, 105), (140, 140, 138), (88, 90, 94)),     # tôle grise
    "agricole": ((128, 112, 92), (140, 124, 100), (112, 100, 84), (150, 136, 112)),      # tôle et bois patinés
    "culturel": ((190, 168, 128), (176, 156, 120), (204, 184, 146), (166, 146, 112)),    # pierre ocre
    "transport": ((110, 122, 138), (124, 134, 148), (98, 110, 126), (136, 144, 156)),    # gris bleuté
    "services": ((92, 128, 128), (104, 140, 138), (84, 118, 120), (116, 150, 146)),      # bleu-vert
    "militaire": ((98, 108, 72), (110, 120, 80), (88, 98, 66), (120, 128, 90)),          # olive
    "communications": ((90, 86, 100), (102, 96, 112), (80, 78, 92), (112, 106, 120)),    # gris violacé
    "electrique": ((176, 160, 70), (190, 172, 80), (164, 148, 64), (200, 182, 96)),      # jaune
}
ROUTES = ((55, 56, 60), (168, 165, 158), (150, 128, 98))          # asphalte, béton, terre
ARBRES = ((38, 58, 34), (58, 82, 40), (70, 88, 46))                # conifère, feuillu, buisson
QUAIS = {"bois": (146, 116, 80), "digue": (136, 130, 118), "dalle": (182, 180, 173), "mur": (182, 180, 173),
         "escalier": (198, 196, 189)}                              # ordre de dessin : bois → escaliers
BETON_BORD = (128, 126, 120)
RAYONS = (2.6, 3.8, 1.4)                                           # rayon moyen de couronne (m)
SOLEIL = np.array([1.0, 1.0]) / np.sqrt(2)                         # ombres vers le sud-est (colonne, ligne)
HAUTEUR_BAT = 6.0                                                  # m, pour l'ombre des bâtiments
GAMMA = 0.85
SS = 2                                                             # suréchantillonnage
TUILE = 1024                                                       # px de sortie par tuile
MARGE = 16                                                         # px de sortie autour d'une tuile


def find_satmap_fine(satmap_dir):
    """Satmap propre du projet, à la résolution native du monde (même choix que fond_topo.find_satmap)."""
    from fond_topo import find_satmap
    return find_satmap(satmap_dir)


def _categories(buildings, categories):
    """Catégorie de chaque emprise : celle du prefab du bâtiment (carte_workbench.lire_carte), sinon la taille
    (plus de 300 m² = industriel, sinon habitat) ; renvoie (catégories, nombre classé par la taille)."""
    aire = np.array([0.5 * abs(np.dot(p[:, 0], np.roll(p[:, 1], 1)) - np.dot(p[:, 1], np.roll(p[:, 0], 1)))
                     for p in buildings])
    cats = list(categories) if categories is not None else [None] * len(buildings)
    out = [c if c in TOITS else ("industriel" if a > 300 else "habitat") for c, a in zip(cats, aire)]
    return out, sum(c not in TOITS for c in cats)


def generate_fond_realiste(satmap_path, heights, output_path, terrain_size_m, size=8192, trees=None,
                           buildings=None, roads=None, water=None, port=None, log=print,
                           revetements=None, categories=None) -> dict:
    """Écrit le fond « satellite réaliste » (PNG RGB, nord en haut, taille multiple de 4).

    trees : {"x", "z", "kind"} de layer_vegetation.load_vegetation ou None ; buildings : rectangles de
    carte_workbench.lire_carte ou None ; roads : routes de carte_workbench.lire_carte ou None ; revetements : leur
    revêtement (0 asphalte, 1 béton, 2 terre) ; categories : catégorie de chaque bâtiment (clé de TOITS, None = d'après
    la taille) ; water : water_layers.load_water()["bodies"] ou None ; port : layer_port.load_port ou None.
    Renvoie {"ok", "path", "size", "arbres", "categories" {catégorie: nombre}, "routes" [asphalte, béton, terre], "port",
    "sea_pct", "water_ha", "seconds"}.
    """
    from fond_topo import colorer_eau
    t0 = time.time()
    n = max(4, int(size) // 4 * 4)
    side = float(terrain_size_m)
    px = side / n                            # m par pixel de sortie
    rng = np.random.default_rng(1)

    # Sol et eau à la taille de sortie
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(satmap_path) as im:
        log(f"[TOPO] Satmap {Path(satmap_path).name} : {im.size[0]} x {im.size[1]} px")
        f = np.asarray(im.convert("RGB").resize((n, n), Image.LANCZOS), dtype=np.float32)
    f = 255.0 * (f / 255.0) ** GAMMA
    f, sea_pct, water_ha, quais = colorer_eau(f, heights, water, side, log=log, port=port)
    qp, qbox = [], np.zeros((0, 4))
    if quais is not None:
        P, G, eau = quais["P"], quais["G"], quais["eau"]
        berge = G == "berge"
        if berge.any():
            # berges bétonnées : liseré béton sur la terre au bord de l'eau, le long des murs de soutènement
            from quais import disque
            mb = np.zeros((n, n), np.uint8)
            for q in P[berge]:
                cv2.fillPoly(mb, [np.round(q * 4).astype(np.int32)], 1, shift=2)
            mb = cv2.dilate(mb, disque(6, px))
            bord = (cv2.morphologyEx(eau, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) == 1) & (eau == 0) & (mb == 1)
            bord = cv2.dilate(bord.astype(np.uint8), np.ones((2, 2), np.uint8)).astype(bool) & (eau == 0)
            f[bord] = BETON_BORD
        ordre_q = list(QUAIS)
        qp = [(P[i], G[i]) for i in sorted(np.nonzero(np.isin(G, ordre_q))[0], key=lambda i: ordre_q.index(G[i]))]
        qbox = np.array([(q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max()) for q, _ in qp]).reshape(-1, 4)
    base = np.clip(f, 0, 255).astype(np.uint8)
    del f

    # Routes : quads en pixels de sortie, revêtement, ordre terre → béton → asphalte
    roads = roads or []
    # revêtements : donnés par l'export du Workbench (famille du générateur de chaque route)
    rev = list(revetements) if revetements is not None else [0] * len(roads)
    nb_routes = [rev.count(k) for k in range(3)]
    ordre = {2: 0, 1: 1, 0: 2}
    rq = [(q / px, rev[i]) for i, (_, q) in sorted(enumerate(roads), key=lambda e: ordre[rev[e[0]]])]
    rbox = np.array([(q[..., 0].min(), q[..., 1].min(), q[..., 0].max(), q[..., 1].max()) for q, _ in rq]).reshape(-1, 4)

    # Bâtiments : polygones en pixels de sortie, catégorie, couleur tirée une fois
    buildings = [np.asarray(p, np.float64) for p in (buildings or []) if len(p) >= 3]
    cats, sans = _categories(buildings, categories) if buildings else ([], 0)
    compte = {c: cats.count(c) for c in TOITS if c in cats}
    bp = [p / px for p in buildings]
    bbox = np.array([(p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()) for p in bp]).reshape(-1, 4)
    bcoul = np.array([TOITS[c][rng.integers(4)] for c in cats], np.float32).reshape(-1, 3)
    bcoul *= rng.uniform(0.9, 1.08, (len(bp), 1))
    log(f"[TOPO] {len(rq)} routes (asphalte {nb_routes[0]}, béton {nb_routes[1]}, terre {nb_routes[2]}), "
        f"{len(bp)} bâtiments ({', '.join(f'{c} {n}' for c, n in compte.items())}, "
        f"{sans} classés par la taille)")

    # Arbres : position en pixels de sortie, rayon et teinte tirés une fois, ordre de dessin global
    if trees is not None and len(trees["x"]):
        tc = np.asarray(trees["x"], np.float64) / px
        tr = (side - np.asarray(trees["z"], np.float64)) / px
        tk = np.asarray(trees["kind"], np.int64).clip(0, 2)
        tR = np.asarray(RAYONS)[tk] * rng.uniform(0.75, 1.3, len(tk))
        tcoul = np.asarray(ARBRES, np.float32)[tk] * rng.uniform(0.8, 1.2, (len(tk), 1)).astype(np.float32)
        o = np.lexsort((-tR, tr))           # du nord au sud, petits par-dessus
        tc, tr, tk, tR, tcoul = tc[o], tr[o], tk[o], tR[o], tcoul[o]
    else:
        tc = tr = tR = np.zeros(0)
        tcoul = np.zeros((0, 3), np.float32)
    log(f"[TOPO] Fond satellite réaliste {n} px : {len(tc)} arbres, rendu par tuiles…")

    out = np.empty_like(base)
    sh = 16 * SS                             # sous-pixels (shift=4) par pixel de sortie
    tuiles = [(y, x) for y in range(0, n, TUILE) for x in range(0, n, TUILE)]
    for it, (y0, x0) in enumerate(tuiles):
        y1, x1 = min(y0 + TUILE, n), min(x0 + TUILE, n)
        ya, xa, yb, xb = y0 - MARGE, x0 - MARGE, y1 + MARGE, x1 + MARGE
        tile = base[max(ya, 0):min(yb, n), max(xa, 0):min(xb, n)]
        tile = cv2.copyMakeBorder(tile, max(-ya, 0), max(yb - n, 0), max(-xa, 0), max(xb - n, 0), cv2.BORDER_REPLICATE)
        H, W = (yb - ya) * SS, (xb - xa) * SS
        img = cv2.resize(tile, (W, H), interpolation=cv2.INTER_CUBIC).astype(np.float32)
        org = np.array([xa, ya], np.float64)
        P = lambda a: np.round((a - org) * sh).astype(np.int32)        # pixels de sortie → sous-pixels de tuile
        dans = lambda b: (b[:, 2] >= xa) & (b[:, 0] <= xb) & (b[:, 3] >= ya) & (b[:, 1] <= yb)

        # Quais : aplats (bois, digues, dalles et murs, escaliers) et contour fin plus sombre
        lq = max(1, int(round(0.4 / px * SS)))
        for i in (np.nonzero(dans(qbox))[0] if len(qp) else []):
            q, g = qp[i]
            col = np.array(QUAIS[g], np.float32)
            cv2.fillPoly(img, [P(q)], col.tolist(), cv2.LINE_AA, shift=4)
            cv2.polylines(img, [P(q)], True, (col * 0.88).tolist(), lq, cv2.LINE_AA, shift=4)

        # Routes : liseré sombre puis chaussée
        sel = np.nonzero(dans(rbox))[0] if len(rq) else []
        lw = max(1, int(round(0.6 / px * SS)))
        for passe in (0, 1):
            for i in sel:
                q, t = rq[i]
                c = (np.array(ROUTES[t], np.float32) * (0.8 if passe == 0 else 1.0)).tolist()
                poly = list(P(q))
                if passe == 0:
                    cv2.polylines(img, poly, True, c, lw, cv2.LINE_AA, shift=4)
                else:
                    cv2.fillPoly(img, poly, c, cv2.LINE_AA, shift=4)

        # Arbres : ombres portées puis couronnes
        m = (tc >= xa - 8) & (tc <= xb + 8) & (tr >= ya - 8) & (tr <= yb + 8)
        ic = np.nonzero(m)[0]
        if len(ic):
            ombre = np.zeros((H, W), np.float32)
            cc, rr, RR = (tc[ic] - xa) * SS, (tr[ic] - ya) * SS, tR[ic] / px * SS
            dc, dr = SOLEIL[0] * RR * 1.1, SOLEIL[1] * RR * 1.1
            for c, r, R in zip((cc + dc).astype(int), (rr + dr).astype(int), np.maximum(RR, 1).astype(int)):
                cv2.circle(ombre, (int(c), int(r)), int(R), 1.0, -1, cv2.LINE_AA)
            ombre = cv2.GaussianBlur(ombre, (0, 0), max(0.6 / px * SS, 0.5))
            img *= (1 - 0.55 * np.clip(ombre, 0, 1))[..., None]
            for c, r, R, col in zip(cc, rr, np.maximum(RR, 1.0), tcoul[ic]):
                c, r = int(c), int(r)
                cv2.circle(img, (c, r), int(R), (col * 0.7).tolist(), -1, cv2.LINE_AA)
                cv2.circle(img, (int(c - R * 0.2), int(r - R * 0.2)), max(1, int(R * 0.7)), col.tolist(), -1, cv2.LINE_AA)
                cv2.circle(img, (int(c - R * 0.35), int(r - R * 0.35)), max(1, int(R * 0.35)), (col * 1.3).tolist(),
                           -1, cv2.LINE_AA)

        # Toits : ombres portées, puis deux pans et faîtage
        sel = np.nonzero(dans(bbox))[0] if len(bp) else []
        if len(sel):
            ombre = np.zeros((H, W), np.float32)
            dec = SOLEIL * HAUTEUR_BAT * 0.8 / px
            for i in sel:
                cv2.fillPoly(ombre, [P(bp[i] + dec)], 1.0, cv2.LINE_AA, shift=4)
            img *= (1 - 0.5 * np.clip(cv2.GaussianBlur(ombre, (0, 0), max(0.4 / px * SS, 0.5)), 0, 1))[..., None]
            for i in sel:
                p, col = bp[i], bcoul[i]
                cv2.fillPoly(img, [P(p)], col.tolist(), cv2.LINE_AA, shift=4)
                if len(p) < 4:
                    continue
                a, b, c_, d_ = p[:4]
                if np.linalg.norm(b - a) > np.linalg.norm(c_ - b):      # faîtage selon le grand axe
                    m1, m2 = (a + d_) / 2, (b + c_) / 2
                    pan = np.array([a, b, m2, m1])
                else:
                    m1, m2 = (a + b) / 2, (d_ + c_) / 2
                    pan = np.array([a, m1, m2, d_])
                k = 0.78 if pan.mean(0) @ SOLEIL > p.mean(0) @ SOLEIL else 1.15   # pan au sud-est à l'ombre
                cv2.fillPoly(img, [P(pan)], (col * k).tolist(), cv2.LINE_AA, shift=4)
                cv2.line(img, tuple(int(v) for v in P(m1)), tuple(int(v) for v in P(m2)), (col * 0.6).tolist(), 1,
                         cv2.LINE_AA, shift=4)

        small = cv2.resize(np.clip(img, 0, 255).astype(np.uint8), (xb - xa, yb - ya), interpolation=cv2.INTER_AREA)
        out[y0:y1, x0:x1] = small[MARGE:MARGE + (y1 - y0), MARGE:MARGE + (x1 - x0)]
        if (it + 1) % 8 == 0 or it + 1 == len(tuiles):
            log(f"[TOPO] Tuiles {it + 1} / {len(tuiles)} ({round(time.time() - t0)} s)")

    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(out).save(dst)
    secs = round(time.time() - t0, 1)
    res = {"ok": True, "path": str(dst), "size": n, "arbres": int(len(tc)), "categories": compte, "routes": nb_routes, "port": len(qp), "sea_pct": sea_pct, "water_ha": water_ha,
           "seconds": secs}
    log(f"[TOPO] Fond satellite réaliste écrit : {dst.name} ({n} px, {secs} s)")
    return res
