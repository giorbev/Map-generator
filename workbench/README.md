# Scripts Workbench de MGP

`MG_ExportCarteApi.c` : fonction `MG_ExportCarte` de l'API réseau du Workbench (lecture seule). Elle écrit les routes
(courbe exacte, largeur), les bâtiments (rectangle orienté) et les autres formes du monde ouvert dans un fichier texte
que la topo réaliste de MGP lit à la place du `.topo` (voir `app/carte_workbench.py`). Écrite d'après
`MG_ExportEntitiesApi.c` de Ben (Reforger Mapper, licence MIT).

Installation : copier le fichier dans l'addon Workbench « Mapgenerator » de Reforger Mapper
(`Documents/My Games/ArmaReforgerWorkbench/addons/Mapgenerator/Scripts/WorkbenchGame/MapGen/`), charger cet addon
avec le monde (dépendance du projet, à retirer avant une publication), activer l'API réseau du Workbench, puis
onglet Satmap > Topo, style réaliste, « Exporter du Workbench ». Le Workbench demande d'autoriser l'écriture
du fichier (« Script Authorization Required ») : répondre Yes.

`MG_SondeEmatApi.c` : fonction `MG_SondeEmat` (lecture seule). Requête `{"emat": "{GUID}chemin.emat"}` ; réponse :
la classe du shader et toutes les variables du matériau, telles que le Workbench les décrit (même code que
`GetResourceInfo` de BI, `MaterialResourceInfo`, mais sans exiger de `.meta`, absent des fichiers du jeu empaquetés).
Champs utiles pour la palette de la satmap : `BCRMiddleMap` (texture middle), `MiddleColor` et `Color` (teintes),
`SatMapBlend` / `SatMapBrightness`, `ScaleUV` / `MiddleScaleUV`, `ClutterConfig`. Même installation que ci-dessus,
dans `Scripts/WorkbenchGame/MapGen/` : les fonctions réseau ne compilent pas dans `Scripts/Game` (type
`NetApiHandler` inconnu), où l'addon ne garde que ses 3 entités.

`MG_SondeTerrainApi.c` : fonction `MG_SondeTerrain` (lecture seule, marche sur un monde verrouillé). Requête `{}` ;
réponse : les variables des entités terrain du monde ouvert, par le même sérialiseur que `MG_SondeEmat`. Sert à lire
les distances d'affichage des textures de près et de mi-distance (`CloseDistanceMax`, `MiddleDistanceMax` et leurs
fondus) : au-delà, le jeu n'affiche plus que la satmap. Même installation, dans `Scripts/WorkbenchGame/MapGen/`.
