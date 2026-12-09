"""Rungtynių vaizdo nuorodos → data/media.json   (paleisti: python fetch_media.py)
 • Highlights: ESPN rungtynių puslapio vaizdo įrašai ir / arba YouTube kanalai iš data/yt_channels.json (kind: "highlights")
 • Pilnos rungtynės: YouTube kanalai iš data/yt_channels.json (kind: "full")
Saugomos tik nuorodos (YouTube ID, ESPN adresas); vaizdo įrašai nesiunčiami ir nesaugomi. Pridedamos tik tos rungtynės, kurių vaizdo įrašas tikrai rastas."""
import json, re, os, unicodedata, datetime as dt
import xml.etree.ElementTree as ET
import requests
from common import get, H
from fetch_gamephotos import videos_of

SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/summary"
FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
CFG, IDS, OUT = "data/yt_channels.json", "data/yt_ids.json", "data/media.json"
ESPN_RECHECK_DAYS = 4      # ESPN highlights atsiranda per kelias valandas – po to nebeieškom
YT_WINDOW_DAYS = 14        # RSS rodo tik paskutinius ~15 kanalo vaizdo įrašų
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015", "m": "http://search.yahoo.com/mrss/"}

def load(p, d):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return d

def nrm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()

# ---------- komandų pavadinimai ----------
ALIASES = {"cal": "california", "american": "american university", "ulm": "ul monroe"}
def build_index(teams):
    """-> (variantas -> {kanoniniai}, rūšiuotas variantų sąrašas). Kanoninis = pilnas pavadinimas (pvz. 'texas longhorns')."""
    vmap = {}
    def add(v, can):
        for x in {v, re.sub(r"\bsaint\b", "st", v), re.sub(r"^st\b", "saint", v)}:    # „St. Mary's“ = „Saint Mary's“
            if len(x) >= 3: vmap.setdefault(x, set()).add(can)
            c = x.replace(" ", "")                                                  # „LeMoyne“ = „Le Moyne“
            if c != x and len(c) >= 6: vmap.setdefault(c, set()).add(can)
    for full, info in teams.items():
        can = nrm(full); add(can, can)
        loc = nrm(info.get("location") or "")
        if loc:
            add(loc, can)
            add(re.sub(r"\bstate\b", "st", loc), can)
        add(re.sub(r"\bstate\b", "st", can), can)
    for short, full in ALIASES.items():                     # trumpiniai konferencijų kanalų pavadinimuose
        for can in list(vmap.get(full, ())): add(short, can)
    return vmap, sorted(vmap, key=lambda v: -len(v))

def with_opponents(teams, sched):
    """Prideda varžovus, kurių nėra conferences.json (pvz. ne D1): pavadinimas be paskutinio žodžio."""
    vmap, _ = build_index(teams); out = dict(teams)
    for g in sched:
        n = g.get("opponent") or ""; w = n.split()
        if len(w) > 1 and canon(n, vmap) == nrm(n) and nrm(n) not in vmap: out[n] = {"location": " ".join(w[:-1])}
    return out

def canon(name, vmap):
    n = nrm(name)
    if n in vmap: return sorted(vmap[n])[0]
    w = n.split()
    for k in range(len(w) - 1, 1, -1):                      # nukertam komandos „mascot“ galūnę
        if " ".join(w[:k]) in vmap: return sorted(vmap[" ".join(w[:k])])[0]
    return n

def teams_ok(ev, found, vmap, title=""):
    """Abi komandos pavadinime – arba bent lietuvio komanda, o varžovo vardas neatpažintas („LeMoyne“, „UConn“…) ir nėra kitos žinomos komandos."""
    if ev["teams"] <= found: return True
    q = nrm(ev.get("query") or "")
    mine = {c for c in ev["teams"] if q and (c == q or c.startswith(q + " ") or q.startswith(c + " ") or c in vmap.get(q, ()))}
    if not mine or not mine <= found or not re.search(r"\b(vs\.?|v\.|at|versus)\b", title, re.I): return False
    group = set(ev["teams"])
    for cs in vmap.values():
        if cs & ev["teams"]: group |= cs
    return not (found - group)                      # pavadinime nėra jokios kitos žinomos komandos

def teams_in(title, vmap, order):
    """Kurias komandas mini pavadinimas. Ilgiausi variantai pirmi, kad „Texas Tech“ nebūtų palaikyta „Texas“."""
    t = f" {nrm(title)} "; found = set()
    for v in order:
        p = f" {v} "
        if p in t:
            found |= vmap[v]; t = t.replace(p, " # ")
    return found

