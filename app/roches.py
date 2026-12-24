# -*- coding: utf-8 -*-
"""
roches.py — Grandes zones rocheuses du fond militaire et symboles de rochers de la carte du jeu

Le terrain n'en montre rien (rochers posés sur un sol doux) : on part des objets des .layer. Seules les grosses
pièces du jeu de base comptent (falaises, gros rochers, blocs, grands amas) ; cailloux, galets et rochers isolés
sont ignorés : la carte marque les grandes zones, pas chaque rocher. Réglages validés en jeu le 24/12/2026.

  1. emprise au sol des grosses pièces hors de l'eau, sur une grille d'environ 2 m ;
  2. densité (gaussienne de DENSITE_M) au-delà de SEUIL, petits trous bouchés, contour lissé ;
  3. zones d'au moins ZONE_MIN_HA, sans les bandes étroites (falaises posées le long des routes, berges, quais) ;
  4. symboles sur de vrais gros rochers, espacés de ESPACEMENTS[niveau] mètres selon le niveau de zoom.

  charger_roches(world_dir, cache, log)      → (n, 3) : x, z, rayon au sol (m), coordonnées monde
  zones_roches(roches, eau, side, log)       → masque booléen (grille de 2 m, nord en haut)
  teinter(img, zones, eau, side)             → teinte des zones sur l'image du fond (sur place)
  symboles(roches, zones, eau, side)         → lignes ROCKS de lignes_carte.preparer_confs
"""

import math
import re
from pathlib import Path

import cv2
import numpy as np

from layer_vegetation import _signature

VERSION_CACHE = 1
RAYON_FALAISE, RAYON_ROCHER = 8.0, 3.5     # rayon au sol de la partie visible, à l'échelle 1 (m)
RAYON_MIN = 1.5
MAILLE = 2.0                               # maille visée de la grille de calcul (m)
DENSITE_M, SEUIL = 25.0, 0.3
ZONE_MIN_HA, TROU_MAX_HA = 1.0, 1.0
CONTOUR_M = 10.0                           # lissage du contour
BANDE_LARGEUR, BANDE_ALLONGEMENT = 60.0, 6.0   # bande étroite : moins de 60 m de large et 6 fois plus longue
TEINTE, FORCE = (186, 160, 146), 0.42
ESPACEMENTS = {2: 200.0, 1: 130.0, 0: 65.0}    # dernier niveau de zoom où le symbole est montré : espacement (m)
RIVE_M = 12.0                              # pas de symbole à moins de RIVE_M de l'eau
CARRE = 512                                # un groupe de symboles par carré (cellules de MGP_MapLines.c)

_PREFAB = re.compile(r'"\{[0-9A-Fa-f]{16}\}([^"]+\.et)"')
_GROS = re.compile(r"cliff|graniterock_0|cluster_large|boulder", re.I)
_PAS_ROCHER = re.compile(r"wall|stair|pav|curb|kerb|bench|monument|column", re.I)


def rayon_prefab(prefab: str) -> float:
    """Rayon au sol (m, à l'échelle 1) d'une grosse pièce rocheuse, 0 pour tout autre prefab."""
    nom = prefab.replace("\\", "/").rsplit("/", 1)[-1]
    if not _GROS.search(nom) or _PAS_ROCHER.search(nom):
        return 0.0
    return RAYON_FALAISE if "cliff" in nom.lower() else RAYON_ROCHER


class _Entite:
    __slots__ = ("rayon", "x", "z", "lacet", "echelle", "parent")

    def __init__(self, rayon, parent):
        self.rayon, self.parent = rayon, parent
        self.x = self.z = self.lacet = 0.0
        self.echelle = 1.0

    def monde(self):
        """(x, z, échelle) dans le monde : repères des entités parentes (position, lacet, échelle)."""
        x, z, s, p = self.x, self.z, self.echelle, self.parent
        while p is not None:
            a = math.radians(p.lacet)
            c, q = math.cos(a), math.sin(a)
            x, z = x * p.echelle, z * p.echelle
            x, z = p.x + x * c + z * q, p.z - x * q + z * c
            s *= p.echelle
            p = p.parent
        return x, z, s


