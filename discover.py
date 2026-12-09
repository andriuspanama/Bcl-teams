"""Automatinė oficialių pilnų rungtynių paieška YouTube: kiekvienoms rungtynėms su lietuviu ieškoma
„<komanda> <varžovas> men's basketball“, priimami TIK oficialūs kanalai (konferencijos, koledžai, transliuotojai).
Pilnos rungtynės atpažįstamos pagal trukmę (≥40 min, kad tilptų ir be pertraukų iškirptos), data tikrinama pagal pavadinimą arba „prieš X dienų“."""
import json, re, time, datetime as dt, requests

CACHE, MEDIA, REJ = "data/discover_cache.json", "data/media.json", "data/discover_rejected.json"
VER = 3
FULL_MIN = 40          # min.; trumpesni laikomi santraukomis
RECENT_DAYS, MAX_PER_RUN, RECHECK_H, OLD_RECHECK_D = 21, 50, 3, 7
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"}

def load(p, d):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return d

def text(x):
    if not x: return ""
    return x.get("simpleText") or "".join(r.get("text", "") for r in x.get("runs", []))

def parse_results(html):
    m = re.search(r"ytInitialData\s*=\s*", html)
    if not m: raise ValueError("blocked")
    data, _ = json.JSONDecoder().raw_decode(html, m.end())
    out, stack = [], [data]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            v = x.get("videoRenderer")
            if v and v.get("videoId"):
                out.append({"id": v["videoId"], "title": text(v.get("title")),
                            "ch": text(v.get("ownerText") or v.get("longBylineText")),
                            "len": text(v.get("lengthText")), "when": text(v.get("publishedTimeText"))})
            lk = x.get("lockupViewModel")
            if lk and lk.get("contentId") and "VIDEO" in str(lk.get("contentType", "VIDEO")):
                out.append(parse_lockup(lk))
            stack.extend(x.values())
        elif isinstance(x, list): stack.extend(x)
    return out

def parse_lockup(lk):
    """Naujesnis YouTube išdėstymas: pavadinimas, kanalas, trukmė ir „prieš kiek laiko“ guli viewModel'iuose."""
    md = (lk.get("metadata") or {}).get("lockupMetadataViewModel") or {}
    rows = ((md.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or []
    parts = [p.get("text", {}).get("content", "") for r in rows for p in r.get("metadataParts", [])]
    badges, st = [], [lk.get("contentImage")]
    while st:
        y = st.pop()
        if isinstance(y, dict):
            t = y.get("thumbnailBadgeViewModel")
            if t: badges.append(t.get("text", ""))
            st.extend(y.values())
        elif isinstance(y, list): st.extend(y)
    when = next((p for p in parts if re.search(r"\bago\b", p)), "")
    return {"id": lk["contentId"], "title": (md.get("title") or {}).get("content", ""), "ch": parts[0] if parts else "",
            "len": next((b for b in badges if re.fullmatch(r"[\d:]+", b or "")), ""), "when": when}

def seconds(s):
    try: p = [int(i) for i in s.split(":")]
    except ValueError: return 0
    return sum(v * 60 ** i for i, v in enumerate(reversed(p)))

def age_days(when):
    """„Streamed 2 weeks ago“ → (dienos, paklaida)."""
    m = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", when or "", re.I)
    if not m: return None
    n, u = int(m[1]), m[2].lower()
    return {"second": (0, 1), "minute": (0, 1), "hour": (0, 1), "day": (n, 1), "week": (7 * n, 7), "month": (30 * n, 16), "year": (365 * n, 400)}[u]

def when_ok(ev, v, now):
    """Įrašas turi būti paskelbtas netrukus po rungtynių (jei pavadinime nėra datos)."""
    a = age_days(v["when"])
    if not a or a[0] > 300: return False
    pub = now.date() - dt.timedelta(days=a[0]); game = (ev["dt"] - dt.timedelta(hours=8)).date()
    return -a[1] - 1 <= (pub - game).days <= a[1] + 4

MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
def title_date(title):
    m = re.search(rf"\b({MONTHS})\w*\.? (\d{{1,2}}),? (\d{{4}})\b", title, re.I)
    if m: return dt.datetime.strptime(f"{m[1][:3]} {m[2]} {m[3]}", "%b %d %Y").date()
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})\b", title)
    if m:
        try: return dt.date(int(m[3]) % 100 + 2000, int(m[1]), int(m[2]))
        except ValueError: return None

