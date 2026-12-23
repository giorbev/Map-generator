# -*- coding: utf-8 -*-
"""
topo_reference.py — Référence de non-régression des fonds TOPO (onglet Satmap > TOPO)

Génère les fonds de carte d'un projet avec la vraie méthode Api.generate_fond_topo, les range dans
<projet>/outputs/generated/reference_topo/<étiquette>/ avec leurs empreintes (report.json), et compare deux
étiquettes à l'octet près. Ne touche ni à settings.json ni aux .layer (lecture seule du mod).

  enregistrer <projet> <étiquette> [--styles militaire,satellite,realiste] [--tailles 4096,8192]
  comparer    <projet> <étiquette_ref> <étiquette>

Réglages fixes : militaire avec pentes fortes à 30°, sans légende ; satellite aux réglages par défaut ; eau cochée.
"""

import hashlib
import json
import shutil
import sys
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "app"))


def _api(project_dir: Path):
    sys.modules.setdefault("webview", types.ModuleType("webview"))   # pas d'interface
    import main
    main._save_settings = lambda *a, **k: None                       # settings.json jamais réécrit
    api = main.Api()
    api._load_project_internal(str(project_dir), json.loads((project_dir / "project.json").read_text(encoding="utf-8")))
    return api


def enregistrer(project_dir: Path, label: str, styles, tailles) -> int:
    api = _api(project_dir)
    out_dir = project_dir / "outputs" / "generated" / "reference_topo" / label
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {}
    for style in styles:
        for size in tailles:
            t = time.time()
            r = api.generate_fond_topo(size=size, style=style, water=True, legende=False,
                                       talus=30.0 if style == "militaire" else 0)
            if not r.get("ok"):
                print(f"[KO] {style} {size} : {r.get('error')}")
                return 1
            png = project_dir / "outputs" / "generated" / r["filename"]
            dst = out_dir / png.name
            shutil.copy2(png, dst)
            report[png.name] = {"sha256": hashlib.sha256(dst.read_bytes()).hexdigest(), "s": round(time.time() - t, 1),
                                **{k: v for k, v in r.items() if k not in ("img_b64", "ok", "path", "legende_path")}}
            print(f"[OK] {png.name} {report[png.name]['sha256'][:16]}… ({report[png.name]['s']} s)")
    old = out_dir / "report.json"
    if old.exists():
        report = {**json.loads(old.read_text(encoding="utf-8")), **report}
    old.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


def comparer(project_dir: Path, ref: str, label: str) -> int:
    base = project_dir / "outputs" / "generated" / "reference_topo"
    a = json.loads((base / ref / "report.json").read_text(encoding="utf-8"))
    b = json.loads((base / label / "report.json").read_text(encoding="utf-8"))
    ko = 0
    for name in sorted(set(a) | set(b)):
        if name not in a or name not in b:
            print(f"[--] {name} : absent de {'la référence' if name not in a else label}")
            continue
        same = a[name]["sha256"] == b[name]["sha256"]
        ko += not same
        print(f"[{'OK' if same else 'KO'}] {name}" + ("" if same else
              f" : {a[name]['sha256'][:16]}… → {b[name]['sha256'][:16]}…"))
    print(f"Bilan : {'identique' if not ko else f'{ko} fond(s) différent(s)'}")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # console Windows (cp1252)
    args = sys.argv[1:]
    opt = lambda k, d: args[args.index(k) + 1].split(",") if k in args else d
    if len(args) >= 3 and args[0] == "enregistrer":
        sys.exit(enregistrer(REPO / "data" / "projects" / args[1], args[2],
                             opt("--styles", ["militaire", "satellite", "realiste"]),
                             [int(v) for v in opt("--tailles", ["4096", "8192"])]))
    if len(args) == 4 and args[0] == "comparer":
        sys.exit(comparer(REPO / "data" / "projects" / args[1], args[2], args[3]))
    print(__doc__)
    sys.exit(2)