# ---------- YouTube ----------
def resolve_handle(handle, ids):
    if handle in ids: return ids[handle]
    h = handle if handle.startswith("@") else "@" + handle
    try:
        r = requests.get("https://www.youtube.com/" + h, headers={**H, "Accept-Language": "en"}, timeout=30)
        m = re.search(r'"(?:channelId|externalId)":"(UC[\w-]{22})"', r.text) or re.search(r"channel/(UC[\w-]{22})", r.text)
        if m: ids[handle] = m.group(1); return m.group(1)
    except Exception as e: print("  nepavyko rasti kanalo ID:", handle, str(e)[:60])
    return None

def parse_feed(xml_text):
    out = []
    for e in ET.fromstring(xml_text).findall("a:entry", NS):
        vid = e.findtext("yt:videoId", namespaces=NS); title = e.findtext("a:title", namespaces=NS); pub = e.findtext("a:published", namespaces=NS)
        if vid and title and pub: out.append({"id": vid, "title": title, "pub": pub})
    return out

AUTHORS = {}
def fetch_feed(cid):
    r = requests.get(FEED.format(cid), headers=H, timeout=30); r.raise_for_status()
    m = re.search(r"<author>\s*<name>([^<]+)</name>", r.text); AUTHORS[cid] = m.group(1) if m else ""
    return parse_feed(r.text)

def resolve_channel(ch, ids, now):
    """channel_id arba viena iš „handles“ – tinka tik tada, jei kanalo autorius atrodo kaip oficialus (apsauga nuo klaidingos rankenos)."""
    import rankinis
    if ch.get("channel_id"): return ch["channel_id"]
    nm = ch.get("name") or ""
    if ids.get("ok:" + nm): return ids["ok:" + nm]
    if ids.get("no:" + nm) and (now - dt.datetime.fromisoformat(ids["no:" + nm])).days < 14: return None
    for h in ch.get("handles") or ([ch["handle"]] if ch.get("handle") else []):
        cid = resolve_handle(h, ids)
        if not cid: continue
        try: fetch_feed(cid)
        except Exception: continue
        if rankinis.official(AUTHORS.get(cid, "")) or rankinis.conf_like(AUTHORS.get(cid, "")):
            ids["ok:" + nm] = cid; print(f"  kanalas rastas: {nm} = {h} ({AUTHORS.get(cid)})"); return cid
        print(f"  {h} atmesta: autorius „{AUTHORS.get(cid)}“ neatrodo kaip {nm}")
    ids["no:" + nm] = now.isoformat(timespec="seconds"); print("  kanalas nerastas:", nm)
    return None

def tparse(s): return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

def title_ok(kind, title):
    hl = bool(re.search(r"highlight|recap|condensed", title, re.I))
    return hl if kind == "highlights" else not hl

OTHER = re.compile(r"women|football|baseball|softball|volleyball|soccer|gymnastics|lacrosse|hockey|wrestling", re.I)

def full_ok(ev, title):
    """Pilnos VYRŲ KREPŠINIO rungtynės šį sezoną: data pavadinime (Big 12: „(11.13.26)“) arba sezonas ir „basketball“ (ACC)."""
    if OTHER.search(title): return False
    day = (ev["dt"] - dt.timedelta(hours=8)).date()        # JAV data, ne UTC
    m = re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\w* (\d{1,2}),? (\d{4})\b", title, re.I)
    if m and "basketball" in title.lower():                 # Pac-12: „MEN'S BASKETBALL: A vs. B | November 20, 2026“
        d = dt.datetime.strptime(f"{m[1][:3]} {m[2]} {m[3]}", "%b %d %Y").date()
        return abs((d - day).days) <= 1
    if not re.search(r"full (game|replay)", title, re.I): return False
    m = re.search(r"\((\d{1,2})\.(\d{1,2})\.(\d{2})\)", title)
    if m:
        try: d = dt.date(2000 + int(m[3]), int(m[1]), int(m[2]))
        except ValueError: return False
        return abs((d - day).days) <= 1
    y = day.year if day.month >= 7 else day.year - 1
    t = title.lower()
    if re.search(rf"\b{day.year} .*\bmen.s basketball regular season", t): return True    # NCAA March Madness kanalas
    return f"{y}-{(y + 1) % 100:02d}" in title and "basketball" in t

def hl_ok(ev, title):
    """Vyrų krepšinio highlights: data pavadinime turi sutapti; be datos reikia žodžio „basketball“ / „MBB“."""
    if not title_ok("highlights", title) or OTHER.search(title) or re.search(r"\bWBB\b", title, re.I): return False
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})\b", title)
    mm = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w* (\d{1,2}),? (\d{4})\b", title, re.I)
    if mm and not m:
        d = dt.datetime.strptime(f"{mm[1][:3]} {mm[2]} {mm[3]}", "%b %d %Y").date()
        return abs((d - (ev["dt"] - dt.timedelta(hours=8)).date()).days) <= 1
    if m:
        try: d = dt.date(int(m[3]) % 100 + 2000, int(m[1]), int(m[2]))
        except ValueError: return False
        return abs((d - (ev["dt"] - dt.timedelta(hours=8)).date()).days) <= 1
    return bool(re.search(r"basketball|\bMBB\b", title, re.I))