def idents(ev, f):
    out = set()
    for n in ev["name"].split(" – "):
        l = f.loc(n); k = rk(l); full = rk(n)
        out.add(k); m = full[len(k):].strip() if full.startswith(k + " ") else ""
        if m: out |= {m, m[:-1] if m.endswith("s") else m}
        for name, l in f.LOCS.items():                      # talismanas iš conferences.json („UT Martin Skyhawks“ → skyhawks)
            nk = rk(name)
            if rk(l) == k and nk.startswith(k + " "):
                mm = nk[len(k):].strip(); out |= {mm, mm[:-1] if mm.endswith("s") else mm}
    return {i for i in out if len(i) > 2}

def rk(s): return re.sub(r"[^a-z0-9]+", " ", (s or "").lower().replace("'", "")).strip()

def classify(ev, v, now, f, vmap, order, official):
    if not official(v["ch"]) or f.OTHER.search(v["title"]) or re.search(r"\bWBB\b|\bfootball\b", v["title"], re.I): return None
    if not f.teams_ok(ev, f.teams_in(v["title"], vmap, order), vmap, v["title"]): return None
    d = title_date(v["title"]); game = (ev["dt"] - dt.timedelta(hours=8)).date()
    if d: ok = abs((d - game).days) <= 1
    else: ok = when_ok(ev, v, now)
    if not ok: return None
    n = seconds(v["len"])
    if re.search(r"press conference|interview|preview|postgame|post-game|pregame|pre-game|film room|podcast|\bshow\b|reaction", v["title"], re.I): return None
    if n >= FULL_MIN * 60: return "full"                   # ir iškirptos (be pertraukų ~60 min), ir ilgesnės transliacijos
    if re.search(r"full (game|replay)", v["title"], re.I) and n >= 25 * 60 and not re.search(r"highlight", v["title"], re.I): return "full"
    if 60 <= n < FULL_MIN * 60 and re.search(r"highlight|recap|condensed|extended", v["title"], re.I): return "hl"
    return None

def diagnose(ev, v, now, f, vmap, order, official):
    """Kodėl YouTube rezultatas netiko (diagnostikai)."""
    if f.OTHER.search(v["title"]) or re.search(r"\bWBB\b|\bfootball\b", v["title"], re.I): return "kita sporto šaka / moterys"
    if not f.teams_ok(ev, f.teams_in(v["title"], vmap, order), vmap, v["title"]): return "pavadinime nėra abiejų komandų"
    d = title_date(v["title"]); game = (ev["dt"] - dt.timedelta(hours=8)).date()
    if d and abs((d - game).days) > 1: return f"data {d} ≠ {game}"
    if not d and not when_ok(ev, v, now): return f"paskelbta „{v['when']}“ – netinka"
    k = classify(ev, v, now, f, vmap, order, lambda n: True)
    if not k: return f"trukmė „{v['len']}“ / pavadinime nėra highlights|full"
    return "OK" if official(v["ch"]) else "kanalas neoficialus"

def search(q, recent=False):
    """recent=True: naujausi pirmi (tinka vakar žaistoms rungtynėms, nes „aktualumo“ rūšiavimas jų gali nerodyti)."""
    r = requests.get("https://www.youtube.com/results", params={"search_query": q, "sp": "CAISAhAB" if recent else "EgIQAQ=="}, headers=H,
                     cookies={"CONSENT": "YES+1"}, timeout=30)
    r.raise_for_status(); return parse_results(r.text)

