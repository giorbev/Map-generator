# Textures_ArmaReforger

**Depuis le 30/11/2026, Map Generator Pro ne livre aucun fichier de Bohemia Interactive** : ni `.emat`, ni
middles (images tirées des textures du jeu). `vanilla_base/` a été supprimé du dépôt et de l'exe
(`tools/build_vanilla_base.py` archivé dans `_archives/code/2026-11-30_retrait_vanilla_base/`). Les anciennes
releases qui les contenaient restent telles quelles.

La satmap propre (onglet Satmap > SATMAP PROPRE : masques officiels du Workbench + palette
`data/satmap_propre/palette.json`) n'a besoin d'aucun de ces fichiers. Seule la satmap V2, temporaire, utilise
encore des middles : sans eux, elle passe en couleurs unies.

## Structure

```
Textures_ArmaReforger/
├── README.md
└── Textures/                    ← dossier modèle, copié dans chaque nouveau projet
    ├── biomes_presets.json      presets de l'onglet Generation — suivi par Git
    ├── catalog.json             créé vide au premier lancement — ignoré par Git
    ├── emat/                    vide au premier lancement — ignoré par Git
    ├── texture_Middle/          vide au premier lancement — ignoré par Git
    └── .initialized             marqueur de premier lancement — ignoré par Git
```

`emat/`, `texture_Middle/` et `catalog.json` ne contiennent que les **copies personnelles** de l'utilisateur
(par exemple des `.emat` copiés dans son mod depuis le Workbench) : elles restent sur sa machine et ne vont
jamais dans le dépôt ni dans l'exe.

## Emplacements

Définis dans `catalog_config.py` :

| Élément | Développement | Exe |
|---|---|---|
| Dossier modèle (`TEXTURES_USER_DIR`) | `<dépôt>/data/Textures_ArmaReforger/Textures/` | `Documents/MapGeneratorPro/data/Textures_ArmaReforger/Textures/` |
| Textures d'un projet (`get_project_textures_dir`) | `<dépôt>/data/projects/<projet>/textures/` | `Documents/MapGeneratorPro/data/projects/<projet>/textures/` |

Le dossier modèle sert aussi de **référence** à la synchronisation : un `.emat` de l'addon qui porte le nom
d'un `.emat` présent dans le modèle est une surcharge (Workbench n'y enregistre que les propriétés
modifiées) et est fusionné avec cette copie. Sans copie, le `.emat` de l'addon est pris tel quel.

## Rôle de chaque élément

| Élément | Écrit par | Lu par |
|---|---|---|
| `catalog.json`, `emat/`, `texture_Middle/` | `_init_first_launch` (vides), puis l'utilisateur (copies personnelles) | copie vers `<projet>/textures/` (`ensure_project_textures`), référence de la synchronisation |
| `biomes_presets.json` | édition manuelle | onglet Generation (`apply_biome_preset`) |

Dans un projet, `catalog.json` est écrit par la synchronisation (`textures_sync.py`). Clés d'une entrée :
`provenance` (vanilla / custom / override / system), `parent`, `middle_bcr`, `middle_source`
(vanilla / projet / addon_image / addon_edds / manual), `manual`, `tiling_scale`, `avg_color`, `tint`,
`tint_srgb`, `color_raw`, `middle_color_raw`, `source`, `role`, `resolved`, `resolved_date`.
`provenance` : `custom` (.emat dans l'addon), `override` (dans l'addon et dans le modèle), `system`
(moteur), `vanilla` (hors de l'addon : jeu de base ou mod dépendant).

## Ajouter une texture

- **Texture custom d'un projet** : la peindre dans Workbench, puis onglet Satmap > Textures > Synchroniser.
  Le `.emat` et son middle (image source à côté du `.edds` dans l'addon, sinon `.edds` décodé) sont copiés
  dans le projet. Si le middle est introuvable (texture du jeu de base hors de l'addon), « Choisir… ».
- **Couleur d'une surface pour la satmap propre** : onglet SATMAP PROPRE, tableau des couleurs (enregistré
  dans `<projet>/satmap_propre_palette.json`).

## Points connus

- **Entrée sans .emat** : `default.emat` (texture par défaut de Workbench, utilisée par ZBK). Ne pas ajouter
  `default.emat` dans `emat/` : il n'a pas de `BCRMiddleMap`.
