# -*- coding: utf-8 -*-
"""
altitudes_jeu.py — Altitudes du terrain telles que le jeu les utilise, depuis <Terrain>/.Data/<préfixe>N.ttile

Le jeu (et le serveur) lisent le chunk HGHT des .ttile : (n × n) entiers u16 petit-boutistes par tuile
(n = 129 pour des tuiles de 4 blocs de 32 mailles), lignes dans le sens des Z croissants ; les tuiles voisines
partagent leur bord. Altitude = valeur × height_scale + height_offset, lus dans le chunk HEAD du .terr
(terrain_terr_reader.read_head_from_terr). Entre les points, le jeu découpe chaque maille en deux triangles.

Les .bterr de .EditorData (bterr_reader) sont la copie de l'éditeur : ils peuvent différer du jeu (relevés de
10 et 12/2026 : jusqu'à 54 cm sur une tuile retouchée, 12,8 m le long des routes modelées).

Placement des tuiles et sens nord en haut comme bterr_reader.load_workbench_heights.

  load_game_heights(data_dir, terr_file, tile_prefix, grid_w, num_blk) → altitudes (nord en haut, m) ou None
"""

from pathlib import Path

import numpy as np

from lrs2_parser import get_tile_coords_from_lrs2, parse_iff_chunks
from terrain_terr_reader import read_head_from_terr


def read_hght(path):
    """(n × n) valeurs u16 brutes du chunk HGHT d'un .ttile et données de son chunk LRS2, ou (None, None)."""
    b = Path(path).read_bytes()
    chunks = parse_iff_chunks(b)
    if "HGHT" not in chunks:
        return None, None
    off, size = chunks["HGHT"]
    n = int(round((size // 2) ** 0.5))
    if n * n * 2 != size:
        return None, None
    lrs2 = b[chunks["LRS2"][0]:chunks["LRS2"][0] + chunks["LRS2"][1]] if "LRS2" in chunks else b""
    return np.frombuffer(b, "<u2", count=n * n, offset=off).reshape(n, n), lrs2


def load_game_heights(data_dir, terr_file, tile_prefix: str, grid_w: int, num_blk: int, log=print):
    """Altitudes complètes du jeu (nord en haut, mètres, float32), ou None si plus de 1 % des tuiles manquent.

    Une tuile absente ou illisible laisse un trou à l'altitude 0 m.
    """
    head = read_head_from_terr(terr_file)
    scale, offset = float(head["height_scale"]), float(head["height_offset"])
    data_dir = Path(data_dir)
    raw, n, missing = None, None, 0
    for tid in range(grid_w * grid_w):
        f = data_dir / f"{tile_prefix}{tid}.ttile"
        h, lrs2 = read_hght(f) if f.exists() else (None, None)
        coords = get_tile_coords_from_lrs2(lrs2, grid_w, num_blk) if h is not None else None
        if coords is None:
            missing += 1
            continue
        if raw is None:
            n = h.shape[0]
            raw = np.full((grid_w * (n - 1) + 1,) * 2, np.nan, np.float32)
        if h.shape[0] != n:
            missing += 1
            continue
        tx, ty = coords
        raw[ty * (n - 1):ty * (n - 1) + n, tx * (n - 1):tx * (n - 1) + n] = h
    if raw is None or missing > grid_w * grid_w * 0.01:
        if missing:
            log(f"[TERRAIN] Altitudes du jeu incomplètes ({missing} tuiles .ttile manquantes)")
        return None
    if missing:
        log(f"[TERRAIN] {missing} tuiles .ttile manquantes (altitude 0 m à leur place)")
    heights = raw * np.float32(scale) + np.float32(offset)
    heights[np.isnan(heights)] = 0.0
    return heights[::-1].copy()
