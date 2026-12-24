# -*- coding: utf-8 -*-
"""
lignes_carte.py — Lignes vectorielles de la carte du jeu : talus et quais, calés sur l'eau du fond installé

Les lignes sont dessinées en jeu par le script MGP_MapLines du mod (traits de carte, nets à tous les zooms) ;
le fond de carte garde les aplats. Elles se calent sur l'eau du fond réellement installé (même style, même
taille : eau_fond.eau_du_fond), et sur les altitudes du jeu (.ttile, altitudes_jeu).

  TALUS    talus façon IGN (TOP 25) : trait du haut d'une bande raide et étroite, barbules vers le bas
             bande de plus de 35°, large de 2 à 15 m, dénivelé d'au moins 2 m, longue d'au moins 15 m ;
             barbules tous les 6 m jusqu'au pied ; ni talus ni barbules sur l'eau ni à moins de 6 m d'un quai
             (les pentes plus larges sont laissées aux courbes de niveau) ; coupés sous les routes, les bâtiments
             et les murs larges que le jeu dessine d'après le .topo (les lignes passent par-dessus eux)
  QUAY     faces côté eau des dalles et murs de quai (au moins 3 sondes sur 4, à 2, 4, 6 et 8 m, dans l'eau libre),
             et des murs de soutènement qui trempent dans l'eau (au moins 5 % de l'emprise) : leur grande face
             qui regarde le plus d'eau ; faces alignées fusionnées, angles joints en onglet, coupure aux escaliers
             (1 m) et aux angles de plus de 60°, morceaux de moins de 3 m retirés
  PONTOON  contour des pontons de bois
  ROCKS    symboles de rochers du jeu, un par point (roches.symboles)

  eau_style(heights, water, port, side, size, style)          → eau du fond (eau_fond.eau_du_fond)
  calculer_talus(heights, side, eau, port, log)               → lignes TALUS
  emprises_topo(topo, side)                                   → emprises des routes, bâtiments et murs larges
  degager_talus(talus, emprises, log)                         → talus coupés sous ces emprises
  calculer_quais(port, side, eau, log)                        → lignes QUAY et PONTOON
  preparer_confs(addon_dir, monde, talus, quais)              → scripts et .conf/.meta à écrire et à retirer
  ajouter_ressource(plan, addon_dir, chemin, texte, guid)     → ajoute une ressource (config de carte) au plan
  controles(addon_dir, index, configs, ecrire)                → rapport avant installation
  ecrire_confs(addon_dir, plan, sauvegarde)                   → écrit le plan (anciens fichiers sauvegardés)
  apercu(fond_png, side, lignes, fenetre, out, px_par_m)      → PNG des lignes sur le fond, sur une fenêtre

En jeu : scripts Scripts/Game/Map/MGP/ (data/mod_lignes_carte, les mêmes pour toutes les cartes), données dans
Configs/Map/Lines/<monde>/, module MGP_MapLinesModule dans la config de carte (fond_topo.map_config).

Une ligne : {"style", "pts" [[x, z], …] en mètres monde, "barbs" [[[x, z] haut, [x, z] pied], …] (talus), "len"}.
"""

import hashlib
import math
import re
import secrets
import shutil
import sys
from collections import deque
from pathlib import Path

import cv2
import numpy as np
import shapely

# talus
PENTE = 35.0          # pente minimale d'une bande de talus (degrés)
LARGEUR_MAX = 15.0    # largeur maximale de la bande (m) : au-delà, laissée aux courbes de niveau
DENIVELE_MIN = 2.0    # dénivelé minimal en travers de la bande (m)
LONGUEUR_MIN = 15     # longueur minimale d'un talus (m)
PAS_BARBULES = 6      # espacement des barbules (m)
GARDE_QUAI = 6.0      # m : pas de talus si près d'un quai, d'un mur de quai ou d'un soutènement dans l'eau
BLOC = 1024           # bloc de calcul (m)
MARGE = 40            # marge de calcul autour d'un bloc (m)
ROUTES = (0, 1, 2, 3)      # classes de route du .topo qui coupent les talus (4 et 5 : sentiers en tireté)
MUR_LARGE = 1.5            # m : murs du .topo au moins aussi larges, dessinés en aplat, qui coupent les talus
JEU = 1.0                  # m laissé libre entre un talus et la route ou le bâtiment qui le coupe
RESTE_MIN = 8.0            # m : morceaux de talus coupé plus courts retirés
BARBULE_MIN = 1.5          # m : barbules coupées plus courtes retirées
# quais
SONDES = (2.0, 4.0, 6.0, 8.0)   # m : face côté eau si au moins 3 sondes sur 4 tombent dans l'eau libre
                                 # (décalées de la taille du pixel au-delà de 2 m)
TREMPE = 0.05                    # part d'eau dans l'emprise d'un soutènement pour en faire un mur de quai
ECART_ESCALIER = 1.0             # m : coupure de la ligne près des escaliers et cales
ANGLE_COUPURE = 60.0             # degrés : coupure aux angles plus vifs (les dents ne se croisent pas)
QUAI_MIN = 3.0                   # m : morceaux plus courts retirés
SOLIDES = ("dalle", "mur", "escalier", "digue")
# fichiers du mod
DOSSIER = "Configs/Map/Lines"   # + /<monde>/
INDEX = "MGP_MapLines"
PREFIXE_TALUS = "MGP_MapLines_Talus_"
PORT = "MGP_MapLines_Port"
ROCHERS = "MGP_MapLines_Rochers"
BLOC_CONF = 2048      # un .conf de talus par carré de BLOC_CONF m
PLATEFORMES = ("XBOX_ONE", "XBOX_SERIES", "PS4", "PS5", "HEADLESS")
# scripts du jeu, copiés tels quels dans le mod (Scripts/Game/Map/MGP/)
_RACINE = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
MODELES = _RACINE / "data" / "mod_lignes_carte"