def parse_layer(path) -> list:
    """[(x, z, rayon)] des grosses pièces rocheuses d'un .layer, groupes $grp et entités enfants compris."""
    out = []
    # pile de (genre, donnée, entité parente) : E entité, G groupe $grp, C conteneur d'entités, O autre bloc
    pile = [("C", None, None)]
    with open(path, encoding="utf-8", errors="replace") as fh:
        for ligne in fh:
            st = ligne.strip()
            if not st:
                continue
            genre, donnee, parent = pile[-1]
            if st == "}":
                if len(pile) > 1:
                    pile.pop()
                if genre == "E" and donnee.rayon:
                    x, z, s = donnee.monde()
                    if donnee.rayon * s >= RAYON_MIN:
                        out.append((x, z, donnee.rayon * s))
            elif st[-1] == "{":
                if genre in "CG":
                    m = _PREFAB.search(st) if '"{' in st else None
                    rayon = rayon_prefab(m.group(1)) if m else (donnee if genre == "G" else 0.0)
                    if genre == "C" and st.startswith("$grp"):
                        pile.append(("G", rayon, parent))
                    else:
                        pile.append(("E", _Entite(rayon, parent), parent))
                elif genre == "E" and st == "{":
                    pile.append(("C", None, donnee))
                else:
                    pile.append(("O", None, None))
            elif genre == "E" and st[0] in "cas":
                mots = st.split()
                try:
                    if mots[0] == "coords":
                        donnee.x, donnee.z = float(mots[1]), float(mots[3])
                    elif mots[0] == "angles":
                        donnee.lacet = float(mots[2])
                    elif mots[0] == "angleY":
                        donnee.lacet = float(mots[1])
                    elif mots[0] == "scale":
                        donnee.echelle = float(mots[1])
                except (ValueError, IndexError):
                    pass
    return out


def charger_roches(world_dir, cache_path=None, log=print):
    """Grosses pièces rocheuses de tous les .layer de world_dir : (n, 3) x, z, rayon (m) ; cache .npz facultatif,
    réutilisé tant qu'aucun .layer n'a changé."""
    world_dir = Path(world_dir)
    files = sorted(world_dir.rglob("*.layer")) if world_dir.is_dir() else []
    sig = f"{VERSION_CACHE}|{_signature(files)}"
    if cache_path is not None and Path(cache_path).is_file():
        try:
            with np.load(cache_path) as d:
                if str(d["signature"]) == sig:
                    log(f"[TOPO] {len(d['roches'])} gros rochers lus dans {len(files)} .layer (cache)")
                    return d["roches"]
        except Exception:
            pass
    pts = []
    for f in files:
        try:
            if _GROS.search(f.read_text(encoding="utf-8", errors="replace")):
                pts += parse_layer(f)
        except Exception as e:
            log(f"[TOPO] .layer illisible, ignoré : {f.name} ({type(e).__name__}: {e})")
    roches = np.array(pts, np.float64).reshape(-1, 3)
    if cache_path is not None:
        cache_path = Path(cache_path)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_name(cache_path.stem + ".tmp.npz")
        np.savez_compressed(tmp, signature=np.array(sig), roches=roches)
        tmp.replace(cache_path)
    log(f"[TOPO] {len(roches)} gros rochers lus dans {len(files)} .layer")
    return roches


def _grille(eau, side):
    """Eau (booléen) sur la grille de calcul, et sa maille (m)."""
    n = max(64, int(round(float(side) / MAILLE)))
    m = np.asarray(eau).astype(np.uint8)
    if m.shape[0] != n:
        m = cv2.resize(m, (n, n), interpolation=cv2.INTER_NEAREST)
    return m > 0, float(side) / n


def _cellules(roches, side, px, n):
    """Roches dans la carte, avec leur ligne et leur colonne dans la grille."""
    R = np.asarray(roches, np.float64).reshape(-1, 3)
    R = R[(R[:, 0] >= 0) & (R[:, 0] < side) & (R[:, 1] > 0) & (R[:, 1] <= side)]
    return R, np.minimum(((side - R[:, 1]) / px).astype(int), n - 1), np.minimum((R[:, 0] / px).astype(int), n - 1)


