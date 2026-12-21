# -*- coding: utf-8 -*-
"""
Map Generator Pro v8.4.0 — PyWebView Launcher
Remplace app.py Streamlit par une fenêtre native desktop.

Lancement : python app/main.py
"""

import webview
import sys as _sys
if hasattr(_sys.stdout, 'reconfigure'):
    try:
        _sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        _sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
import json
import shutil
import sys
# Fix PyInstaller + LZ4/joblib sur Windows — évite le double lancement
if getattr(sys, 'frozen', False):
    import multiprocessing
    multiprocessing.freeze_support()
import io
import os
import threading
from pathlib import Path
from datetime import datetime

# Force le chemin pour trouver les modules locaux (compatible PyInstaller)
# (mode dev : racine du dépôt, parent de app/, où sont web/ et data/)
_RUNTIME_DIR = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
# Forcer le cwd vers le dossier de l'exe pour que les DLL soient trouvées
os.chdir(str(_RUNTIME_DIR))
sys.path.append(str(_RUNTIME_DIR))

# Import module partagé pour chemins catalog
from catalog_config import USER_DIR as _USER_DIR
import carte_workbench
# Import module unique de résolution projet
import project_reader

# ── Constantes ────────────────────────────────────────────────────────────────
# Compatibilité PyInstaller (exe) et développement (script)
if getattr(sys, 'frozen', False):
    _APP_DIR = Path(sys._MEIPASS)
else:
    # Racine du dépôt (parent de app/)
    _APP_DIR = Path(__file__).resolve().parent.parent

_SETTINGS_FILE = _USER_DIR / "settings.json"

def _save_settings(key: str, value) -> None:
    """Sauvegarde une valeur dans settings.json (rien n'est écrit si la valeur est inchangée)."""
    try:
        s = json.loads(_SETTINGS_FILE.read_text(encoding="utf-8")) if _SETTINGS_FILE.exists() else {}
        if key in s and s[key] == value:
            return
        s[key] = value
        _SETTINGS_FILE.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

def _load_settings(key: str, default=None):
    """Charge une valeur depuis settings.json."""
    try:
        if _SETTINGS_FILE.exists():
            return json.loads(_SETTINGS_FILE.read_text(encoding="utf-8")).get(key, default)
    except Exception:
        pass
    return default

WEB_DIR = _APP_DIR / "web"
PROJECTS_DIR = _USER_DIR / "data" / "projects"
_FIRST_LAUNCH = not PROJECTS_DIR.exists()
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
# Logs globaux
_GLOBAL_LOGS_DIR = _USER_DIR / "logs"
_GLOBAL_LOGS_DIR.mkdir(parents=True, exist_ok=True)
PROJECT_VERSION = "1.2"
APP_VERSION = "8.4.0"

# ── Session state simplifié (dict Python) ────────────────────────────────────
_session = {
    "current_project_path": None,
    "current_project": None,
    "active_tab": None,
    "session_log": [],
    "skip_restore": False,
}


# ── Journal des modules (print) ───────────────────────────────────────────────
class _ModuleLog(io.TextIOBase):
    """Remplace sys.stdout / sys.stderr : chaque ligne print() des modules est ajoutée, horodatée, à
    <logs>/modules_AAAAMMJJ.log (dossier des logs du projet courant, sinon logs globaux) et reste
    affichée dans la console quand il y en a une (mode dev). L'exe n'a pas de console (console=False) :
    sans ce journal, ces lignes (pipeline, satmap, scan…) étaient perdues. Fichier séparé du journal de
    session pour garder le panneau de log lisible (un module peut écrire une ligne par fichier lu)."""

    _lock = threading.Lock()
    _fh = None
    _fh_path = None
    _pending = {}

    def __init__(self, console):
        super().__init__()
        self.console = console

    @property
    def encoding(self):
        return "utf-8"

    def writable(self):
        return True

    def write(self, s):
        if self.console is not None:
            try:
                self.console.write(s)
            except Exception:
                pass
        if not s:
            return 0
        tid = threading.get_ident()
        with self._lock:
            *lines, rest = (self._pending.get(tid, "") + s).split("\n")
            self._pending[tid] = rest
            if lines:
                self._emit(lines)
        return len(s)

    def flush(self):
        if self.console is not None:
            try:
                self.console.flush()
            except Exception:
                pass

    @classmethod
    def _emit(cls, lines):
        try:
            p = _session.get("current_project_path")
            log_dir = Path(p) / "outputs" / "logs" if p else _GLOBAL_LOGS_DIR
            path = log_dir / f"modules_{datetime.now().strftime('%Y%m%d')}.log"
            if path != cls._fh_path:
                if cls._fh:
                    cls._fh.close()
                log_dir.mkdir(parents=True, exist_ok=True)
                cls._fh = open(path, "a", encoding="utf-8")
                cls._fh_path = path
            ts = datetime.now().strftime("%H:%M:%S")
            for line in lines:
                # Ligne de progression réécrite par \r : seul le dernier état est gardé
                line = next((seg for seg in reversed(line.split("\r")) if seg.strip()), "")
                if line:
                    cls._fh.write(f"[{ts}] {line}\n")
            cls._fh.flush()
        except Exception:
            pass


def _project_heightmap(proj: Path, data: dict):
    """Heightmap .asc du projet (paths.heightmap : fichier, ou dossier où chercher le premier .asc), ou None."""
    hm = proj / data.get("paths", {}).get("heightmap", "inputs/heightmap/")
    if hm.is_file() and hm.suffix.lower() == ".asc":
        return hm
    candidates = sorted(hm.glob("*.asc")) if hm.is_dir() else []
    return candidates[0] if candidates else None


def _heightmap_signature(path: Path) -> dict:
    st = path.stat()
    return {"source_name": path.name, "source_size": st.st_size, "source_mtime": int(st.st_mtime)}


def _terrain_cache(proj: Path):
    """Cache de l'atlas (outputs/cache/terrain_data.npz) : (chemin, None) s'il est utilisable, sinon
    (chemin, "no_cache" | "stale"). « stale » : le cache a été calculé sur une autre heightmap que celle
    du projet (nom, taille ou date différents). Un ancien cache sans signature reste accepté."""
    import numpy as np
    cache = proj / "outputs" / "cache" / "terrain_data.npz"
    if not cache.exists():
        return cache, "no_cache"
    try:
        data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
        hm = _project_heightmap(proj, data)
        with np.load(str(cache), allow_pickle=True) as d:
            if hm is not None and "source_name" in d:
                sig = _heightmap_signature(hm)
                if (str(d["source_name"]) != sig["source_name"] or int(d["source_size"]) != sig["source_size"]
                        or int(d["source_mtime"]) != sig["source_mtime"]):
                    return cache, "stale"
            # La maille du cache doit correspondre à l'en-tête .asc (un vieux cache sans signature, à maille 1 m sur
            # une heightmap à 4 m, donnait des pentes 4 fois trop fortes sans que rien ne le signale)
            if hm is not None and str(hm).lower().endswith(".asc"):
                head = {}
                with open(hm, encoding="utf-8", errors="ignore") as f:
                    for _ in range(6):
                        k, *v = f.readline().split()
                        if v:
                            head[k.lower()] = float(v[0])
                cell = float(head.get("cellsize", 0))
                c_cell = float(d["cellsize"]) if "cellsize" in d else 1.0
                if cell and abs(c_cell - cell) > 1e-6:
                    return cache, "stale"
    except Exception:
        pass
    return cache, None


sys.stdout = _ModuleLog(sys.stdout)
sys.stderr = _ModuleLog(sys.stderr)


