"""
masques_blocs.py — textures de chaque bloc de tuile d'après les masques exportés officiellement par le Workbench
(ExportSurfaceMasks : un PNG 8 bits par surface, nommé comme son .emat, nord en haut ; poids 0 à 31 = masque >> 3),
sans décoder les .ttile ni les _layer.

Géométrie des blocs du Workbench (mesurée le 07/12/2026 sur ZBK : l'import de dossier refusait des blocs comptés
autrement, voir docs/reprise/PHASE4_MASQUES.md § 12 de Reforger Mapper) : masque de côté N = pas x grid_w + 1 ; une fois
le masque retourné (ligne 0 = sud), tuile (tx, ty) = les pas + 1 px depuis (tx x pas, ty x pas) ; bloc (bx, by) =
pas / num_blk intervalles depuis (tx x pas + bx x pas / num_blk, ...), soit pas / num_blk + 1 px (128 sur ZBK : blocs
de 127 au pas de 127), la dernière ligne et la dernière colonne partagées avec le bloc suivant ; by = 0 au sud.
Jusqu'au 06/12/2026, ce module prenait des tuiles de surface_tile_px (512) px et des blocs de 128 px, décalés de 0 à
3 px des vrais blocs (782 blocs « au-delà de 7 » sur ZBK au lieu d'un seul).

Une passe sur les masques (scanner) donne :
  - le nombre de pixels de poids non nul de chaque surface dans chaque bloc (scan global, scan de zone) ;
  - un cache par surface des tuiles où elle est peinte (inspection d'une tuile sans relire les masques entiers).
Les entrées de poids nul d'un bloc (textures enregistrées mais pas peintes) n'existent pas dans les masques.
"""

import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

POIDS_MAX = 31
SCAN_FORMAT_VERSION = 2          # format de qtre_scan.json (lu par le Tile Diagnostic)


