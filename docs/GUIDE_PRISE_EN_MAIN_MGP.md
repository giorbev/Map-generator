# Guide de prise en main — Map Generator Pro

Ce guide décrit un premier parcours, depuis une heightmap jusqu'aux masques de terrain et aux satmaps. Les noms entre guillemets reprennent les boutons et onglets de l'application.

## 1. À quoi sert MGP ?

Map Generator Pro (MGP) accompagne la création d'un terrain pour **Arma Reforger**. Il analyse une heightmap, propose des classes de texture de sol à partir du relief, génère des masques et peut produire des images de satmap.

MGP ne sculpte pas le terrain et ne peint pas directement les tuiles dans le Workbench. L'intégration des masques générés dans le terrain se fait ensuite dans le Terrain Tool du Workbench.

## 2. Préparer les fichiers

Avant de créer le projet, réunissez :

- **La heightmap finale**, de préférence exportée du Workbench en `.asc`. C'est le format utilisé par l'Atlas métrique, la génération des biomes et l'ombrage de la satmap.
- **Le projet du Workbench** correspondant à cette heightmap : l'addon du monde et son terrain. Il doit contenir les données du terrain, notamment `.Data`, `.EditorData` et les tuiles `.ttile`.
- **Les données de grille du Workbench** (« General Info »), qui serviront à configurer le nombre et la taille des tuiles.

Des fichiers PNG/TIF peuvent être proposés dans le sélecteur de heightmap de l'interface, mais les fonctions d'analyse et de génération de relief utilisent la heightmap `.asc`. Si vous n'avez qu'une image, exportez une heightmap `.asc` depuis le Workbench avant de continuer.

Facultatif : préparez aussi une satmap de référence, un masque d'exclusion PNG ou des masques `Flow` et `Deposit` exportés depuis Gaea.

> **Important :** la heightmap et le monde Workbench doivent décrire le même terrain et la même emprise. Si la heightmap change, relancez son analyse dans l'Atlas métrique avant de générer les masques.

## 3. Créer le projet MGP

1. Lancez MGP et ouvrez l'écran **Projets**.
2. Saisissez un nom de projet et, si vous le souhaitez, un auteur et une description.
3. Cliquez sur **Créer le projet**. MGP crée le projet et l'ouvre.
4. Repérez le dossier de données affiché sur l'écran **Projets** : il contient les projets MGP. Le dossier du projet contiendra notamment `inputs/` pour les sources et `outputs/` pour les résultats.

Pour reprendre un projet existant, utilisez **Parcourir un projet existant** ou importez sa sauvegarde `.mgp.zip`.

## 4. Relier le projet au terrain du Workbench

Ouvrez **Terrain → Chemins & fichiers**.

### Heightmap et sources

1. Dans **Heightmap**, cliquez sur **Parcourir** et choisissez le fichier `.asc` final. MGP en copie une version dans `inputs/` du projet.
2. Facultativement, sélectionnez une satmap, un masque d'exclusion ou les masques Gaea `Flow` et `Deposit` dans leurs cartes respectives.

### Dossiers du Workbench

3. Dans **Addon Reforger**, sélectionnez le dossier de l'addon contenant le monde. Choisissez le dossier de l'addon, pas le dossier général de tous les addons.
4. Dans **Data Dir**, sélectionnez le dossier `.Data` du terrain correspondant. Le dossier voisin `.EditorData` est également nécessaire à plusieurs vérifications de fichiers.

Les chemins vers l'addon et `.Data` sont propres à l'ordinateur : configurez-les pour chaque installation MGP ou nouvel ordinateur.

### Grille du terrain

5. Ouvrez le monde correspondant dans Reforger Workbench. Dans les informations du terrain (**Terrain → General Info**), copiez le texte complet.
6. Revenez dans MGP, collez ce texte dans **Workbench — General Info**, puis cliquez sur **Apply Reforger grid**.
7. Vérifiez que la grille, le nombre de blocs par tuile et l'échelle affichés correspondent au monde ouvert. Le texte complet est important : MGP y lit notamment les dimensions des tuiles et de la Surface Map.
8. Choisissez le **Budget textures par bloc** (5 ou 7) correspondant à la configuration visée dans le jeu. Ce choix active les analyses de tuiles et sert à limiter les masques générés.

## 5. Analyser et visualiser le terrain