# ------------------------------------------------------------------------------------------------ eau du fond
def eau_style(heights, water, port, side: float, size: int, style: str) -> dict:
    """Eau du fond installé (style, taille en pixels) : eau_fond.eau_du_fond sur les altitudes du style."""
    from eau_fond import altitudes_fond, eau_du_fond
    return eau_du_fond(altitudes_fond(heights, size, style), heights, water, port, float(side), int(size))


class _Grille:
    """Masque (size x size, nord en haut) lu en coordonnées monde (x, z)."""

    def __init__(self, masque, side):
        self.m = np.asarray(masque).astype(bool)
        self.n = self.m.shape[0]
        self.side = float(side)
        self.px = self.side / self.n

    def ij(self, x, z):
        i = np.floor((self.side - np.asarray(z, float)) / self.px).astype(int)
        j = np.floor(np.asarray(x, float) / self.px).astype(int)
        return i, j

    def lit(self, x, z):
        i, j = self.ij(x, z)
        ok = (i >= 0) & (i < self.n) & (j >= 0) & (j < self.n)
        out = np.zeros(np.shape(i), bool)
        out[ok] = self.m[i[ok], j[ok]]
        return out


def _raster(polys, n, side):
    """Remplit des emprises monde (k, 4, 2) dans un masque n x n nord en haut."""
    M = np.zeros((n, n), np.uint8)
    px = side / n
    for q in polys:
        pts = np.stack([q[:, 0] / px, (side - q[:, 1]) / px], 1)
        cv2.fillPoly(M, [np.round(pts * 4).astype(np.int32)], 1, shift=2)
    return M.astype(bool)