def run(evs, vmap, order, now=None, fetch=search, pause=1.5):
    import fetch_media as f, rankinis
    if not f.LOCS:                                          # discover importuoja atskirą fetch_media kopiją – užpildome pavadinimus
        f.LOCS.update({k: v.get("location") for k, v in load("data/conferences.json", {}).get("teams", {}).items() if v.get("location")})
    now = now or dt.datetime.now(dt.timezone.utc)
    media = load(MEDIA, {"events": {}}); cache = load(CACHE, {})
    if cache.get("_v") != VER: cache = {"_v": VER}          # taisyklės pasikeitė – tikriname iš naujo
    todo = []
    for eid, ev in evs.items():
        if media["events"].get(eid, {}).get("full") and media["events"][eid].get("hl"): continue
        last = cache.get(eid)
        age = (now - ev["dt"]).days
        if last:
            h = (now - dt.datetime.fromisoformat(last)).total_seconds() / 3600
            if h < (RECHECK_H if age <= RECENT_DAYS else OLD_RECHECK_D * 24): continue
        todo.append((ev["dt"], eid))
    todo.sort(reverse=True)
    n_full = n_hl = n_q = 0; rejected = load(REJ, {}); debug = {}
    for _, eid in todo[:MAX_PER_RUN]:
        ev = evs[eid]; names = [f.qname(t) for t in ev["name"].split(" – ")]
        q = f"{names[0]} {names[-1]} men's basketball"
        have = media["events"].get(eid, {})
        fresh = (now - ev["dt"]).days <= 7
        try:
            res = fetch(q, fresh) if not have.get("full") else []
            if not have.get("hl"):                       # antra paieška santraukoms (oficialūs „highlights“)
                time.sleep(pause); res = res + fetch(f"{names[0]} vs {names[-1]} highlights", fresh)
        except Exception as ex:
            print("Automatinė paieška sustabdyta:", str(ex)[:60], "(gal YouTube blokuoja serverį)"); break
        n_q += 1; cache[eid] = now.isoformat(timespec="seconds")
        if fresh: debug[eid] = {"rungtynės": ev["name"], "rezultatų": len(res), "viršus": [
            {"kanalas": v["ch"], "pavadinimas": v["title"][:70], "trukmė": v["len"], "kada": v["when"],
             "kodėl_ne": diagnose(ev, v, now, f, vmap, order, lambda n: rankinis.official(n, idents(ev, f)))} for v in res[:12]]}
        for v in res:
            k = classify(ev, v, now, f, vmap, order, lambda n: True)
            if not k: continue
            if not rankinis.official(v["ch"], idents(ev, f)):               # tinka pagal viską, bet kanalas nežinomas
                rej = rejected.setdefault(v["ch"], {"n": 0, "pvz": v["title"][:80], "id": v["id"]}); rej["n"] += 1; continue
            slot = media["events"].setdefault(eid, {})
            if k in slot: continue
            slot[k] = {"kind": "yt", "id": v["id"], "title": v["title"][:160], "ch": v["ch"], "auto": True}
            n_full += k == "full"; n_hl += k == "hl"; print(f"Auto ({k}):", ev["name"], "←", v["ch"], "|", v["title"][:60])
        time.sleep(pause)
    media["events"] = {k: v for k, v in media["events"].items() if v}
    json.dump(media, open(MEDIA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(cache, open(CACHE, "w"), indent=0)
    if debug: json.dump(debug, open("data/discover_debug.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(rejected, open(REJ, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for ch, i in sorted(rejected.items(), key=lambda x: -x[1]["n"])[:15]:
        print(f"Neįtrauktas kanalas (tinkamas įrašas): {ch} ×{i['n']} | {i['pvz']}")
    print(f"Automatinė paieška: užklausų {n_q}/{len(todo)}, rasta pilnų {n_full}, highlights {n_hl}")
