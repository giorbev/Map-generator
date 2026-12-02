"""
palette_middles.py — couleurs de la satmap propre pour les surfaces absentes de la palette (textures de mod).

Constat (02/12/2026, mesures sur les satmaps vanilla d'Everon, d'Arland et de Cain) : la satmap du jeu reprend la texture
« middle » de chaque surface, vue de loin. Sa couleur médiane et ses deux teintes (pixels sombres / clairs) donnent
celles de la satmap, à une petite correction près (CORRECTION). La teinte MiddleColor du .emat multiplie la middle en
couleur linéaire (vérifié sur les sols de forêt d'Arland : 89,75,62 calculé, 92,78,59 mesuré).

Pour chaque surface du terrain ouvert dans le Workbench (GetSurfaceMaterials), la sonde MG_SondeEmat donne la middle
(BCRMiddleMap) et MiddleColor ; sans elle (addon Mapgenerator non chargé), les .emat du mod sont lus (fichiers texte,
champs absents pris chez le parent) :
  - surface de la palette : rien à faire ;
  - middle de mod (fichier sur le disque) : l'image source (PNG, TIF… : TextureSourcePath) est lue, puis médiane,
    sombre et clair × MiddleColor × CORRECTION ;
  - middle du jeu (rangée dans les .pak, illisible et non lue) : la surface de la palette qui a la même middle
    (clé « middle ») sert de référence, corrigée du rapport des MiddleColor.
Aucun fichier du jeu n'est lu.
"""

import re
from pathlib import Path

import numpy as np

# satmap ≈ middle × CORRECTION : médiane des rapports satmap / middle de 19 surfaces vanilla sans teinte (02/12/2026).
# Avec elle, écart médian de 9 % sur 30 surfaces vanilla (0 à 5 % pour herbes, roches, asphalte, champs ; plus pour le
# béton, MountainGrass_01, le charbon et les forêts d'Everon, dont la satmap est peinte en vert sombre)
CORRECTION = (0.95, 0.95, 0.90)
_POIDS_L = np.array([0.299, 0.587, 0.114])


