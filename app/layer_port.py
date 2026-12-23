# -*- coding: utf-8 -*-
"""
layer_port.py — Objets de port et pièces de murs / clôtures des .layer d'un monde, avec leur emprise au sol

Chaque objet est rendu par son emprise au sol : boîte du modèle du jeu (port_prefabs.py, généré par
tools/build_port_prefabs.py) tournée du lacet de l'objet. Un prefab de l'addon inconnu de la table est
résolu par son prefab parent (héritage .et dans l'addon). Même lecture des repères que layer_vegetation
(coords + lacet des entités parentes) ; le lacet de l'objet est pris à la fermeture de son bloc.
L'échelle (« scale », uniforme) de l'objet agrandit son emprise ; celle d'une entité parente agrandit aussi la
position et la taille de ses enfants (avant le 23/12/2026, des murs de canal posés à l'échelle 3,159 sortaient en
boîtes de 8 × 2,6 m au lieu de 25,3 × 8,2 m).

Genres : « dalle » (quai en béton), « mur » (mur de quai), « escalier » (escaliers, cales, échelles),
« bollard », « bois » (pontons en bois), « digue » (blocs de pierre). Les défenses (pneus, planches),
cordes, bouées et cabanes sont ignorées.

Murs et clôtures (load_murs, table mur_prefabs.py) : chaque pièce posée par un générateur WG_… est enregistrée
dans le .layer comme enfant du générateur, avec sa position et son lacet, comme une pièce posée à la main ;
on lit donc les pièces, pas les splines. Familles : « mur » (pierre, brique, béton, soutènement), « palissade »
(tôle, métal, bois plein), « cloture » (poteaux, grillage, bois, barbelés) ; rambardes, bordures, glissières,
poteaux seuls et portails sont ignorés.
"""

import math
import re
from pathlib import Path

import numpy as np

from layer_vegetation import _signature

_ENTITY = re.compile(r'^\s*(\$grp\s+)?(\w+)(?:\s+\w+)?\s*:\s*"\{[0-9A-Fa-f]+\}([^"]+)"\s*\{\s*$')
_COORDS = re.compile(r'^\s*coords\s+(\S+)\s+(\S+)\s+(\S+)')
_ANGLES = re.compile(r'^\s*angles\s+(\S+)\s+(\S+)\s+(\S+)')
_SCALE = re.compile(r'^\s*scale\s+(\S+)')
_PARENT = re.compile(r'^\s*\w+\s*:\s*"\{[0-9A-Fa-f]+\}([^"]+\.et)"')

GENRES = ("dalle", "mur", "escalier", "bollard", "bois", "digue")
# Retaining walls are wider at the foot, which is buried or under water: overhang of the model box beyond the
# top of the wall, on each side (m, at scale 1, measured on the game models)
PIED_SOUTENEMENT = {"concreteretainingwall_01": 0.46, "concreteretainingwall_02": 0.70}


def genre_port(stem: str):
    """Genre d'un prefab de port d'après son nom, ou None (défenses, cordes, bouées, cabanes…)."""
    s = stem.lower()
    if "bollard" in s:
        return "bollard"
    if "stairs" in s or "slipway" in s or "ladder" in s:
        return None if "cradle" in s else "escalier"
    if "breakwater" in s:
        return "digue"
    if "wall" in s and "pierconcrete" in s:
        return "mur"
    if "pierwooden" in s:
        return None if "pole" in s else "bois"
    if "pierconcrete" in s or re.fullmatch(r"pier_0\d.*", s):
        return "dalle"
    return None


def _sans_pied(stem: str, boite) -> tuple:
    """Boîte (x0, z0, x1, z1) d'un mur de soutènement ramenée au haut du mur, seul visible au bord de l'eau."""
    x0, z0, x1, z1 = boite
    pied = next((v for k, v in PIED_SOUTENEMENT.items() if stem.lower().startswith(k)), 0.0)
    return x0, z0 + pied, x1, z1 - pied