def _disque(rayon_m, px):
    r = max(int(math.ceil(rayon_m / px)), 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _soutenements_dans_l_eau(polys, eau):
    """Soutènements dont au moins TREMPE de l'emprise est dans l'eau (échantillons tous les mètres)."""
    garde = []
    for q in polys:
        a, u, v = q[0], q[1] - q[0], q[3] - q[0]
        nu = max(2, int(np.hypot(*u))); nv = max(2, int(np.hypot(*v)))
        s, t = np.meshgrid(np.linspace(0.05, 0.95, nu), np.linspace(0.05, 0.95, nv))
        p = a + u * s.reshape(-1, 1) + v * t.reshape(-1, 1)
        garde.append(eau.lit(p[:, 0], p[:, 1]).mean() >= TREMPE)
    return np.array(garde, bool)


# ------------------------------------------------------------------------------------------------ géométrie
def _lisser(P, k=3):
    if len(P) < 2 * k + 1:
        return P
    c = np.cumsum(np.vstack([np.zeros((1, 2)), P]), axis=0)
    Q = P.copy()
    Q[k:len(P) - k] = (c[2 * k + 1:] - c[:len(P) - 2 * k]) / (2 * k + 1)
    return Q


def _reechantillonner(P, pas):
    seg = np.hypot(*np.diff(P, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    if s[-1] < pas:
        return P[[0, -1]]
    t = np.arange(0, s[-1] + 1e-9, pas)
    return np.stack([np.interp(t, s, P[:, 0]), np.interp(t, s, P[:, 1])], 1)


def _simplifier(P, tol):
    """Douglas-Peucker (Shapely)."""
    if len(P) < 3:
        return np.asarray(P)
    return shapely.get_coordinates(shapely.simplify(shapely.LineString(P), tol, preserve_topology=False))


def _longueur(P):
    return float(np.hypot(*np.diff(np.asarray(P), axis=0).T).sum())


# ------------------------------------------------------------------------------------------------ talus
def calculer_talus(heights, side: float, eau: dict, port=None, log=print) -> list:
    """Talus de toute la terre émergée.

    heights : altitudes du jeu (nord en haut, n x n sommets) ; side : côté du terrain (m) ;
    eau : eau_style(...) du fond installé ; port : layer_port.load_port ou None (garde autour des quais).
    """
    H4 = np.ascontiguousarray(np.asarray(heights, np.float32)[::-1])     # ligne = z croissant
    cellule = float(side) / (H4.shape[0] - 1)
    final = eau["final"].astype(bool)
    # eau élargie d'un trait (2 m) : pas de talus collé au bord de l'eau dessinée
    px = float(side) / final.shape[0]
    mouille = cv2.dilate(final.astype(np.uint8), _disque(2.0, px)).astype(bool) if px < 2.0 else final
    interdit = mouille.copy()
    if port is not None and len(port["genre"]):
        P, G = np.asarray(port["poly"], float), np.asarray(port["genre"])
        dur = list(P[np.isin(G, ["dalle", "mur"])])
        sout = P[G == "soutenement"]
        if len(sout):
            dur += list(sout[_soutenements_dans_l_eau(sout, _Grille(eau["eau"], side))])
        if dur:
            quais = _raster(np.array(dur), final.shape[0], side).astype(np.uint8)
            interdit |= cv2.dilate(quais, _disque(GARDE_QUAI, px)).astype(bool)
    mouille, interdit = _Grille(mouille, side), _Grille(interdit, side)

    terre = H4 > 0.5
    pas_bloc = max(1, int(round(BLOC / cellule)))
    blocs = []
    for z in range(0, int(side), BLOC):
        for x in range(0, int(side), BLOC):
            gz, gx = int(z / cellule), int(x / cellule)
            if terre[gz:gz + pas_bloc + 1, gx:gx + pas_bloc + 1].any():
                blocs.append((x, z))
    log(f"[TOPO] Talus : {len(blocs)} blocs de {BLOC} m à calculer…")
    tous = []
    for k, (x, z) in enumerate(blocs):
        tous += _talus_bloc(H4, cellule, x, z, BLOC, mouille, interdit)
        if (k + 1) % 32 == 0:
            log(f"[TOPO] Talus : {k + 1}/{len(blocs)} blocs, {len(tous)} talus")
    log(f"[TOPO] Talus : {len(tous)} talus, {sum(t['len'] for t in tous) / 1000:.1f} km, "
        f"{sum(len(t['barbs']) for t in tous)} barbules")
    return tous


def _talus_bloc(H4, cellule, X0, Z0, taille, mouille, interdit):
    xa, za = X0 - MARGE, Z0 - MARGE
    n = taille + 2 * MARGE
    g0x, g0z = int(xa // cellule), int(za // cellule)
    m4 = int(n / cellule) + 3
    sub = H4[max(g0z, 0):g0z + m4, max(g0x, 0):g0x + m4]
    if sub.shape != (m4, m4):
        sub = np.pad(sub, ((max(-g0z, 0), m4 - sub.shape[0] - max(-g0z, 0)),
                           (max(-g0x, 0), m4 - sub.shape[1] - max(-g0x, 0))), mode="edge")
    # altitudes bilinéaires au mètre
    xs = (np.arange(n) + xa + 0.5) / cellule - g0x
    zs = (np.arange(n) + za + 0.5) / cellule - g0z
    ix = np.clip(xs.astype(int), 0, m4 - 2); tx = xs - ix
    iz = np.clip(zs.astype(int), 0, m4 - 2); tz = zs - iz
    H = ((sub[iz][:, ix] * (1 - tx) + sub[iz][:, ix + 1] * tx) * (1 - tz)[:, None]
         + (sub[iz + 1][:, ix] * (1 - tx) + sub[iz + 1][:, ix + 1] * tx) * tz[:, None])
    if H.max() < 0.5:
        return []
    gz, gx = np.gradient(H, 1.0)
    M = (np.degrees(np.arctan(np.hypot(gx, gz))) > PENTE) & (H > 0.5)
    if not M.any():
        return []
    norme = np.maximum(np.hypot(gx, gz), 1e-6)
    ux, uz = gx / norme, gz / norme                                          # vers le haut

    # haut de bande : cellule raide dont le voisin amont n'est pas raide et le voisin aval l'est
    ii, jj = np.nonzero(M)
    ui = np.clip(np.round(ii + uz[ii, jj] * 1.5).astype(int), 0, n - 1)
    uj = np.clip(np.round(jj + ux[ii, jj] * 1.5).astype(int), 0, n - 1)
    di = np.clip(np.round(ii - uz[ii, jj]).astype(int), 0, n - 1)
    dj = np.clip(np.round(jj - ux[ii, jj]).astype(int), 0, n - 1)
    garde = (~M[ui, uj]) & M[di, dj]
    cellules = set(zip(ii[garde].tolist(), jj[garde].tolist()))

    def voisins(c):
        a, b = c
        return [(a + da, b + db) for da in (-1, 0, 1) for db in (-1, 0, 1)
                if (da or db) and (a + da, b + db) in cellules]
    bouts = deque(c for c in cellules if len(voisins(c)) <= 1)
    chaines = []
    while cellules:
        depart = None
        while bouts:
            c = bouts.popleft()
            if c in cellules:
                depart = c
                break
        if depart is None:
            depart = next(iter(cellules))
        ch = [depart]
        cellules.discard(depart)
        while True:
            nb = voisins(ch[-1])
            if not nb:
                break
            nb.sort(key=lambda c: abs(c[0] - ch[-1][0]) + abs(c[1] - ch[-1][1]))
            ch.append(nb[0])
            cellules.discard(nb[0])
        if len(ch) >= 10:
            chaines.append(ch)

    def case(p):
        return min(max(int(p[1] - za), 0), n - 1), min(max(int(p[0] - xa), 0), n - 1)

    def barbule(p):
        q = p.copy()
        for pas in range(80):
            i, j = int(q[1] - za), int(q[0] - xa)
            if not (0 <= i < n and 0 <= j < n) or (pas > 2 and not M[i, j]):
                break
            nq = q - np.array([ux[i, j], uz[i, j]]) * 0.5
            if mouille.lit(nq[0], nq[1]):                                    # dernier point sec
                break
            q = nq
        return q

    sortie = []
    for ch in chaines:
        R = _reechantillonner(_lisser(np.array([(c[1] + xa + 0.5, c[0] + za + 0.5) for c in ch], float)), 1.0)
        if len(R) < 12:
            continue
        Q = np.array([barbule(p) for p in R])
        w = np.hypot(*(Q - R).T)
        chute = np.array([H[case(p)] - H[case(q)] for p, q in zip(R, Q)])
        sec = ~interdit.lit(R[:, 0], R[:, 1])
        ok = (w >= 2) & (w <= LARGEUR_MAX) & (chute >= DENIVELE_MIN) & sec
        okc = ok.copy()
        for k in range(len(ok)):                                             # petits trous bouchés
            if not ok[k] and sec[k] and ok[max(0, k - 3):k].any() and ok[k + 1:k + 4].any():
                okc[k] = True
        pied_sec = ~mouille.lit(Q[:, 0], Q[:, 1])
        k = 0
        while k < len(okc):
            if not okc[k]:
                k += 1
                continue
            e = k
            while e < len(okc) and okc[e]:
                e += 1
            if e - k >= LONGUEUR_MIN:
                run, runQ = R[k:e], Q[k:e]
                dedans = (run[:, 0] >= X0) & (run[:, 0] < X0 + taille) & (run[:, 1] >= Z0) & (run[:, 1] < Z0 + taille)
                if dedans.mean() >= 0.5:
                    barbs = [[run[t].round(2).tolist(), runQ[t].round(2).tolist()]
                             for t in range(PAS_BARBULES // 2, len(run), PAS_BARBULES) if w[k + t] >= 2 and pied_sec[k + t]]
                    sortie.append({"style": "TALUS", "pts": _simplifier(run, 0.4).round(2).tolist(),
                                   "len": float(e - k), "barbs": barbs})
            k = e

    # doublons : un talus dont plus de la moitié longe (à moins de 2,5 m) un talus plus long est retiré
    # (les deux bords parallèles d'une même bande)
    sortie.sort(key=lambda t: -t["len"])
    gardes, zone = [], None
    for t in sortie:
        ligne = shapely.LineString(t["pts"])
        if zone is not None and ligne.intersection(zone).length > 0.5 * ligne.length:
            continue
        gardes.append(t)
        tampon = ligne.buffer(2.5)
        zone = tampon if zone is None else zone.union(tampon)
    return gardes


# ------------------------------------------------------------------------------------------------ quais
def calculer_quais(port, side: float, eau: dict, log=print) -> list:
    """Lignes QUAY (faces côté eau) et PONTOON (contours) des objets de port, sur l'eau du fond installé.

    port : layer_port.load_port ; eau : eau_style(...) ; side : côté du terrain (m).
    """
    if port is None or not len(port["genre"]):
        return []
    P, G = np.asarray(port["poly"], float), np.asarray(port["genre"])
    final = eau["final"].astype(bool)
    n = final.shape[0]
    W = _Grille(final, side)
    libre = _Grille(final & ~_raster(P[np.isin(G, SOLIDES)], n, side), side)

    # soutènements qui trempent dans l'eau (avant son retrait sous les quais) : leur grande face qui regarde le
    # plus d'eau dessinée
    sout = P[G == "soutenement"]
    faces = []
    if len(sout):
        for q in sout[_soutenements_dans_l_eau(sout, _Grille(eau["eau"], side))]:
            a, b = _face_eau(q, W)
            if _regarde_l_eau(a, b, W):                     # sinon mur caché derrière une dalle de quai
                faces.append((a, b))
    segs = _fusionner_alignes(_faces_cote_eau(P[np.isin(G, ["dalle", "mur"])], libre) + faces)
    escaliers = P[G == "escalier"]
    marches = shapely.union_all([shapely.Polygon(q) for q in escaliers]).buffer(ECART_ESCALIER) if len(escaliers) else None

    lignes = []
    for c in _chainer_onglet(segs):
        for morceau in _couper(c, marches):
            if _longueur(morceau) >= QUAI_MIN:
                lignes.append({"style": "QUAY", "pts": morceau.round(2).tolist(), "len": _longueur(morceau)})
    nq = len(lignes)
    for q in P[G == "bois"]:
        pts = np.vstack([q, q[:1]])
        lignes.append({"style": "PONTOON", "pts": pts.round(2).tolist(), "len": _longueur(pts)})
    log(f"[TOPO] Quais : {nq} lignes, {sum(t['len'] for t in lignes[:nq]) / 1000:.2f} km "
        f"({len(faces)} soutènements dans l'eau) ; {len(lignes) - nq} pontons")
    return lignes


def _faces_cote_eau(polys, libre):
    """Bords des emprises dont l'extérieur est de l'eau libre (>= 3 sondes sur 4), eau à gauche du sens."""
    out = []
    S = np.array(SONDES) + max(0.0, libre.px - 2.0)        # fonds grossiers : sondes hors du pixel du quai
    for q in polys:
        for a, b in [(q[i], q[(i + 1) % 4]) for i in range(4)]:
            L = float(np.hypot(*(b - a)))
            if L < 0.5:
                continue
            t = (b - a) / L
            gauche = np.array([-t[1], t[0]])
            d = np.arange(0.5, L, 1.0) if L > 1 else np.array([L / 2])
            base = a + t * d[:, None]
            for sg in (1, -1):
                p = base[:, None, :] + (sg * gauche) * S[None, :, None]
                ok = list(libre.lit(p[..., 0], p[..., 1]).sum(1) >= 3) + [False]
                d0 = None
                for k, v in enumerate(ok):
                    if v and d0 is None:
                        d0 = k
                    elif not v and d0 is not None:
                        p0 = a + t * max(d[d0] - 0.5, 0.0)
                        p1 = a + t * min(d[k - 1] + 0.5, L)
                        out.append((p0, p1) if sg == 1 else (p1, p0))
                        d0 = None
    return out


def _regarde_l_eau(a, b, W):
    """Vrai si au moins la moitié des sondes (SONDES, à gauche de a → b) tombent dans l'eau dessinée."""
    t = (b - a) / (np.hypot(*(b - a)) or 1)
    dehors = np.array([-t[1], t[0]])
    p = np.array([a + (b - a) * f + dehors * s for f in (0.2, 0.5, 0.8) for s in SONDES])
    return W.lit(p[:, 0], p[:, 1]).mean() >= 0.5


def _face_eau(q, W):
    """La grande face d'une emprise qui regarde le plus d'eau (sondes de 2 à 16 m), eau à gauche du sens."""
    bords = [(q[i], q[(i + 1) % 4]) for i in range(4)]
    longueurs = [np.hypot(*(b - a)) for a, b in bords]
    centre = q.mean(0)
    meilleur = None
    for k in sorted(range(4), key=lambda k: -longueurs[k])[:2]:
        a, b = bords[k]
        t = (b - a) / (longueurs[k] or 1)
        dehors = np.array([-t[1], t[0]])
        if dehors @ ((a + b) / 2 - centre) < 0:
            dehors = -dehors
        p = np.array([a + (b - a) * f + dehors * s for f in (0.2, 0.5, 0.8) for s in (2, 4, 6, 8, 12, 16)])
        touches = int(W.lit(p[:, 0], p[:, 1]).sum())
        if meilleur is None or touches > meilleur[0]:
            gauche = np.array([-t[1], t[0]])
            meilleur = (touches, (a, b) if gauche @ dehors > 0 else (b, a))
    return meilleur[1]


def _fusionner_alignes(segs, tol_angle=2.0, tol_decalage=0.4, trou=0.6):
    """Fusionne les segments orientés portés par une même droite (direction à tol_angle degrés près, décalage à
    tol_decalage m près) qui se chevauchent ou sont à moins de trou m : dalles voisines = un seul bord."""
    groupes = {}
    for p0, p1 in segs:
        t = p1 - p0
        L = float(np.hypot(*t))
        if L < 0.2:
            continue
        t = t / L
        nv = np.array([-t[1], t[0]])
        ang = math.degrees(math.atan2(t[1], t[0]))
        dec = float(nv @ p0)
        cle = None
        for da in (0, -1, 1):
            for dd in (0, -1, 1):
                k = (round(ang / tol_angle) + da, round(dec / tol_decalage) + dd)
                if (k in groupes and abs((groupes[k]["ang"] - ang + 180) % 360 - 180) <= tol_angle
                        and abs(groupes[k]["dec"] - dec) <= tol_decalage):
                    cle = k
                    break
            if cle:
                break
        if cle is None:
            cle = (round(ang / tol_angle), round(dec / tol_decalage))
            while cle in groupes:
                cle = (cle[0], cle[1] + 1000)
            groupes[cle] = {"ang": ang, "dec": dec, "t": t, "n": nv, "iv": []}
        g = groupes[cle]
        g["iv"].append((float(g["t"] @ p0), float(g["t"] @ p1)))
    out = []
    for g in groupes.values():
        iv = sorted(g["iv"])
        cur = list(iv[0])
        for a, b in iv[1:]:
            if a <= cur[1] + trou:
                cur[1] = max(cur[1], b)
            else:
                out.append((cur[0], cur[1], g))
                cur = [a, b]
        out.append((cur[0], cur[1], g))
    return [(g["t"] * a + g["n"] * g["dec"], g["t"] * b + g["n"] * g["dec"]) for a, b, g in out if b - a >= 0.5]


def _chainer_onglet(segs, tol=2.0, onglet=3.0):
    """Enchaîne les segments orientés (fin de l'un à moins de tol m du début du suivant) ; entre deux segments non
    parallèles, la jointure est l'intersection de leurs droites si elle est à moins de onglet m des deux bouts."""
    segs = [(np.asarray(a, float), np.asarray(b, float)) for a, b in segs]
    if not segs:
        return []
    S = np.array([a for a, _ in segs])
    E = np.array([b for _, b in segs])
    pris = np.zeros(len(segs), bool)
    out = []
    for i in range(len(segs)):
        if pris[i]:
            continue
        pris[i] = True
        suite = [i]
        while True:
            d = np.hypot(*(S - E[suite[-1]]).T); d[pris] = 1e9; k = int(d.argmin())
            if d[k] > tol:
                break
            pris[k] = True
            suite.append(k)
        while True:
            d = np.hypot(*(E - S[suite[0]]).T); d[pris] = 1e9; k = int(d.argmin())
            if d[k] > tol:
                break
            pris[k] = True
            suite.insert(0, k)
        pts = [S[suite[0]]]
        for u, v in zip(suite[:-1], suite[1:]):
            a0, a1, b0, b1 = S[u], E[u], S[v], E[v]
            ta = (a1 - a0) / (np.hypot(*(a1 - a0)) or 1)
            tb = (b1 - b0) / (np.hypot(*(b1 - b0)) or 1)
            croix = ta[0] * tb[1] - ta[1] * tb[0]
            if abs(croix) > math.sin(math.radians(10)):
                s = ((b0 - a0)[0] * tb[1] - (b0 - a0)[1] * tb[0]) / croix
                X = a0 + ta * s
                if np.hypot(*(X - a1)) <= onglet and np.hypot(*(X - b0)) <= onglet:
                    pts.append(X)
                    continue
                pts += [a1, b0]
            else:
                pts.append((a1 + b0) / 2)
        pts.append(E[suite[-1]])
        Pf = [pts[0]]
        for q in pts[1:]:
            if np.hypot(*(q - Pf[-1])) > 0.05:
                Pf.append(q)
        out.append(np.array(Pf))
    return out


def emprises_topo(topo, side: float) -> np.ndarray:
    """Emprises (polygones Shapely, coordonnées monde) dessinées par le jeu d'après le .topo et qui cachent le
    relief : routes (ROUTES), bâtiments et murs d'au moins MUR_LARGE."""
    from fond_militaire import BT_BATIMENTS, read_topo_buildings
    from fond_realiste import read_topo_roads
    routes = [q for classe, q in read_topo_roads(topo) if classe in ROUTES and len(q)]
    polys = list(shapely.polygons(np.concatenate(routes))) if routes else []
    polys += [shapely.Polygon(q) for q in read_topo_buildings(topo) if len(q) > 2]
    murs = [shapely.Polygon(q) for q in read_topo_buildings(topo, tuple(c for c in range(5) if c not in BT_BATIMENTS))
            if len(q) > 2]
    for m in murs:
        c = shapely.get_coordinates(shapely.minimum_rotated_rectangle(m))
        if len(c) >= 4 and min(np.hypot(*(c[1] - c[0])), np.hypot(*(c[2] - c[1]))) >= MUR_LARGE:
            polys.append(m)
    # z du fichier : compté depuis le nord
    polys = shapely.transform(np.array(polys, object), lambda p: np.column_stack([p[:, 0], side - p[:, 1]]))
    return np.where(shapely.is_valid(polys), polys, shapely.convex_hull(polys))


def degager_talus(talus: list, emprises, log=print) -> list:
    """Coupe les talus et leurs barbules sous les emprises (emprises_topo), à JEU m près."""
    if not talus or not len(emprises):
        return talus
    arbre = shapely.STRtree(emprises)
    lignes = [shapely.LineString(t["pts"]) for t in talus]
    traits = [shapely.MultiLineString([t["pts"], *t["barbs"]]) for t in talus]
    pres = {}
    for i, j in zip(*arbre.query(traits, predicate="dwithin", distance=JEU)):
        pres.setdefault(int(i), []).append(int(j))
    sortie, coupes = [], 0
    for i, t in enumerate(talus):
        if i not in pres:
            sortie.append(t)
            continue
        coupes += 1
        cache = shapely.union_all(emprises[pres[i]]).buffer(JEU)
        reste = lignes[i].difference(cache)
        morceaux = [g for g in getattr(reste, "geoms", [reste]) if g.length > 0]
        entier = len(morceaux) == 1 and morceaux[0].length > lignes[i].length - 0.01
        barbs = [[] for _ in morceaux]
        for haut, pied in t["barbs"] if morceaux else []:
            p = shapely.Point(haut)
            if cache.intersects(p):
                continue
            b = shapely.LineString([haut, pied]).difference(cache)
            b = next((g for g in getattr(b, "geoms", [b]) if g.distance(p) < 0.01), None)      # morceau relié au trait
            if b is not None and b.length >= BARBULE_MIN:
                k = int(np.argmin([g.distance(p) for g in morceaux]))
                barbs[k].append([list(haut), shapely.get_coordinates(b)[-1].round(2).tolist()])
        for g, bs in zip(morceaux, barbs):
            if entier or g.length >= RESTE_MIN:
                sortie.append({**t, "pts": shapely.get_coordinates(g).round(2).tolist(), "barbs": bs,
                               "len": t["len"] if entier else float(g.length)})
    log(f"[TOPO] Talus coupés sous les routes, bâtiments et murs larges : {coupes} touchés, {len(talus)} → "
        f"{len(sortie)} lignes, {sum(t['len'] for t in talus) / 1000:.1f} → {sum(t['len'] for t in sortie) / 1000:.1f} km")
    return sortie


def _couper(P, marches):
    """Simplifie une ligne, la coupe autour des escaliers (Shapely) et aux angles vifs."""
    P = _simplifier(np.asarray(P), 0.3)
    if len(P) < 2:
        return []
    morceaux = [P]
    if marches is not None:
        reste = shapely.LineString(P).difference(marches)
        morceaux = [shapely.get_coordinates(g) for g in getattr(reste, "geoms", [reste]) if not g.is_empty]
    out = []
    cos_max = math.cos(math.radians(ANGLE_COUPURE))
    for R in morceaux:
        if len(R) < 2:
            continue
        debut = 0
        for k in range(1, len(R) - 1):
            u, v = R[k] - R[k - 1], R[k + 1] - R[k]
            if (u @ v) / ((np.hypot(*u) * np.hypot(*v)) or 1) < cos_max:
                out.append(R[debut:k + 1])
                debut = k
        out.append(R[debut:])
    return [o for o in out if len(o) >= 2]


# ------------------------------------------------------------------------------------------------ fichiers du mod
def _guid_meta(texte):
    m = re.search(r'Name "\{([0-9A-F]{16})\}', texte)
    return m.group(1) if m else None


def _meta(chemin, guid):
    return (f'MetaFileClass {{\n Name "{{{guid}}}{chemin}"\n Configurations {{\n  CONFResourceClass PC {{\n  }}\n'
            + "".join(f"  CONFResourceClass {p} : PC {{\n  }}\n" for p in PLATEFORMES) + " }\n}\n")


def _flottants(vals):
    return "\n".join("    " + " ".join(f"{v:.2f}" for v in vals[k:k + 8]) for k in range(0, len(vals), 8))


def _jeu(lignes, guid_jeu):
    """Texte d'un MGP_MapLineSet ; identifiants des lignes tirés du GUID du fichier (sorties reproductibles)."""
    L = ["MGP_MapLineSet {", " m_aLines {"]
    for k, ln in enumerate(lignes):
        gid = hashlib.sha1(f"{guid_jeu}/{k}".encode()).hexdigest()[:16].upper()
        L += [f'  MGP_MapLine "{{{gid}}}" {{', f"   m_eStyle {ln['style']}",
              *([f"   m_iMaxLayer {ln['max']}"] if "max" in ln else []), "   m_aPoints {",
              _flottants([c for p in ln["pts"] for c in p]), "   }"]
        if ln.get("barbs"):
            L += ["   m_aBarbs {", _flottants([c for a, b in ln["barbs"] for c in (*a, *b)]), "   }"]
        L.append("  }")
    return "\n".join(L + [" }", "}", ""])


def fichiers_script() -> dict:
    """Scripts du jeu (modèles de data/mod_lignes_carte, identiques dans tous les mods) : {chemin relatif: texte}."""
    out = {}
    for f in sorted(MODELES.rglob("*.c")):
        out[f.relative_to(MODELES).as_posix()] = f.read_bytes().decode("utf-8")   # fins de ligne gardées
    return out


def preparer_confs(addon_dir, monde: str, talus=None, quais=None, rochers=None) -> dict:
    """Fichiers à écrire dans le mod (rien n'est écrit) : scripts du jeu, et dans Configs/Map/Lines/<monde>/ un jeu
    de talus par carré de BLOC_CONF m, un jeu de port, un jeu de rochers et l'index ; GUID des .meta existants gardés ; fichiers déjà
    identiques laissés de côté. monde : nom du dossier du monde (les cartes chargées ensemble ne se masquent pas).
    talus / quais / rochers None = non installés (jeux retirés).

    Renvoie {"ecrire": {chemin relatif: texte}, "retirer": [chemins relatifs], "jeux": [ResourceName],
    "index" (ResourceName pour MGP_MapLinesModule), "inchanges" (nombre de fichiers déjà à jour)}.
    """
    if not monde or any(c in monde for c in '/\\:"'):
        raise ValueError(f"Nom de monde invalide : {monde!r}")
    racine = Path(addon_dir)
    dossier = f"{DOSSIER}/{monde}"
    ecrire, jeux = dict(fichiers_script()), []

    def guid_de(chemin):
        mp = racine / (chemin + ".meta")
        g = _guid_meta(mp.read_text(encoding="utf-8")) if mp.is_file() else None
        if g is None:
            g = secrets.token_hex(8).upper()
            ecrire[chemin + ".meta"] = _meta(chemin, g)
        return g

    groupes = {}
    for t in talus or []:
        p = t["pts"][len(t["pts"]) // 2]
        groupes.setdefault((int(p[0] // BLOC_CONF), int(p[1] // BLOC_CONF)), []).append(t)
    for bx, bz in sorted(groupes):
        chemin = f"{dossier}/{PREFIXE_TALUS}{bx}_{bz}.conf"
        g = guid_de(chemin)
        ecrire[chemin] = _jeu(groupes[(bx, bz)], g)
        jeux.append(f"{{{g}}}{chemin}")
    for nom, lignes in ((PORT, quais), (ROCHERS, rochers)):
        if lignes:
            chemin = f"{dossier}/{nom}.conf"
            g = guid_de(chemin)
            ecrire[chemin] = _jeu(lignes, g)
            jeux.append(f"{{{g}}}{chemin}")
    index = f"{dossier}/{INDEX}.conf"
    gi = guid_de(index)
    ecrire[index] = "MGP_MapLinesIndex {\n m_aSets {\n" + "".join(f'  "{s}"\n' for s in jeux) + " }\n}\n"

    retirer = []
    d = racine / dossier
    if d.is_dir():
        for f in sorted(d.glob("MGP_MapLines_*.conf")):
            rel = f"{dossier}/{f.name}"
            if rel not in ecrire:
                retirer.append(rel)
                if (racine / (rel + ".meta")).is_file():
                    retirer.append(rel + ".meta")
    inchanges = 0
    for rel in list(ecrire):
        f = racine / rel
        if f.is_file() and f.read_bytes() == ecrire[rel].encode("utf-8"):
            del ecrire[rel]
            inchanges += 1
    return {"ecrire": ecrire, "retirer": retirer, "jeux": jeux, "index": f"{{{gi}}}{index}", "inchanges": inchanges}


_REF_CONFIG = re.compile(rb'(m_s\w*MapConfigPath)\s+"(?:\{([0-9A-F]{16})\})?([^"]+)"')


def references_configs(addon_dir) -> list:
    """Configs de carte choisies par les modes de jeu (SCR_MapConfigComponent) dans les .layer et .ent du mod :
    [{"fichier", "attribut", "guid", "chemin"}]."""
    racine = Path(addon_dir)
    out = []
    for f in sorted(list(racine.rglob("*.layer")) + list(racine.rglob("*.ent"))):
        if ".git" in f.parts:
            continue
        try:
            data = f.read_bytes()
        except OSError:
            continue
        if b"MapConfigPath" not in data:
            continue
        for m in _REF_CONFIG.finditer(data):
            out.append({"fichier": f.relative_to(racine).as_posix(), "attribut": m.group(1).decode(),
                        "guid": (m.group(2) or b"").decode(), "chemin": m.group(3).decode("utf-8", "replace")})
    return out


def ajouter_ressource(plan: dict, addon_dir, chemin: str, texte: str, guid_connu: str = "") -> str:
    """Ajoute au plan une ressource et son .meta : GUID du .meta existant, sinon guid_connu (référence déjà présente
    dans le mod), sinon nouveau. Fichiers déjà identiques laissés de côté. Renvoie le ResourceName."""
    racine = Path(addon_dir)
    mp = racine / (chemin + ".meta")
    g = _guid_meta(mp.read_text(encoding="utf-8")) if mp.is_file() else None
    nouveaux = {chemin: texte}
    if g is None:
        g = guid_connu or secrets.token_hex(8).upper()
        nouveaux[chemin + ".meta"] = _meta(chemin, g)
    for rel, t in nouveaux.items():
        f = racine / rel
        if f.is_file() and f.read_bytes() == t.encode("utf-8"):
            plan["inchanges"] += 1
        else:
            plan["ecrire"][rel] = t
    return f"{{{g}}}{chemin}"


def controles(addon_dir, index: str, configs: dict, ecrire: dict) -> list:
    """Contrôles avant installation : [{"niveau": "ok" | "info" | "attention", "texte"}].

    index : ResourceName de l'index des lignes ; configs : {attribut du mode de jeu (m_sGadgetMapConfigPath…):
    ResourceName de la config de carte de MGP pour ce mode} ; ecrire : fichiers du plan (configs telles qu'elles seront).
    """
    racine = Path(addon_dir)
    out = []
    # autres scripts du mod qui dessinent des éléments de carte (ancienne version des lignes, par exemple)
    nos = set(fichiers_script())
    autres = [f.relative_to(racine).as_posix() for f in sorted((racine / "Scripts").rglob("*.c"))
              if f.relative_to(racine).as_posix() not in nos
              and b"CreateCustomMapItem" in f.read_bytes()] if (racine / "Scripts").is_dir() else []
    for a in autres:
        out.append({"niveau": "attention", "texte": f"{a} dessine aussi des éléments sur la carte : si c'est une "
                    f"ancienne version des lignes, retirez-la (sinon les lignes seraient dessinées deux fois)"})
    nos_cfg = {rn.split("}", 1)[-1]: (attr, rn[1:17]) for attr, rn in configs.items()}
    index_rel = index.split("}", 1)[-1]
    refs = references_configs(racine)
    vus = set()
    for r in refs:
        rel, attr = r["chemin"], r["attribut"]
        vus.add(attr)
        attendu = configs.get(attr, "").split("}", 1)[-1]
        if rel in nos_cfg:
            if r["guid"] and r["guid"] != nos_cfg[rel][1]:
                out.append({"niveau": "attention", "texte": f"{r['fichier']} : {attr} vise {rel} avec le GUID "
                            f"{r['guid']}, différent de son .meta ({nos_cfg[rel][1]}) : référence à refaire dans Workbench"})
            elif attendu and rel != attendu:
                out.append({"niveau": "attention", "texte": f"{r['fichier']} : {attr} = {rel}, config d'un autre mode "
                            f"de carte : choisir {attendu}"})
            else:
                out.append({"niveau": "ok", "texte": f"{r['fichier']} : {attr} = {rel} (courbes et lignes)"})
            continue
        f = racine / rel
        txt = ecrire.get(rel) or (f.read_text(encoding="utf-8", errors="replace") if f.is_file() else None)
        conseil = f" (choisir {attendu})" if attendu else ""
        if txt is None:
            out.append({"niveau": "attention", "texte": f"{r['fichier']} : {attr} = {rel}, absente du mod (config du "
                        f"jeu de base ou d'un autre mod, ou fichier supprimé) : ni nos courbes ni les lignes{conseil}"})
        elif "MGP_MapLinesModule" in txt or any(c in txt for c in nos_cfg):
            ok = index_rel in txt or any(c in txt for c in nos_cfg)
            out.append({"niveau": "ok" if ok else "attention", "texte": f"{r['fichier']} : {attr} = {rel}, "
                        + ("avec les lignes" if ok else "module des lignes avec un autre index")})
        else:
            out.append({"niveau": "info", "texte": f"{r['fichier']} : {attr} = {rel}, config du mod sans les lignes"
                        f"{conseil}"})
    if not refs:
        out.append({"niveau": "attention", "texte": "Aucun mode de jeu ne choisit de config de carte : dans Workbench, "
                    "sur l'entité du mode de jeu, ajouter SCR_MapConfigComponent et y choisir "
                    + ", ".join(f"{a} = {rn.split('}', 1)[-1]}" for a, rn in configs.items())
                    + ", puis enregistrer le monde"})
    return out


def ecrire_confs(addon_dir, plan: dict, sauvegarde) -> dict:
    """Écrit le plan de preparer_confs ; les fichiers remplacés ou retirés sont d'abord copiés dans sauvegarde."""
    racine, sauvegarde = Path(addon_dir), Path(sauvegarde)
    copies = 0
    for rel in list(plan["ecrire"]) + list(plan["retirer"]):
        f = racine / rel
        if f.is_file():
            dst = sauvegarde / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
            copies += 1
    for rel, texte in plan["ecrire"].items():
        f = racine / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(texte)
    for rel in plan["retirer"]:
        (racine / rel).unlink(missing_ok=True)
    return {"ok": True, "ecrits": len(plan["ecrire"]), "retires": len(plan["retirer"]), "sauvegardes": copies}


# ------------------------------------------------------------------------------------------------ aperçu
COULEURS = {"TALUS": (36, 84, 148), "QUAY": (31, 31, 31), "PONTOON": (40, 80, 120)}     # BGR


def apercu(fond_png, side: float, lignes: list, fenetre, out, px_par_m: float = 2.0) -> Path:
    """Lignes dessinées sur une fenêtre (x0, z0, x1, z1 en m) du fond : contrôle avant installation."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    x0, z0, x1, z1 = fenetre
    with Image.open(fond_png) as im:
        n = im.size[0]
        k = n / float(side)
        boite = (int(x0 * k), int((side - z1) * k), int(math.ceil(x1 * k)), int(math.ceil((side - z0) * k)))
        img = im.convert("RGB").crop(boite)
        larg, haut = int((x1 - x0) * px_par_m), int((z1 - z0) * px_par_m)
        img = np.ascontiguousarray(np.asarray(img.resize((larg, haut), Image.BICUBIC))[..., ::-1])

    def pix(p):
        return (np.stack([(np.asarray(p)[:, 0] - x0) * px_par_m, (z1 - np.asarray(p)[:, 1]) * px_par_m], 1) * 16
                ).round().astype(np.int32)
    ep = max(1, int(round(px_par_m)))
    for ln in lignes:
        P = np.asarray(ln["pts"], float)
        if P[:, 0].max() < x0 or P[:, 0].min() > x1 or P[:, 1].max() < z0 or P[:, 1].min() > z1:
            continue
        c = COULEURS[ln["style"]]
        cv2.polylines(img, [pix(P)], False, c, ep + 1, cv2.LINE_AA, shift=4)
        for a, b in ln.get("barbs", []):
            cv2.polylines(img, [pix([a, b])], False, c, ep, cv2.LINE_AA, shift=4)
        if ln["style"] == "QUAY":                                            # dents vers l'eau (gauche), 8 m, 3 m
            for (a, b) in zip(P[:-1], P[1:]):
                L = float(np.hypot(*(b - a)))
                t = (b - a) / (L or 1)
                g = np.array([-t[1], t[0]])
                for s in np.arange(4.0, L, 8.0):
                    q = a + t * s
                    cv2.polylines(img, [pix([q, q + g * 3.0])], False, c, ep, cv2.LINE_AA, shift=4)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)
    return out