def search_channel(cid, query):
    """Senesnės rungtynės, kurių RSS neberodo: paieška kanalo puslapyje (tik pavadinimai ir ID)."""
    r = requests.get(f"https://www.youtube.com/channel/{cid}/search", params={"query": query},
                     headers={**H, "Accept-Language": "en"}, cookies={"CONSENT": "YES+1"}, timeout=30)
    r.raise_for_status()
    return parse_search(r.text)

def parse_search(html):
    """Kanalo paieškos rezultatai (senas ir naujas YouTube išdėstymas) → [{id, title}]."""
    import discover
    return [{"id": v["id"], "title": v["title"]} for v in discover.parse_results(html) if v["title"]]

LOCS = {}
def loc(name):
    """„Arizona Wildcats“ → „Arizona“, „LSU New Orleans Privateers“ → „LSU New Orleans“ (kaip komandas vadina kanalai)."""
    if name in LOCS: return LOCS[name]
    w = name.split(); cut = " ".join(w[:-1])
    return cut if cut and cut in set(LOCS.values()) else name        # be talismano („UT Martin“) paliekame kaip yra

def qname(name):
    """Paieškos pavadinimas, kaip jį rašo kanalai („California“ → „Cal“, „UL Monroe“ → „ULM“)."""
    l = loc(name)
    return {"california": "Cal", "ul monroe": "ULM"}.get(l.lower(), l)

def match(ev, vids, kind, vmap, order):
    """Geriausias vaizdo įrašas rungtynėms: abi komandos pavadinime, paskelbtas po rungtynių pradžios per YT_WINDOW_DAYS."""
    best = None
    for v in vids:
        if not (full_ok(ev, v["title"]) if kind == "full" else hl_ok(ev, v["title"])): continue
        if not teams_ok(ev, teams_in(v["title"], vmap, order), vmap, v["title"]): continue
        d = (tparse(v["pub"]) - ev["dt"]).total_seconds() / 86400
        if d < -0.2 or d > YT_WINDOW_DAYS: continue
        if best is None or d < best[0]: best = (d, v)
    return best[1] if best else None