def famille_mur(stem: str):
    """Famille d'une pièce de mur d'après son nom : « mur », « palissade », « cloture » ou None."""
    s = stem.lower()
    if any(k in s for k in ("piperailing", "kerb", "crashbarrier", "pavement", "gate", "pile")) or re.search(r"_pole(_|$)", s):
        return None
    if any(k in s for k in ("stonewall", "brickwall", "concretewall", "concreteretainingwall", "concretefence")):
        return "mur"
    if any(k in s for k in ("tinwall", "metalwall", "woodenwall")):
        return "palissade"
    if any(k in s for k in ("polefence", "netfence", "woodenfence", "woodenrural", "gameproof", "barbedwire",
                            "woodenconcretepole", "wirefence")):
        return "cloture"
    return None


def _table():
    from port_prefabs import PORT_PREFABS
    return PORT_PREFABS


def _table_murs():
    from mur_prefabs import MUR_PREFABS
    return MUR_PREFABS


def _addon_root(world_dir: Path) -> Path:
    root = world_dir
    while root.parent != root and not (root / "addon.gproj").is_file():
        root = root.parent
    return root if (root / "addon.gproj").is_file() else world_dir


def _resoudre(prefab: str, root: Path, table: dict, cache: dict, indice=None):
    """Clé de la table pour un chemin de prefab (nom, sinon prefab parent dans l'addon), ou None.

    indice(chemin) : vrai si un prefab inconnu de la table mérite qu'on suive son héritage dans l'addon.
    """
    if prefab in cache:
        return cache[prefab]
    stem = Path(prefab).stem
    res = None
    if indice is None:
        indice = lambda p: genre_port(Path(p).stem) is not None or "naval" in p.lower()
    if stem in table:
        res = stem
    elif indice(prefab):
        p, vus = root / prefab, 0
        while p.is_file() and vus < 6:
            m = _PARENT.match(p.read_text(encoding="utf-8", errors="ignore"))
            if not m:
                break
            if Path(m.group(1)).stem in table:
                res = Path(m.group(1)).stem
                break
            p, vus = root / m.group(1), vus + 1
    cache[prefab] = res
    return res


def parse_layer(path, root: Path, table: dict, cache: dict, indice=None) -> list:
    """[(clé de table, x, z, lacet, échelle)] des objets de port d'un fichier .layer, coordonnées monde."""
    out = []
    stack = [dict(key=None, grp=False, data=False, local=None, yaw=0.0, scale=1.0, world=(0.0, 0.0, 0.0, 1.0))]

    def world(i):
        fr = stack[i]
        if fr["world"] is None:
            px, pz, pyaw, psc = world(i - 1)
            lx, lz = fr["local"] or (0.0, 0.0)
            lx, lz = lx * psc, lz * psc
            a = math.radians(pyaw)
            c, s = math.cos(a), math.sin(a)
            fr["world"] = (px + lx * c + lz * s, pz - lx * s + lz * c, pyaw + fr["yaw"], psc * fr["scale"])
        return fr["world"]

    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            st = line.strip()
            if not st:
                continue
            if st == "}":
                if len(stack) > 1:
                    fr = stack[-1]
                    if fr["key"] and fr["local"] is not None and not fr["grp"]:
                        x, z, yaw, sc = world(len(stack) - 1)
                        out.append((fr["key"], x, z, yaw, sc))
                    stack.pop()
                continue
            if st.endswith("{"):
                parent = stack[-1]
                new = dict(key=None, grp=False, data=True, local=None, yaw=0.0, scale=1.0, world=None)
                if not parent["data"]:
                    m = _ENTITY.match(line)
                    if m:
                        new.update(data=False, grp=bool(m.group(1)), key=_resoudre(m.group(3), root, table, cache, indice))
                    elif st == "{":
                        # Instance d'un $grp (hérite de son prefab) ou conteneur d'entités enfants
                        new.update(data=False, key=parent["key"] if parent["grp"] else None)
                    elif st.startswith("$grp") or st.split()[0].endswith("Entity"):
                        new.update(data=False, grp=st.startswith("$grp"))
                stack.append(new)
                continue
            fr = stack[-1]
            if fr["data"] or fr["grp"]:
                continue
            m = _COORDS.match(st)
            if m:
                try:
                    fr["local"] = (float(m.group(1)), float(m.group(3)))
                except ValueError:
                    pass
                continue
            m = _ANGLES.match(st)
            if m:
                try:
                    fr["yaw"] = float(m.group(2))
                except ValueError:
                    pass
                continue
            m = _SCALE.match(st)
            if m:
                try:
                    fr["scale"] = float(m.group(1))
                except ValueError:
                    pass
    return out