def _bandes(Z, px):
    """Étiquettes des zones et drapeau « bande étroite » de chacune."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(Z.astype(np.uint8))
    bande = np.zeros(n, bool)
    for q in range(1, n):
        x, y, w, h = st[q, :4]
        bloc = np.pad((lab[y:y + h, x:x + w] == q).astype(np.uint8), 1)
        large = cv2.distanceTransform(bloc, cv2.DIST_L2, 5) * 2 * px           # largeur locale
        axe = (large >= cv2.dilate(large, np.ones((3, 3)))) & (large > 4 * px)
        largeur = float(np.percentile(large[axe], 75)) if axe.any() else 0.0
        longueur = math.hypot(w, h) * px
        bande[q] = largeur < BANDE_LARGEUR and longueur > BANDE_ALLONGEMENT * max(largeur, 1.0)
    return lab, bande


def zones_roches(roches, eau, side: float, log=print) -> np.ndarray:
    """Masque booléen (grille de calcul, nord en haut) des grandes zones rocheuses ; eau : masque du fond."""
    W, px = _grille(eau, side)
    n = W.shape[0]
    R, i, j = _cellules(roches, float(side), px, n)
    R = R[~W[i, j]]
    M = np.zeros((n, n), np.uint8)
    for x, z, r in R:
        cv2.circle(M, (int(x / px * 8), int((side - z) / px * 8)), int(r / px * 8), 1, -1, cv2.LINE_8, 3)
    M[W] = 0
    Z = (cv2.GaussianBlur(M.astype(np.float32), (0, 0), DENSITE_M / px) > SEUIL).astype(np.uint8)
    ha = px * px / 1e4
    _, lab, st, _ = cv2.connectedComponentsWithStats(1 - Z, connectivity=4)
    trou = st[:, 4] * ha < TROU_MAX_HA
    trou[0] = False
    Z |= trou[lab].astype(np.uint8)
    Z = (cv2.GaussianBlur(Z.astype(np.float32), (0, 0), CONTOUR_M / px) > 0.5).astype(np.uint8)
    Z[W] = 0
    _, lab, st, _ = cv2.connectedComponentsWithStats(Z)
    grande = st[:, 4] * ha >= ZONE_MIN_HA
    grande[0] = False
    lab, bande = _bandes(grande[lab], px)
    garde = ~bande
    garde[0] = False
    Z = garde[lab]
    log(f"[TOPO] Zones rocheuses : {int(garde.sum())} d'au moins {ZONE_MIN_HA:g} ha, {round(float(Z.sum()) * ha)} ha "
        f"({int(bande.sum())} bandes étroites écartées)")
    return Z


def teinter(img: np.ndarray, zones: np.ndarray, eau: np.ndarray, side: float):
    """Teinte des zones sur img (size x size x 3, float32), sauf sur l'eau ; modifie img."""
    size = img.shape[0]
    a = zones.astype(np.float32)
    if a.shape[0] != size:
        a = cv2.resize(a, (size, size), interpolation=cv2.INTER_AREA if a.shape[0] > size else cv2.INTER_LINEAR)
    a = cv2.GaussianBlur(a, (0, 0), max(2.4 * size / float(side), 0.6)) * FORCE
    a[np.asarray(eau) > 0] = 0
    np.minimum(img, 255.0, out=img)            # pentes au soleil : même teinte que sur le plat
    img *= 1.0 - a[..., None]
    img += a[..., None] * np.asarray(TEINTE, np.float32)


def _espacer(points, ecart, deja=()):
    """Points retenus dans l'ordre, chacun à au moins ecart mètres des précédents et de deja ; (retenus, reste)."""
    cases, pris, reste = {}, [], []

    def case(x, z):
        return int(x // ecart), int(z // ecart)

    for x, z in deja:
        cases.setdefault(case(x, z), []).append((x, z))
    for x, z in points:
        a, b = case(x, z)
        if any((x - u) ** 2 + (z - v) ** 2 < ecart * ecart for da in (-1, 0, 1) for db in (-1, 0, 1)
               for u, v in cases.get((a + da, b + db), ())):
            reste.append((x, z))
        else:
            cases.setdefault((a, b), []).append((x, z))
            pris.append((x, z))
    return pris, reste


def symboles(roches, zones, eau, side: float) -> list:
    """Symboles posés sur les plus gros rochers des zones : [{"style": "ROCKS", "max", "pts"}], un groupe par carré
    de CARRE m et par dernier niveau de zoom (max) où il est montré.

    La répartition est celle du zoom le plus proche ; chaque niveau plus éloigné n'en garde qu'une partie.
    """
    W, px = _grille(eau, side)
    k = int(round(RIVE_M / px))
    rive = cv2.dilate(W.astype(np.uint8), np.ones((2 * k + 1,) * 2, np.uint8)) > 0
    R, i, j = _cellules(roches, float(side), px, W.shape[0])
    R = R[zones[i, j] & ~rive[i, j]]
    reste, _ = _espacer([(x, z) for x, z, _ in R[np.argsort(-R[:, 2], kind="stable")]], min(ESPACEMENTS.values()))
    poses, lignes = [], []
    for niveau in sorted(ESPACEMENTS, reverse=True):           # du plus éloigné (le moins dense) au plus proche
        pris, reste = _espacer(reste, ESPACEMENTS[niveau], poses)
        poses += pris
        groupes = {}
        for x, z in pris:
            groupes.setdefault((int(x // CARRE), int(z // CARRE)), []).append([round(float(x), 2), round(float(z), 2)])
        lignes += [{"style": "ROCKS", "max": niveau, "pts": groupes[c]} for c in sorted(groupes)]
    return lignes
