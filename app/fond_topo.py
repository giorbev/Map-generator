# -*- coding: utf-8 -*-
"""
fond_topo.py — Fond de la carte du jeu (topo) à partir de la satmap du projet

L'image sert de « Satellite background image » à SCR_MapEntity : le jeu l'affiche sous la carte
(routes, eau, courbes de niveau, quadrillage par-dessus). Réglages validés sur ZBK (05/11/2026) :

  mer         terrain sous 0 m (altitudes Workbench) recoloré à la couleur exacte de la mer de la
              carte du jeu (RVB 95 126 132, mesurée hors image) : raccord sans couture au bord ;
              transition douce sur 1 m autour de la côte
  terre       satmap, tons moyens éclaircis (gamma), contraste, saturation, voile blanc optionnel
  quais       l'eau du terrain sous les quais et le liseré derrière eux restent à la terre (quais.py)
  taille      multiple de 4 (compression DXT de Workbench : 4097 ou 8193 px sont refusés à l'import)

Import dans Workbench : Import Settings > Color Space = ToSRGB (le défaut ToLinear des textures
« Unspecified » éclaircit toute l'image, gamma ≈ 2,2) Tiled Texture décoché (sinon aucun fond en jeu) et Generate Mips décoché (sinon
la carte n'affiche qu'une version très réduite, environ 1/32).
"""

import time
from pathlib import Path

import numpy as np
from PIL import Image

SEA_RGB = (95, 126, 132)          # mer de la carte du jeu (Reforger 1.9)
DEFAULTS = {"gamma": 0.7, "contrast": 1.2, "saturation": 1.15, "white": 0.12}


def find_satmap(generated_dir: Path):
    """Satmap la plus récente du projet (satmap_v2_textured_*.png), hors fichiers temporaires."""
    cands = [p for p in Path(generated_dir).glob("satmap_v2_textured_*.png") if "temp" not in p.stem]
    return max(cands, key=lambda p: p.stat().st_mtime) if cands else None


def colorer_eau(f, heights, water=None, terrain_size_m=None, sea_rgb=SEA_RGB, log=print, port=None):
    """Mer (terrain sous 0 m) et lacs et rivières à la couleur de la mer du jeu sur l'image f (float, size x size x 3).

    heights : altitudes nord en haut, ou None (rien n'est recoloré) ; port : layer_port.load_port ou None, l'eau
    sous les quais et le liseré derrière eux sont alors laissés à la terre (quais.py, même règle que le fond
    militaire). Renvoie (f, sea_pct, water_ha, quais) ; quais : None, ou {"P", "G", "eau"} (emprises en pixels,
    genres, masque d'eau final) pour dessiner les quais.
    """
    from PIL import ImageFilter
    size = f.shape[0]
    flou = lambda m: np.asarray(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.7)),
                                dtype=np.float32)[..., None] / 255.0          # bords adoucis
    sea_pct, water_ha, quais = 0.0, 0.0, None
    if heights is None:
        log("[TOPO] Altitudes absentes : mer non recolorée")
        return f, sea_pct, water_ha, quais
    from eau_fond import altitudes_fond, eau_du_fond
    h = altitudes_fond(heights, size, "satellite")
    w = np.clip((0.5 - h) / 1.0, 0.0, 1.0)[..., None]           # 0 au-dessus de 0,5 m, 1 sous -0,5 m
    sea_pct = round(float((h < 0).mean()) * 100, 1)
    m = e = None
    if terrain_size_m:
        side = float(terrain_size_m)
        e = eau_du_fond(h, heights, water, port, side, size)
        m = e["lacs"]
        if m is not None:
            water_ha = round(float(m.sum()) * (side / size) ** 2 / 1e4, 1)
    if e is not None and e["P"] is not None:
        P, G, eau, final = e["P"], e["G"], e["eau"], e["final"]
        terre = flou(((eau == 1) & (final == 0)).astype(np.float32))
        w = w * (1.0 - terre)
        if m is not None:
            m = m * (final > 0)
        quais = {"P": P, "G": G, "eau": final}
        log(f"[TOPO] {len(G)} objets de port ; eau sous les quais rendue à la terre : "
            f"{round(float(((eau == 1) & (final == 0)).sum()) * (side / size) ** 2)} m²")
    f = f * (1.0 - w) + np.asarray(sea_rgb, np.float32) * w
    if m is not None:
        a = flou(m)
        f = f * (1.0 - a) + np.asarray(sea_rgb, np.float32) * a
        log(f"[TOPO] Lacs et rivières : {len(water)} formes, {water_ha} ha d'eau")
    return f, sea_pct, water_ha, quais