def _lin(c):
    c = np.asarray(c, np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _srgb(l):
    l = np.clip(np.asarray(l, np.float64), 0, 1)
    return 255.0 * np.where(l <= 0.0031308, l * 12.92, 1.055 * l ** (1 / 2.4) - 0.055)


def teinter(rgb, middle_color):
    """Couleur sRGB d'une middle teintée par MiddleColor (produit en couleur linéaire)."""
    return _srgb(_lin(rgb) * np.asarray(middle_color[:3], np.float64))


def stats_image(fichier, middle_color=(1, 1, 1), correction=CORRECTION):
    """(rgb médiane, facteurs sombre, facteurs clair) d'une texture middle : couleur médiane de toute l'image, et
    couleurs médianes de ses 15 % de pixels les plus sombres / les plus clairs, rapportées à la médiane."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(fichier) as im:
        im = im.convert("RGB")
        if max(im.size) > 1024:
            im = im.resize((1024, 1024), Image.BOX)
        a = np.asarray(im, np.float64).reshape(-1, 3)
    a = teinter(a, middle_color) * np.asarray(correction)
    L = a @ _POIDS_L
    q15, q85 = np.percentile(L, [15, 85])
    med = np.median(a, 0)
    sombre, clair = np.median(a[L <= q15], 0), np.median(a[L >= q85], 0)
    m = np.maximum(med, 1)
    return [round(float(v), 1) for v in med], [round(float(v), 3) for v in sombre / m], \
        [round(float(v), 3) for v in clair / m]


def _ressource(champ) -> tuple:
    """(chemin de la ressource sans GUID, fichier source sur le disque ou None) d'un champ texture de la sonde."""
    if not isinstance(champ, dict):
        return "", None
    nom = champ.get("resourceName") or ""
    if not nom and champ.get("status"):
        m = re.search(r"\{[0-9A-Fa-f]+\}\S+", champ.get("message", ""))
        nom = m.group(0) if m else ""
    chemin = re.sub(r"^\{[0-9A-Fa-f]+\}", "", nom)
    source = (champ.get("data") or {}).get("TextureSourcePath") or champ.get("absolutePath") or None
    return chemin, (source if source and Path(source).is_file() else None)


def _reference(palette: dict, middle: str, mc):
    """Entrée de la palette qui a cette middle du jeu et la teinte MiddleColor la plus proche (rapport le plus faible :
    une forêt teintée part d'une forêt, pas de la terre qui partage sa middle) ; à égalité, celle qui porte le nom de
    la middle (Dirt_01 pour Dirt_01_Middle_BCR)."""
    cands = [(k, e) for k, e in palette["surfaces"].items()
             if (e.get("middle") or "").lower() == middle.lower() and not k.startswith("zi_")]
    if not cands:
        return None, None
    mc = np.maximum(np.asarray(mc[:3], np.float64), 1e-3)

    def ecart(ke):
        ref = np.maximum(np.asarray(ke[1].get("middle_color", [1, 1, 1]), np.float64), 1e-3)
        return (round(float(np.abs(np.log(mc / ref)).sum()), 3), not middle.lower().startswith(ke[0].lower() + "_"))
    return min(cands, key=ecart)


_IMAGES = (".png", ".tif", ".tiff", ".tga", ".dds", ".jpg")


class _Mod:
    """Lecture des .emat d'un mod (fichiers texte) quand la sonde du Workbench ne répond pas (addon Mapgenerator non
    chargé). Un champ absent est cherché chez le parent : dans le mod, sinon dans la palette (parent du jeu)."""

    def __init__(self, dossier):
        self.racine = Path(dossier)
        self.emats = {f.stem.lower(): f for f in self.racine.rglob("*.emat")}

    def _champs(self, f: Path) -> dict:
        t = f.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"\s*\w+\s*:\s*\"(?:\{[0-9A-Fa-f]+\})?([^\"]+)\"", t)
        out = {"parent": Path(m.group(1)).stem if m else ""}
        m = re.search(r"^\s*BCRMiddleMap\s+\"(?:\{[0-9A-Fa-f]+\})?([^\"]+)\"", t, re.M)
        if m:
            out["middle"] = m.group(1)
        m = re.search(r"^\s*MiddleColor\s+([-0-9.]+)\s+([-0-9.]+)\s+([-0-9.]+)", t, re.M)
        if m:
            out["mc"] = [float(v) for v in m.groups()]
        return out

    def materiau(self, nom: str, palette: dict, prof: int = 0) -> dict:
        """{"middle": chemin relatif, "mc": [r, v, b], "source": image sur le disque ou None} ; {} si .emat absent."""
        f = self.emats.get(nom.lower())
        if f is None or prof > 8:
            return {}
        c = self._champs(f)
        if ("middle" not in c or "mc" not in c) and c["parent"]:
            par = self.materiau(c["parent"], palette, prof + 1)
            if not par:
                e = palette["surfaces"].get(c["parent"].lower()) or {}
                par = {"mc": e.get("middle_color"), "middle_nom": e.get("middle")}
            c.setdefault("mc", par.get("mc"))
            if "middle" not in c:
                c["middle"] = par.get("middle") or ((par.get("middle_nom") or "") + ".edds" if par.get("middle_nom") else "")
        c["mc"] = c.get("mc") or [1.0, 1.0, 1.0]
        c["source"] = None
        if c.get("middle"):
            base = (self.racine / c["middle"]).with_suffix("")
            for ext in _IMAGES:
                for cand in (base.with_suffix(ext), base.with_suffix(ext.upper())):
                    if cand.is_file():
                        c["source"] = str(cand)
                        break
                if c["source"]:
                    break
        return c


