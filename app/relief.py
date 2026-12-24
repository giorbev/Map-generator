# -*- coding: utf-8 -*-
"""
relief.py — Estompage du relief des fonds de carte TOPO, calculé par GDAL (gdaldem hillshade multidirectionnel)

Choix de l'équipe du 23/12/2026, sur comparaison au zoom maximal et à 10 km de 5 rendus gdaldem (classique,
multidirectionnel, igor, combined, multidirectionnel 35° exagéré) : le multidirectionnel à 45° lit le mieux les
vallées et les crêtes sans écraser les pentes tournées au nord-est.

  1. les altitudes, fonds marins ramenés à 0 m, sont lissées (gaussienne de LISSAGE mètres) : les coups de pinceau
     de la sculpture du terrain s'effacent, les vraies bosses restent (validé en jeu le 24/12/2026, contre 20 m) ;
  2. les altitudes lissées (grille du terrain) sont ramenées à la taille du fond par gdal.Warp en cubique : pas de
     facettes de la grille de 4 m ;
  3. gdal.DEMProcessing « hillshade » multidirectionnel (Mark 1992 : lumières à 225, 270, 315 et 360°) ;
  4. l'ombrage devient un facteur multiplicatif : plat = 1, ombres jusqu'à 1 - FORCE, pentes au soleil
     éclaircies jusqu'à 1 + LUMIERE.

GDAL : wheel Windows de Christoph Gohlke (voir requirements.txt), absente de PyPI.

  estompage(heights, side, size, altitude=ALTITUDE, lissage=LISSAGE) → facteur (size x size, float32, nord en haut)
"""

import cv2
import numpy as np

ALTITUDE = 45.0      # hauteur de la lumière (degrés)
FORCE = 0.6          # assombrissement maximal des pentes à l'ombre
LUMIERE = 0.12       # éclaircissement maximal des pentes au soleil
LISSAGE = 8.0        # écart-type du lissage des altitudes avant l'ombrage (m), 0 = sans


def _raster(arr, x0, ytop, res):
    """Raster GDAL en mémoire, nord en haut, centre du pixel (0, 0) en (x0, ytop)."""
    from osgeo import gdal
    ds = gdal.GetDriverByName("MEM").Create("", arr.shape[1], arr.shape[0], 1, gdal.GDT_Float32)
    ds.SetGeoTransform((x0 - res / 2, res, 0, ytop + res / 2, 0, -res))
    ds.GetRasterBand(1).WriteArray(arr)
    return ds


def _hillshade(dem, altitude):
    from osgeo import gdal
    out = gdal.DEMProcessing("", dem, "hillshade", format="MEM", computeEdges=True,
                             multiDirectional=True, altitude=float(altitude))
    return out.GetRasterBand(1).ReadAsArray().astype(np.float32)


def estompage(heights, side: float, size: int, altitude: float = ALTITUDE,
              lissage: float = LISSAGE) -> np.ndarray:
    """Facteur d'estompage du relief (size x size, nord en haut) à multiplier sur l'image du fond.

    heights : altitudes de la grille du terrain (n x n, nord en haut, n - 1 mailles sur side mètres) ;
    lissage : écart-type en mètres du lissage gaussien des altitudes, 0 = altitudes brutes.
    """
    from osgeo import gdal
    gdal.UseExceptions()
    H = np.ascontiguousarray(heights, dtype=np.float32)
    cell = float(side) / (H.shape[0] - 1)
    if lissage > 0:
        H = cv2.GaussianBlur(np.maximum(H, 0.0), (0, 0), float(lissage) / cell)
    src = _raster(H, 0.0, float(side), cell)
    dem = gdal.Warp("", src, format="MEM", width=int(size), height=int(size),
                    outputBounds=(0.0, 0.0, float(side), float(side)), resampleAlg="cubic")
    hs = _hillshade(dem, altitude)
    plat = float(_hillshade(_raster(np.zeros((8, 8), np.float32), 0.0, 0.0, 1.0), altitude)[4, 4])
    rel = hs / max(plat, 1.0)
    clair = np.clip((rel - 1.0) / max(255.0 / plat - 1.0, 1e-3), 0.0, 1.0)
    return np.where(rel < 1.0, 1.0 - FORCE * (1.0 - rel), 1.0 + LUMIERE * clair).astype(np.float32)
