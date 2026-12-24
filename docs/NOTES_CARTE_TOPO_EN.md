# MapGeneratorPro: in-game topo map

An update focused on the military style of the TOPO tab: clearer relief, plus talus, quays and rocks drawn by the game itself, sharp at every zoom level where they appear.

## New
- **Talus and quays drawn in game**: vector lines that follow the water edge of the background and stop under roads and buildings.
- **Rocky areas**: large areas (1 ha and over) are tinted and get the game's own rock symbol, more or less dense depending on the zoom.
- **Installation into the mod**: dry run, check report, then writing with a backup, with Workbench closed.
- **Three map configs**: player map, respawn menu and Game Master.

## Improved
- **Relief**: hillshade lit from four directions (GDAL), smoothed to remove the terrain sculpting marks.
- **Contour lines**: every 2 m at the closest zoom, then 10, 20, 25 and 50 m.
- **Water**: same outline in all three background styles; contour lines no longer show over lakes and rivers where the `.topo` water matches the background.
- **Quays**: position corrected, object scale taken into account.
- **Legend**: talus and rocky areas added.

## Performance
- **Leak fixed in the line script**: lines removed from the screen stayed in memory and gradually slowed the game down, even with the map closed. They are now reused.
- **Load test on Zimnitrita** (local dedicated server, powerful PC): an 8192 px background costs no more than a 4096 px one, and 2 m contours no more than 5 m ones. The lines add 4 to 6 ms per frame at the second zoom level, 1 ms at most elsewhere.

## Good to know
- Map configs are set on the game mode of each mission. Conflict, which has its own configs, is not supported yet.
- Summits now show from 1 m of altitude, instead of 300 m in the base game. On Zimnitrita, the Workbench export put them in the wrong place: check them on your map.
- Regenerate the background before installing the lines, with the same boxes ticked.
- If you already installed the lines with a development version, reinstall them from the TOPO tab to get the leak fix.
- Installing from source: GDAL and Shapely are new dependencies.
