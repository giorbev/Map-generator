# -*- coding: utf-8 -*-
"""
catalog_config.py — Dossier des données de l'utilisateur (mode dev et mode exe PyInstaller).

Depuis le 30/11/2026, MGP n'a plus de catalogue de textures (.emat, middles) : la satmap V2 et l'onglet
Textures ont été retirés (archive _archives/code/2026-11-30_retrait_satmap_v2/). Il reste le dossier des
données et le nom du dossier textures/ des anciens projets (repris tel quel par l'archivage de projet).
"""

import sys
from pathlib import Path

if getattr(sys, 'frozen', False):
    # Mode EXE (PyInstaller) : dossier choisi par l'utilisateur (location.json), par défaut Documents
    from data_location import resolve_data_dir
    USER_DIR = resolve_data_dir()
else:
    # Mode DEV : racine du dépôt (parent de app/)
    USER_DIR = Path(__file__).resolve().parent.parent

# Dossier textures/ d'un projet créé avant le 30/11/2026 (catalog.json, emat/, texture_Middle/)
PROJECT_TEXTURES_SUBDIR = "textures"
