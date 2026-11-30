"""
workbench_net.py — dialogue avec le Workbench d'Arma Reforger par son API réseau (Net API).

Voie officielle : le Workbench ouvert répond sur une connexion TCP locale (port 5775 par défaut, réglable dans ses
options). Sert à faire exporter les masques des surfaces (ExportSurfaceMasks) et à lister les surfaces d'un terrain
(GetSurfaceMaterials), sans lire aucun fichier du jeu.

Protocole (écrit pour MGP) : entier de version (4 octets, petit-boutiste), puis trois chaînes (longueur sur 4 octets
+ UTF-8) : nom du client, type de contenu « JsonRPC », demande JSON {"APIFunc": nom, ...paramètres}. Réponse : deux
chaînes, le code d'erreur puis le contenu JSON.
"""

import json
import socket

PORT_DEFAUT = 5775
_HOTE = "127.0.0.1"
_VERSION = 1
_CONTENU = "JsonRPC"
_CLIENT = "Map Generator Pro"


class WorkbenchError(RuntimeError):
    """Workbench injoignable ou réponse en erreur."""


def _envoyer_entier(sock: socket.socket, n: int) -> None:
    sock.sendall(int(n).to_bytes(4, "little"))


def _envoyer_chaine(sock: socket.socket, s: str) -> None:
    b = s.encode("utf-8")
    _envoyer_entier(sock, len(b))
    sock.sendall(b)


def _lire_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise WorkbenchError("connexion fermée par le Workbench")
        buf += part
    return buf


def _lire_chaine(sock: socket.socket) -> str:
    n = int.from_bytes(_lire_exact(sock, 4), "little")
    return _lire_exact(sock, n).decode("utf-8")


def appeler(port: int, fonction: str, parametres: dict, delai_s: float) -> dict:
    """Appelle une fonction de l'API réseau du Workbench et renvoie sa réponse (dict, avec « ErrorCode »).
    delai_s : attente maximale de la réponse (l'export des masques d'une grande carte prend plusieurs minutes)."""
    demande = dict(parametres)
    demande["APIFunc"] = fonction
    try:
        with socket.create_connection((_HOTE, int(port)), timeout=5) as sock:
            sock.settimeout(delai_s)
            _envoyer_entier(sock, _VERSION)
            _envoyer_chaine(sock, _CLIENT)
            _envoyer_chaine(sock, _CONTENU)
            _envoyer_chaine(sock, json.dumps(demande))
            code = _lire_chaine(sock)
            contenu = _lire_chaine(sock)
    except (ConnectionRefusedError, socket.timeout, OSError) as e:
        raise WorkbenchError(
            f"Workbench injoignable sur le port {port} ({type(e).__name__}) : ouvrir le Workbench avec le monde, "
            f"et activer son API réseau (Net API) dans ses options") from e
    try:
        rep = json.loads(contenu) if contenu else {}
    except json.JSONDecodeError:
        rep = {"contenu": contenu}
    rep["ErrorCode"] = code
    if code.lower() != "ok":
        raise WorkbenchError(f"{fonction} : erreur du Workbench « {code} »")
    return rep


def surfaces_du_terrain(port: int, terrain: int) -> list:
    """Chemins des .emat du terrain n° `terrain` du monde ouvert (ordre du .terr)."""
    return list(appeler(port, "GetSurfaceMaterials", {"terrainIndex": int(terrain)}, 60).get("materials", []))


def exporter_masques(port: int, terrain: int, dossier: str, delai_s: float) -> bool:
    """Fait écrire par le Workbench un PNG 8 bits par surface (nommé comme son .emat) dans `dossier`.
    Les masques sont à la résolution de la Surface Map ; leur somme vaut 255 sur chaque pixel."""
    rep = appeler(port, "ExportSurfaceMasks", {"terrainIndex": int(terrain), "exportDirectory": str(dossier)}, delai_s)
    return bool(rep.get("success", False))
