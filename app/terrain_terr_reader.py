"""
terrain_terr_reader.py — Lecture du fichier terrain.terr d'Enfusion
Extrait la liste ordonnée des matériaux depuis le chunk MATS.
C'est la SOURCE DE VÉRITÉ pour l'ordre des matériaux (id = position 0-based).

Format MATS :
  u16 LE  : nombre de groupes UI (ignoré pour l'ordre)
  répéter :
    u32 LE  : longueur de la chaîne
    string  : "{GUID}Terrains/.../Surface.emat\0"
"""
import struct
import re
from pathlib import Path

# -------------------------------------------------------------------------------
# FONCTIONS DE LECTURE DES MATÉRIAUX DE terrain.terr
# -------------------------------------------------------------------------------
def read_mats_from_terr(terr_path: str | Path) -> list[dict]:
    """
    Lit la liste des matériaux depuis terrain.terr.

    Returns:
        list de dicts : [
            {
                "id":   int,    # index 0-based = id Enfusion
                "name": str,    # nom court (ex: "Grass_03")
                "guid": str,    # GUID Enfusion (ex: "CBF745CAEA83CF98")
                "path": str,    # chemin relatif (ex: "Terrains/Common/Surfaces/Grass_03.emat")
                "emat": str,    # nom du fichier .emat (ex: "Grass_03.emat")
            }
        ]
    """
    data = open(terr_path, "rb").read()

    # Localiser le chunk MATS
    i = data.find(b"MATS")
    if i < 0:
        raise ValueError(f"Chunk MATS introuvable dans {terr_path}")

    chunk_size = struct.unpack_from(">I", data, i + 4)[0]
    chunk = data[i + 8: i + 8 + chunk_size]

    # Parser
    off = 2  # skip u16 "nombre de groupes"
    entries = []

    while off < len(chunk) - 4:
        str_len = struct.unpack_from("<I", chunk, off)[0]
        if str_len == 0 or str_len > 300:
            off += 1
            continue
        off += 4
        if off + str_len > len(chunk):
            break

        raw = chunk[off: off + str_len].decode("ascii", errors="replace").rstrip("\x00")
        off += str_len

        m = re.match(r"\{([0-9A-Fa-f]+)\}(.+\.emat)", raw)
        if m:
            guid, path = m.groups()
            name = path.split("/")[-1].replace(".emat", "")
            entries.append({
                "id":   len(entries),
                "name": name,
                "guid": guid.upper(),
                "path": path,
                "emat": path.split("/")[-1],
            })

    return entries

# -------------------------------------------------------------------------------
# FONCTIONS DE CONSTRUCTION DE DICTIONNAIRES D'INDEX
# -------------------------------------------------------------------------------
def build_id_to_name(terr_path: str | Path) -> dict[int, str]:
    """Retourne {id: nom} pour tous les matériaux."""
    return {e["id"]: e["name"] for e in read_mats_from_terr(terr_path)}

# -------------------------------------------------------------------------------
def build_name_to_id(terr_path: str | Path) -> dict[str, int]:
    """Retourne {nom: id} pour tous les matériaux."""
    return {e["name"]: e["id"] for e in read_mats_from_terr(terr_path)}

# -------------------------------------------------------------------------------
def build_guid_to_id(terr_path: str | Path) -> dict[str, int]:
    """Retourne {guid: id} — utile pour les lookups par référence Enfusion."""
    return {e["guid"]: e["id"] for e in read_mats_from_terr(terr_path)}

# -------------------------------------------------------------------------------
# EN-TÊTE DU TERRAIN (chunk HEAD)
# -------------------------------------------------------------------------------
def read_head_from_terr(terr_path: str | Path) -> dict:
    """
    Grille du terrain et codage des altitudes, depuis le chunk HEAD de terrain.terr (VERS 9) :
      u32 LE × 4 : points en X, points en Z, points par côté de bloc (33), blocs par côté de tuile (4)
      f32 LE × 3 : maille (m), échelle et décalage des altitudes
    Altitude en mètres d'un point du chunk HGHT d'un .ttile = valeur × height_scale + height_offset
    (par exemple × 0,03125 − 204,78125).
    """
    from lrs2_parser import parse_iff_chunks
    data = Path(terr_path).read_bytes()
    chunks = parse_iff_chunks(data)
    if "HEAD" not in chunks or chunks["HEAD"][1] < 28:
        raise ValueError(f"Chunk HEAD introuvable ou trop court dans {terr_path}")
    off = chunks["HEAD"][0]
    vx, vz, bv, bpt = struct.unpack_from("<IIII", data, off)
    cell, scale, offset = struct.unpack_from("<fff", data, off + 16)
    return {"verts_x": vx, "verts_z": vz, "block_verts": bv, "blocks_per_tile": bpt,
            "cell": cell, "height_scale": scale, "height_offset": offset}

# -------------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "Terrain.terr"
    entries = read_mats_from_terr(path)
    print(f"{'id':4} {'nom':45} {'guid':18} chemin")
    print("-" * 120)
    for e in entries:
        print(f"[{e['id']:2d}] {e['name']:45} {{{e['guid']}}} {e['path']}")
    print(f"\nTotal: {len(entries)} matériaux")
