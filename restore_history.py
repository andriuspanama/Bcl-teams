"""Atkuria komandas, kurios iš <turnyras>/data.json dingo (pvz. kai turnyras perėjo į kitą etapą),
iš Git istorijos. Naudojimas (repozitorijaus šaknyje):  python restore_history.py fiba [bcl eurocup ...]
Kiekvienai dingusiai komandai paimama versija su daugiausia rungtynių. Po to paleisk įprastą scraper.py -
jis atnaujins šių komandų lygos rungtynes."""
import json, pathlib, subprocess, sys

DIRS = {"bcl", "eurocup", "euroleague", "fiba"}


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8").stdout


def restore(d, limit=120):
    f = pathlib.Path(d) / "data.json"
    cur = json.loads(f.read_text(encoding="utf-8"))
    names = {t["name"] for t in cur.get("teams", [])}
    shas = git("log", f"-n{limit}", "--format=%H", "--", str(f).replace("\\", "/")).split()
    best = {}
    for sha in shas:
        try:
            old = json.loads(git("show", f"{sha}:{str(f).replace(chr(92), '/')}"))
        except Exception:
            continue
        for t in old.get("teams", []):
            n = t.get("name")
            if not n or n in names:
                continue
            if n not in best or len(t.get("games", [])) > len(best[n].get("games", [])):
                best[n] = t
    for t in best.values():
        t["carried"] = True
        t["note"] = "Atkurta iš istorijos"
        t["fixtures"] = []
    cur["teams"] = cur.get("teams", []) + list(best.values())
    f.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[atkūrimas] {d}: peržiūrėta {len(shas)} versijų, atkurta komandų {len(best)}: {sorted(best)}")


if __name__ == "__main__":
    want = [a.lower() for a in sys.argv[1:] if a.strip()]
    bad = [a for a in want if a not in DIRS]
    if bad or not want:
        raise SystemExit(f"Nurodyk turnyrą: {', '.join(sorted(DIRS))}. Gauta: {want}")
    for d in want:
        restore(d)