if __name__ == "__main__":
    teams = (load("data/conferences.json", {}) or {}).get("teams", {})
    sched = load("data/schedule.json", [])
    vmap, order = build_index(with_opponents(teams, sched))
    LOCS.update({k: v.get("location") for k, v in teams.items() if v.get("location")})
    players = load("data/players.json", {"players": []})["players"]
    lt_events = set()
    for p in players:
        for g in load(f"data/games/{p['id']}.json", []): lt_events.add(g["event_id"])
    evs = {}
    for g in sched:
        if g.get("state") != "post" or g["event_id"] not in lt_events or g["event_id"] in evs: continue
        evs[g["event_id"]] = {"query": g["team"], "dt": tparse(g["date"]), "teams": {canon(g["team"], vmap), canon(g["opponent"], vmap)}, "name": f"{g['team']} – {g['opponent']}"}
    out = load(OUT, {"events": {}, "updated": ""}); out.setdefault("events", {})
    now = dt.datetime.now(dt.timezone.utc)
    print("Rungtynių su lietuviais:", len(evs))

    # --- ESPN highlights ---
    n_espn = 0
    for eid, ev in evs.items():
        cur = out["events"].setdefault(eid, {})
        if cur.get("hl") or (now - ev["dt"]).days > ESPN_RECHECK_DAYS: continue
        try: j = get(SUMMARY, event=eid)
        except Exception as ex: print("ESPN klaida", eid, str(ex)[:60]); continue
        hv = [v for v in videos_of(j) if re.search(r"highlight", v["headline"], re.I) and (v["thumb"] or v["src"] or v["link"])]
        if hv:
            v = hv[0]; cur["hl"] = {"kind": "espn", "title": v["headline"][:160], "thumb": v["thumb"], "src": v["src"], "link": v["link"], "dur": v["duration"]}; n_espn += 1
            print("ESPN highlights:", ev["name"])

    # --- YouTube kanalai ---
    cfg = load(CFG, {"channels": []}); ids = load(IDS, {}); n_yt = 0
    for ch in cfg.get("channels", []):
        cid = resolve_channel(ch, ids, now)
        if not cid: print("Praleistas kanalas (nėra ID):", ch); continue
        try: vids = fetch_feed(cid)
        except Exception as ex: print("RSS klaida", ch.get("name") or cid, str(ex)[:70]); continue
        kind = ch.get("kind", "full"); hit = 0
        for eid, ev in evs.items():
            if (now - ev["dt"]).days > YT_WINDOW_DAYS: continue
            cur = out["events"].setdefault(eid, {}); key = "full" if kind == "full" else "hl"
            if key in cur and cur[key].get("kind") == "yt": continue
            m = match(ev, vids, kind, vmap, order)
            if m:
                cur[key] = {"kind": "yt", "id": m["id"], "title": m["title"][:160], "ch": ch.get("name") or "", "pub": m["pub"]}; hit += 1; n_yt += 1
                print(f"YouTube ({kind}):", ev["name"], "←", m["title"][:70])
        # --- senesnės rungtynės: paieška kanale ---
        if kind == "full" and ch.get("search"):
            teams_cfg = set(ch.get("teams", []))
            found = {}
            for eid, ev in evs.items():
                names = ev["name"].split(" – ")
                # ACC/SEC iššūkis: lietuvis gali žaisti SEC komandoje prieš ACC – tinka, jei bent viena komanda iš šios konferencijos
                if not (set(names) & teams_cfg) or out["events"].get(eid, {}).get("full") or (now - ev["dt"]).days > 60: continue
                q = f"{qname(names[0])} {qname(names[-1])} full game replay"
                if q not in found:
                    try: found[q] = search_channel(cid, q)
                    except Exception as ex: print("Paieškos klaida", q, str(ex)[:70]); found[q] = []
                for v in found[q]:
                    if teams_ok(ev, teams_in(v["title"], vmap, order), vmap, v["title"]) and full_ok(ev, v["title"]):
                        out["events"].setdefault(eid, {})["full"] = {"kind": "yt", "id": v["id"], "title": v["title"][:160], "ch": ch.get("name") or ""}
                        hit += 1; n_yt += 1; print("YouTube (paieška):", ev["name"], "←", v["title"][:70]); break
        # --- santraukos: RSS rodo tik ~15 naujausių, o konferencijos vakare įkelia dešimtis → ieškome kanale ---
        if kind == "highlights" and ch.get("search"):
            teams_cfg = set(ch.get("teams", [])); pairs = {}
            for ev in evs.values(): pairs[frozenset(ev["teams"])] = pairs.get(frozenset(ev["teams"]), 0) + 1
            found = {}
            for eid, ev in evs.items():
                names = ev["name"].split(" – ")
                if (now - ev["dt"]).days > 21 or not (set(names) & teams_cfg) or out["events"].get(eid, {}).get("hl", {}).get("kind") == "yt": continue
                q = f"{qname(names[0])} {qname(names[-1])} highlights"
                if q not in found:
                    try: found[q] = search_channel(cid, q)
                    except Exception as ex: print("Paieškos klaida", q, str(ex)[:70]); found[q] = []
                for v in found[q]:
                    if not (hl_ok(ev, v["title"]) and teams_ok(ev, teams_in(v["title"], vmap, order), vmap, v["title"])): continue
                    if not re.search(r"\b(\d{1,2}[./]\d{1,2}[./]\d{2,4}|20\d\d)\b", v["title"]) and pairs[frozenset(ev["teams"])] > 1: continue   # be datos neaišku, kuri iš kelių rungtynių
                    out["events"].setdefault(eid, {})["hl"] = {"kind": "yt", "id": v["id"], "title": v["title"][:160], "ch": ch.get("name") or ""}
                    hit += 1; n_yt += 1; print("YouTube (paieška, hl):", ev["name"], "←", v["title"][:70]); break
        print(f"Kanalas {ch.get('name') or cid} [{kind}]: vaizdo įrašų RSS: {len(vids)}, priskirta rungtynių: {hit}")
        if vids: print("  RSS apima nuo:", min(v["pub"] for v in vids)[:16], "(jei seniau nei žaistos rungtynės – įrašai iškrito iš 15 naujausių)")
        if hit == 0 and vids: print("  pavyzdžiai:", [v["title"][:50] for v in vids[:3]])
    out["events"] = {k: v for k, v in out["events"].items() if v}
    out["updated"] = now.isoformat(timespec="seconds")
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(ids, open(IDS, "w"), indent=1)
    import discover; discover.run(evs, vmap, order)
    import rankinis; rankinis.run(evs, vmap, order)
    print(f"Baigta. Naujų ESPN highlights: {n_espn}, naujų YouTube: {n_yt}, rungtynių su media: {len(out['events'])}")
