"""
satmap_propre.py — satmap « propre » : aucun fichier du jeu n'est lu.

Entrées : les masques des surfaces exportés officiellement par le Workbench (un PNG 8 bits par surface, nommé comme son
.emat, somme 255 par pixel ; voir workbench_net.exporter_masques), une palette de couleurs et, pour la version avec
relief, la heightmap du projet.

Méthode (Ben, Reforger Mapper, licence MIT ; réécrite pour MGP, voir data/satmap_propre/palette.json) :
  1. chaque masque est ramené à la taille de la satmap du monde (Workbench : Satellite Texture, Total) ;
  2. chaque surface a une couleur sRGB, plus un détail procédural : bruit de valeurs sur 4 octaves (grilles tournées,
     pas de motif répété), variation de luminosité sur ~60 m et dérive chaud/froid sur ~140 m ; graine fixe ;
  3. pixel = somme des couleurs pondérées par les poids ;
  4. version relief : facteur d'éclairage 0,7..1,25 (soleil au nord-ouest, 45°) tiré des pentes de la heightmap.
Sortie : satmap_propre_plat.png et satmap_propre_relief.png (validées en jeu sur ZBK le 30/11/2026).
"""

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates

_RACINE = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
PALETTE_DEFAUT = _RACINE / "data" / "satmap_propre" / "palette.json"
NOM_PLAT = "satmap_propre_plat.png"
NOM_RELIEF = "satmap_propre_relief.png"
_BANDE = 512   # lignes de satmap calculées à la fois (mémoire)


# ── Informations du Workbench ────────────────────────────────────────────────────────────────────

def infos_workbench(texte: str) -> dict:
    """Côté de la satmap (px) et taille du monde (m), lus dans le texte « Blocks and Tiles » collé du Workbench."""
    t = texte.replace("\r\n", "\n")
    i = t.find("Satellite Texture:")
    m_sat = re.search(r"Total:\s*\n\s*(\d+)\s*x\s*(\d+)\s*px", t[i:]) if i >= 0 else None
    m_monde = re.search(r"Total:\s*\n\s*\d+\s*x\s*\d+\s*vertices\s*\(([0-9.]+)\s*x\s*([0-9.]+)\s*m2\)", t)
    if not m_sat:
        raise ValueError("taille de la satmap inconnue : coller le texte General Info du Workbench dans la page Terrain "
                         "(section « Satellite Texture », ligne « Total »)")
    if not m_monde:
        raise ValueError("taille du monde (Height Map, Total … m2) introuvable dans les informations du Workbench")
    return {"cote_px": int(m_sat.group(1)), "taille_m": float(m_monde.group(1))}


# ── Palette ──────────────────────────────────────────────────────────────────────────────────────

def charger_palette(fichier: Path) -> dict:
    """{'surfaces': {nom en minuscules: entrée}, 'familles': [(regex, rgb)]} depuis un fichier de palette."""
    j = json.loads(Path(fichier).read_text(encoding="utf-8"))
    return {"surfaces": {k.lower(): v for k, v in j["surfaces"].items()},
            "familles": [(re.compile(f["match"], re.I), f["rgb"]) for f in j.get("families", [])]}


def entree(palette: dict, nom: str):
    """(rgb, grain, échelle m, origine) d'une surface : palette, sinon famille d'après le nom, sinon gris."""
    e = palette["surfaces"].get(nom.lower())
    if e:
        return e["rgb"], e.get("grain", 0.6), e.get("scale", 3), "palette"
    for r, c in palette["familles"]:
        if r.search(nom):
            return c, 0.6, 3, "famille"
    return [128, 128, 128], 0.6, 3, "inconnue"


# ── Bruit procédural (même calcul que satmap-clean.mjs de Ben, entiers 32 bits) ─────────────────────

_U = np.uint32


