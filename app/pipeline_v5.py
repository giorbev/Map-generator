"""
pipeline_v5.py — restes de l'ancien moteur de génération (retiré le 18/11/2026, archivé le 01/12/2026 dans
_archives/code/2026-12-01_retrait_decodeurs avec ses lectures des .ttile) :
  load_heightmap_asc  lecture d'une heightmap .asc ou GeoTIFF du projet (altitudes, pas en m)
  module_normalize    normalisation des masques par soustraction progressive (biomes climatiques)
"""

from pathlib import Path
from typing import Tuple

import numpy as np


def load_heightmap_asc(asc_path: Path) -> Tuple[np.ndarray, float]:
    asc_path = Path(asc_path)
    suffix = asc_path.suffix.lower()

    SUPPORTED = {'.asc', '.tif', '.tiff'}
    if suffix not in SUPPORTED:
        raise ValueError(
            f"Format '{suffix}' non supporté. Formats acceptés : .asc, .tif, .tiff\n"
            f"PNG 16-bit non supporté (pas de métadonnées altitude)."
        )

    # ── GeoTIFF ──────────────────────────────────────────────────────────────
    if suffix in ('.tif', '.tiff'):
        try:
            import rasterio
        except ImportError:
            raise ImportError("rasterio requis pour lire les GeoTIFF : pip install rasterio")

        with rasterio.open(asc_path) as src:
            dem = src.read(1).astype(np.float32)
            cellsize = src.res[0]  # résolution X en mètres
            nodata = src.nodata
            if nodata is not None:
                dem[dem == nodata] = np.nan
            nrows, ncols = dem.shape

        print(f"[1/9] Chargement heightmap (GeoTIFF): {asc_path.name}")
        print(f"       {nrows}×{ncols} px, cellsize={cellsize}m")
        print(f"       Altitude: {np.nanmin(dem):.1f}m -> {np.nanmax(dem):.1f}m")
        return dem, cellsize

    # ── ASC ──────────────────────────────────────────────────────────────────
    with open(asc_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    header = {}
    for line in lines[:10]:
        parts = line.strip().split()
        if len(parts) == 2:
            try:
                header[parts[0].lower()] = float(parts[1])
            except ValueError:
                pass
    ncols    = int(header.get('ncols', 0))
    nrows    = int(header.get('nrows', 0))
    cellsize = header.get('cellsize', 4.0)
    nodata   = header.get('nodata_value', -9999.0)

    dem = np.loadtxt(asc_path, skiprows=6, dtype=np.float32)
    dem[dem == nodata] = np.nan

    print(f"[1/9] Chargement heightmap (ASC): {asc_path.name}")
    print(f"       {nrows}×{ncols} px, cellsize={cellsize}m")
    print(f"       Altitude: {np.nanmin(dem):.1f}m -> {np.nanmax(dem):.1f}m")
    return dem, cellsize


def module_normalize(masques, mask_config):
    """
    Normalisation par soustraction progressive.

    Les masques s'appliquent dans l'ordre de priorité.
    Chaque masque ne prend que les pixels non encore attribués par les masques précédents.
    → Budget 6 slots garanti par construction (un pixel = un seul masque).
    """
    print("[6/9] Normalisation par soustraction...")
    priority_names = [cfg[0] for cfg in mask_config if cfg[0] in masques]

    first = next(iter(masques.values()))
    h, w  = first.shape

    # Masque des pixels déjà attribués
    attribue = np.zeros((h, w), dtype=bool)

    normalized = {}
    for name in priority_names:
        raw = masques[name].copy()
        # N'activer que les pixels non encore attribués
        raw[attribue] = 0.0
        # Marquer les pixels actifs de ce masque comme attribués
        actif = raw > 0
        attribue |= actif
        normalized[name] = raw

    # Conserver les masques hors priorité inchangés (ne participent pas à la soustraction)
    for name in masques:
        if name not in normalized:
            normalized[name] = masques[name]

    n_attribues = int(attribue.sum())
    pct = n_attribues / (h * w) * 100
    print(f"       Soustraction : {len(priority_names)} masques, {n_attribues:,} px attribués ({pct:.1f}%)")
    return normalized