def emprise(key: str, x: float, z: float, yaw: float, table=None, scale: float = 1.0) -> np.ndarray:
    """Coins (4, 2) de l'emprise au sol d'un objet, coordonnées monde (x, z), dans l'ordre du contour."""
    _, x0, z0, x1, z1 = (table or _table())[key]
    x0, z0, x1, z1 = x0 * scale, z0 * scale, x1 * scale, z1 * scale
    a = math.radians(yaw)
    c, s = math.cos(a), math.sin(a)
    return np.array([(x + lx * c + lz * s, z - lx * s + lz * c) for lx, lz in ((x0, z0), (x1, z0), (x1, z1), (x0, z1))])


def load_port(world_dir, cache_path=None, log=print) -> dict:
    """Objets de port de tous les .layer de world_dir (récursif), avec cache .npz facultatif.

    Retourne {"ok", "genre" (n,) str, "poly" (n, 4, 2) coordonnées monde, "files", "cached"} ou {"ok": False, "error"}.

    Les murs de soutènement en béton (ConcreteRetainingWall_*, table des murs) sont ajoutés en genre
    « soutenement », sans leur pied élargi (_sans_pied) : quais de canal quand ils bordent l'eau, simples murs
    sinon (le fond militaire ne garde que ceux qui touchent l'eau).
    """
    table = dict(_table())
    table.update({k: ("soutenement",) + _sans_pied(k, v[1:]) for k, v in _table_murs().items()
                  if "retainingwall" in k.lower()})
    return _load(world_dir, table, lambda p: genre_port(Path(p).stem) is not None or "naval" in p.lower()
                 or "retainingwall" in p.lower(), cache_path, log)


def load_murs(world_dir, cache_path=None, log=print) -> dict:
    """Pièces de murs, palissades et clôtures de tous les .layer de world_dir, avec cache .npz facultatif.

    Même retour que load_port ; "genre" vaut « mur », « palissade » ou « cloture ».
    """
    return _load(world_dir, _table_murs(), lambda p: "/walls/" in p.replace("\\", "/").lower() and
                 famille_mur(Path(p).stem) is not None, cache_path, log)


def _load(world_dir, table, indice, cache_path, log) -> dict:
    world_dir = Path(world_dir)
    files = sorted(world_dir.rglob("*.layer")) if world_dir.is_dir() else []
    if not files:
        return {"ok": False, "error": f"Aucun fichier .layer dans {world_dir}"}
    sig = _signature(files) + f"|{len(table)}|echelle|sans_pied"  # caches d'avant le 24/12 périmés
    if cache_path is not None and Path(cache_path).is_file():
        try:
            with np.load(cache_path) as d:
                if str(d["signature"]) == sig:
                    return {"ok": True, "genre": d["genre"], "poly": d["poly"], "files": len(files), "cached": True}
        except Exception:
            pass
    root, cache, objs = _addon_root(world_dir), {}, []
    for f in files:
        try:
            objs += parse_layer(f, root, table, cache, indice)
        except Exception as e:
            log(f"[TOPO] .layer illisible, ignoré : {f.name} ({type(e).__name__}: {e})")
    genre = np.array([table[k][0] for k, *_ in objs], dtype="<U12")
    poly = np.array([emprise(k, x, z, yaw, table, sc) for k, x, z, yaw, sc in objs], np.float64).reshape(-1, 4, 2)
    res = {"ok": True, "genre": genre, "poly": poly, "files": len(files), "cached": False}
    if cache_path is not None:
        cache_path = Path(cache_path)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_name(cache_path.stem + ".tmp.npz")
        np.savez_compressed(tmp, genre=genre, poly=poly, signature=np.array(sig))
        tmp.replace(cache_path)
    return res