def _hachage(ix, iz, graine):
    h = ix.astype(np.int64).astype(_U) * _U(374761393) + iz.astype(np.int64).astype(_U) * _U(668265263) \
        + _U(graine & 0xFFFFFFFF) * _U(1274126177)
    h = (h ^ (h >> _U(13))) * _U(1103515245)
    return (h ^ (h >> _U(16))).astype(np.float64) / 4294967296.0


def _valeur(x, z, graine):
    ix, iz = np.floor(x), np.floor(z)
    fx, fz = x - ix, z - iz
    u, v = fx * fx * (3 - 2 * fx), fz * fz * (3 - 2 * fz)
    a, b = _hachage(ix, iz, graine), _hachage(ix + 1, iz, graine)
    c, d = _hachage(ix, iz + 1, graine), _hachage(ix + 1, iz + 1, graine)
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v


_ROT = [(np.cos(a), np.sin(a)) for a in (0, 0.65, 1.3, 1.95)]


def _fbm(x, z, echelle, graine):
    """Bruit sur 4 octaves, de `echelle` m jusqu'à ~10 fois plus, chaque octave sur une grille tournée ; -1..1."""
    s, amp, norm, f = 0, 1.0, 0.0, 1.0 / echelle
    with np.errstate(over="ignore"):
        for o in range(4):
            ca, sa = _ROT[o]
            s = s + (_valeur((x * ca - z * sa) * f, (x * sa + z * ca) * f, graine + o * 31) * 2 - 1) * amp
            norm += amp
            amp *= 0.6
            f /= 2.2
    return s / norm


def couleur(palette: dict, nom: str, x, z, graine: int):
    """Couleur (n, 3) d'une surface aux points monde (x, z) : couleur de base × détail procédural."""
    c, grain, echelle, _ = entree(palette, nom)
    n, large = _fbm(x, z, echelle, graine), _fbm(x, z, 60, graine + 101)
    lum = 1 + grain * (0.22 * n + 0.06 * large)
    teinte = 0.04 * grain * _fbm(x, z, 140, graine + 202)
    return np.stack([c[0] * lum * (1 + teinte), c[1] * lum, c[2] * lum * (1 - teinte)], -1)


def ombrage(H: np.ndarray, pas_m: float) -> np.ndarray:
    """Facteur d'éclairage autour de 1 (0,7..1,25), soleil au nord-ouest à 45° ; H : hauteurs, ligne 0 = nord."""
    Hp = np.pad(H, 1, mode="edge")
    dx = (Hp[1:-1, 2:] - Hp[1:-1, :-2]) / (2 * pas_m)
    dz = (Hp[:-2, 1:-1] - Hp[2:, 1:-1]) / (2 * pas_m)
    L = (-0.5, 0.7071, 0.5)
    n = np.sqrt(dx * dx + 1 + dz * dz)
    lit = (-dx * L[0] + L[1] - dz * L[2]) / n
    return np.clip(1 + (lit - 0.7071) * 0.9, 0.7, 1.25)


# ── Génération ───────────────────────────────────────────────────────────────────────────────────

def _masques_reduits(dossier_masques: Path, cote: int, cache: Path, log) -> dict:
    """Masques non vides ramenés à `cote` px (bilinéaire), gardés en cache (.npy) tant que le PNG ne change pas."""
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for f in sorted(Path(dossier_masques).glob("*.png")):
        st = f.stat()
        dst = cache / f"{f.stem}.npy"
        sig = cache / f"{f.stem}.sig"
        cle = f"{st.st_size}:{st.st_mtime_ns}:{cote}"
        if not (dst.exists() and sig.exists() and sig.read_text() == cle):
            im = Image.open(f)
            if im.mode != "L":
                im = im.convert("L")
            a = np.zeros(0, np.uint8) if not im.getbbox() else np.asarray(im.resize((cote, cote), Image.BILINEAR))
            np.save(dst, a)
            sig.write_text(cle)
            log(f"[SATMAP PROPRE] masque {f.stem} {'vide' if not a.size else 'réduit'}")
        a = np.load(dst, mmap_mode="r")
        if a.size:
            out[f.stem] = a
    return out