# ─────────────────────────────────────────────────────────────────────────────
# API exposée au JavaScript via window.pywebview.api.*
# ─────────────────────────────────────────────────────────────────────────────
class Api:

    # ── Projets ───────────────────────────────────────────────────────────────

    def list_projects(self) -> list:
        """Retourne la liste des projets triés par date de modification."""
        projects = []
        for p in PROJECTS_DIR.iterdir():
            json_file = p / "project.json"
            if p.is_dir() and json_file.exists():
                try:
                    data = json.loads(json_file.read_text(encoding="utf-8"))
                    hm_path = data.get("paths", {}).get("heightmap", "")
                    hm_name = ""
                    if hm_path:
                        # Chercher le premier fichier dans le dossier heightmap
                        hm_dir = p / hm_path
                        if hm_dir.exists():
                            files = list(hm_dir.glob("*.asc")) + list(hm_dir.glob("*.png")) + list(hm_dir.glob("*.tif"))
                            hm_name = files[0].name if files else ""
                    projects.append({
                        "path": str(p),
                        "name": data["project"]["name"],
                        "author": data["project"].get("author", ""),
                        "description": data["project"].get("description", ""),
                        "updated_at": data.get("updated_at", ""),
                        "heightmap": hm_name,
                    })
                except Exception:
                    pass
        return sorted(projects, key=lambda x: x["updated_at"], reverse=True)

    def create_project(self, name: str, author: str = "", description: str = "") -> dict:
        """Crée un nouveau projet et le charge."""
        try:
            slug = name.strip().replace(" ", "_")
            project_dir = PROJECTS_DIR / slug
            subdirs = [
                "inputs/heightmap", "inputs/satmap", "inputs/masks", "inputs/gaea",
                "outputs/masks/latest", "outputs/satmap", "outputs/reports",
                "outputs/generated", "outputs/cache", "outputs/logs",
            ]
            for subdir in subdirs:
                (project_dir / subdir).mkdir(parents=True, exist_ok=True)

            now = datetime.now().isoformat(timespec="seconds")
            data = {
                "version": PROJECT_VERSION,
                "created_at": now,
                "updated_at": now,
                "project": {"name": name, "author": author, "description": description, "tags": []},
                "paths": {
                    "heightmap": "inputs/heightmap/",
                    "satmap": "inputs/satmap/",
                    "exclusion_mask": "inputs/masks/",
                    "gaea_flow": "inputs/gaea/",
                    "gaea_deposit": "inputs/gaea/",
                    "addon_reforger": "",
                    "satmap_v2": "outputs/generated/satmap_v2_textured_4096.png",
                    "data_dir": ""
                },
            }
            (project_dir / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            self._load_project_internal(str(project_dir), data)
            self._log(f"[PROJET] Créé : {name}")
            return {"ok": True, "path": str(project_dir), "name": name}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def load_project(self, project_path: str) -> dict:
        """Charge un projet existant."""
        try:
            p = Path(project_path)
            data = json.loads((p / "project.json").read_text(encoding="utf-8"))
            # Ancien projet (V7) : grille reprise de reforger_grid, copie de l'ancien project.json gardée
            added = project_reader.migrate_v7_grid(data)
            if added:
                backup = p / "project.json.v7.bak"
                if not backup.exists():
                    shutil.copy2(p / "project.json", backup)
                data["updated_at"] = datetime.now().isoformat(timespec="seconds")
                (p / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                self._log(f"[PROJET] Ancien projet mis à jour : {', '.join(added)} repris de reforger_grid "
                          f"(copie de l'ancien fichier : {backup.name})")
            self._load_project_internal(str(p), data)
            self._log(f"[PROJET] Chargé : {data['project']['name']}")
            _save_settings("last_project_path", str(p))
            return {"ok": True, "name": data["project"]["name"], "path": str(p)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def delete_project(self, project_path: str) -> dict:
        """Supprime un projet définitivement."""
        try:
            p = Path(project_path)
            name = json.loads((p / "project.json").read_text(encoding="utf-8"))["project"]["name"]
            shutil.rmtree(p, ignore_errors=True)
            if _session["current_project_path"] == str(p):
                _session["current_project_path"] = None
                _session["current_project"] = None
            self._log(f"[PROJET] Supprimé : {name}")
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def restore_last_project(self) -> dict:
        """Restaure le dernier projet ouvert au démarrage."""
        if _session.get("skip_restore"):
            _session["skip_restore"] = False
            return {"ok": False}
        _session["skip_restore"] = False
        last = _load_settings("last_project_path")
        if not last:
            return {"ok": False}
        p = Path(last)
        if not p.exists() or not (p / "project.json").exists():
            return {"ok": False}
        return self.load_project(str(p))

    def get_current_project(self) -> dict | None:
        """Retourne les infos du projet courant."""
        if not _session["current_project_path"]:
            return None
        p = _session["current_project"]
        return {
            "path": _session["current_project_path"],
            "name": p["project"]["name"],
            "author": p["project"].get("author", ""),
            "updated_at": p.get("updated_at", ""),
        }

    # ── Navigation ────────────────────────────────────────────────────────────

    def navigate(self, tab: str):
        """Change l'onglet actif — fire and forget, aucun retour JS."""
        import threading
        _session["active_tab"] = tab
        tab_map = {
            "heightmap":    "terrain.html",
            "diagnostic":   "diagnostic.html",
            "pipeline_v5":  "generation.html",
            "satmap":       "satmap.html",
            "help":         "help.html",
        }
        html_file = tab_map.get(tab, "navigation_preview.html")
        html_path = WEB_DIR / html_file
        window = webview.windows[0] if webview.windows else None
        if window and html_path.exists():
            uri = html_path.as_uri()
            t = threading.Thread(target=lambda: __import__('time').sleep(0.1) or window.load_url(uri), daemon=True)
            t.start()

    def go_navigation(self):
        """Charge la page navigation."""
        import threading
        html_path = WEB_DIR / "navigation_preview.html"
        window = webview.windows[0] if webview.windows else None
        if window and html_path.exists():
            threading.Timer(0.05, lambda: window.load_url(html_path.as_uri())).start()

    def go_projects(self):
        """Charge la page de gestion des projets (depuis accueil)."""
        _session["skip_restore"] = True
        import threading
        if _FIRST_LAUNCH:
            self._log(f"[INIT] Premier lancement — dossier projets cree : {PROJECTS_DIR}")
        html_path = WEB_DIR / "projects.html"
        window = webview.windows[0] if webview.windows else None
        if window and html_path.exists():
            threading.Timer(0.05, lambda: window.load_url(html_path.as_uri())).start()

    def go_accueil(self):
        """Retourne à la page d'accueil animée."""
        import threading
        html_path = WEB_DIR / "accueil_preview.html"
        window = webview.windows[0] if webview.windows else None
        if window and html_path.exists():
            threading.Timer(0.05, lambda: window.load_url(html_path.as_uri())).start()

    # ── Log ───────────────────────────────────────────────────────────────────

    def get_log(self) -> list:
        """Retourne les lignes du log session."""
        return _session["session_log"][-100:]

    def clear_log(self) -> dict:
        _session["session_log"] = []
        return {"ok": True}


    # ── Terrain — Heightmap & Chemins ─────────────────────────────────────────

    def get_paths(self) -> dict | None:
        """Retourne les chemins du projet courant."""
        if not _session["current_project_path"]:
            return None
        try:
            p = Path(_session["current_project_path"])
            data = json.loads((p / "project.json").read_text(encoding="utf-8"))
            return data.get("paths", {})
        except Exception:
            return None

    def pick_file(self, key: str, extensions: list) -> dict:
        """Ouvre un dialogue de sélection de fichier et copie dans inputs/."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        window = webview.windows[0] if webview.windows else None
        if not window:
            return {"ok": False, "error": "Pas de fenêtre"}
        if extensions:
            file_types = tuple(f"{e.upper()} files (*.{e})" for e in extensions)
        else:
            file_types = ("All files (*.*)",)
        try:
            from webview import FileDialog
            open_const = FileDialog.OPEN
        except (ImportError, AttributeError):
            open_const = getattr(webview, 'OPEN', None) or getattr(webview, 'OPEN_DIALOG', 0)
        files = window.create_file_dialog(open_const, allow_multiple=False, file_types=file_types)
        if not files:
            return {"ok": False, "cancelled": True}
        src = Path(files if isinstance(files, str) else files[0])
        proj = Path(_session["current_project_path"])
        dest_dir = proj / "inputs"
        dest = dest_dir / src.name
        rel_path = f"inputs/{src.name}"
        # Fichier déjà dans inputs/ du projet : pas de copie (copier un fichier sur lui-même échouait
        # avant l'enregistrement, sans message : le choix semblait ne pas être pris en compte)
        same_file = dest.exists() and dest.resolve() == src.resolve()
        try:
            if not same_file:
                dest_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
        except Exception as e:
            self._log(f"[TERRAIN] Copie impossible de {src} : {e}")
            return {"ok": False, "error": f"Copie impossible : {e}"}
        # Sauvegarder dans project.json
        try:
            data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            previous = data.get("paths", {}).get(key, "")
            if key == "heightmap" and not (same_file and previous == rel_path):
                # Nouvelle heightmap : le cache de l'atlas (stats, auto-calibrage) vient de l'ancienne
                cache = proj / "outputs" / "cache" / "terrain_data.npz"
                if cache.exists():
                    cache.unlink()
                    self._log("[TERRAIN] Heightmap changée : analyse de l'atlas à relancer (Atlas métrique)")
            data.setdefault("paths", {})[key] = rel_path
            data["updated_at"] = datetime.now().isoformat(timespec="seconds")
            (proj / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            return {"ok": False, "error": str(e)}
        self._log(f"[TERRAIN] Fichier {key} : {src.name}")
        return {"ok": True, "path": rel_path, "filename": src.name}

    def pick_folder(self, key: str) -> dict:
        """Ouvre un dialogue de sélection de dossier."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        window = webview.windows[0] if webview.windows else None
        if not window:
            return {"ok": False, "error": "Pas de fenêtre"}
        folders = window.create_file_dialog(webview.FOLDER_DIALOG)
        if not folders:
            return {"ok": False, "cancelled": True}
        folder_path = str(folders[0])
        try:
            proj = Path(_session["current_project_path"])
            data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            old_value = data.get("paths", {}).get(key)
            data.setdefault("paths", {})[key] = folder_path
            data["updated_at"] = datetime.now().isoformat(timespec="seconds")
            (proj / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

            # Recharger matériaux si addon_reforger a changé (affecte chemin .terr)
            if key == "addon_reforger" and old_value != folder_path:
                _session["current_project"] = data  # Mettre à jour session avant reload
                self._load_materials()
        except Exception as e:
            return {"ok": False, "error": str(e)}
        self._log(f"[TERRAIN] Dossier {key} : {folder_path}")
        return {"ok": True, "path": folder_path}

    def remove_path(self, key: str) -> dict:
        """Supprime un chemin du project.json."""
        if not _session["current_project_path"]:
            return {"ok": False}
        try:
            proj = Path(_session["current_project_path"])
            data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            data.setdefault("paths", {})[key] = ""
            data["updated_at"] = datetime.now().isoformat(timespec="seconds")
            (proj / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def get_terrain_stats(self) -> dict:
        """Retourne les stats terrain si disponibles (cache npz)."""
        if not _session["current_project_path"]:
            return {"ok": False}
        try:
            import numpy as np
            proj = Path(_session["current_project_path"])
            cache, problem = _terrain_cache(proj)
            if problem:
                return {"ok": False, "reason": problem}
            d = np.load(str(cache), allow_pickle=True)
            hm = d["heightmap"]
            cellsize = float(d.get("cellsize", 1.0)) if "cellsize" in d else 1.0
            # Préférer cell_size de project.json si disponible (valeur Workbench)
            proj_data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            if proj_data.get("cell_size"):
                cellsize = float(proj_data["cell_size"])
            land_mask = hm > 0
            alt_land = hm[land_mask] if land_mask.any() else hm.flatten()
            total_px = hm.size
            land_px = int(land_mask.sum())
            sea_px = total_px - land_px
            params = {}
            if "params" in d:
                p = d["params"].item() if hasattr(d["params"], "item") else {}
                params = {k: round(float(v), 1) if isinstance(v, float) else v for k, v in p.items()}
            return {
                "ok": True,
                "denivele": round(float(alt_land.max() - alt_land.min())),
                "land_pct": round(land_px / total_px * 100, 1),
                "sea_pct": round(sea_px / total_px * 100, 1),
                "cellsize": cellsize,
                "params": params,
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def analyse_terrain(self) -> dict:
        """Calcule les dérivés terrain et sauvegarde le cache terrain_data.npz."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import numpy as np
            proj = Path(_session["current_project_path"])
            data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            hm_path = _project_heightmap(proj, data)
            if hm_path is None:
                return {"ok": False, "error": "Aucune heightmap .asc trouvée — configurez le chemin dans Terrain > Chemins"}
            cache_dir = proj / "outputs" / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path = cache_dir / "terrain_data.npz"

            from terrain_analysis import compute_terrain_data

            def progress_cb(step, pct):
                self._log(f"[ATLAS] {step} — {int(pct*100)}%")

            self._log(f"[ATLAS] Analyse terrain : {hm_path.name}")
            terrain_data = compute_terrain_data(str(hm_path), progress_callback=progress_cb)

            # Sauvegarder en npz
            np.savez_compressed(
                str(cache_path),
                heightmap=terrain_data["heightmap"],
                slope=terrain_data["slope"],
                cellsize=terrain_data["cellsize"],
                params=terrain_data["params"],
                # Heightmap d'origine : un cache calculé sur une autre heightmap est signalé (_terrain_cache)
                **_heightmap_signature(hm_path),
            )
            self._log(f"[ATLAS] Cache sauvegardé : {cache_path}")
            return {"ok": True, "computation_time": round(terrain_data["computation_time"], 1)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def gen_hypsometric(self, hillshade: bool = False, enrichment: bool = False) -> dict:
        """Génère la colormap hypsométrique et retourne le chemin."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            from hypsometric_colormap import HypsometricColormapGenerator
            proj = Path(_session["current_project_path"])
            # Chercher la heightmap
            data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            hm_rel = data.get("paths", {}).get("heightmap", "")
            if not hm_rel:
                return {"ok": False, "error": "Heightmap non configurée"}
            hm_path = proj / hm_rel
            if not hm_path.exists() or not hm_path.is_file():
                # Chercher dans inputs/
                candidates = list((proj / "inputs").glob("*.asc")) + list((proj / "inputs").glob("*.png"))
                if not candidates:
                    return {"ok": False, "error": "Fichier heightmap introuvable"}
                hm_path = candidates[0]
            output_dir = proj / "outputs" / "generated"
            output_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"color_map_hypsometric_{ts}.png"
            gen = HypsometricColormapGenerator(str(hm_path), output_dir=str(output_dir))
            gen.save(filename, add_hillshade=hillshade, add_enrichment=enrichment)
            out_path = str(output_dir / filename)
            self._log(f"[TERRAIN] Hypsométrique générée : {filename}")
            return {"ok": True, "path": out_path, "filename": filename}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def open_file_location(self, path: str) -> dict:
        """Ouvre l'explorateur Windows sur le dossier du fichier."""
        import subprocess
        try:
            p = Path(path)
            if p.is_file():
                subprocess.Popen(f'explorer /select,"{p}"')
            elif p.is_dir():
                subprocess.Popen(f'explorer "{p}"')
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def open_project_folder(self):
        """Ouvre l'explorateur Windows sur le dossier du projet courant — fire and forget."""
        import subprocess, threading
        if not _session["current_project_path"]:
            return
        path = _session["current_project_path"]
        threading.Thread(target=lambda: subprocess.Popen(f'explorer "{path}"'), daemon=True).start()

    def parse_workbench_info(self, text: str) -> dict:
        """Parse le texte copié depuis Workbench pour extraire grid_w, num_blk, cell_size, tile_size_m, surface_tile_px."""
        import re
        try:
            self._log("[GENERATION] Analyse info Workbench...")

            # Normaliser \r\n → \n
            text = text.replace('\r\n', '\n')

            # Sections connues (pour bornage)
            SECTIONS = ["Blocks and Tiles", "Height Map:", "Satellite Texture:", "Surface Map:", "Normal Map:"]

            def find_section_end(text_pos: int, current_section: str) -> int:
                """Trouve la fin d'une section = début de la prochaine section connue (hors section courante)."""
                min_pos = len(text)
                for section in SECTIONS:
                    if section == current_section:
                        continue
                    pos = text.find(section, text_pos + len(current_section))
                    if pos != -1 and pos < min_pos:
                        min_pos = pos
                return min_pos

            # === VALEURS EXISTANTES (TOUJOURS EXTRAITES) ===

            # Tiles: \n32 x 32
            m_grid = re.search(r'Tiles:\s*\n\s*(\d+)\s*x\s*(\d+)', text)
            # Blocks per tile: \n4 x 4
            m_blk  = re.search(r'Blocks per tile:\s*\n\s*(\d+)\s*x\s*(\d+)', text)
            # Planar resolution: \n4 m
            m_cell = re.search(r'Planar resolution:\s*\n\s*([0-9.]+)\s*m', text)

            if not m_grid:
                self._log("[GENERATION] ERREUR : 'Tiles:' non trouvé dans le texte")
                return {"ok": False, "error": "Tiles non trouvé — coller le texte complet depuis Workbench"}
            if not m_blk:
                self._log("[GENERATION] ERREUR : 'Blocks per tile:' non trouvé dans le texte")
                return {"ok": False, "error": "Blocks per tile non trouvé — coller le texte complet depuis Workbench"}
            if not m_cell:
                self._log("[GENERATION] ERREUR : 'Planar resolution:' non trouvé dans le texte")
                return {"ok": False, "error": "Planar resolution non trouvé — coller le texte complet depuis Workbench"}

            grid_w    = int(m_grid.group(1))
            num_blk   = int(m_blk.group(1))
            cell_size = float(m_cell.group(1))

            # === NOUVELLES VALEURS (PEUVENT ÉCHOUER) ===

            tile_size_m = None
            surface_tile_px = None
            warnings = []

            # 1. tile_size_m — Section "Height Map:", ligne "Tile: 129 x 129 vertices (512 x 512 m2)"
            height_map_pos = text.find("Height Map:")

            if height_map_pos != -1:
                # Borner section
                height_end = find_section_end(height_map_pos, "Height Map:")
                height_section = text[height_map_pos:height_end]

                # Regex ancrée sur "Tile:" uniquement
                m_tile = re.search(r'Tile:\s*\d+\s*x\s*\d+\s*vertices\s*\(\s*(\d+)\s*x\s*\d+\s*m2\)', height_section)
                if m_tile:
                    tile_size_m = int(m_tile.group(1))
                else:
                    warnings.append("Height Map > Tile: regex non trouvée")
            else:
                warnings.append("Section Height Map: introuvable")

            # 2. surface_tile_px — Section "Surface Map:", ligne "Tile resolution: 512 x 512 px"
            surface_map_pos = text.find("Surface Map:")

            if surface_map_pos != -1:
                # Borner section
                surface_end = find_section_end(surface_map_pos, "Surface Map:")
                surface_section = text[surface_map_pos:surface_end]

                # Regex "Tile resolution:" dans cette section uniquement
                m_surface = re.search(r'Tile resolution:\s*(\d+)\s*x\s*\d+\s*px', surface_section)
                if m_surface:
                    surface_tile_px = int(m_surface.group(1))
                else:
                    warnings.append("Surface Map > Tile resolution: regex non trouvée")
            else:
                warnings.append("Section Surface Map: introuvable")

            # 3. Calcul échelle si valeurs présentes
            echelle_m_per_px = None
            if tile_size_m is not None and surface_tile_px is not None:
                echelle_m_per_px = tile_size_m / surface_tile_px
            else:
                warnings.append("Échelle non calculée (valeurs manquantes)")

            # Sauvegarder dans le projet courant
            if _session["current_project_path"]:
                proj_path = Path(_session["current_project_path"])
                data = json.loads((proj_path / "project.json").read_text(encoding="utf-8"))
                data["grid_w"]    = grid_w
                data["num_blk"]   = num_blk
                data["cell_size"] = cell_size
                # Ne pas écrire None (conserver valeur existante)
                if tile_size_m is not None:
                    data["tile_size_m"] = tile_size_m
                if surface_tile_px is not None:
                    data["surface_tile_px"] = surface_tile_px
                # Enregistrer le texte brut et la date (EN PLUS)
                data["workbench_info_raw"] = text
                data["workbench_info_updated"] = datetime.now().isoformat(timespec="seconds")
                data["updated_at"] = datetime.now().isoformat(timespec="seconds")
                (proj_path / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                # Mettre à jour la session
                _session["current_project"] = data

            # Log
            log_msg = f"[GENERATION] Grille OK : {grid_w}×{grid_w} tiles | {num_blk} blk/tile | {cell_size} m/cell"
            if echelle_m_per_px is not None:
                log_msg += f" | échelle {echelle_m_per_px:.3f} m/px"
            self._log(log_msg)

            if warnings:
                for w in warnings:
                    self._log(f"[GENERATION] WARNING : {w}")

            # Retourner TOUJOURS ok: True avec grid_w/num_blk/cell_size
            return {
                "ok": True,
                "grid_w": grid_w,
                "num_blk": num_blk,
                "cell_size": cell_size,
                "tile_size_m": tile_size_m,
                "surface_tile_px": surface_tile_px,
                "echelle_m_per_px": echelle_m_per_px,
                "warnings": warnings
            }

        except Exception as e:
            self._log(f"[GENERATION] ERREUR parse_workbench_info : {e}")
            return {"ok": False, "error": str(e)}

    def get_block_budget(self) -> dict:
        """Retourne la valeur actuelle de pipeline.reforger_block_limit (5, 7 ou vide)."""
        if not _session["current_project_path"]:
            return {"value": None}
        try:
            proj_path = Path(_session["current_project_path"])
            # Délégation à project_reader
            budget = project_reader.get_block_budget(proj_path)
            return {"value": budget}
        except Exception as e:
            self._log(f"[TERRAIN] ERREUR get_block_budget : {e}")
            return {"value": None}

    def set_block_budget(self, value: int) -> dict:
        """Sauvegarde pipeline.reforger_block_limit dans project.json."""
        if not _session["current_project_path"]:
            return {"ok": False, "error_key": "error.no.project"}

        # Valider : uniquement 5 ou 7
        if value not in (5, 7):
            return {"ok": False, "error_key": "terrain.budget.error.invalid"}

        try:
            proj_path = Path(_session["current_project_path"])
            pjson = proj_path / "project.json"
            if not pjson.exists():
                return {"ok": False, "error": "project.json introuvable"}

            # Lire project.json
            data = json.loads(pjson.read_text(encoding="utf-8"))

            # Créer section pipeline si absente
            if "pipeline" not in data:
                data["pipeline"] = {}

            # Écrire uniquement reforger_block_limit
            data["pipeline"]["reforger_block_limit"] = value
            data["updated_at"] = datetime.now().isoformat(timespec="seconds")

            # Sauvegarder
            pjson.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

            # Mettre à jour la session
            _session["current_project"] = data

            self._log(f"[TERRAIN] Budget textures par bloc défini : {value} (fichier : {pjson.resolve()})")

            return {"ok": True}

        except Exception as e:
            self._log(f"[TERRAIN] ERREUR set_block_budget : {e}")
            return {"ok": False, "error": str(e)}

    def get_saved_workbench_info(self) -> dict:
        """Retourne les valeurs de grille enregistrées via project_reader + date."""
        if not _session["current_project_path"]:
            return {"ok": False}

        try:
            proj_path = Path(_session["current_project_path"])

            # Lire via project_reader
            grid_result = project_reader.get_grid(proj_path)

            if not grid_result.get("ok"):
                # Aucune grille enregistrée
                return {"ok": False}

            # Charger project.json pour récupérer la date
            data = json.loads((proj_path / "project.json").read_text(encoding="utf-8"))
            date_updated = data.get("workbench_info_updated")

            # Calculer taille terrain en km
            terrain_size_km = grid_result["terrain_size_m"] / 1000

            return {
                "ok": True,
                "grid_w": grid_result["grid_w"],
                "num_blk": grid_result["num_blk"],
                "tile_size_m": grid_result["tile_size_m"],
                "surface_tile_px": grid_result["surface_tile_px"],
                "m_per_px": grid_result["m_per_px"],
                "terrain_size_km": terrain_size_km,
                "date_updated": date_updated,
            }

        except Exception as e:
            self._log(f"[TERRAIN] ERREUR get_saved_workbench_info : {e}")
            return {"ok": False}

    # ── Tile Diagnostic : cache du scan global ───────────────────────────────────

    def _qtre_cache_stale(self, data: dict) -> bool:
        """Cache QTRE périmé : ancien format, ou .ttile / _layer ajoutés, retirés ou modifiés depuis le scan."""
        from masques_blocs import SCAN_FORMAT_VERSION, signature_source
        if data.get("version") != SCAN_FORMAT_VERSION or data.get("origine") != "masques" or "source" not in data:
            return True
        if "tile_px" not in data:  # compté avant le 07/12/2026 avec les tuiles de 512 px, pas les blocs du Workbench
            return True
        return signature_source(Path(data["source"]["masques"])) != data["source"]

    def get_satmap_b64(self) -> dict:
        """Retourne la satmap fond encodée en base64 pour la grille QTRE."""
        if not _session["current_project_path"]:
            return {"ok": False}
        try:
            import base64
            proj = Path(_session["current_project_path"])
            # Chercher satmap_fond_512.png ou satmap dans inputs/
            candidates = [
                proj / "outputs" / "generated" / "satmap_fond_512.png",
                proj / "inputs" / "satmap_fond_512.png",
                proj / "inputs" / "satmap_fond_512.jpg",
            ]
            for c in candidates:
                if c.exists():
                    ext = c.suffix.lower().replace(".", "")
                    b64 = base64.b64encode(c.read_bytes()).decode()
                    return {"ok": True, "b64": b64, "ext": ext}
            return {"ok": False, "reason": "no_satmap"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def get_scan_info(self) -> dict:
        """Retourne les infos du cache scan."""
        if not _session["current_project_path"]:
            return {"has_cache": False}
        try:
            proj = Path(_session["current_project_path"])
            cache = proj / "outputs" / "cache" / "qtre_scan.json"
            if not cache.exists():
                return {"has_cache": False}
            data = json.loads(cache.read_text(encoding="utf-8"))
            return {
                "has_cache": True,
                "n_tiles": len(data.get("tiles", [])),
                "generated_at": data.get("generated_at", "")[:19],
                "stale": self._qtre_cache_stale(data)
            }
        except Exception:
            return {"has_cache": False}

    def scan_tiles(self) -> dict:
        """Scan global du Tile Diagnostic : textures et couverture de chaque bloc d'après les masques exportés par le
        Workbench (masques_blocs), écrit dans outputs/cache/qtre_scan.json."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            proj = Path(_session["current_project_path"])

            # Récupérer grille + préfixe
            grid = self._get_tile_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}

            grid_w = grid["grid_w"]
            num_blk = grid["num_blk"]

            # Lire reforger_block_limit
            pjson = proj / "project.json"
            if not pjson.exists():
                return {"ok": False, "error": "project.json introuvable"}
            try:
                pdata = json.loads(pjson.read_text(encoding="utf-8"))
            except Exception as e:
                return {"ok": False, "error": f"Erreur lecture project.json : {e}"}

            block_budget = pdata.get("pipeline", {}).get("reforger_block_limit")
            if block_budget is None:
                return {"ok": False, "error_key": "terrain.budget.error.missing"}
            if block_budget not in (5, 7):
                return {"ok": False, "error_key": "terrain.budget.error.invalid"}

            cache_dir = proj / "outputs" / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_json = cache_dir / "qtre_scan.json"

            masques = self._masques_diagnostic()
            if masques is None:
                return {"ok": False, "error": "Pas de masques du Workbench : les exporter d'abord (onglet Satmap propre)"}
            import masques_blocs
            self._log(f"[DIAGNOSTIC] Scan des masques du Workbench ({masques})…")
            res = masques_blocs.scanner(masques, cache_dir / "masques_tuiles", grid_w, num_blk,
                                        int(grid["surface_tile_px"]), log=self._log)
            scan = masques_blocs.scan_json(res, grid_w, num_blk, block_budget, masques_blocs.SCAN_FORMAT_VERSION)
            cache_json.write_text(json.dumps(scan, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            self._log(f"[DIAGNOSTIC] Scan terminé : {len(scan['tiles'])} tuiles, {len(res['surfaces'])} surfaces "
                      f"peintes, grille={grid_w}×{grid_w}, budget={block_budget} (masques du Workbench)")
            return {"ok": True, "n_tiles": len(scan["tiles"]), "log": ""}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ── Tile Diagnostic (étape 11d) ──────────────────────────────────────────────

    def _load_scan_v2(self) -> dict:
        """Charge qtre_scan.json (format version 2), gardé en mémoire tant que le fichier ne change pas."""
        from masques_blocs import SCAN_FORMAT_VERSION
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        cache = Path(_session["current_project_path"]) / "outputs" / "cache" / "qtre_scan.json"
        if not cache.exists():
            return {"ok": False, "reason": "no_cache"}
        key = (str(cache), cache.stat().st_mtime)
        if _session.get("scan_v2_key") != key:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("version") != SCAN_FORMAT_VERSION:
                return {"ok": False, "reason": "old_format"}
            _session["scan_v2"] = data
            _session["scan_v2_key"] = key
        return {"ok": True, "data": _session["scan_v2"]}

    def _masques_diagnostic(self):
        """Dossier des masques exportés par le Workbench (celui de la satmap propre) s'il en contient, sinon None."""
        d = self._satmap_propre_contexte()["masques"]
        return d if d.is_dir() and any(d.glob("*.png")) else None

    def _surface_name(self, surfaces: list, mat_id: int) -> str:
        """Nom du matériau mat_id dans la table du .terr (MAT_<id> s'il est hors table)."""
        if mat_id >= len(surfaces):
            return f"MAT_{mat_id}"
        s = surfaces[mat_id]
        return s.get("emat", s.get("name", str(mat_id))) if isinstance(s, dict) else str(s)

    def diagnostic_grid(self) -> dict:
        """Grille du projet pour la page Tile Diagnostic : {"ok", "grid_w", "num_blk"}."""
        grid = self._get_tile_grid()
        if not grid.get("ok"):
            return {"ok": False, "error": grid["error"]}
        return {"ok": True, "grid_w": grid["grid_w"], "num_blk": grid["num_blk"]}

    def diagnostic_map(self, threshold: float) -> dict:
        """
        Carte globale : pour chaque tuile, nombre de textures et de slots négligeables de chaque bloc.

        Bloc i d'une tuile = (bx, by) avec i = by * num_blk + bx. Slot négligeable : couverture < threshold (0-1).
        Returns:
            {"ok", "grid_w", "num_blk", "block_budget", "generated_at", "stale",
             "tiles": [{"tx", "ty", "n_tex": [..], "n_neg": [..]}]}
        """
        try:
            scan = self._load_scan_v2()
            if not scan["ok"]:
                return scan
            data = scan["data"]
            num_blk = data["num_blk"]
            block_px = data["block_px"] or 1
            tiles = []
            for t in data["tiles"]:
                n_tex = [0] * (num_blk * num_blk)
                n_neg = [0] * (num_blk * num_blk)
                for b in t["blocks"]:
                    i = b["by"] * num_blk + b["bx"]
                    n_tex[i] = len(b["mat_ids"])
                    n_neg[i] = sum(1 for c in (b["coverage_px"] or []) if c / block_px < threshold)
                tiles.append({"tx": t["tx"], "ty": t["ty"], "n_tex": n_tex, "n_neg": n_neg})
            return {"ok": True, "grid_w": data["grid_w"], "num_blk": num_blk, "block_budget": data["block_budget"],
                    "generated_at": data["generated_at"], "stale": self._qtre_cache_stale(data), "tiles": tiles}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def diagnostic_materials(self) -> dict:
        """Textures de la table du .terr présentes dans le scan, avec leur nombre de blocs (pour la recherche)."""
        try:
            scan = self._load_scan_v2()
            if not scan["ok"]:
                return scan
            grid = self._get_tile_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            surfaces = scan["data"]["surfaces"]
            counts = {}
            for t in scan["data"]["tiles"]:
                for b in t["blocks"]:
                    for m in b["mat_ids"]:
                        counts[m] = counts.get(m, 0) + 1
            mats = [{"id": m, "name": self._surface_name(surfaces, m), "n_blocks": n} for m, n in counts.items()]
            mats.sort(key=lambda x: x["name"].lower())
            return {"ok": True, "materials": mats}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _blocks_with_all(self, data: dict, mat_ids: list):
        """Blocs du scan qui contiennent toutes les textures mat_ids (tous les blocs si la liste est vide)."""
        wanted = set(mat_ids)
        for t in data["tiles"]:
            for b in t["blocks"]:
                if wanted <= set(b["mat_ids"]):
                    yield t, b

    def diagnostic_search_blocks(self, mat_ids: list) -> dict:
        """Recherche des blocs contenant toutes les textures choisies. Returns {"ok", "blocks": [[tx, ty, bx, by], ..]}."""
        try:
            if not mat_ids:
                return {"ok": False, "error": "Aucune texture choisie"}
            scan = self._load_scan_v2()
            if not scan["ok"]:
                return scan
            blocks = [[t["tx"], t["ty"], b["bx"], b["by"]] for t, b in self._blocks_with_all(scan["data"], mat_ids)]
            self._log(f"[DIAGNOSTIC] Recherche {len(mat_ids)} texture(s) : {len(blocks)} bloc(s)")
            return {"ok": True, "blocks": blocks}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def diagnostic_export_csv(self, threshold: float, mat_ids: list) -> dict:
        """
        Exporte les blocs en CSV (séparateur ;) dans outputs/generated/diagnostic_blocs.csv :
        tous les blocs, ou seulement ceux qui contiennent toutes les textures mat_ids.
        """
        try:
            import csv
            scan = self._load_scan_v2()
            if not scan["ok"]:
                return scan
            grid = self._get_tile_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            data = scan["data"]
            surfaces = data["surfaces"]
            num_blk = data["num_blk"]
            budget = data["block_budget"]
            block_px = data["block_px"] or 1

            out = Path(_session["current_project_path"]) / "outputs" / "generated" / "diagnostic_blocs.csv"
            out.parent.mkdir(parents=True, exist_ok=True)
            n_rows = 0
            with open(out, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["tx", "ty", "bx", "by", "lrs_x", "lrs_y", "n_textures", "budget", "depassement",
                            "slots_negligeables", "textures (couverture %)"])
                for t, b in self._blocks_with_all(data, mat_ids or []):
                    cov = b["coverage_px"]
                    names = [self._surface_name(surfaces, m) for m in b["mat_ids"]]
                    pcts = [c / block_px * 100 for c in cov] if cov else None
                    n_neg = sum(1 for p in pcts if p < threshold * 100) if pcts else ""
                    textures = " | ".join(f"{n} {p:.1f}" for n, p in zip(names, pcts)) if pcts else " | ".join(names)
                    n_tex = len(b["mat_ids"])
                    w.writerow([t["tx"], t["ty"], b["bx"], b["by"], t["tx"] * num_blk + b["bx"], t["ty"] * num_blk + b["by"],
                                n_tex, budget, "oui" if budget and n_tex > budget else "non", n_neg, textures])
                    n_rows += 1
            self._log(f"[DIAGNOSTIC] Export CSV : {n_rows} bloc(s) → {out}")
            return {"ok": True, "path": str(out), "n_rows": n_rows}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def diagnostic_inspect_tile(self, tx: int, ty: int, mode: str) -> dict:
        """
        Inspect d'une tuile (mode inspect, weights ou validate), coordonnées bornées par la grille.
        Returns: {"ok", "log", "img_b64"} (img_b64 = None pour validate)
        """
        try:
            import base64
            if mode not in ("inspect", "weights", "validate"):
                return {"ok": False, "error": f"Mode inconnu : {mode}"}
            grid = self._get_tile_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            grid_w = grid["grid_w"]
            tx, ty = int(tx), int(ty)
            if not (0 <= tx < grid_w and 0 <= ty < grid_w):
                return {"ok": False, "error_key": "diag.tile.out.of.grid", "max": grid_w - 1}

            dest_dir = Path(_session["current_project_path"]) / "outputs" / "generated" / "tiles"
            dest_dir.mkdir(parents=True, exist_ok=True)

            import masques_blocs
            if mode == "validate":
                return {"ok": False, "error": "Validate contrôlait les fichiers .ttile et _layer, qui ne sont plus lus"}
            cache = Path(_session["current_project_path"]) / "outputs" / "cache" / "masques_tuiles"
            poids = masques_blocs.poids_tuile(cache, tx, ty)
            if not poids:
                return {"ok": False, "error": f"Tuile ({tx},{ty}) absente du cache des masques : relancer le scan global"}
            if mode == "inspect":
                img_path = dest_dir / f"tile_{tx}_{ty}_cleanup.png"
                lignes = masques_blocs.image_inspect(poids, tx, ty, grid["num_blk"], 0.01,
                                                     self._satmap_propre_contexte()["palette"], img_path)
            else:
                img_path = dest_dir / f"tile_{tx}_{ty}_weights.png"
                lignes = masques_blocs.image_poids(poids, tx, ty, grid["num_blk"], img_path)
            self._log(f"[DIAGNOSTIC] Inspect ({tx},{ty}) mode={mode} (masques du Workbench)")
            log = "\n".join([f"MODE {mode.upper()} - Tile ({tx},{ty}), masques du Workbench"] + lignes)
            return {"ok": True, "log": log, "img_b64": base64.b64encode(img_path.read_bytes()).decode()}
        except Exception as e:
            import traceback
            return {"ok": False, "error": str(e), "log": traceback.format_exc()[-800:]}

    # ── Generation ───────────────────────────────────────────────────────────────

    def get_generation_data(self) -> dict:
        """Données de l'onglet Generation : textures du .terr, sources et biome choisi.

        Le moteur classique (pipeline v5, 13 masques tempérés) a été retiré le 18/11/2026 : la génération passe
        par les biomes climatiques (biomes_climat.py). Un projet encore réglé sur « classique » passe au tempéré."""
        if not _session["current_project_path"]:
            return {"ok": False}
        try:
            proj = Path(_session["current_project_path"])
            data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            textures = ["default"]
            surfaces_json = proj / "surfaces.json"
            if surfaces_json.exists():
                s = json.loads(surfaces_json.read_text(encoding="utf-8"))
                textures = list(s.get("materials", {}).keys()) or ["default"]
            moteur = data.get("generation", {}).get("moteur", "")
            if not moteur or moteur == "classique":
                moteur = "tempere"
            return {"ok": True, "textures": textures, "sources": data.get("paths", {}), "moteur": moteur}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ── Biomes climatiques ───────────────────────────────────────────

    def biomes_climat_liste(self) -> dict:
        """Biomes climatiques disponibles (data/biomes_climat/*.json)."""
        try:
            import biomes_climat as bc
            out = []
            for f in sorted(bc.DOSSIER.glob("*.json")):
                b = json.loads(f.read_text(encoding="utf-8"))
                out.append({"nom": f.stem, "label": b.get("label", f.stem), "label_en": b.get("label_en", f.stem),
                            "description": b.get("description", "")})
            return {"ok": True, "biomes": out}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def set_generation_moteur(self, moteur: str) -> dict:
        """Biome climatique choisi pour le projet (nom d'un fichier data/biomes_climat/<nom>.json)."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            pj = Path(_session["current_project_path"]) / "project.json"
            data = json.loads(pj.read_text(encoding="utf-8"))
            if data.get("generation", {}).get("moteur") != moteur:
                data.setdefault("generation", {})["moteur"] = moteur
                pj.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                self._log(f"[GENERATION] Moteur : {moteur}")
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def biome_climat_classes(self, nom: str) -> dict:
        """Classes du biome nom (sans calcul) et texture proposée ou déjà choisie pour chacune, avec les règles."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import biomes_climat as bc
            proj = Path(_session["current_project_path"])
            textures, budget, _ = self._biome_contexte()
            vals = self._biome_reglages(nom)
            b = bc.appliquer_reglages(bc.charger_biome(nom), vals)
            ordre = ["mer"] + [r["classe"] for r in b["regles"] if r["classe"] != "mer"]
            ordre = list(dict.fromkeys(ordre + [b.get("defaut", "sol_nu")]))
            saved = json.loads((proj / "project.json").read_text(encoding="utf-8")).get("biome_climat", {})
            assoc = saved.get("association", {}) if saved.get("nom") == nom else {}
            lignes = []
            for c in ordre:
                lab, col, vanilla = bc.CLASSES.get(c, (c, (128, 128, 128), ""))
                sug = bc.suggestion(c, textures)
                tex = assoc.get(c) if assoc.get(c) in textures else (sug if c not in assoc else "")
                lignes.append({"classe": c, "label": lab, "couleur": "#%02x%02x%02x" % tuple(col), "pct": None,
                               "vanilla": vanilla, "suggestion": sug, "texture": tex})
            regles = [{"classe": r["classe"], "label": bc.CLASSES.get(r["classe"], (r["classe"],))[0],
                       "si": r.get("si", {})} for r in b["regles"]]
            return {"ok": True, "lignes": lignes, "textures": textures, "budget": budget, "regles": regles,
                    "reglages": bc.reglages(bc.charger_biome(nom), vals),
                    "defaut": bc.CLASSES.get(b.get("defaut", "sol_nu"), (b.get("defaut", "sol_nu"),))[0],
                    "description": b.get("description", "")}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def _biome_reglages(self, nom: str) -> dict:
        """Réglages du biome nom enregistrés dans le projet (project.json, biome_climat_reglages)."""
        data = json.loads((Path(_session["current_project_path"]) / "project.json").read_text(encoding="utf-8"))
        return {k: float(v) for k, v in data.get("biome_climat_reglages", {}).get(nom, {}).items()}

    def biome_climat_set_reglages(self, nom: str, valeurs: dict) -> dict:
        """Enregistre les réglages du biome nom (valeurs à 0 / au lissage du JSON = retirées) ; renvoie les règles
        ajustées pour l'onglet Paramètres."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import biomes_climat as bc
            b = bc.charger_biome(nom)
            defauts = {r["cle"]: r["defaut"] for r in bc.reglages(b)}
            vals = {k: float(v) for k, v in (valeurs or {}).items() if k in defauts and float(v) != float(defauts[k])}
            pj = Path(_session["current_project_path"]) / "project.json"
            data = json.loads(pj.read_text(encoding="utf-8"))
            tous = data.setdefault("biome_climat_reglages", {})
            if vals:
                tous[nom] = vals
            else:
                tous.pop(nom, None)
            pj.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            ab = bc.appliquer_reglages(b, vals)
            regles = [{"classe": r["classe"], "label": bc.CLASSES.get(r["classe"], (r["classe"],))[0],
                       "si": r.get("si", {})} for r in ab["regles"]]
            return {"ok": True, "regles": regles}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def _biome_calcul(self, nom: str):
        """Signaux du terrain et masques du biome nom pour le projet courant : (sig, ordre, masques).

        Le masque d'exclusion du projet (noir = zone B préservée) est appliqué comme dans le pipeline v5 :
        aucune classe n'y est posée, sauf la mer."""
        import biomes_climat as bc
        proj = Path(_session["current_project_path"])
        cache, problem = _terrain_cache(proj)
        if problem == "no_cache":
            raise RuntimeError("Heightmap non analysée : lancez l'analyse dans Terrain > Atlas Métrique")
        if problem == "stale":
            raise RuntimeError("La heightmap a changé depuis l'analyse : relancez l'analyse dans Terrain > Atlas Métrique")
        sig = bc.signaux(cache, 4096)
        vals = self._biome_reglages(nom)
        if vals:
            self._log(f"[BIOME] Réglages : {', '.join(f'{k} = {v:g}' for k, v in vals.items())}")
        ordre, masques = bc.masques_biome(sig, bc.appliquer_reglages(bc.charger_biome(nom), vals))
        rel = json.loads((proj / "project.json").read_text(encoding="utf-8")).get("paths", {}).get("exclusion_mask", "")
        if rel:
            excl = Path(rel) if Path(rel).is_absolute() else proj / rel
            if excl.is_file():
                n = bc.appliquer_exclusion(masques, excl)
                self._log(f"[BIOME] Masque d'exclusion {excl.name} : zone B préservée ({n} % de la carte)")
        return sig, ordre, masques

    def _biome_contexte(self):
        """Textures du .terr (surfaces.json), budget du pipeline et taille d'un bloc à 4096 px."""
        proj = Path(_session["current_project_path"])
        s = proj / "surfaces.json"
        textures = list(json.loads(s.read_text(encoding="utf-8")).get("materials", {}).keys()) if s.exists() else []
        grid = self._get_project_grid()
        if not grid.get("ok"):
            raise RuntimeError(grid["error"])
        bloc_px = max(1, 4096 // (grid["grid_w"] * grid["num_blk"]))
        return textures, project_reader.get_block_budget(proj) - 1, bloc_px

    def biome_climat_apercu(self, nom: str) -> dict:
        """Aperçu du biome nom (couleurs génériques sur relief) et tableau classe → texture proposée."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import base64
            import biomes_climat as bc
            from PIL import Image
            proj = Path(_session["current_project_path"])
            textures, budget, bloc_px = self._biome_contexte()
            self._log(f"[BIOME] Biome {nom} : calcul des masques…")
            sig, ordre, masques = self._biome_calcul(nom)
            dossier = proj / "outputs" / "biomes" / nom
            dossier.mkdir(parents=True, exist_ok=True)
            png = bc.apercu(sig, ordre, masques, dossier / "apercu.png")
            b = bc.bilan(ordre, masques, bloc_px)
            saved = json.loads((proj / "project.json").read_text(encoding="utf-8")).get("biome_climat", {})
            assoc = saved.get("association", {}) if saved.get("nom") == nom else {}
            lignes = []
            for c in ordre:
                lab, col, vanilla = bc.CLASSES.get(c, (c, (128, 128, 128), ""))
                sug = bc.suggestion(c, textures)
                tex = assoc.get(c) if assoc.get(c) in textures else sug
                lignes.append({"classe": c, "label": lab, "couleur": "#%02x%02x%02x" % tuple(col),
                               "pct": b["pct"].get(c, 0), "vanilla": vanilla, "suggestion": sug, "texture": tex})
            with Image.open(png) as im:
                im.thumbnail((900, 900), Image.LANCZOS)
                buf = io.BytesIO()
                im.convert("RGB").save(buf, format="JPEG", quality=88)
            depasse = sum(v for k, v in b["histogramme"].items() if k > budget)
            self._log(f"[BIOME] {len(ordre)} classes, {depasse} blocs au-delà de {budget} classes (corrigés à l'export)")
            return {"ok": True, "img_b64": base64.b64encode(buf.getvalue()).decode(), "lignes": lignes,
                    "textures": textures, "budget": budget, "blocs_depasses": depasse, "apercu_path": str(png)}
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._log(f"[BIOME] Échec : {type(e).__name__}: {e}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def biome_climat_exporter(self, nom: str, association: dict) -> dict:
        """Masques du biome nom par texture (classes de même texture fusionnées, budget par bloc respecté),
        PNG 16 bits dans outputs/masks/biome_<nom>/ ; l'association est gardée dans project.json. Une classe sans
        texture (absente du projet) sort quand même son masque, « manquant_<classe> »."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import biomes_climat as bc
            proj = Path(_session["current_project_path"])
            textures, budget, bloc_px = self._biome_contexte()
            inconnues = sorted({t for t in association.values() if t and t not in textures})
            if inconnues:
                return {"ok": False, "error": "Textures absentes de la liste des surfaces du terrain : " + ", ".join(inconnues)}
            pj = proj / "project.json"
            data = json.loads(pj.read_text(encoding="utf-8"))
            data["biome_climat"] = {"nom": nom, "association": association, "updated": datetime.now().isoformat()}
            pj.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            sig, ordre, masques = self._biome_calcul(nom)
            ordre_t, masques_t = bc.par_texture(ordre, masques, association)
            corriges = bc.limiter_budget(ordre_t, masques_t, budget, bloc_px)
            b = bc.charger_biome(nom)
            entete = [f"MGP — biome {b.get('label', nom)} ({nom}) — {proj.name} — {datetime.now():%Y-%m-%d %H:%M}",
                      f"{len(ordre)} classes, {len(ordre_t)} masques ; {corriges} blocs ramenés à {budget} textures "
                      f"(budget du projet moins un slot pour le mappeur)"]
            dossier = bc.exporter_masques_16(ordre_t, masques_t, proj / "outputs" / "masks" / f"biome_{nom}",
                                             bc.groupes_par_texture(ordre, association), entete)
            manquantes = [c for c in ordre if not association.get(c)]
            self._log(f"[BIOME] {len(ordre)} classes → {len(ordre_t)} masques ; {corriges} blocs ramenés à {budget} "
                      f"textures ; masques écrits dans {dossier}"
                      + (f" ; sans texture dans le projet : {', '.join(manquantes)}" if manquantes else ""))
            return {"ok": True, "dossier": str(dossier), "n_textures": len(ordre_t), "n_classes": len(ordre),
                    "blocs_corriges": corriges, "budget": budget, "manquantes": manquantes}
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._log(f"[BIOME] Échec de l'export : {type(e).__name__}: {e}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    # ── Textures du projet ───────────────────────────────────────────────────────


    # ── Satmap ───────────────────────────────────────────────────────────────────

    def _heights_for_sea(self, proj: Path, rp: dict, grid: dict, data_dir: Path, tile_prefix: str, tag: str):
        """Altitudes (nord en haut) : terrain exporté par l'API réseau du Workbench (altitudes_exporter, retouches
        comprises) ; à défaut, cache de l'atlas s'il correspond à la heightmap du projet, sinon le fichier .asc ;
        sinon None."""
        import numpy as np
        f, meta = self._altitudes_fichiers(proj)
        if f.exists() and meta.exists():
            m = json.loads(meta.read_text(encoding="utf-8"))
            self._log(f"{tag} Mer : altitudes exportées par le Workbench le {m.get('date', '?')}")
            return np.load(f)
        self._log(f"{tag} Altitudes du Workbench non exportées (onglet Satmap propre) : heightmap du projet")
        cache, problem = _terrain_cache(proj)
        if not problem:
            with np.load(str(cache), allow_pickle=True) as d:
                heights = d["heightmap"]
            self._log(f"{tag} Mer : heightmap du projet (cache de l'atlas)")
            return heights
        data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
        hm = _project_heightmap(proj, data)
        if hm is not None:
            from pipeline_v5 import load_heightmap_asc
            heights, _ = load_heightmap_asc(hm)
            self._log(f"{tag} Mer : heightmap du projet ({hm.name})")
            return heights
        self._log(f"{tag} Heightmap introuvable : carte sans mer")
        return None

    @staticmethod
    def _altitudes_fichiers(proj: Path):
        """Cache des altitudes exportées par le Workbench : (tableau .npy, métadonnées .json)."""
        d = Path(proj) / "outputs" / "cache"
        return d / "altitudes_workbench.npy", d / "altitudes_workbench.json"

    def _verifier_monde(self, port: int, grid: dict, terrain: int = 0):
        """Message d'erreur si le terrain ouvert dans le Workbench n'est pas celui du projet (grille, taille), sinon None."""
        import workbench_net
        info = workbench_net.appeler(int(port), "GetTerrainInfo", {"terrainIndex": int(terrain)}, 30)
        taille_wb = (int(info.get("resolutionX", 0)) - 1) * float(info.get("unitScale", 0))
        taille_proj = grid["grid_w"] * grid["tile_size_m"]
        if int(info.get("tilesX", 0)) != int(grid["grid_w"]) or abs(taille_wb - taille_proj) > 1:
            return (f"Le monde ouvert dans le Workbench ({info.get('tilesX')} tuiles, {taille_wb:.0f} m) n'est pas "
                    f"celui du projet ({grid['grid_w']} tuiles, {taille_proj:.0f} m) : ouvrir le bon monde")
        return None

    def altitudes_exporter(self, port: int, terrain: int = 0) -> dict:
        """Fait lire au Workbench (API réseau, GetTileHeightmap) les altitudes de tout le terrain ouvert et les garde
        en cache dans le projet : topos, carte 2D et onglet EAU les lisent ensuite à la place du .bterr."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import time
            import numpy as np
            import workbench_net
            proj = Path(_session["current_project_path"])
            grid = self._get_project_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            err = self._verifier_monde(port, grid, terrain)
            if err:
                return {"ok": False, "error": err}
            self._log(f"[ALTITUDES] Lecture des altitudes par le Workbench (port {port}, terrain {terrain})…")
            t0 = time.time()
            H, info = workbench_net.exporter_altitudes(int(port), int(terrain), log=self._log)
            f, meta = self._altitudes_fichiers(proj)
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f.stem + ".tmp.npy")
            np.save(tmp, H)
            tmp.replace(f)
            m = {"date": time.strftime("%d/%m/%Y %H:%M"), "taille_px": int(H.shape[0]),
                 "min_m": round(float(H.min()), 2), "max_m": round(float(H.max()), 2),
                 "terrain": {k: info.get(k) for k in ("resolutionX", "resolutionY", "tilesX", "tilesY", "unitScale")}}
            meta.write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
            self._log(f"[ALTITUDES] {H.shape[0]} x {H.shape[1]} points, de {m['min_m']} à {m['max_m']} m, "
                      f"en {time.time() - t0:.0f} s")
            return {"ok": True, **m, "secondes": round(time.time() - t0)}
        except Exception as e:
            self._log(f"[ALTITUDES] Échec : {e}")
            return {"ok": False, "error": str(e)}

    def _water_bodies(self, proj: Path, rp: dict, tag: str):
        """Lacs et rivières des .layer du monde (dossier parent de Terrain), cache dans outputs/cache ; None si absent."""
        from water_layers import load_water
        wr = load_water(Path(rp["terrain_dir"]).parent, proj / "outputs" / "cache" / "water_layers.json", log=self._log)
        if not wr.get("ok"):
            self._log(f"{tag} {wr.get('error')} : lacs et rivières non dessinés")
            return None
        self._log(f"{tag} {len(wr['bodies'])} lacs et rivières lus dans {wr['files']} .layer"
                  f"{' (cache)' if wr['cached'] else ''}")
        return wr["bodies"]

    def generate_fond_topo(self, size: int = 4096, gamma: float = 0.7, contrast: float = 1.2,
                           saturation: float = 1.15, white: float = 0.12, water: bool = True,
                           style: str = "satellite", legende: bool = False,
                           lang: str = "FR", talus: float = 0) -> dict:
        """Fond de la carte du jeu (topo), taille multiple de 4, avec une miniature (img_b64) en retour.

        style "satellite" : dernière satmap du projet, mer recolorée d'après le terrain (fond_topo_<size>.png) ;
        style "militaire" : aplats et relief façon carte des années 80 (fond_topo_militaire_<size>.png), sans satmap ;
        style "realiste" : satmap la plus fine + routes, arbres et toits dessinés (fond_topo_realiste_<size>.png).
        legende (style militaire) :
        cartouche incrusté dans un coin libre, la légende seule est toujours écrite (legende_militaire.png) ;
        talus (style militaire) : seuil en degrés de l'ombrage des pentes fortes, 0 = sans (True = 30°).
        """
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import base64
            from PIL import Image
            from fond_topo import find_satmap, generate_fond_topo
            proj = Path(_session["current_project_path"])
            gen_dir = proj / "outputs" / "generated"
            militaire = style == "militaire"
            realiste = style == "realiste"
            if realiste:
                from fond_realiste import find_satmap_fine
            sat_dir = proj / "outputs" / "satmap_propre"
            satmap = None if militaire else (find_satmap_fine(sat_dir) if realiste else find_satmap(sat_dir))
            if satmap is None and not militaire:
                return {"ok": False, "error": "Aucune satmap dans outputs/satmap_propre : générez d'abord la satmap (onglet SATMAP PROPRE)"}
            grid = self._get_project_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            rp = self._get_terrain_dirs()
            if not rp.get("ok"):
                return {"ok": False, "error": f"Addon invalide : {rp.get('error')}"}
            data_dir = Path(rp["data_dir"])
            prefix = project_reader.get_tile_prefix(data_dir)
            if not prefix.get("ok"):
                return {"ok": False, "error": prefix.get("error", "Préfixe des tuiles introuvable")}
            heights = self._heights_for_sea(proj, rp, grid, data_dir, prefix["tile_prefix"], "[TOPO]")
            bodies = self._water_bodies(proj, rp, "[TOPO]") if water else None
            size = int(size) // 4 * 4
            if militaire:
                if heights is None:
                    return {"ok": False, "error": "Terrain introuvable : le fond militaire a besoin des altitudes"}
                out = gen_dir / f"fond_topo_militaire_{size}.png"
                res = self._fond_militaire(proj, rp, grid, data_dir, prefix["tile_prefix"], heights, bodies, out, size,
                                           bool(legende), str(lang or "FR"),
                                           30.0 if talus is True else float(talus or 0))
            elif realiste:
                out = gen_dir / f"fond_topo_realiste_{size}.png"
                res = self._fond_realiste(proj, rp, grid, satmap, heights, bodies, out, size)
            else:
                out = gen_dir / f"fond_topo_{size}.png"
                self._log(f"[TOPO] Fond de carte {size} px (gamma {gamma:g}, contraste {contrast:g}, "
                          f"saturation {saturation:g}, voile {white:g})…")
                res = generate_fond_topo(satmap, heights, out, size=size, gamma=float(gamma), contrast=float(contrast),
                                         saturation=float(saturation), white=float(white), water=bodies,
                                         terrain_size_m=grid["grid_w"] * grid["tile_size_m"],
                                         port=self._port_layers(Path(rp["terrain_dir"]).parent, proj),
                                         log=self._log)
            if not res.get("ok"):
                return res
            Image.MAX_IMAGE_PIXELS = None
            with Image.open(out) as img:
                img.thumbnail((900, 900), Image.LANCZOS)
                buf = io.BytesIO()
                img.convert("RGB").save(buf, format="JPEG", quality=85)
            res["img_b64"] = base64.b64encode(buf.getvalue()).decode()
            res["filename"] = out.name
            res["satmap"] = satmap.name if satmap else ""
            return res
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._log(f"[TOPO] Échec : {type(e).__name__}: {e}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def _fond_militaire(self, proj: Path, rp: dict, grid: dict, data_dir: Path, tile_prefix: str,
                        heights, bodies, out: Path, size: int, legende: bool = False,
                        lang: str = "FR", talus: float = 0) -> dict:
        """Rassemble arbres et objets de port (.layer) du monde puis écrit le fond militaire."""
        from fond_militaire import generate_fond_militaire
        from layer_vegetation import load_vegetation
        world_dir = Path(rp["terrain_dir"]).parent
        veg = load_vegetation(world_dir, proj / "outputs" / "cache" / "vegetation_layers.npz", log=self._log)
        if not veg.get("ok"):
            self._log(f"[TOPO] {veg.get('error')} : forêts tirées des seules textures")
        port = self._port_layers(world_dir, proj)
        self._log(f"[TOPO] Fond militaire {size} px…")
        # forêts et champs peints : masques exportés par le Workbench
        masques = self._masques_diagnostic()
        return generate_fond_militaire(heights, out, grid["grid_w"] * grid["tile_size_m"], size=size,
                                       trees=veg if veg.get("ok") else None,
                                       water=bodies, port=port, talus=talus,
                                       legende=legende, lang=lang, log=self._log, masques=masques)

    def _port_layers(self, world_dir: Path, proj: Path):
        """Objets de port des .layer (cache outputs/cache/port_layers.npz), ou None."""
        from layer_port import load_port
        port = load_port(world_dir, proj / "outputs" / "cache" / "port_layers.npz", log=self._log)
        if not port.get("ok"):
            self._log(f"[TOPO] {port.get('error')} : pas de quais")
            return None
        self._log(f"[TOPO] {len(port['genre'])} objets de port (quais, murs, escaliers, bollards…) lus dans "
                  f"{port['files']} .layer{' (cache)' if port['cached'] else ''}")
        return port

    def generate_map_config(self, masquer_murs: bool = False) -> dict:
        """Config de carte des courbes de niveau (outputs/generated/MGP_MapFullscreen_courbes.conf) du projet.

        masquer_murs : murs du .topo invisibles en jeu, quand un script du mod les dessine (lignes vectorielles de carte).
        """
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            from fond_topo import write_map_config
            out = write_map_config(Path(_session["current_project_path"]) / "outputs" / "generated", bool(masquer_murs))
            self._log(f"[TOPO] Config des courbes de niveau écrite : {out.name}"
                      f"{' (murs du .topo masqués)' if masquer_murs else ''}")
            return {"ok": True, "path": str(out), "filename": out.name}
        except Exception as e:
            self._log(f"[TOPO] Échec de la config de carte : {type(e).__name__}: {e}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def _fond_realiste(self, proj: Path, rp: dict, grid: dict, satmap: Path, heights, bodies, out: Path,
                       size: int) -> dict:
        """Rassemble arbres (.layer), routes et bâtiments (export du Workbench) puis écrit le fond satellite réaliste."""
        from fond_realiste import generate_fond_realiste
        from layer_vegetation import load_vegetation
        world_dir = Path(rp["terrain_dir"]).parent
        cache = proj / "outputs" / "cache"
        veg = load_vegetation(world_dir, cache / "vegetation_layers.npz", log=self._log)
        if not veg.get("ok"):
            self._log(f"[TOPO] {veg.get('error')} : pas d'arbres")
        export = carte_workbench.chemin_export(proj)
        if not export.exists():
            return {"ok": False, "error": "Routes et bâtiments non exportés : bouton « Exporter du Workbench » de "
                                          "l'onglet Topo (style réaliste), le monde ouvert avec l'addon Mapgenerator"}
        c = carte_workbench.lire_carte(export, grid["grid_w"] * grid["tile_size_m"])
        buildings, roads, revs = c["batiments"], c["routes"], c["revetements"]
        self._log(f"[TOPO] {len(roads)} routes et {len(buildings)} bâtiments lus dans l'export du Workbench "
                  f"({export.name}) ; générateurs non routiers ignorés : {c['ignorees']}")
        return generate_fond_realiste(satmap, heights, out, grid["grid_w"] * grid["tile_size_m"], size=size,
                                      trees=veg if veg.get("ok") else None, buildings=buildings, roads=roads,
                                      water=bodies, port=self._port_layers(world_dir, proj), log=self._log,
                                      revetements=revs, categories=c["categories"])

    def topo_exporter_carte(self, port: int) -> dict:
        """Fait exporter par le Workbench (monde ouvert, addon Mapgenerator chargé) les routes et les bâtiments
        du monde dans le projet ; la topo réaliste les lit ensuite à la place du .topo."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            proj = Path(_session["current_project_path"])
            # garde-fou : le terrain ouvert dans le Workbench doit être celui du projet (même grille et même taille)
            grid = self._get_project_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            err = self._verifier_monde(port, grid)
            if err:
                return {"ok": False, "error": err}
            f = carte_workbench.chemin_export(proj)
            self._log(f"[TOPO] Export des routes et bâtiments par le Workbench (port {port}) vers {f}")
            r = carte_workbench.exporter(int(port), f, 3600)
            if r.get("status") != "ok":
                return {"ok": False, "error": r.get("message") or "réponse du Workbench sans succès"}
            self._log(f"[TOPO] Export terminé : {r.get('message')}")
            return {"ok": True, "message": r.get("message"), "path": str(f)}
        except Exception as e:
            self._log(f"[TOPO] Échec de l'export : {e}")
            return {"ok": False, "error": str(e)}

    def eau_analyse(self) -> dict:
        """Onglet EAU : propositions de formes de lacs et de Width de rivières ajustées à l'eau réelle.

        Analyse tous les .layer du monde qui contiennent de l'eau ; les propositions restent en mémoire
        pour eau_ecrire. Renvoie un résumé par calque.
        """
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import time as _time
            from eau_layers import analyse, find_water_layers
            t0 = _time.time()
            proj = Path(_session["current_project_path"])
            grid = self._get_project_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            rp = self._get_terrain_dirs()
            if not rp.get("ok"):
                return {"ok": False, "error": f"Addon invalide : {rp.get('error')}"}
            data_dir = Path(rp["data_dir"])
            prefix = project_reader.get_tile_prefix(data_dir)
            if not prefix.get("ok"):
                return {"ok": False, "error": prefix.get("error", "Préfixe des tuiles introuvable")}
            heights = self._heights_for_sea(proj, rp, grid, data_dir, prefix["tile_prefix"], "[EAU]")
            if heights is None:
                return {"ok": False, "error": "Terrain introuvable : l'analyse de l'eau a besoin des altitudes"}
            world_dir = Path(rp["terrain_dir"]).parent
            files = find_water_layers(world_dir)
            if not files:
                return {"ok": False, "error": f"Aucun lac ni rivière dans les .layer de {world_dir}"}
            self._log(f"[EAU] Analyse de {len(files)} calques avec de l'eau…")
            props = analyse(world_dir, files, heights, grid["grid_w"] * grid["tile_size_m"], log=self._log)
            self._eau = {"proj": str(proj), "world": str(world_dir), "props": props}
            rows = []
            for f in files:
                ps = [p for p in props if p["file"] == f]
                mod = [p for p in ps if p["status"] == "modifié"]
                rows.append({
                    "file": f, "lakes": sum(p["kind"] == "lake" for p in ps), "rivers": sum(p["kind"] == "river" for p in ps),
                    "modified": len(mod),
                    "avant_ha": round(sum(p["carte_avant_m2"] for p in mod) / 1e4, 2),
                    "apres_ha": round(sum(p["carte_apres_m2"] for p in mod) / 1e4, 2),
                    "eau_ha": round(sum(p["eau_m2"] for p in mod) / 1e4, 2),
                    "manual": sum(p["status"] in ("à la main", "erreur", "marais ?", "sans eau") for p in ps),
                    "details": [f"{'Lac' if p['kind'] == 'lake' else 'Rivière'} x {p['cx']} z {p['cz']} : {p['status']} — {p['note']}"
                                for p in ps if p["status"] not in ("ok",)],
                })
            n_mod = sum(r["modified"] for r in rows)
            secs = round(_time.time() - t0, 1)
            self._log(f"[EAU] {len(props)} lacs et rivières, {n_mod} à ajuster ({secs} s)")
            return {"ok": True, "rows": rows, "bodies": len(props), "modified": n_mod, "seconds": secs,
                    "world": str(world_dir)}
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._log(f"[EAU] Échec : {type(e).__name__}: {e}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def eau_ecrire(self, files: list) -> dict:
        """Écrit les calques choisis, corrigés, dans outputs/eau_corrigee/<date>/ (jamais dans le mod)."""
        st = getattr(self, "_eau", None)
        if not st or not _session["current_project_path"] or Path(st["proj"]) != Path(_session["current_project_path"]):
            return {"ok": False, "error": "Lancez d'abord l'analyse"}
        try:
            import time as _time
            from eau_layers import write
            files = set(files or [])
            props = [p for p in st["props"] if p["file"] in files]
            if not any(p["status"] == "modifié" for p in props):
                return {"ok": False, "error": "Aucune correction dans les calques cochés"}
            out = Path(st["proj"]) / "outputs" / "eau_corrigee" / _time.strftime("%Y-%m-%d_%H%M%S")
            res = write(st["world"], out, props, log=self._log)
            if res.get("ok"):
                from eau_layers import etat
                res["etat"] = etat(out)
            return res
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._log(f"[EAU] Échec de l'écriture : {type(e).__name__}: {e}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def _eau_out_dir(self, out_dir: str) -> Path:
        """Dossier de sortie EAU du projet courant (refuse tout autre chemin)."""
        if not _session["current_project_path"]:
            raise RuntimeError("Aucun projet ouvert")
        base = (Path(_session["current_project_path"]) / "outputs" / "eau_corrigee").resolve()
        p = Path(out_dir).resolve()
        if p.parent != base or not (p / "manifest.json").is_file():
            raise RuntimeError("Dossier de sortie EAU invalide")
        return p

    def eau_appliquer(self, out_dir: str, rel: str) -> dict:
        """Remplace un calque du mod par sa version corrigée (original gardé), Workbench fermé."""
        try:
            from eau_layers import appliquer, etat
            p = self._eau_out_dir(out_dir)
            res = appliquer(p, rel, log=self._log)
            res["etat"] = etat(p)
            return res
        except Exception as e:
            self._log(f"[EAU] {rel} non appliqué : {e}")
            return {"ok": False, "error": str(e)}

    def eau_restaurer(self, out_dir: str, rel: str) -> dict:
        """Remet dans le mod l'original d'un calque appliqué."""
        try:
            from eau_layers import etat, restaurer
            p = self._eau_out_dir(out_dir)
            res = restaurer(p, rel, log=self._log)
            res["etat"] = etat(p)
            return res
        except Exception as e:
            self._log(f"[EAU] {rel} non restauré : {e}")
            return {"ok": False, "error": str(e)}

    def generate_map2d(self, size: int = 8192, vegetation: bool = True, relief_strength: float = 1.0,
                       water: bool = True) -> dict:
        """Carte 2D dans l'esprit de la carte du jeu : relief des normales Workbench, mer, végétation.

        Écrit outputs/generated/carte2d_<size>.png et renvoie une miniature (img_b64).
        """
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import base64
            from PIL import Image
            from map2d import generate_map2d
            proj = Path(_session["current_project_path"])
            grid = self._get_project_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}
            rp = self._get_terrain_dirs()
            if not rp.get("ok"):
                return {"ok": False, "error": f"Addon invalide : {rp.get('error')}"}
            data_dir = Path(rp["data_dir"])
            prefix = project_reader.get_tile_prefix(data_dir)
            if not prefix.get("ok"):
                return {"ok": False, "error": prefix.get("error", "Préfixe des tuiles introuvable")}

            heights = self._heights_for_sea(proj, rp, grid, data_dir, prefix["tile_prefix"], "[CARTE2D]")

            # Arbres et buissons des .layer du monde (dossier parent de Terrain), cache dans outputs/cache
            trees = None
            if vegetation:
                from layer_vegetation import load_vegetation
                world_dir = Path(rp["terrain_dir"]).parent
                veg = load_vegetation(world_dir, proj / "outputs" / "cache" / "vegetation_layers.npz", log=self._log)
                if veg.get("ok"):
                    trees = veg
                    self._log(f"[CARTE2D] {len(veg['x'])} arbres et buissons lus dans {veg['files']} .layer"
                              f"{' (cache)' if veg['cached'] else ''}")
                else:
                    self._log(f"[CARTE2D] {veg.get('error')} : végétation tirée des textures de forêt")

            size = int(size)
            out = proj / "outputs" / "generated" / f"carte2d_{size}.png"
            self._log(f"[CARTE2D] Génération {size} px (végétation {'oui' if vegetation else 'non'}, relief {relief_strength:g})…")
            res = generate_map2d(heights, out, grid["grid_w"], size=size, vegetation=bool(vegetation),
                                 relief_strength=float(relief_strength), trees=trees,
                                 terrain_size_m=grid["grid_w"] * grid["tile_size_m"],
                                 water=self._water_bodies(proj, rp, "[CARTE2D]") if water else None,
                                 log=self._log, masques=self._masques_diagnostic())
            if not res.get("ok"):
                self._log(f"[CARTE2D] Échec : {res.get('error')}")
                return res
            Image.MAX_IMAGE_PIXELS = None
            with Image.open(out) as img:
                img.thumbnail((900, 900), Image.LANCZOS)
                buf = io.BytesIO()
                img.convert("RGB").save(buf, format="JPEG", quality=85)
            res["img_b64"] = base64.b64encode(buf.getvalue()).decode()
            res["filename"] = out.name
            return res
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._log(f"[CARTE2D] Échec : {type(e).__name__}: {e}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    # ── Satmap propre (aucun fichier du jeu : masques officiels du Workbench + palette + relief) ──────────

    def _satmap_propre_contexte(self) -> dict:
        """Projet ouvert, réglages, dossiers et palette fusionnée (défaut + remplacements du projet)."""
        import satmap_propre as sp
        proj = Path(_session["current_project_path"])
        data = json.loads((proj / "project.json").read_text(encoding="utf-8"))
        reglages = {"port": 5775, "terrain": 0, "graine": 1, **data.get("satmap_propre", {})}
        masques = data.get("paths", {}).get("satmap_propre_masques") or str(proj / "outputs" / "satmap_propre" / "masques")
        fichier_proj = proj / "satmap_propre_palette.json"
        remplacements = json.loads(fichier_proj.read_text(encoding="utf-8")) if fichier_proj.exists() else {}
        palette = sp.charger_palette(sp.PALETTE_DEFAUT)
        for nom, e in remplacements.items():
            palette["surfaces"][nom.lower()] = {**palette["surfaces"].get(nom.lower(), {}), **e}
        return {"proj": proj, "data": data, "reglages": reglages, "masques": Path(masques),
                "sortie": proj / "outputs" / "satmap_propre", "cache": proj / "outputs" / "cache" / "satmap_propre",
                "palette": palette, "remplacements": remplacements, "fichier_palette": fichier_proj}

    def satmap_propre_etat(self) -> dict:
        """État de l'onglet : masques présents, taille de la satmap, heightmap, palette des surfaces peintes."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import satmap_propre as sp
            c = self._satmap_propre_contexte()
            res = {"ok": True, "reglages": c["reglages"], "dossier_masques": str(c["masques"]), "surfaces": []}
            try:
                res["infos"] = sp.infos_workbench(c["data"].get("workbench_info_raw", ""))
            except ValueError as e:
                res["infos_erreur"] = str(e)
            hm = _project_heightmap(c["proj"], c["data"])
            res["heightmap"] = hm.name if hm else None
            pngs = sorted(c["masques"].glob("*.png")) if c["masques"].is_dir() else []
            res["nb_masques"] = len(pngs)
            if pngs:
                res["date_masques"] = datetime.fromtimestamp(max(p.stat().st_mtime for p in pngs)).strftime("%d/%m/%Y %H:%M")
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = None
            for p in pngs:
                # surface peinte = masque non vide (lecture complète : quelques secondes par masque sur une grande carte)
                if Image.open(p).getbbox() is None:
                    continue
                rgb, grain, echelle, origine = sp.entree(c["palette"], p.stem)
                rp = c["remplacements"].get(p.stem)
                if rp is not None:
                    origine = "middle" if str(rp.get("src", "")).startswith("middle") else "projet"
                res["surfaces"].append({"nom": p.stem, "rgb": [round(v) for v in rgb], "grain": grain, "echelle": echelle,
                                        "origine": origine})
            for nom in (sp.NOM_RELIEF, sp.NOM_PLAT):
                if (c["sortie"] / nom).exists():
                    res.setdefault("sorties", []).append(str(c["sortie"] / nom))
            return res
        except Exception as e:
            import traceback
            return {"ok": False, "error": str(e), "traceback": traceback.format_exc()[-800:]}

    def satmap_propre_exporter_masques(self, port: int, terrain: int) -> dict:
        """Fait exporter par le Workbench ouvert les masques des surfaces dans le dossier des masques du projet."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import workbench_net
            c = self._satmap_propre_contexte()
            dossier = c["masques"]
            dossier.mkdir(parents=True, exist_ok=True)
            # marque retirée seulement à la fin d'un export réussi : tant qu'elle est là, la génération refuse
            import satmap_propre as sp
            (dossier / sp.MARQUE_EXPORT).write_text(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
            # anciens masques retirés : une surface enlevée du terrain ne doit pas rester dans la satmap
            for p in dossier.glob("*.png"):
                p.unlink()
            self._log(f"[SATMAP PROPRE] Export des masques par le Workbench (port {port}, terrain {terrain}) vers {dossier}")
            ok = workbench_net.exporter_masques(int(port), int(terrain), str(dossier), 3600)
            # liste des surfaces du terrain (numéros des tuiles, textures proposées par l'onglet Génération)
            self._ecrire_surfaces_workbench(c["proj"], int(port), int(terrain))
            # masques vides (surfaces de la liste du terrain jamais peintes) effacés : ce dossier ne sert qu'à la
            # satmap (pour réimporter des masques dans le terrain, il faudrait au contraire garder les vides)
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = None
            toutes, vides = [], []
            for p in sorted(dossier.glob("*.png")):
                toutes.append(p.stem)
                with Image.open(p) as im:
                    vide = im.getbbox() is None
                if vide:
                    vides.append(p.stem)
                    p.unlink()
            (dossier / "surfaces_du_terrain.json").write_text(json.dumps(
                {"surfaces": toutes, "vides_effaces": vides}, indent=1, ensure_ascii=False), encoding="utf-8")
            if vides:
                self._log(f"[SATMAP PROPRE] {len(vides)} masques vides effacés (surfaces non peintes)")
            n = len(list(dossier.glob("*.png")))
            data = c["data"]
            data["satmap_propre"] = {**c["reglages"], "port": int(port), "terrain": int(terrain)}
            (c["proj"] / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            if not ok or n == 0:
                return {"ok": False, "error": f"Le Workbench n'a pas exporté les masques ({n} fichier(s))"}
            (dossier / sp.MARQUE_EXPORT).unlink(missing_ok=True)
            self._log(f"[SATMAP PROPRE] {n} masques exportés")
            return {"ok": True, "nb": n, "vides": len(vides)}
        except Exception as e:
            self._log(f"[SATMAP PROPRE] Échec de l'export : {e}")
            return {"ok": False, "error": str(e)}

    def satmap_propre_couleurs_middles(self, port: int, terrain: int) -> dict:
        """Couleurs des surfaces du terrain absentes de la palette (textures de mod), calculées d'après leur texture
        middle (palette_middles.py), écrites dans la palette du projet. Une couleur retouchée à la main est gardée."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import satmap_propre as sp
            import palette_middles as pm
            c = self._satmap_propre_contexte()
            defaut = sp.charger_palette(sp.PALETTE_DEFAUT)
            self._log(f"[SATMAP PROPRE] Couleurs des textures hors palette d'après leur middle (port {port})")
            dossier_mod = (c["data"].get("paths") or {}).get("addon_reforger") or None
            # liste des matériaux : Workbench ouvert, sinon la dernière lue (surfaces.json, écrit à l'export des masques)
            emats = None
            try:
                import workbench_net
                emats = workbench_net.appeler(int(port), "GetSurfaceMaterials", {"terrainIndex": int(terrain)}, 60)["materials"]
            except Exception as e:
                f_surf = c["proj"] / "surfaces.json"
                emats = json.loads(f_surf.read_text(encoding="utf-8")).get("emat") if f_surf.exists() else None
                if not emats:
                    raise
                self._log(f"[SATMAP PROPRE] Workbench injoignable ({e}) : surfaces lues dans surfaces.json")
            props = pm.proposer(int(port), int(terrain), defaut, self._log, dossier_mod=dossier_mod, emats=emats)
            rempl = dict(c["remplacements"])
            faites, gardees, sans = [], [], []
            for p in props:
                if p["rgb"] is None:
                    sans.append(f"{p['nom']} ({p['detail']})")
                    continue
                avant = rempl.get(p["nom"])
                if avant and not str(avant.get("src", "")).startswith("middle"):
                    gardees.append(p["nom"])
                    continue
                e = {"rgb": [int(round(v)) for v in p["rgb"]], "grain": 0.8, "scale": 3.0,
                     "src": f"middle ({p['origine']}) : {p['detail']}"}
                if p["sombre"] and p["clair"]:
                    e["sombre"], e["clair"] = p["sombre"], p["clair"]
                rempl[p["nom"]] = e
                faites.append(p["nom"])
            if rempl:
                c["fichier_palette"].write_text(json.dumps(rempl, indent=1, ensure_ascii=False), encoding="utf-8")
            self._log(f"[SATMAP PROPRE] {len(faites)} couleur(s) calculée(s), {len(gardees)} retouche(s) gardée(s), "
                      f"{len(sans)} sans middle lisible")
            return {"ok": True, "faites": faites, "gardees": gardees, "sans": sans}
        except Exception as e:
            self._log(f"[SATMAP PROPRE] Échec du calcul des couleurs : {e}")
            return {"ok": False, "error": str(e)}

    def satmap_propre_palette(self, surfaces: list) -> dict:
        """Enregistre les couleurs modifiées du projet : [{nom, rgb, grain, echelle}] ; une entrée égale au défaut est retirée."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import satmap_propre as sp
            c = self._satmap_propre_contexte()
            defaut = sp.charger_palette(sp.PALETTE_DEFAUT)
            rempl = dict(c["remplacements"])
            for s in surfaces:
                nom = s["nom"]
                e = {"rgb": [int(v) for v in s["rgb"]], "grain": float(s["grain"]), "scale": float(s["echelle"])}
                avant = rempl.get(nom, {})
                rgb0, g0, e0, _ = sp.entree(defaut, nom)
                if [round(v) for v in rgb0] == e["rgb"] and g0 == e["grain"] and e0 == e["scale"] and "sombre" not in avant:
                    rempl.pop(nom, None)
                elif [round(v) for v in avant.get("rgb", [])] != e["rgb"] or avant.get("grain") != e["grain"] \
                        or avant.get("scale") != e["scale"]:
                    # entrée retouchée à la main : ses teintes (sombre, clair) restent, son origine devient « projet »
                    rempl[nom] = {**avant, **e, "src": "projet (retouche)"}
            if rempl:
                c["fichier_palette"].write_text(json.dumps(rempl, indent=1, ensure_ascii=False), encoding="utf-8")
            elif c["fichier_palette"].exists():
                c["fichier_palette"].unlink()
            self._log(f"[SATMAP PROPRE] Palette du projet : {len(rempl)} surface(s) modifiée(s)")
            return {"ok": True, "nb": len(rempl)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def satmap_propre_generer(self) -> dict:
        """Génère satmap_propre_plat.png et satmap_propre_relief.png (si le projet a une heightmap)."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}
        try:
            import base64, io
            import numpy as np
            from PIL import Image
            import satmap_propre as sp
            c = self._satmap_propre_contexte()
            infos = sp.infos_workbench(c["data"].get("workbench_info_raw", ""))
            if not c["masques"].is_dir() or not any(c["masques"].glob("*.png")):
                return {"ok": False, "error": "Aucun masque : exporter d'abord les masques depuis le Workbench"}
            raison = sp.masques_incomplets(c["masques"])
            if raison:
                self._log(f"[SATMAP PROPRE] Génération refusée : {raison}")
                return {"ok": False, "error": f"Masques incomplets : {raison}"}
            H, pas = None, None
            hm = _project_heightmap(c["proj"], c["data"])
            if hm:
                # heightmap gardée en cache .npy tant que le fichier .asc ne change pas (lecture longue)
                c["cache"].mkdir(parents=True, exist_ok=True)
                sig = _heightmap_signature(hm)
                f_h, f_sig = c["cache"] / "heightmap.npy", c["cache"] / "heightmap.json"
                meta = json.loads(f_sig.read_text(encoding="utf-8")) if f_sig.exists() else {}
                if not (f_h.exists() and {k: meta.get(k) for k in sig} == sig and meta.get("pas_m")):
                    from pipeline_v5 import load_heightmap_asc
                    self._log(f"[SATMAP PROPRE] Lecture de la heightmap {hm.name} (une seule fois, gardée en cache)")
                    dem, pas_lu = load_heightmap_asc(hm)
                    np.save(f_h, dem)
                    meta = {**sig, "pas_m": float(pas_lu)}
                    f_sig.write_text(json.dumps(meta), encoding="utf-8")
                    del dem
                H, pas = np.load(f_h, mmap_mode="r"), float(meta["pas_m"])
                etendue = (H.shape[0] - 1) * float(pas)
                if abs(etendue - infos["taille_m"]) > float(pas):
                    self._log(f"[SATMAP PROPRE] Attention : heightmap de {etendue:.0f} m pour un monde de {infos['taille_m']:.0f} m")
            else:
                self._log("[SATMAP PROPRE] Pas de heightmap dans le projet : version sans relief seulement")
            r = sp.generer(c["masques"], c["sortie"], c["cache"], infos["cote_px"], infos["taille_m"],
                           H, float(pas) if pas else 1.0, c["palette"], int(c["reglages"]["graine"]), self._log)
            Image.MAX_IMAGE_PIXELS = None
            apercus = {}
            for f in r["fichiers"]:
                img = Image.open(f)
                img.thumbnail((800, 800), Image.LANCZOS)
                buf = io.BytesIO()
                img.convert("RGB").save(buf, format="JPEG", quality=80)
                apercus[Path(f).name] = base64.b64encode(buf.getvalue()).decode()
            inconnues = [n for n, o in r["surfaces"].items() if o != "palette"]
            self._log(f"[SATMAP PROPRE] Terminé en {r['duree_s']} s : {', '.join(Path(f).name for f in r['fichiers'])}")
            return {"ok": True, "fichiers": r["fichiers"], "apercus": apercus, "cote": r["cote"],
                    "m_par_px": round(r["m_par_px"], 3), "duree_s": r["duree_s"], "hors_palette": inconnues}
        except Exception as e:
            import traceback
            self._log(f"[SATMAP PROPRE] Échec : {e}")
            return {"ok": False, "error": str(e), "traceback": traceback.format_exc()[-800:]}

    def pick_any_file(self, extensions: list) -> dict:
        """Ouvre un dialogue de sélection de fichier sans copier — retourne le chemin absolu."""
        window = webview.windows[0] if webview.windows else None
        if not window:
            return {"ok": False, "error": "Pas de fenetre"}
        if extensions:
            file_types = tuple(f"{e.upper()} files (*.{e})" for e in extensions)
        else:
            file_types = ("All files (*.*)",)
        try:
            from webview import FileDialog
            open_const = FileDialog.OPEN
        except (ImportError, AttributeError):
            open_const = getattr(webview, 'OPEN', None) or getattr(webview, 'OPEN_DIALOG', 0)
        files = window.create_file_dialog(open_const, allow_multiple=False, file_types=file_types)
        if not files:
            return {"ok": False, "cancelled": True}
        path = str(files[0])
        return {"ok": True, "path": path, "filename": Path(files[0]).name}

    # ── Grille et dossiers terrain du projet ─────────────────────────────────────

    def _get_terrain_dirs(self) -> dict:
        """Retourne les dossiers terrain (.Data, .EditorData) et surfaces depuis le projet."""
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}

        proj = Path(_session["current_project_path"])

        # Délégation à project_reader pour résoudre les chemins terrain
        result = project_reader.get_terrain_dirs(proj)
        if not result.get("ok"):
            return result

        # Liste des surfaces (surfaces.json), vide tant que les masques n'ont pas été exportés
        mat_id_to_name = self._get_materials_table()
        surfaces = [mat_id_to_name.get(i, f"MAT_{i}") for i in range(max(mat_id_to_name) + 1)] if mat_id_to_name else []

        return {
            "ok": True,
            "terrain_dir": result["terrain_dir"],
            "data_dir": result["data_dir"],
            "editor_dir": result["editor_dir"],
            "surfaces": surfaces,
            "terr_file": result["terr_file"],
        }

    def _get_tile_grid(self) -> dict:
        """
        Retourne la configuration grille + détection du préfixe des .ttile.

        Combine _get_project_grid() + détection automatique du tile_prefix depuis .Data.

        Returns:
            {"ok": True, "grid_w", "num_blk", "surface_tile_px", "tile_size_m", "tile_prefix": str, "dirs": dict}
            ou {"ok": False, "error": str}
        """
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}

        # Lire grille depuis project_reader
        grid = self._get_project_grid()
        if not grid.get("ok"):
            return grid

        # Obtenir dirs terrain depuis project_reader
        dirs = self._get_terrain_dirs()
        if not dirs["ok"]:
            return {"ok": False, "error": dirs["error"]}

        # Détecter préfixe depuis project_reader
        prefix_result = project_reader.get_tile_prefix(Path(dirs["data_dir"]))
        if not prefix_result.get("ok"):
            return prefix_result

        return {
            "ok": True,
            "grid_w": grid["grid_w"],
            "num_blk": grid["num_blk"],
            "surface_tile_px": grid["surface_tile_px"],
            "tile_size_m": grid["tile_size_m"],
            "tile_prefix": prefix_result["tile_prefix"],
            "dirs": dirs,
        }

    def _get_project_grid(self) -> dict:
        """
        Lit la configuration grille depuis project.json uniquement.

        Clés OBLIGATOIRES (entiers > 0) :
        - grid_w : nombre de tuiles par côté (ex: 32 → 32×32)
        - num_blk : nombre de blocs par tuile et par côté (ex: 4 → 4×4)
        - surface_tile_px : résolution de la surface map par tuile (ex: 512)
        - tile_size_m : taille d'une tuile en mètres (ex: 512)

        Returns:
            {"ok": True, "grid_w": int, "num_blk": int, "surface_tile_px": int, "tile_size_m": int}
            ou {"ok": False, "missing": [str], "error": str}
        """
        if not _session["current_project_path"]:
            return {"ok": False, "error": "Aucun projet ouvert"}

        proj = Path(_session["current_project_path"])

        # Délégation à project_reader
        result = project_reader.get_grid(proj)

        # Retourner seulement les 4 clés attendues (pas m_per_px ni terrain_size_m)
        if result.get("ok"):
            return {
                "ok": True,
                "grid_w": result["grid_w"],
                "num_blk": result["num_blk"],
                "surface_tile_px": result["surface_tile_px"],
                "tile_size_m": result["tile_size_m"],
            }

        return result

    def diagnostic_scan_zone(self, mask_path: str) -> dict:
        """Scan par zone définie par un masque PNG."""
        try:
            mask = Path(mask_path)
            if not mask.exists():
                return {"ok": False, "error": f"Masque introuvable : {mask_path}"}

            scan = self._load_scan_v2()
            if not scan.get("ok"):
                return {"ok": False, "error": "Lancer d'abord le scan global (masques du Workbench)"}
            from masques_blocs import rapport_zone
            log = rapport_zone(scan["data"], mask)
            self._log(f"[DIAGNOSTIC] Scan zone termine : {mask.name} (masques du Workbench)")
            return {"ok": True, "log": log}
        except Exception as e:
            import traceback
            return {"ok": False, "error": str(e), "log": traceback.format_exc()[-800:]}

    def diagnostic_terrain_health(self) -> dict:
        """Analyse de santé globale du terrain."""
        try:
            import re

            # Récupérer grille et tile_prefix
            grid = self._get_tile_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}

            dirs = grid["dirs"]
            data_dir = Path(dirs["data_dir"])
            editor_dir = Path(dirs["editor_dir"])
            tile_prefix = grid["tile_prefix"]

            if not data_dir.exists():
                return {"ok": False, "error": f"Dossier .Data introuvable : {data_dir}"}

            self._log(f"[DIAGNOSTIC] Terrain Health : dossier={data_dir}, préfixe={tile_prefix}")

            # Lister tuiles avec le préfixe du projet
            pattern = re.compile(rf'^{re.escape(tile_prefix)}(\d+)\.ttile$')
            ttiles = [f for f in data_dir.glob("*.ttile") if pattern.match(f.name)]
            n_tiles = len(ttiles)
            n_ok = 0; n_warn = 0; n_err = 0
            log_lines = [f"[SANTE] {n_tiles} tuiles .ttile trouvees dans {data_dir}"]
            # Vérifier taille minimale de chaque tuile
            for t in ttiles[:100]:  # Limiter à 100 pour la perf
                size = t.stat().st_size
                if size < 100:
                    n_err += 1
                    log_lines.append(f"  ERREUR tuile trop petite : {t.name} ({size} bytes)")
                elif size < 1000:
                    n_warn += 1
                    log_lines.append(f"  WARN tuile suspecte : {t.name} ({size} bytes)")
                else:
                    n_ok += 1
            if n_tiles > 100:
                log_lines.append("  (Analyse limitee aux 100 premieres tuiles)")
            # Vérifier .EditorData
            if editor_dir.exists():
                edds = list(editor_dir.glob("*.edds"))
                log_lines.append(f"[SANTE] {len(edds)} fichiers .edds dans .EditorData")
            else:
                log_lines.append("[SANTE] WARN : .EditorData absent")
                n_warn += 1
            log = chr(10).join(log_lines)
            self._log(f"[DIAGNOSTIC] Sante terrain : {n_ok} OK / {n_warn} warn / {n_err} err")
            return {"ok": True, "n_tiles": n_tiles, "n_ok": n_ok, "n_warn": n_warn, "n_err": n_err, "log": log}
        except Exception as e:
            import traceback
            return {"ok": False, "error": str(e), "log": traceback.format_exc()[-800:]}

    def diagnostic_file_inventory(self) -> dict:
        """Inventaire complet des fichiers .ttile et .edds attendus vs présents."""
        try:
            import re

            # Vérifier grille AVANT l'addon
            grid = self._get_tile_grid()
            if not grid.get("ok"):
                return {"ok": False, "error": grid["error"]}

            grid_w = grid["grid_w"]
            tile_prefix = grid["tile_prefix"]
            dirs = grid["dirs"]
            data_dir = Path(dirs["data_dir"])
            editor_dir = Path(dirs["editor_dir"])

            if not data_dir.exists():
                return {"ok": False, "error": f"Dossier .Data introuvable : {data_dir}"}

            self._log(f"[DIAGNOSTIC] Inventaire : dossier={data_dir}, préfixe={tile_prefix}, grille={grid_w}x{grid_w}")

            # .ttile attendus : {prefix}0.ttile … {prefix}{grid_w*grid_w - 1}.ttile
            n_expected = grid_w * grid_w
            present_ttile = set()
            pattern = re.compile(rf'^{re.escape(tile_prefix)}(\d+)\.ttile$')

            for f in data_dir.glob("*.ttile"):
                match = pattern.match(f.name)
                if match:
                    try:
                        n = int(match.group(1))
                        present_ttile.add(n)
                    except ValueError:
                        pass

            missing = [f"{tile_prefix}{i}.ttile" for i in range(n_expected) if i not in present_ttile]
            # Layers : .edds dans .Data | Weights : .dds dans .EditorData
            n_edds = len(list(data_dir.glob("*.edds"))) if data_dir.exists() else 0
            n_dds = len(list(editor_dir.glob("*.dds"))) if editor_dir.exists() else 0
            log_lines = [
                f"[INVENTAIRE] Grille {grid_w}x{grid_w} = {n_expected} tuiles attendues",
                f"[INVENTAIRE] .ttile presents : {len(present_ttile)} / {n_expected}",
                f"[INVENTAIRE] .ttile manquants : {len(missing)}",
                f"[INVENTAIRE] Layers : {n_edds} .edds (.Data) | {n_dds} .dds (.EditorData)",
            ]
            if missing[:10]:
                log_lines.append(f"[INVENTAIRE] Premiers manquants : {', '.join(missing[:10])}")
            self._log(f"[DIAGNOSTIC] Inventaire : {len(missing)} .ttile manquants")
            return {
                "ok": True,
                "n_ttile_present": len(present_ttile),
                "missing_ttile": len(missing),
                "n_edds_present": n_edds,
                "n_dds_present": n_dds,
                "missing_list": missing[:50],
                "log": chr(10).join(log_lines),
            }
        except Exception as e:
            import traceback
            return {"ok": False, "error": str(e), "log": traceback.format_exc()[-800:]}

    def export_project(self, project_path: str = "", include_outputs: bool = False) -> dict:
        """Sauvegarde un projet dans un fichier .mgp.zip (dialogue Enregistrer sous).

        project_path vide : projet courant. include_outputs : emporte aussi outputs/
        (cache, satmaps générées, masques, rapports).
        """
        from project_archive import ARCHIVE_SUFFIX, default_archive_name, export_project
        proj = Path(project_path) if project_path else (
            Path(_session["current_project_path"]) if _session["current_project_path"] else None)
        if not proj or not (proj / "project.json").exists():
            return {"ok": False, "error": "Aucun projet à sauvegarder"}
        try:
            name = json.loads((proj / "project.json").read_text(encoding="utf-8"))["project"]["name"]
        except Exception:
            name = proj.name
        window = webview.windows[0] if webview.windows else None
        if not window:
            return {"ok": False, "error": "Pas de fenetre"}
        try:
            from webview import FileDialog
            save_const = FileDialog.SAVE
        except (ImportError, AttributeError):
            save_const = getattr(webview, 'SAVE_DIALOG', 2)
        chosen = window.create_file_dialog(save_const, save_filename=default_archive_name(name),
                                           file_types=("Map Generator Pro (*.zip)",))
        if not chosen:
            return {"ok": False, "cancelled": True}
        dest = Path(chosen if isinstance(chosen, str) else chosen[0])
        if not dest.name.lower().endswith(ARCHIVE_SUFFIX):
            dest = dest.with_name(dest.name.removesuffix(".zip") + ARCHIVE_SUFFIX)
        self._log(f"[EXPORT] Sauvegarde de {name} vers {dest} (résultats {'inclus' if include_outputs else 'exclus'})…")
        res = export_project(proj, dest, include_outputs, APP_VERSION)
        if res.get("ok"):
            self._log(f"[EXPORT] Terminé : {res['n_files']} fichiers, {res['size'] / 1e6:.1f} Mo")
            for m in res["missing"]:
                self._log(f"[EXPORT] Entrée introuvable, non sauvegardée : {m['key']} = {m['path']}")
            if not res["has_textures"]:
                self._log("[EXPORT] Projet sans dossier textures/ (à synchroniser après import)")
        else:
            self._log(f"[EXPORT] Échec : {res.get('error')}")
        return res

    def import_project(self, archive_path: str = "", new_name: str = "", replace: bool = False) -> dict:
        """Crée un projet depuis une sauvegarde .mgp.zip et l'ouvre.

        archive_path vide : dialogue d'ouverture. Si le dossier du projet existe déjà, renvoie
        {"conflict": True, "suggested_name", "archive_path"} : rappeler avec new_name ou replace=True.
        """
        from project_archive import import_project
        if not archive_path:
            window = webview.windows[0] if webview.windows else None
            if not window:
                return {"ok": False, "error": "Pas de fenetre"}
            try:
                from webview import FileDialog
                open_const = FileDialog.OPEN
            except (ImportError, AttributeError):
                open_const = getattr(webview, 'OPEN', None) or getattr(webview, 'OPEN_DIALOG', 0)
            files = window.create_file_dialog(open_const, allow_multiple=False,
                                              file_types=("Map Generator Pro (*.zip)",))
            if not files:
                return {"ok": False, "cancelled": True}
            archive_path = files if isinstance(files, str) else files[0]
        self._log(f"[IMPORT] Lecture de {archive_path}…")
        res = import_project(archive_path, PROJECTS_DIR, new_name or None, bool(replace))
        res["archive_path"] = str(archive_path)
        if res.get("conflict"):
            self._log(f"[IMPORT] Un projet « {res['folder']} » existe déjà : renommer "
                      f"(proposé : {res['suggested_name']}) ou remplacer")
            return res
        if not res.get("ok"):
            self._log(f"[IMPORT] Échec : {res.get('error')}")
            return res
        self._log(f"[IMPORT] Projet {'remplacé' if res['replaced'] else 'créé'} : {res['project_name']} "
                  f"({res['n_files']} fichiers, sauvegarde de la version {res['app_version'] or '?'})")
        if res["old_left"]:
            self._log(f"[IMPORT] WARNING : ancien dossier non supprimé, à effacer à la main : {res['old_left']}")
        loaded = self.load_project(res["path"])
        if not loaded.get("ok"):
            self._log(f"[IMPORT] WARNING : projet importé mais non ouvert : {loaded.get('error')}")
        for m in res["missing_external"]:
            self._log(f"[IMPORT] Chemin absent sur ce PC, à repointer (Terrain > Chemins & fichiers) : {m['key']} = {m['path']}")
        if not res["has_textures"]:
            self._log("[IMPORT] Sauvegarde sans textures : lancer Synchroniser (Satmap > Textures)")
        return res

    # ── Dossier des données ───────────────────────────────────────────────────

    def get_data_location(self) -> dict:
        """Dossier des données courant ; can_change faux en mode dev (données dans le dépôt)."""
        return {"path": str(_USER_DIR), "can_change": bool(getattr(sys, 'frozen', False)),
                "first_launch": _FIRST_LAUNCH}

    def open_data_folder(self):
        """Ouvre l'explorateur Windows sur le dossier des données."""
        import subprocess
        subprocess.Popen(f'explorer "{_USER_DIR}"')

    def change_data_location(self) -> dict:
        """Choix d'un nouveau dossier des données : copie des données, puis relance nécessaire.

        L'ancien dossier n'est pas supprimé. Le nouveau est utilisé au prochain lancement.
        """
        from data_location import copy_data_dir, save_location
        if not getattr(sys, 'frozen', False):
            return {"ok": False, "error": "Mode dev : les données restent dans le dépôt"}
        window = webview.windows[0] if webview.windows else None
        if not window:
            return {"ok": False, "error": "Pas de fenetre"}
        try:
            from webview import FileDialog
            folder_const = FileDialog.FOLDER
        except (ImportError, AttributeError):
            folder_const = getattr(webview, 'FOLDER', None) or getattr(webview, 'FOLDER_DIALOG', 1)
        folders = window.create_file_dialog(folder_const)
        if not folders:
            return {"ok": False, "cancelled": True}
        folder = folders if isinstance(folders, str) else folders[0]
        self._log(f"[DONNEES] Nouvel emplacement demandé : {folder} (copie depuis {_USER_DIR})…")
        res = copy_data_dir(_USER_DIR, folder)
        if not res.get("ok"):
            self._log(f"[DONNEES] Échec : {res.get('error')}")
            return res
        save_location(res["path"])
        res["old_path"] = str(_USER_DIR)
        if res["copied"]:
            self._log(f"[DONNEES] Données copiées ({res['size'] / 1e6:.0f} Mo) vers {res['path']} ; "
                      f"ancien dossier conservé : {_USER_DIR}")
        else:
            self._log(f"[DONNEES] Données déjà présentes dans {res['path']}, reprises sans copie")
        self._log("[DONNEES] Relancer l'application pour utiliser le nouveau dossier")
        return res

    def restart_app(self):
        """Relance l'exe (nouveau dossier des données) et ferme cette fenêtre."""
        import subprocess
        if getattr(sys, 'frozen', False):
            subprocess.Popen([sys.executable])
        for w in list(webview.windows):
            w.destroy()

    def pick_existing_project(self) -> dict:
        """Ouvre un dialogue pour selectionner un dossier projet existant."""
        window = webview.windows[0] if webview.windows else None
        if not window:
            return {"ok": False, "error": "Pas de fenetre"}
        try:
            from webview import FileDialog
            folder_const = FileDialog.FOLDER
        except (ImportError, AttributeError):
            folder_const = getattr(webview, 'FOLDER', None) or getattr(webview, 'FOLDER_DIALOG', 1)
        folders = window.create_file_dialog(folder_const)
        if not folders:
            return {"ok": False, "cancelled": True}
        folder = Path(folders[0])
        project_json = folder / "project.json"
        if not project_json.exists():
            return {"ok": False, "error": "Aucun project.json dans ce dossier"}
        # Charger le projet
        result = self.load_project(str(folder))
        if result.get("ok"):
            self._log(f"[PROJET] Projet existant ouvert : {folder.name}")
        return result

    # ── Interne ───────────────────────────────────────────────────────────────

    def _compare_materials_snapshot(self, old_materials: dict, new_materials: dict) -> list:
        """Compare ancien/nouveau snapshot matériaux, retourne liste IDs modifiés."""
        changes = []
        all_ids = set(old_materials.keys()) | set(new_materials.keys())

        for id_ in sorted(all_ids):
            old_name = old_materials.get(id_, None)
            new_name = new_materials.get(id_, None)
            if old_name != new_name:
                changes.append((id_, old_name or "(absent)", new_name or "(absent)"))

        return changes

    @staticmethod
    def _surfaces_workbench(proj: Path):
        """Table numéro -> nom des surfaces de surfaces.json quand il a été écrit d'après le Workbench
        (GetSurfaceMaterials, à l'export des masques), sinon None."""
        f = Path(proj) / "surfaces.json"
        if not f.exists():
            return None
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return None
        if s.get("source") != "workbench":
            return None
        return {int(i): n for n, i in s.get("materials", {}).items()}

    def _ecrire_surfaces_workbench(self, proj: Path, port: int, terrain: int) -> int:
        """Écrit surfaces.json d'après la liste des surfaces du terrain ouvert dans le Workbench (GetSurfaceMaterials :
        même liste et même ordre que le .terr, vérifié sur ZBK le 01/12/2026) ; renvoie le nombre de surfaces."""
        import workbench_net
        from datetime import datetime
        emats = workbench_net.appeler(int(port), "GetSurfaceMaterials", {"terrainIndex": int(terrain)}, 60)["materials"]
        noms = [Path(e.split("}", 1)[-1]).stem for e in emats]
        f = Path(proj) / "surfaces.json"
        ancien = self._surfaces_workbench(proj) or _session.get("materials_id_to_name") or {}
        changes = self._compare_materials_snapshot(ancien, dict(enumerate(noms))) if ancien else []
        if changes:
            self._log(f"[MATERIAUX] Liste des surfaces modifiée dans le Workbench : {len(changes)} numéros changés")
        f.write_text(json.dumps({"source": "workbench", "terrain": int(terrain),
                                 "generated": datetime.now().isoformat(timespec="seconds"), "count": len(noms),
                                 "materials": {n: i for i, n in enumerate(noms)}, "emat": emats},
                                indent=2, ensure_ascii=False), encoding="utf-8")
        _session["materials_id_to_name"] = dict(enumerate(noms))
        _session["materials_terr_path"] = str(f)
        _session["materials_terr_mtime"] = f.stat().st_mtime
        self._log(f"[MATERIAUX] {len(noms)} surfaces lues dans le Workbench (surfaces.json)")
        return len(noms)

    def _load_materials(self):
        """Charge la table numéro -> nom des surfaces depuis surfaces.json (écrit d'après le Workbench à l'export des
        masques ; un ancien surfaces.json tiré du .terr reste lisible). Table vide si le fichier manque."""
        _session["materials_id_to_name"] = {}
        _session["materials_terr_path"] = None
        _session["materials_terr_mtime"] = None
        proj_path = _session.get("current_project_path")
        if not proj_path:
            return
        f = Path(proj_path) / "surfaces.json"
        if not f.exists():
            self._log("[MATERIAUX] Pas encore de liste des surfaces : exporter les masques du Workbench (onglet Satmap propre)")
            return
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
            table = {int(i): n for n, i in s.get("materials", {}).items()}
        except Exception as e:
            self._log(f"[WARNING] surfaces.json illisible : {e}")
            return
        _session["materials_id_to_name"] = table
        _session["materials_terr_path"] = str(f)
        _session["materials_terr_mtime"] = f.stat().st_mtime
        origine = "liste du Workbench" if s.get("source") == "workbench" else "ancienne liste, à réexporter"
        self._log(f"[MATERIAUX] Chargés depuis surfaces.json ({origine}, {len(table)} matériaux)")

    def _get_materials_table(self) -> dict:
        """Point d'accès unique à la table des matériaux, relue quand surfaces.json change."""
        proj_path = _session.get("current_project_path")
        if not proj_path:
            return {}
        f = Path(proj_path) / "surfaces.json"
        try:
            mtime = f.stat().st_mtime
        except OSError:
            mtime = None
        if _session.get("materials_terr_path") != str(f) or _session.get("materials_terr_mtime") != mtime:
            self._load_materials()
        return _session.get("materials_id_to_name", {})

    def _load_project_internal(self, path: str, data: dict):
        _session["current_project_path"] = path
        _session["current_project"] = data
        # Charger matériaux depuis .terr
        self._load_materials()
        # Détecter et logger grille projet
        grid = self._get_project_grid()
        if grid.get("ok"):
            self._log(f"[GRID] Configuré : grid_w={grid['grid_w']}, num_blk={grid['num_blk']}, tile_size_m={grid['tile_size_m']}, surface_tile_px={grid['surface_tile_px']}")
        else:
            self._log(f"[GRID] WARNING : {grid['error']}")

    def _log(self, message: str):
        ts = datetime.now().strftime("%H:%M:%S")
        # Message gardé tel quel (accents compris) : le fichier est en UTF-8 et la page l'affiche en Unicode
        line = f"[{ts}] {message}"
        _session["session_log"].append(line)
        log_path = self._get_log_path()
        if log_path:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def _get_log_path(self) -> Path | None:
        p = _session.get("current_project_path")
        if p:
            log_dir = Path(p) / "outputs" / "logs"
        else:
            log_dir = _GLOBAL_LOGS_DIR
        log_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d")
        return log_dir / f"session_{ts}.log"


# ── Lancement ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    api = Api()

    # Fichier d'entrée : accueil animé
    accueil_path = WEB_DIR / "accueil_preview.html"
    if not accueil_path.exists():
        # Fallback sur navigation si accueil absent
        accueil_path = WEB_DIR / "navigation_preview.html"

    window = webview.create_window(
        title=f"Map Generator Pro v{APP_VERSION}",
        url=accueil_path.as_uri(),
        js_api=api,
        min_size=(900, 600),
        resizable=True,
        frameless=False,
    )

    def _maximize():
        import time
        time.sleep(0.3)
        try:
            window.maximize()
        except Exception:
            pass

    import threading
    threading.Thread(target=_maximize, daemon=True).start()

    webview.start(debug=False)