def generate_fond_topo(satmap_path, heights, output_path, size: int = 4096, gamma: float = DEFAULTS["gamma"],
                       contrast: float = DEFAULTS["contrast"], saturation: float = DEFAULTS["saturation"],
                       white: float = DEFAULTS["white"], sea_rgb=SEA_RGB, water=None, terrain_size_m=None,
                       port=None, log=print) -> dict:
    """Écrit le fond de carte (PNG RGB, nord en haut) ; heights : altitudes nord en haut, ou None (pas de mer).

    water : lacs et rivières (water_layers.load_water()["bodies"]) colorés comme la mer, ou None ;
    terrain_size_m : côté du terrain en mètres (obligatoire avec water et port) ;
    port : layer_port.load_port ou None (eau sous les quais laissée à la terre ; les quais eux-mêmes ne sont pas
    dessinés, ce style ne dessine aucun objet).
    Renvoie {"ok", "path", "size", "sea_pct", "water_ha", "seconds"} ou {"ok": False, "error"}.
    """
    t0 = time.time()
    size = max(4, int(size) // 4 * 4)                       # multiple de 4 (DXT)
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(satmap_path) as im:
        src = im.convert("RGB")
        log(f"[TOPO] Satmap {Path(satmap_path).name} : {src.size[0]} x {src.size[1]} px")
        f = np.asarray(src.resize((size, size), Image.LANCZOS), dtype=np.float32)
    gray = f.mean(axis=2, keepdims=True)
    f = gray + (f - gray) * float(saturation)
    f = 255.0 * np.clip(f / 255.0, 0.0, 1.0) ** float(gamma)    # tons moyens
    f = (f - 140.0) * float(contrast) + 140.0
    f = f * (1.0 - float(white)) + 255.0 * float(white)
    f, sea_pct, water_ha, _ = colorer_eau(f, heights, water, terrain_size_m, sea_rgb, log, port=port)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(f, 0, 255).astype(np.uint8)).save(out)
    secs = round(time.time() - t0, 1)
    log(f"[TOPO] Fond de carte écrit : {out.name} ({size} px, mer {sea_pct} %, {secs} s)")
    return {"ok": True, "path": str(out), "size": size, "sea_pct": sea_pct, "water_ha": water_ha, "seconds": secs}


# ── Config de carte : courbes de niveau (validée en jeu sur ZBK le 05/11/2026) ──
# Hérite de la config plein écran du jeu de base (GUID de Configs/Map/MapFullscreen.conf du jeu) ;
# seuls l'écart des courbes et des maîtresses par couche de zoom, les épaisseurs et la couleur terre
# changent, et la courbe de côte (0 m) est rendue invisible : le jeu la trace en segments grossiers qui
# coupent les baies (vu en jeu sur Zimnitrita le 13/11), le fond dessine déjà une côte précise.
# Jeu de base : 20 / 50 / 100 / 125 m, maîtresses 100 m. Le 5e niveau (16 à 32 km pour 2000 pixels) sert aux cartes
# de 16 km vues en entier. Sommets : le jeu de base masque ceux de moins de 300 m (majeurs à 500 m), à tous les zooms
# (relevé du 24/12/2026) ; seuils abaissés à 1 m et 200 m.
MAP_CONFIG_NAME = "MGP_MapFullscreen_courbes.conf"
MAP_CONFIG = """SCR_MapConfig : "{1B8AC767E06A0ACD}Configs/Map/MapFullscreen.conf" {
 m_LayersConfig SCR_MapLayersBase "{58C8DDC97E580BED}" : "{3CAC09C3E89190F7}Configs/Map/MapLayersDefault.conf" {
  m_aLayers {
   SCR_LayerConfiguration "{54D50001FDCE8F33}" {
    m_fContourDensity 5
    m_fMajorContourDensity 25
   }
   SCR_LayerConfiguration "{54D50001FDAC5B34}" {
    m_fContourDensity 10
    m_fMajorContourDensity 50
   }
   SCR_LayerConfiguration "{54D50001C2EE1562}" {
    m_fContourDensity 20
    m_fMajorContourDensity 100
   }
   SCR_LayerConfiguration "{54D50001C3C8B072}" {
    m_fContourDensity 25
    m_fMajorContourDensity 100
   }
   SCR_LayerConfiguration "{54D50001C383D40C}" {
    m_fContourDensity 50
    m_fMajorContourDensity 250
   }
  }
 }
 m_MapPropsConfig SCR_MapPropsBase "{58C89E75E1BB275D}" : "{AF65563F653FED68}Configs/Map/MapPropsDefault.conf" {
  m_aMapPropConfigs {
   SCR_ContourPropsConfig "{55948AFEC4F12B7D}" {
    m_fContourWidth 1.3
    m_fMajorContourWidth 2.6
    m_LandColor 0.28 0.12 0.05 0.95
    m_CoastalColor 0.202 0.064 0.031 0
   }
   SCR_HillPropsConfig "{570701161AE55C5E}" {
    m_fMajorHillFloorLimit 200
    m_fSignificantHillFloorLimit 1
   }
  }
 }
}
"""


