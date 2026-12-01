"""
carte_workbench.py — routes et bâtiments du monde, exportés officiellement par le Workbench (sans décoder le .topo).

Export : API réseau du Workbench, fonction MG_ExportCarte (script MG_ExportCarteApi.c de l'addon Workbench
« Mapgenerator », chargé avec le monde). Le fichier texte a une ligne par objet :
  B <classe> <prefab> <x> <z> <yaw> <x1> <z1> ... <x4> <z4>   objet : rectangle orienté en coordonnées monde
  R <prefab du générateur> <largeur> <fermée> <x z ...>        route : courbe exacte et largeur
  S <générateurs> <fermée> <x z ...>                           autre forme
Les noms de prefabs peuvent contenir des espaces : les nombres sont lus depuis la fin de la ligne.

Lecture (lire_carte) : mêmes structures que le .topo pour fond_realiste, en coordonnées fichier (x, taille - z) :
  - bâtiments : rectangles des entités Building / SCR_DestructibleBuildingEntity, hors murs, quais, ponts
    (routiers et ferroviaires), piliers, cimetières et accessoires (validé le 01/12/2026 : 96 % des bâtiments d'un .topo de 7500 bâtiments à plus de 80 %, voir CONCEPTION §7 ter) ;
  - routes : chaussée découpée en quadrilatères le long de la courbe, avec son revêtement (0 asphalte, 1 béton,
    2 terre) tiré de la famille du générateur ; marquages « Runway » de moins de 5 m ignorés (bandes, stops,
    parkings), pistes « Runway » plus larges gardées en asphalte ; FlowerBed, PlowedField, Beach… ignorés.
"""

from pathlib import Path

import numpy as np

FICHIER = Path("outputs") / "carte_workbench" / "carte.txt"
CLASSES_BATIMENT = ("SCR_DestructibleBuildingEntity", "Building")
# parties du nom de prefab exclues des bâtiments (murs, quais, ponts routiers et ferroviaires, piliers, cimetières,
# accessoires), classées « bâtiment » par le jeu mais sans toit sur la carte
DOSSIERS_EXCLUS = ("/Walls/", "/Naval/", "/Bridges/", "Bridge", "Pillar", "/Cemeteries/", "/Props/")
# famille du générateur (dossier du prefab) -> revêtement de fond_realiste (0 asphalte, 1 béton, 2 terre)
REVETEMENT = {"Asphalt": 0, "Concrete": 1, "ConcretePanels": 1, "Cobblestone": 1, "Dirt": 2}
PISTE_MIN_M = 5.0


def chemin_export(projet: Path) -> Path:
    """Fichier de l'export dans le projet."""
    return Path(projet) / FICHIER


def exporter(port: int, fichier: Path, delai_s: float) -> dict:
    """Demande l'export au Workbench (monde ouvert, addon Mapgenerator chargé) ; renvoie sa réponse.
    Le Workbench peut demander d'autoriser le script (écriture hors de son profil) : delai_s doit le permettre."""
    import workbench_net
    fichier = Path(fichier).resolve()
    fichier.parent.mkdir(parents=True, exist_ok=True)
    return workbench_net.appeler(int(port), "MG_ExportCarte", {"file": str(fichier)}, delai_s)


def _famille(prefab: str) -> str:
    parts = prefab.replace("\\", "/").split("/")
    return parts[-2] if len(parts) >= 2 else ""


def _quads(courbe: np.ndarray, largeur: float) -> np.ndarray:
    """Chaussée d'une courbe (n, 2) : un quadrilatère (4, 2) par segment, de demi-largeur largeur / 2."""
    a, b = courbe[:-1], courbe[1:]
    d = b - a
    lg = np.hypot(d[:, 0], d[:, 1])
    ok = lg > 1e-6
    a, b, d, lg = a[ok], b[ok], d[ok], lg[ok]
    n = np.stack([-d[:, 1], d[:, 0]], -1) / lg[:, None] * (largeur / 2)
    return np.stack([a + n, b + n, b - n, a - n], 1)


def lire_carte(fichier: Path, taille_m: float) -> dict:
    """{"batiments": [(4, 2)], "categories": [0 maison | 1 industriel | None] (layer_objets.type_batiment du prefab
    de chaque bâtiment), "routes": [(classe, quads (k, 4, 2))], "revetements": [0|1|2],
    "ignorees": {famille: nombre}} en coordonnées fichier (x, taille_m - z), comme le .topo."""
    from layer_objets import type_batiment
    W = float(taille_m)
    batiments, categories, routes, revs, ignorees = [], [], [], [], {}
    for ligne in Path(fichier).read_text(encoding="utf-8").splitlines():
        if ligne.startswith("B "):
            p = ligne.split()
            if p[1] not in CLASSES_BATIMENT:
                continue
            prefab = " ".join(p[2:-11])
            if any(x in prefab for x in DOSSIERS_EXCLUS):
                continue
            r = np.array(p[-8:], float).reshape(4, 2)
            r[:, 1] = W - r[:, 1]
            batiments.append(r)
            categories.append(type_batiment(prefab))
        elif ligne.startswith("R "):
            p = ligne.split()
            k = next((i for i, t in enumerate(p) if t.endswith(".et")), None)
            if k is None:
                continue
            prefab = " ".join(p[1:k + 1])
            largeur = float(p[k + 1])
            fam = _famille(prefab)
            if fam == "Runway":
                rev = 0 if largeur >= PISTE_MIN_M else None
            else:
                rev = REVETEMENT.get(fam)
            if rev is None:
                ignorees[fam] = ignorees.get(fam, 0) + 1
                continue
            c = np.array(p[k + 3:], float).reshape(-1, 2)
            if len(c) < 2:
                continue
            c[:, 1] = W - c[:, 1]
            q = _quads(c, largeur)
            if len(q):
                routes.append((rev, q))
                revs.append(rev)
    return {"batiments": batiments, "categories": categories, "routes": routes, "revetements": revs,
            "ignorees": ignorees}
