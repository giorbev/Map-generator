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