Dans **Terrain** :

1. Ouvrez l'onglet **Atlas métrique**.
2. Cliquez sur **Analyser la heightmap** et attendez la fin du calcul. MGP calcule les altitudes, les pentes et les paramètres de terrain nécessaires à la génération.
3. Si vous remplacez ou modifiez la heightmap, relancez cette analyse.
4. L'onglet **Visualisation** permet de produire une carte hypsométrique en PNG, avec éventuellement ombrage et enrichissement morphologique. C'est une visualisation du relief, distincte des masques de matériaux.

## 6. Générer les masques d'un biome

Ouvrez **Generation**. La génération actuelle utilise des **biomes climatiques**.

### Biomes disponibles

Chaque biome définit des classes et des règles différentes pour répartir les surfaces sur le relief :

| Biome | Aspect recherché |
|---|---|
| **Tempéré océanique** | Plages et galets près de la côte, landes et forêts sur les pentes douces, alpages en altitude, roche sur les pentes raides. |
| **Méditerranéen** | Herbe sèche, garrigue et maquis selon l'exposition, pinèdes et roche exposée. |
| **Montagnard alpin** | Étagement du bas vers les sommets : forêts, conifères, alpages, éboulis, parois et neige. |
| **Glaciaire** | Neige, névés, glace, moraines, éboulis et toundra ; taïga dans certains creux. |
| **Boréal (taïga)** | Taïga, toundra et éboulis, avec marais et tourbières dans les zones humides. |
| **Désertique** | Sable, reg (plaine de graviers), hamada (plateau rocheux), roche, lits d'oued et oasis. |

### Comment le biome s'adapte à la carte

Un biome n'est pas une image prédéfinie : MGP recalcule ses masques à partir de la heightmap analysée du projet. Les règles combinent les signaux du terrain, notamment l'altitude (aussi exprimée relativement aux altitudes de la carte), la pente, l'exposition au soleil, les creux et bosses, l'écoulement de l'eau et la distance à la côte. Chaque profil utilise ces signaux différemment ; par exemple, le profil montagnard place ses étages selon l'altitude et le froid relatif, tandis que le méditerranéen distingue davantage les versants ensoleillés.

Vous pouvez donc essayer plusieurs biomes sur **la même carte** : ils partent de la même heightmap, mais produisent des répartitions différentes. MGP ne lit pas une carte météo et ne devine pas automatiquement le climat réel de la région. Le nom du biome est un point de départ à valider avec l'aperçu. Sur une carte trop plate pour un profil montagnard, par exemple, les classes de haute montagne peuvent occuper peu de place ou pas du tout.