# Murs du .topo (type BT_WALL : murs, clôtures, bordures, glissières confondus) rendus invisibles quand un
# script du mod les dessine lui-même (lignes vectorielles de carte) : surcharge par GUID de l'entrée BT_WALL de
# MapPropsDefault.conf, couleur d'opacité 0. Le fond de carte ne dessine plus les murs (15/11/2026).
MAP_CONFIG_MURS = """   SCR_BuildingPropsConfig "{5592D3961E4DC088}" {
    m_aBuildingTypes {
     SCR_BuildingTypeProps "{5A16C2F7EB6E9ECF}" {
      m_FillColor 0.204 0.204 0.204 0
     }
    }
   }
"""


# Eau intérieure du .topo : couleur opaque, pour cacher les courbes que le jeu trace sur les lacs et rivières (validé
# en jeu le 23/12/2026). Elle doit être celle de l'eau du fond ; le jeu l'attend en valeurs linéaires.
MAP_CONFIG_EAU = """   SCR_WaterBodyPropsConfig "{56F288D9A839B7E1}" {
    m_LandWaterColor %s 1
   }
"""


# Lignes vectorielles de la carte (lignes_carte.py) : module MGP_MapLinesModule (script du mod) ajouté aux modules
# de la config plein écran du jeu de base (entrée d'identifiant nouveau : ajoutée, pas substituée), avec l'index
# des lignes de la carte.
MAP_CONFIG_LIGNES = """ m_aModules {
  MGP_MapLinesModule "{68D002889FB832E0}" {
   m_sIndex "%s"
  }
 }
"""


# Les trois cartes d'un mode de jeu (SCR_MapConfigComponent) : plein écran (Gadget), éditeur (Game Master) et menu
# de réapparition (Spawn). Chacune hérite de sa config du jeu de base ; les objets de couches et de propriétés y ont
# leurs propres identifiants (relevés dans Configs/Map/MapEditor.conf et MapSpawnMenu.conf du jeu de base).
MAP_CONFIGS = {
    # mode: (fichier écrit par MGP, attribut du mode de jeu, config du jeu de base, id des couches, id des propriétés)
    "fullscreen": (MAP_CONFIG_NAME, "m_sGadgetMapConfigPath", "{1B8AC767E06A0ACD}Configs/Map/MapFullscreen.conf",
                   "58C8DDC97E580BED", "58C89E75E1BB275D"),
    "editor": ("MGP_MapEditor_courbes.conf", "m_sEditorMapConfigPath", "{19C76194B21EC3E1}Configs/Map/MapEditor.conf",
               "58C89E71EB05BD95", "58C89E75E0624E84"),
    "spawn": ("MGP_MapSpawnMenu_courbes.conf", "m_sSpawnMapConfigPath", "{418989FA279F1257}Configs/Map/MapSpawnMenu.conf",
              "58C89E706508F123", "58C89E75E31DA817"),
}


def _lineaire(rgb) -> str:
    """Couleur sRVB (0-255) en valeurs linéaires, au format des configs du jeu."""
    v = [c / 255 for c in rgb]
    return " ".join(f"{round(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4, 3):g}" for c in v)


def map_config(masquer_murs: bool = False, index_lignes: str = "", mode: str = "fullscreen", eau_rgb=None) -> str:
    """Texte de la config de carte ; masquer_murs : murs du .topo invisibles (un script du mod les dessine) ;
    index_lignes : ResourceName de l'index des lignes vectorielles (lignes_carte.preparer_confs), "" = sans ;
    mode : fullscreen, editor ou spawn (MAP_CONFIGS) ;
    eau_rgb : couleur de l'eau du fond (sRVB 0-255), None = couleur du jeu de base."""
    txt = MAP_CONFIG
    if mode != "fullscreen":
        _, _, base, couches, props = MAP_CONFIGS[mode]
        _, _, base0, couches0, props0 = MAP_CONFIGS["fullscreen"]
        for a, b in ((base0, base), (couches0, couches), (props0, props)):
            assert txt.count(a) == 1
            txt = txt.replace(a, b)
    if eau_rgb is not None:
        sommets = '   SCR_HillPropsConfig "{570701161AE55C5E}" {'
        assert txt.count(sommets) == 1
        txt = txt.replace(sommets, MAP_CONFIG_EAU % _lineaire(eau_rgb) + sommets)
    if masquer_murs:
        txt = txt.replace('   SCR_ContourPropsConfig "{55948AFEC4F12B7D}" {',
                          MAP_CONFIG_MURS + '   SCR_ContourPropsConfig "{55948AFEC4F12B7D}" {', 1)
    if index_lignes:
        assert txt.endswith("}\n")
        txt = txt[:-2] + MAP_CONFIG_LIGNES % index_lignes + "}\n"
    return txt


def write_map_config(output_dir, masquer_murs: bool = False, index_lignes: str = "") -> Path:
    """Écrit la config de carte des courbes de niveau (MGP_MapFullscreen_courbes.conf) dans output_dir."""
    out = Path(output_dir) / MAP_CONFIG_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(map_config(masquer_murs, index_lignes), encoding="utf-8", newline="\n")
    return out