def proposer(port: int, terrain: int, palette: dict, log=print, dossier_mod=None, emats=None) -> list:
    """Propositions pour les surfaces du terrain absentes de la palette : [{nom, rgb, sombre, clair, origine, detail}].
    origine : « middle du mod », « middle du jeu » ; les surfaces sans proposition possible ont rgb None.
    La sonde MG_SondeEmat (addon Mapgenerator) est essayée d'abord ; sans elle, les .emat du mod `dossier_mod` sont
    lus. emats : liste des matériaux du terrain (sinon demandée au Workbench, GetSurfaceMaterials)."""
    import workbench_net
    if emats is None:
        emats = workbench_net.appeler(int(port), "GetSurfaceMaterials", {"terrainIndex": int(terrain)}, 60)["materials"]
    mod = _Mod(dossier_mod) if dossier_mod and Path(dossier_mod).is_dir() else None
    sonde_ok = True
    out = []
    for emat in emats:
        nom = Path(emat.split("}", 1)[-1]).stem
        if nom.lower() in palette["surfaces"]:
            continue
        p = {"nom": nom, "rgb": None, "sombre": None, "clair": None, "origine": "", "detail": ""}
        out.append(p)
        mc, chemin, source = None, "", None
        if sonde_ok:
            try:
                mat = workbench_net.appeler(int(port), "MG_SondeEmat", {"emat": emat}, 60).get("material") or {}
                mc = (mat.get("MiddleColor") or [1, 1, 1, 1])[:3]
                chemin, source = _ressource(mat.get("BCRMiddleMap"))
            except Exception as e:
                sonde_ok = False
                log(f"[PALETTE] sonde MG_SondeEmat indisponible ({e}) : lecture des .emat du mod")
        if mc is None:
            m = mod.materiau(nom, palette) if mod else {}
            if not m:
                p["detail"] = ".emat introuvable (sonde indisponible" + ("" if mod else ", dossier du mod inconnu") + ")"
                continue
            mc, chemin, source = m["mc"], m.get("middle") or "", m.get("source")
        middle = Path(chemin).stem
        # variante d'automne d'une famille déjà dans la palette (ForestDeciduous_02_aut -> ForestDeciduous_01_Base_aut) :
        # sa couleur d'automne prime sur la middle partagée avec les surfaces d'été
        famille = nom.split("_")[0].lower()
        soeur = next((k for k in palette["surfaces"] if nom.lower().endswith("_aut") and k.endswith("_aut")
                      and k.split("_")[0] == famille), None) if not source else None
        if soeur:
            e = palette["surfaces"][soeur]
            p["rgb"], p["sombre"], p["clair"] = list(e["rgb"]), e.get("sombre"), e.get("clair")
            p["origine"] = "middle du jeu"
            p["detail"] = f"= {soeur} (même famille, automne)"
        elif source:
            p["rgb"], p["sombre"], p["clair"] = stats_image(source, mc)
            p["origine"] = "middle du mod"
            p["detail"] = f"{Path(source).name} × MiddleColor {[round(v, 3) for v in mc]}"
        elif middle:
            k, e = _reference(palette, middle, mc)
            if e is None:
                p["detail"] = f"middle du jeu {middle} sans surface de référence dans la palette"
                continue
            mc_ref = e.get("middle_color", [1, 1, 1])
            # même middle : seul le rapport des teintes (en linéaire) change la couleur
            rap = np.asarray(mc, np.float64) / np.maximum(np.asarray(mc_ref, np.float64), 1e-3)
            p["rgb"] = [round(float(v), 1) for v in _srgb(_lin(e["rgb"]) * rap)]
            p["sombre"], p["clair"] = e.get("sombre"), e.get("clair")
            p["origine"] = "middle du jeu"
            p["detail"] = f"{k} (même middle {middle}) × rapport des MiddleColor {[round(float(v), 3) for v in rap]}"
        else:
            p["detail"] = "pas de texture middle dans le .emat"
        log(f"[PALETTE] {nom} : {p['rgb']} ({p['origine'] or p['detail']})")
    return out