def geometrie(cote: int, grid_w: int, num_blk: int) -> dict:
    """Pas entre tuiles, taille d'une tuile et d'un bloc dans un masque de côté `cote` px, comme le Workbench les
    compte : tuile = pas + 1 px, bloc = pas / num_blk + 1 px (pas_bloc = pas / num_blk), voisins partageant une ligne
    et une colonne."""
    if (cote - 1) % grid_w:
        raise ValueError(f"masque de {cote} px : (côté - 1) n'est pas un multiple de la grille ({grid_w} tuiles)")
    pas = (cote - 1) // grid_w
    if pas % num_blk:
        raise ValueError(f"masque de {cote} px : le pas des tuiles ({pas} px) n'est pas un multiple de {num_blk} blocs")
    return {"cote": cote, "pas": pas, "tuile": pas + 1, "pas_bloc": pas // num_blk, "bloc": pas // num_blk + 1}


def _signature(f: Path) -> str:
    st = f.stat()
    return f"{st.st_size}:{st.st_mtime_ns}"


def _lire(f: Path) -> np.ndarray:
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(f) as im:
        a = np.asarray(im if im.mode == "L" else im.convert("L"))
    return a[::-1]                                   # ligne 0 = sud, comme les tuiles


def scanner(dossier: Path, cache: Path, grid_w: int, num_blk: int, tile_px: int = None, log=print) -> dict:
    """Comptes par bloc et cache des tuiles de chaque masque (recalculés seulement pour les PNG modifiés).
    tile_px n'est plus utilisé (blocs du Workbench, voir l'en-tête) ; gardé pour les appels existants.
    Renvoie {"geo", "surfaces": [noms], "comptes": (S, grid_w, grid_w, num_blk, num_blk) int32 indexé
    [surface, ty, tx, by, bx], "source": {"n_files", "max_mtime"}}."""
    dossier, cache = Path(dossier), Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    fichiers = sorted(dossier.glob("*.png"))
    if not fichiers:
        raise ValueError(f"aucun masque dans {dossier}")
    geo = None
    noms, comptes = [], []
    t0 = time.time()
    for i, f in enumerate(fichiers):
        sig_f, npz = cache / f"{f.stem}.sig", cache / f"{f.stem}.npz"
        sig = f"{_signature(f)}:{grid_w}:{num_blk}:blocs-workbench"
        if sig_f.exists() and npz.exists() and sig_f.read_text() == sig:
            with np.load(npz) as z:
                c, g = z["comptes"], json.loads(str(z["geo"]))
        else:
            m = _lire(f)
            g = geometrie(m.shape[0], grid_w, num_blk)
            p, T, pb = g["pas"], g["tuile"], g["pas_bloc"]
            debuts = (np.arange(grid_w)[:, None] * p + np.arange(num_blk)[None, :] * pb).ravel()   # colonne (tx, bx)
            c = np.zeros((grid_w, grid_w, num_blk, num_blk), np.int32)
            tuiles = {}
            for ty in range(grid_w):
                bande = m[ty * p:ty * p + T]                     # la dernière tuile finit sur la dernière ligne
                if not bande.any():
                    continue
                actif = (bande >= 8).astype(np.int32)
                lignes = np.stack([actif[by * pb:by * pb + pb + 1].sum(0) for by in range(num_blk)])   # (by, N)
                cs = np.concatenate([np.zeros((num_blk, 1), np.int64), np.cumsum(lignes, 1)], 1)
                blocs = cs[:, debuts + pb + 1] - cs[:, debuts]   # (by, tx x bx)
                c[ty] = blocs.reshape(num_blk, grid_w, num_blk).transpose(1, 0, 2)                    # (tx, by, bx)
                for tx in np.nonzero(c[ty].any((1, 2)))[0]:
                    tuiles[f"t{ty}_{tx}"] = bande[:, tx * p:tx * p + T]
            np.savez_compressed(npz, comptes=c, geo=json.dumps(g), **tuiles)
            sig_f.write_text(sig)
            del m
            log(f"[DIAGNOSTIC] masque {f.stem} lu ({len(tuiles)} tuiles peintes, {i + 1}/{len(fichiers)}, "
                f"{time.time() - t0:.0f} s)")
        if geo is None:
            geo = g
        elif g != geo:
            raise ValueError(f"le masque {f.name} n'a pas la taille des autres")
        if c.any():
            noms.append(f.stem)
            comptes.append(c)
    mt = [f.stat().st_mtime for f in fichiers]
    return {"geo": geo, "surfaces": noms, "comptes": np.stack(comptes) if comptes else None,
            "source": {"masques": str(dossier), "n_files": len(fichiers), "max_mtime": round(max(mt), 3)}}


def signature_source(dossier: Path) -> dict:
    """Même signature que scanner()["source"], pour savoir si le scan est périmé."""
    fichiers = list(Path(dossier).glob("*.png"))
    mt = [f.stat().st_mtime for f in fichiers]
    return {"masques": str(dossier), "n_files": len(fichiers), "max_mtime": round(max(mt), 3) if mt else 0.0}


def scan_json(res: dict, grid_w: int, num_blk: int, block_budget, version: int) -> dict:
    """Scan au format de qtre_scan.json (version 2) : mat_ids = indices dans res["surfaces"] (liste écrite dans le
    scan), du plus couvrant au moins couvrant ; coverage_px = pixels de poids non nul dans le bloc."""
    from datetime import datetime
    C = res["comptes"]
    tuiles = []
    for ty in range(grid_w):
        for tx in range(grid_w):
            blocs, actives = [], set()
            for by in range(num_blk):
                for bx in range(num_blk):
                    v = C[:, ty, tx, by, bx] if C is not None else np.zeros(0, np.int32)
                    ids = [int(s) for s in np.argsort(-v, kind="stable") if v[s] > 0]
                    actives.update(ids)
                    blocs.append({"bx": bx, "by": by, "mat_ids": ids, "coverage_px": [int(v[s]) for s in ids]})
            tuiles.append({"tid": ty * grid_w + tx, "tx": tx, "ty": ty,
                           "max_tex_per_block": max(len(b["mat_ids"]) for b in blocs),
                           "n_active_mats": len(actives), "active_mat_ids": sorted(actives), "blocks": blocs})
    bs = res["geo"]["bloc"]
    return {"version": version, "origine": "masques", "generated_at": datetime.now().isoformat(),
            "grid_w": grid_w, "num_blk": num_blk, "block_budget": block_budget, "block_px": bs * bs,
            "tile_px": res["geo"]["tuile"], "surfaces": res["surfaces"], "source": res["source"], "tiles": tuiles}


def poids_tuile(cache: Path, tx: int, ty: int) -> dict:
    """{surface: poids (tuile x tuile, 0 à 1, ligne 0 = sud)} des surfaces peintes dans la tuile, depuis le cache."""
    out = {}
    cle = f"t{ty}_{tx}"
    for npz in sorted(Path(cache).glob("*.npz")):
        with np.load(npz) as z:
            if cle in z.files:
                out[npz.stem] = (z[cle] >> 3).astype(np.float32) / POIDS_MAX
    return out


# ── Images d'inspection d'une tuile (mêmes vues que l'ancien Tile Diagnostic, sans décodage) ─────────────

def _texte(img, t, xy, echelle, couleur, ep):
    import cv2
    cv2.putText(img, t, (xy[0] + 1, xy[1] + 1), cv2.FONT_HERSHEY_SIMPLEX, echelle, (0, 0, 0), ep + 1, cv2.LINE_AA)
    cv2.putText(img, t, xy, cv2.FONT_HERSHEY_SIMPLEX, echelle, couleur, ep, cv2.LINE_AA)


def _surfaces_bloc(poids: dict, bx: int, by: int, pb: int):
    """[(nom, poids du bloc)] des surfaces de poids non nul dans le bloc (pb intervalles, pb + 1 px), de la plus
    couvrante à la moins couvrante."""
    out = []
    for nom, w in poids.items():
        b = w[by * pb:by * pb + pb + 1, bx * pb:bx * pb + pb + 1]
        n = int((b > 0).sum())
        if n:
            out.append((n, nom, b))
    return [(nom, b) for n, nom, b in sorted(out, key=lambda e: -e[0])]


def image_inspect(poids: dict, tx: int, ty: int, num_blk: int, seuil: float, palette: dict, sortie: Path) -> list:
    """Image 800 x 850 de la tuile : couleurs de la palette de la satmap propre pondérées par les poids, et pour chaque
    bloc ses surfaces avec leur couverture (rouge sous le seuil, vert au-dessus de 50 %). Renvoie les lignes du journal."""
    import cv2
    from satmap_propre import entree
    T = next(iter(poids.values())).shape[0]
    pb = (T - 1) // num_blk
    acc, tot = np.zeros((T, T, 3), np.float32), np.zeros((T, T), np.float32)
    for nom, w in poids.items():
        acc += w[..., None] * np.asarray(entree(palette, nom)[0][:3], np.float32)
        tot += w
    img = np.clip(acc / np.maximum(tot, 1e-3)[..., None], 0, 255).astype(np.uint8)[::-1]      # nord en haut
    img = cv2.resize(np.ascontiguousarray(img), (800, 800), interpolation=cv2.INTER_LINEAR)
    cell = 800 // num_blk
    grille = img.copy()
    for i in range(1, num_blk):
        cv2.line(grille, (i * cell, 0), (i * cell, 800), (255, 255, 255), 2)
        cv2.line(grille, (0, i * cell), (800, i * cell), (255, 255, 255), 2)
    img = cv2.addWeighted(img, 0.7, grille, 0.3, 0)
    journal = []
    for by in range(num_blk):
        for bx in range(num_blk):
            lx, ly = tx * num_blk + bx, ty * num_blk + by
            x, y = bx * cell + 10, (num_blk - 1 - by) * cell + 30
            _texte(img, f"{lx},{ly}", (x, y), 0.7, (255, 255, 255), 2)
            y += 25
            for nom, b in _surfaces_bloc(poids, bx, by, pb):
                cov = float((b > 0).mean())
                couleur = (255, 0, 0) if cov < seuil else ((0, 255, 0) if cov > 0.5 else (255, 255, 255))
                _texte(img, f"{nom} {cov * 100:.0f}%", (x, y), 0.35, couleur, 1)
                journal.append(f"  bloc ({bx},{by}) LRS=({lx},{ly})  {nom:<32} {cov * 100:6.1f} %")
                y += 20
    out = np.zeros((850, 800, 3), np.uint8)
    out[:800] = img
    _texte(out, "LEGENDE :", (20, 830), 0.4, (200, 200, 200), 1)
    _texte(out, f"ROUGE < {seuil * 100:.0f}%", (120, 830), 0.4, (255, 0, 0), 1)
    _texte(out, f"BLANC {seuil * 100:.0f}-50%", (300, 830), 0.4, (255, 255, 255), 1)
    _texte(out, "VERT > 50%", (490, 830), 0.4, (0, 255, 0), 1)
    if not cv2.imwrite(str(sortie), cv2.cvtColor(out, cv2.COLOR_RGB2BGR)):
        raise OSError(f"écriture impossible : {sortie}")
    return journal


def image_poids(poids: dict, tx: int, ty: int, num_blk: int, sortie: Path) -> list:
    """Image 800 x 800 : pour chaque bloc, poids moyen (0 à 31, sur les pixels où la surface est présente) et
    couverture de chaque surface. Renvoie les lignes du journal (moyenne, min, max, couverture)."""
    import cv2
    T = next(iter(poids.values())).shape[0]
    pb = (T - 1) // num_blk
    img = np.full((800, 800, 3), 40, np.uint8)
    cell = 800 // num_blk
    for i in range(1, num_blk):
        cv2.line(img, (i * cell, 0), (i * cell, 800), (120, 120, 120), 1)
        cv2.line(img, (0, i * cell), (800, i * cell), (120, 120, 120), 1)
    journal = [f"{'Bloc':<22} {'Surface':<32} {'Moy':>6} {'Min':>6} {'Max':>6} {'Cover':>7}"]
    for by in range(num_blk):
        for bx in range(num_blk):
            lx, ly = tx * num_blk + bx, ty * num_blk + by
            x, y = bx * cell, (num_blk - 1 - by) * cell
            _texte(img, f"{lx},{ly}", (x + 10, y + 22), 0.6, (255, 255, 255), 2)
            y += 45
            for nom, b in _surfaces_bloc(poids, bx, by, pb):
                w = np.round(b * POIDS_MAX)
                a = w[w > 0]
                moy, cov = float(a.mean()), a.size / w.size * 100
                couleur = (0, 255, 0) if moy >= 20 else ((0, 200, 255) if moy >= 10 else (0, 100, 255))
                _texte(img, f"{nom[:14]} w={moy:.0f} ({cov:.0f}%)", (x + 6, y), 0.28, couleur, 1)
                journal.append(f"  ({bx},{by}) LRS=({lx:3d},{ly:3d})  {nom:<32} {moy:6.1f} {a.min():6.0f} "
                               f"{a.max():6.0f} {cov:6.1f}%")
                y += 22
    cv2.rectangle(img, (0, 0), (799, 799), (180, 180, 180), 2)
    if not cv2.imwrite(str(sortie), img):
        raise OSError(f"écriture impossible : {sortie}")
    return journal


# ── Scan d'une zone (masque PNG, blanc = zone, nord en haut) ─────────────────────────────────────────────

def rapport_zone(scan: dict, zone: Path, seuil: float = 0.01) -> str:
    """Rapport texte des blocs du scan couverts par la zone : blocs pleins et limitrophes, surfaces présentes avec
    leur nombre de blocs, blocs au-dessus du budget et blocs avec des surfaces sous le seuil de couverture."""
    import cv2
    m = cv2.imread(str(zone), cv2.IMREAD_GRAYSCALE)
    if m is None:
        raise ValueError(f"masque de zone illisible : {zone}")
    if m.shape[0] != m.shape[1]:
        raise ValueError(f"le masque de zone doit être carré ({m.shape[1]} x {m.shape[0]})")
    gw, nb = scan["grid_w"], scan["num_blk"]
    n = gw * nb
    part = cv2.resize((m > 0).astype(np.float32), (n, n), interpolation=cv2.INTER_AREA)[::-1]   # ligne 0 = sud
    noms, budget, bpx = scan["surfaces"], scan.get("block_budget"), scan["block_px"] or 1
    pleins = limitrophes = 0
    par_surface, trop, faibles = {}, [], []
    for t in scan["tiles"]:
        for b in t["blocks"]:
            lx, ly = t["tx"] * nb + b["bx"], t["ty"] * nb + b["by"]
            f = part[ly, lx]
            if f <= 0:
                continue
            if f >= 0.999:
                pleins += 1
            else:
                limitrophes += 1
            for s in b["mat_ids"]:
                par_surface[s] = par_surface.get(s, 0) + 1
            if budget and len(b["mat_ids"]) > budget:
                trop.append((lx, ly, t["tx"], t["ty"], len(b["mat_ids"])))
            neg = [noms[s] for s, c in zip(b["mat_ids"], b["coverage_px"]) if c / bpx < seuil]
            if neg:
                faibles.append((lx, ly, t["tx"], t["ty"], neg))
    L = [f"[SCAN ZONE] Masque : {zone}",
         f"[SCAN ZONE] {pleins + limitrophes} blocs dans la zone : {pleins} pleins, {limitrophes} limitrophes", "",
         "Surfaces peintes dans la zone (nombre de blocs) :"]
    L += [f"  {noms[s]:<36} {k}" for s, k in sorted(par_surface.items(), key=lambda e: -e[1])]
    L += ["", f"Blocs au-dessus du budget ({budget} textures) : {len(trop)}"]
    L += [f"  LRS2=({lx},{ly}) Tile({tx},{ty}) : {k} textures" for lx, ly, tx, ty, k in trop[:50]]
    L += ["", f"Blocs avec des surfaces sous {seuil * 100:g} % de couverture : {len(faibles)}"]
    L += [f"  LRS2=({lx},{ly}) Tile({tx},{ty}) : {' '.join(neg)}" for lx, ly, tx, ty, neg in faibles[:50]]
    if len(trop) > 50 or len(faibles) > 50:
        L.append("  (50 premiers blocs de chaque liste ; l'export CSV de la carte globale donne tout)")
    return "\n".join(L)


# ── Poids réduits par classe de surface (fonds de carte) ─────────────────────────────────────────────────

def poids_par_classe(dossier: Path, size: int, classer) -> dict:
    """{classe: poids (size x size, 0 à 1, nord en haut)} : somme des masques dont classer(nom) renvoie la classe
    (None = surface ignorée), poids exact (masque >> 3) / 31 ramené à size px."""
    import cv2
    Image.MAX_IMAGE_PIXELS = None
    out = {}
    for f in sorted(Path(dossier).glob("*.png")):
        k = classer(f.stem)
        if k is None:
            continue
        with Image.open(f) as im:
            a = np.asarray(im if im.mode == "L" else im.convert("L"))
        if not a.any():
            continue
        w = cv2.resize((a >> 3).astype(np.float32) / POIDS_MAX, (size, size), interpolation=cv2.INTER_AREA)
        out[k] = out[k] + w if k in out else w
    return {k: np.clip(v, 0, 1) for k, v in out.items()}