Pour ajuster le résultat, choisissez un profil, calculez l'aperçu, puis examinez la carte et les pourcentages par classe dans l'onglet **Textures**. Ajustez les réglages exposés dans **Paramètres** (par exemple la limite de neige ou l'étendue des marais selon le biome), puis recalculez l'aperçu. Les réglages sont propres au projet et au biome sélectionné. Si vous modifiez la heightmap, relancez d'abord l'analyse de l'Atlas métrique.

### Textures vanilla et textures personnalisées

Les classes de biome sont génériques ; elles doivent ensuite être associées aux surfaces réellement présentes dans le terrain Workbench du projet. Les suggestions de MGP privilégient une texture vanilla proche lorsqu'elle existe dans le terrain, puis essaient de proposer une texture d'après son nom. **Une suggestion est seulement indicative** : vérifiez que son apparence convient à la classe.

Une texture non vanilla (addon ou texture personnalisée) peut être utilisée si elle est déjà déclarée comme surface du terrain dans le `.terr` ouvert dans Workbench. Pour qu'elle apparaisse dans la liste de MGP :

1. Ajoutez et configurez la surface dans le terrain avec le Workbench, puis enregistrez le monde.
2. Ouvrez ce monde et ce terrain dans le Workbench et vérifiez les chemins de l'addon dans MGP.
3. Dans **Satmap → Satmap propre**, cliquez sur **Exporter du Workbench**. Cette opération actualise dans le projet la liste des surfaces du terrain ; elle n'oblige pas à générer une satmap.
4. Revenez dans **Generation → Textures** et associez la nouvelle surface à la classe voulue. Si elle n'apparaît toujours pas, vérifiez que le bon monde/terrain est ouvert et que la Net API répond sur le bon port, puis relancez l'export.

Si une classe n'a pas de texture adaptée dans le terrain, choisissez une surface voisine déjà présente ou ajoutez d'abord une vraie surface au terrain. Laisser la classe sans texture n'invente pas de matériau : MGP exporte un masque nommé `manquant_…`, qui ne pourra pas être utilisé comme texture tant qu'une surface correspondante n'aura pas été créée et associée.

1. Dans **1. Biome**, choisissez le biome adapté au terrain.
2. Dans **2. Paramètres**, examinez ou ajustez les réglages du biome. Vous pouvez les réinitialiser avec **Réinitialiser**.
3. Dans **3. Textures**, associez chaque classe du biome (par exemple sol, roche ou sable) à une surface disponible dans le terrain du projet. Les classes associées à la même surface sont fusionnées à l'export.
4. Dans **4. Baking**, cliquez sur **Calculer l'aperçu**. Vérifiez les zones colorées, les classes et l'indication de budget.
5. Revenez aux paramètres ou aux textures si nécessaire, puis recalculez l'aperçu.
6. Quand le résultat vous convient, cliquez sur **Exporter les masques**.

Les masques sont exportés en PNG 16 bits dans :

```text
<dossier du projet MGP>/outputs/masks/biome_<nom_du_biome>/
```

L'export produit les fichiers, mais ne les applique pas au terrain Workbench. Importez-les dans le Terrain Tool du Workbench, vérifiez le résultat dans le monde, puis sauvegardez le terrain. Consultez l'aide du Workbench pour les commandes d'import adaptées à votre version.

À l'import, respectez l'ordre numérique des fichiers (`01_…`, `02_…`, etc.) : l'ordre des masques influence le rendu. Le fichier `00_LISEZMOI_import.txt` dans le dossier d'export récapitule cet ordre, les surfaces associées et les éventuelles classes sans texture.

## 7. Utiliser Tile Diagnostic

**Tile Diagnostic** vérifie les masques actuellement peints dans le terrain Workbench et les fichiers du terrain. Il ne remplace pas l'import des masques générés par MGP.

### Préparer le diagnostic

1. Après avoir appliqué les masques dans le Workbench, enregistrez le monde et laissez-le ouvert sur le bon terrain.
2. Dans **Satmap → Satmap propre**, exportez les masques du Workbench (voir l'étape suivante). Le diagnostic utilise ce même export.
3. Dans **Terrain**, vérifiez que la grille et le budget de 5 ou 7 sont configurés.

### Carte globale et inspection

4. Dans **Tile Diagnostic → Carte globale**, cliquez sur **Scanner toutes les tuiles**.
5. Consultez la carte en mode **Budget de textures** pour repérer les blocs à la limite ou en dépassement. Le mode **Slots négligeables** aide à repérer les textures présentes en très faible proportion.
6. Cliquez sur un bloc pour voir ses détails. Utilisez ensuite **Inspecter cette tuile**, ou l'onglet **Inspect tuile**, pour afficher la couverture des surfaces ou leurs poids.
7. Les autres onglets permettent de scanner une zone définie par un masque PNG blanc/noir, de vérifier la santé des tuiles et d'inspecter l'inventaire des fichiers.

Le scan est une analyse des masques exportés ; il ne peint et ne corrige pas le terrain. Réexportez les masques et relancez le scan après une modification de peinture dans le Workbench.

## 8. Générer et importer la Satmap du monde Reforger

La **Satmap propre** sert à créer l'image de **Satellite Texture du terrain dans le monde Reforger**. Le résultat est destiné à être importé dans le Workbench comme satmap du terrain ; ce n'est pas seulement un aperçu dans MGP. Elle colore les surfaces réellement peintes dans le Workbench. Elle ne lit pas les textures du jeu : elle utilise les masques exportés par le Workbench, une palette de couleurs et, pour la variante ombrée, la heightmap du projet.

### Connecter MGP au Workbench

1. Laissez le Workbench ouvert sur le monde et le terrain correspondant au projet MGP.
2. Activez la **Net API** dans les options du Workbench. Le port par défaut dans MGP est `5775`.
3. Dans **Terrain → Chemins & fichiers**, collez également le **General Info** complet si ce n'est pas déjà fait : MGP en lit la résolution de la satmap et la taille du monde.
4. Dans **Satmap → Satmap propre**, vérifiez le port Net API et l'index du terrain. L'index initial est `0` ; modifiez-le si le monde ouvert contient plusieurs terrains.

### Exporter les masques et générer les images

5. Vérifiez le dossier de masques indiqué par MGP, puis cliquez sur **Exporter du Workbench**. Sur un grand terrain, l'export peut prendre plusieurs minutes.
6. Si le Workbench demande l'autorisation **Script Authorization Required** pour `ExportSurfaceMasks`, acceptez-la. Attendez la confirmation de fin dans MGP avant de générer.
7. Vérifiez la liste des surfaces peintes et leurs couleurs. Vous pouvez enregistrer des ajustements de couleur ; les textures personnalisées peuvent proposer **Couleurs des textures custom**.
8. Cliquez sur **Générer les 2 satmaps**.

Les fichiers sont placés dans :

```text
<dossier du projet MGP>/outputs/satmap_propre/
```

- `satmap_propre_plat.png` : version sans ombrage, référence recommandée.
- `satmap_propre_relief.png` : version avec léger ombrage, si une heightmap `.asc` est configurée.

### Importer la Satmap propre dans le monde

1. Dans le Workbench, utilisez la fonction d'import de satmap du terrain concerné et sélectionnez le PNG généré dans `outputs/satmap_propre/`. La version **plate** est recommandée : les satmaps du jeu n'ont pas besoin d'ombrage, car le moteur éclaire déjà le relief.
2. Pendant l'import, laissez **In linear color space** décoché.
3. Vérifiez que l'image importée est bien utilisée comme **Satellite Texture** du terrain, puis enregistrez le monde dans le Workbench.
4. Si vous modifiez les surfaces peintes, réexportez leurs masques depuis MGP et régénérez la satmap avant de la réimporter.

La taille des images est déterminée par les informations **General Info** du Workbench. Ne confondez pas cette satmap du terrain avec **Topo** : Topo produit un fond distinct pour la carte affichée en jeu.

Si les masques viennent d'être exportés, attendez la fin de l'export avant de lancer la génération ; MGP refuse les exports incomplets ou encore en cours.

## 9. Autres outils de l'onglet Satmap

L'onglet **Satmap** contient aussi des outils différents de **Satmap propre** :

- **Carte 2D** : aperçu du relief du terrain Workbench, avec options de végétation et d'eau.
- **Topo** : génération du fond de carte du jeu à partir de la satmap du projet ; plusieurs styles et résolutions sont disponibles.
- **Eau** : analyse des lacs et rivières issus du monde.

Ces outils dépendent des chemins de l'addon et de `.Data` configurés dans **Terrain**. Certains exports nécessitent le Workbench ouvert et l'accès à sa Net API.

## 10. Dépannage rapide

| Symptôme | Vérification |
|---|---|
| « Heightmap non configurée » ou analyse impossible | Sélectionnez une heightmap `.asc` dans **Terrain → Chemins & fichiers**. |
| Aperçu du biome refusé après un changement de heightmap | Relancez **Terrain → Atlas métrique → Analyser la heightmap**. |
| Grille ou taille incohérente | Ouvrez le bon monde dans le Workbench et recollez son **General Info** complet. |
| Workbench injoignable | Laissez le Workbench ouvert, vérifiez que la Net API est activée et que le port MGP correspond au port configuré dans Workbench. |
| Aucun masque disponible pour le diagnostic ou la Satmap propre | Exportez d'abord les masques du Workbench dans **Satmap → Satmap propre**. |
| Export de masques incomplet | Attendez la fin du Workbench ; si l'export a été interrompu, relancez **Exporter du Workbench**. |
| Dossier `.Data` ou tuiles introuvables | Vérifiez les chemins de l'addon et de `.Data`, ainsi que la présence des tuiles `.ttile` et du dossier `.EditorData`. |

## Ordre conseillé en une ligne

**Créer le projet → charger la heightmap `.asc` → relier l'addon et `.Data` → coller General Info et régler la grille/budget → analyser l'Atlas → choisir un biome et ses textures → calculer l'aperçu → exporter les masques → les appliquer dans le Workbench → exporter les masques Workbench → lancer Tile Diagnostic et/ou générer la Satmap propre.**