def generer(dossier_masques: Path, dossier_sortie: Path, dossier_cache: Path, cote: int, taille_m: float,
            heightmap: np.ndarray, pas_heightmap_m: float, palette: dict, graine: int, log) -> dict:
    """Écrit satmap_propre_plat.png et, si `heightmap` n'est pas None, satmap_propre_relief.png (côté `cote` px,
    monde de `taille_m` m). heightmap : hauteurs, ligne 0 = nord, pas `pas_heightmap_m`. log : fonction(texte)."""
    Image.MAX_IMAGE_PIXELS = None
    t0 = time.time()
    dossier_sortie = Path(dossier_sortie)
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    masques = _masques_reduits(Path(dossier_masques), cote, Path(dossier_cache) / "masques", log)
    if not masques:
        raise ValueError(f"aucun masque peint dans {dossier_masques}")
    origines = {n: entree(palette, n)[3] for n in masques}
    W, N = float(taille_m), int(cote)
    px = W / (N - 1)
    tmp = Path(dossier_cache)
    plat = np.lib.format.open_memmap(tmp / "plat.npy", "w+", np.uint8, (N, N, 3))
    rel = np.lib.format.open_memmap(tmp / "relief.npy", "w+", np.uint8, (N, N, 3)) if heightmap is not None else None
    for r0 in range(0, N, _BANDE):
        r1 = min(N, r0 + _BANDE)
        h = r1 - r0
        yy, xx = np.mgrid[r0:r1, 0:N]
        x, z = xx * px, W - yy * px
        acc = np.zeros((h, N, 3), np.float32)
        tot = np.zeros((h, N), np.float32)
        for nom, a in masques.items():
            w = np.asarray(a[r0:r1]).astype(np.float32) / 255
            sel = w > 0
            if not sel.any():
                continue
            c = np.minimum(255, couleur(palette, nom, x[sel], z[sel], graine))
            acc[sel] += c * w[sel][:, None]
            tot[sel] += w[sel]
        img = acc / np.maximum(tot, 1)[..., None]
        plat[r0:r1] = np.clip(np.round(img), 0, 255).astype(np.uint8)
        if rel is not None:
            # heightmap interpolée sur la bande, avec une ligne de marge pour les dérivées
            ya, yb = max(0, r0 - 1), min(N, r1 + 1)
            yy2, xx2 = np.mgrid[ya:yb, 0:N]
            lz = (W - (W - yy2 * px)) / pas_heightmap_m
            l0 = int(max(0, np.floor(lz.min()) - 1))
            l1 = int(min(heightmap.shape[0], np.ceil(lz.max()) + 2))
            Hs = map_coordinates(np.asarray(heightmap[l0:l1], np.float64),
                                 [lz - l0, xx2 * px / pas_heightmap_m], order=1, mode="nearest")
            sh = ombrage(Hs, px)[r0 - ya: r0 - ya + h]
            rel[r0:r1] = np.clip(np.round(img * sh[..., None]), 0, 255).astype(np.uint8)
        log(f"[SATMAP PROPRE] lignes {r1}/{N} ({time.time() - t0:.0f} s)")
    fichiers = []
    for nom, a in ((NOM_PLAT, plat), (NOM_RELIEF, rel)):
        if a is None:
            continue
        a.flush()
        Image.fromarray(np.asarray(a)).save(dossier_sortie / nom)
        fichiers.append(str(dossier_sortie / nom))
        log(f"[SATMAP PROPRE] écrit {dossier_sortie / nom}")
    # toutes les références aux fichiers projetés en mémoire sont lâchées avant l'effacement (Windows le refuse sinon)
    a = plat = rel = None
    import gc
    gc.collect()
    for f in ("plat.npy", "relief.npy"):
        (tmp / f).unlink(missing_ok=True)
    return {"fichiers": fichiers, "surfaces": origines, "cote": N, "m_par_px": px, "duree_s": round(time.time() - t0)}
