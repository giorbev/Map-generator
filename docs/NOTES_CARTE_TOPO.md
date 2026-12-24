# MapGeneratorPro : carte topo en jeu

Une mise à jour consacrée au style militaire de l'onglet TOPO : relief plus lisible, et talus, quais et rochers dessinés par le jeu, nets à tous les zooms où ils apparaissent.

## Nouveau
- **Talus et quais dessinés en jeu** : tracés vectoriels calés sur l'eau du fond, coupés sous les routes et les bâtiments.
- **Zones rocheuses** : les grandes zones (1 ha et plus) sont teintées et reçoivent le symbole de rochers du jeu, plus ou moins dense selon le zoom.
- **Installation dans le mod** : essai à blanc, rapport de contrôle, puis écriture avec sauvegarde, Workbench fermé.
- **Trois configs de carte** : carte du joueur, menu de réapparition et Game Master.

## Amélioré
- **Relief** : ombrage à quatre lumières (GDAL), adouci pour effacer les traces de sculpture du terrain.
- **Courbes de niveau** : tous les 2 m au zoom le plus proche, puis 10, 20, 25 et 50 m.
- **Eau** : même tracé dans les trois styles de fond ; les courbes n'apparaissent plus sur les lacs et rivières là où l'eau du `.topo` suit celle du fond.
- **Quais** : position corrigée, échelle des objets prise en compte.
- **Légende** : talus et zones rocheuses ajoutés.

## Performances
- **Fuite corrigée dans le script des lignes** : les tracés retirés de l'écran restaient en mémoire et ralentissaient peu à peu le jeu, même carte fermée. Ils sont maintenant réutilisés.
- **Test de charge sur Zimnitrita** (serveur dédié local, PC puissant) : un fond de 8192 px ne coûte pas plus qu'un fond de 4096 px, et les courbes à 2 m pas plus que celles à 5 m. Les tracés ajoutent 4 à 6 ms par image au deuxième niveau de zoom, 1 ms au plus ailleurs.

## À savoir
- Les configs de carte se règlent sur le mode de jeu de chaque mission. Conflict, qui a ses propres configs, n'est pas encore pris en charge.
- Les sommets s'affichent désormais dès 1 m d'altitude, contre 300 m dans le jeu de base. Sur Zimnitrita, l'export du Workbench les plaçait au mauvais endroit : à vérifier sur votre carte.
- Regénérez le fond avant d'installer les lignes, avec les mêmes cases cochées.
- Si vous avez déjà installé les lignes avec une version de développement, réinstallez-les depuis l'onglet TOPO pour recevoir la correction de la fuite.
- Installation depuis les sources : GDAL et Shapely s'ajoutent aux dépendances.
