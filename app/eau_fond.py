# -*- coding: utf-8 -*-
"""
eau_fond.py — Eau des fonds de carte TOPO, commune aux trois styles (satellite, militaire, satellite réaliste)

Un seul calcul de l'eau dessinée sur le fond, pour que les lignes vectorielles de la carte (talus, quais) se
calent exactement sur le fond installé :

  mer      terrain sous 0 m
  lacs     lacs et rivières des .layer (water_layers.water_mask)
  quais    l'eau sous les quais, le liseré derrière eux et les petites flaques voisines rendus à la terre (quais.py)

Les altitudes sont ramenées à la taille du fond avec la méthode propre à chaque style (OpenCV pour le militaire,
PIL pour les deux styles satellite) : les deux méthodes ne donnent pas les mêmes pixels au bord de l'eau.

  altitudes_fond(heights, size, style)                  → altitudes (size x size, float32, nord en haut)
  eau_du_fond(h, heights, water, port, side, size)      → {"mer", "lacs", "eau", "final", "P", "G"}
"""

import cv2
import numpy as np
from PIL import Image

STYLES = ("satellite", "militaire", "realiste")


def altitudes_fond(heights, size: int, style: str) -> np.ndarray:
    """Altitudes (nord en haut) ramenées à size x size pixels comme le fait le style donné."""
    if style not in STYLES:
        raise ValueError(f"Style de fond inconnu : {style}")
    H = np.asarray(heights, dtype=np.float32)
    if style == "militaire":
        return cv2.resize(H, (size, size), interpolation=cv2.INTER_LINEAR)
    return np.asarray(Image.fromarray(H).resize((size, size), Image.BILINEAR))


def eau_du_fond(h, heights, water, port, side: float, size: int) -> dict:
    """Masques d'eau du fond.

    h : altitudes_fond(heights, size, style) ; heights : altitudes d'origine (nord en haut) ;
    water : water_layers.load_water()["bodies"] ou None ; port : layer_port.load_port ou None ;
    side : côté du terrain (m).
    Renvoie {"mer" (bool), "lacs" (bool ou None), "eau" (uint8, avant les quais), "final" (uint8, eau dessinée),
    "P", "G" (emprises des objets de port en pixels et genres, quais.emprises, ou None)}.
    """
    mer = h < 0
    lacs = None
    if water:
        from water_layers import water_mask
        lacs = water_mask(water, heights, float(side), size)
    eau = (mer if lacs is None else (mer | lacs)).astype(np.uint8)
    P = G = None
    final = eau
    if port is not None and len(port["genre"]):
        from quais import emprises, retirer_eau
        P, G = emprises(port, eau, float(side), size)
        final = retirer_eau(eau.copy(), P, G, float(side) / size)
    return {"mer": mer, "lacs": lacs, "eau": eau, "final": final, "P": P, "G": G}
