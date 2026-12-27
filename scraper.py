"""Europos krepšinio turnyrų (BCL, EuroCup, EuroLeague, FIBA Europe Cup) komandų sekimas jų nacionaliniuose
čempionatuose (Flashscore). Vienas scraperis visiems turnyrams: lygų lentelės ir logotipai nuskaitomi vieną kartą.
Paleidimas: python scraper.py            (visi turnyrai)
            python scraper.py bcl fiba   (tik nurodyti)
"""
import json, re, sys, time, hashlib, pathlib, datetime
from collections import Counter
from playwright.sync_api import sync_playwright
from build_site import build

BASE = "https://www.flashscore.com"
ROOT = pathlib.Path(".")
DELAY = 2.5

# ===================== TURNYRAI =====================
# dir  - aplankas, kuriame gyvena turnyro data.json, index.html ir logos
# url  - Flashscore turnyro puslapis
# sofa - komandos, kurių Flashscore nepalaiko: {"pavadinimo dalis": {"id": Sofascore unique-tournament ID, "league": "Lygos pavadinimas"}}
# expected - tik diagnostikai: žurnale parodys, kurių komandų lentelėje nerado
COMPETITIONS = [
    {"key": "bcl", "dir": "bcl", "title": "FIBA Champions League 2026-2027",
     "url": "/basketball/europe/champions-league/",
     "sofa": {"sabah": {"id": 24261, "league": "Azerbaidžano lyga"}}, "expected": []},
    {"key": "eurocup", "dir": "eurocup", "title": "EuroCup 2026-2027",
     "url": "/basketball/europe/eurocup/", "sofa": {}, "expected": []},
    {"key": "euroleague", "dir": "euroleague", "title": "EuroLeague 2026-2027",
     "url": "/basketball/europe/euroleague/", "sofa": {}, "expected": ["Anadolu Efes Istanbul", "Armani Olimpia Milan", "Besiktas Istanbul", "Crvena Zvezda Meridianbet Belgrade", "Dubai Basketball", "FC Barcelona", "FC Bayern Munich", "Fenerbahce Tarfin Istanbul", "Hapoel IBI Tel Aviv", "Kosner Baskonia Vitoria-Gasteiz", "LDLC ASVEL Villeurbanne", "Maccabi Rapyd Tel Aviv", "Olympiacos Piraeus", "Panathinaikos AKTOR Athens", "Paris Basketball", "Partizan Mozzart Bet Belgrade", "Real Madrid", "Valencia Basket", "Virtus Bologna", "Zalgiris Kaunas"]},
    {"key": "fiba", "dir": "fiba", "title": "FIBA Europe Cup 2026-2027",
     "url": "/basketball/europe/fiba-europe-cup/", "sofa": {"neftchi": {"id": 24261, "league": "Azerbaidžano lyga"}}, "expected": ["Bakken Bears", "BC Bashkimi", "BC Batumi 2010", "BC Parnu", "BC Prievidza", "BC Split", "BC Vienna", "Bigbank/Kalev", "Biotekno Korfez Basket", "BK Opava", "Coretec Oostende", "CSM CSU Raiffeisen Oradea", "Dinamo Bucharest", "Dziki Warszawa", "Elan Chalon", "Esenler Erokspor", "FIATC Girona", "Fitness First Wurzburg Baskets", "Fribourg Olympic Basket", "Gence BC", "Iraklis BC", "KB Peja", "Keravnos BC", "King Szczecin", "KK Samobor", "Kolossos H Hotels BC", "LANDAU Lions", "Lions de Geneve", "Lokomotiv Plovdiv", "Manchester Basketball", "Mykonos Betsson BC", "MZT Skopje Aerodrom", "Neftchi SC", "NHSZ-Szolnoki Olajbanyasz", "Nitra Blue Wings", "Patrioti Levice", "Petrolina AEK", "Promitheas Patras BC", "Rilski Sportist", "SCM Universitatea Craiova", "SL Benfica", "SLUC Nancy Basket", "Sporting CP", "Tartu Ulikool Maks & Moorits", "Trepca", "Valmiera Glass VIA", "VEF Riga", "VET-CONCEPT Gladiators Trier", "Yukatel Denizli Basket", "Zastal Zielona Gora"]},
]

LEAGUE_OVERRIDES = {}
INTL = {"europe", "world"}
SKIP_SLUG = ("cup", "friendl", "copa", "coupe", "pokal", "coppa", "beker")

# Jungtinės lygos atpažįstamos pagal Flashscore nuorodos pavadinimą (europe/<slug>).
# Jei kuri nors neatpažįstama, žurnale prie komandos ("lygos=[...]") matysi tikrą nuorodą, ir pataisyk joint_name().
def joint_name(href):
    parts = (href or "").strip("/").split("/")
    if len(parts) < 3 or parts[1] != "europe":
        return None
    s = parts[2]
    if s.endswith("-2") or "women" in s:
        return None
    if "aba-league" in s or s.startswith("adriatic"):
        return "Adrijos lyga"
    if "bnxt" in s:
        return "BNXT lyga"
    if any(k in s for k in ("latvian", "estonian", "baltic")):
        return "Lat-EST lyga"
    return None


JS_MATCHES = r"""()=>{
 const out=[];let cur=null;
 const re=/^\/basketball\/[a-z0-9-]+\/[a-z0-9-]+\/?$/;
 document.querySelectorAll('.event__match, a[href^="/basketball/"]').forEach(el=>{
  if(el.classList.contains('event__match')){
   const q=s=>{const e=el.querySelector(s);return e?((e.innerText||e.textContent||'')+'').trim():''};
   const dre=/\b\d{1,2}\.\d{1,2}\.(?:\d{2,4})?(?:\s*\d{1,2}:\d{2})?/;
   let time=q('.event__time')||q('[class*="event__time"]');
   if(!time){const mm=((el.innerText||'')+' '+(el.textContent||'')).match(dre);time=mm?mm[0]:'';}
   out.push({id:el.id||'',comp:cur,home:q('.event__homeParticipant'),away:q('.event__awayParticipant'),
     hs:q('.event__score--home'),as:q('.event__score--away'),time:time,
     html:time?'':(el.outerHTML||'').slice(0,600)});
  } else if(!el.closest('.event__match')){
   const h=el.getAttribute('href')||'';
   if(!re.test(h)) return;
   const t=(el.innerText||'').replace(/\s+/g,' ').trim();
   if(!t && cur && cur.href===h) return;
   cur={href:h,name:t};
  }});
 return out;}"""

JS_STANDINGS = """()=>[...document.querySelectorAll('.ui-table__row')].map(r=>{
 const a=r.querySelector('a.tableCellParticipant__name');
 const img=r.querySelector('img');
 return {name:a?a.innerText.trim():'',href:a?a.getAttribute('href'):'',
         rank:(r.querySelector('.tableCellRank')||{}).innerText||'',
         logo:img?img.src:'',
         cells:[...r.querySelectorAll('.table__cell--value')].map(c=>c.innerText.trim())};
}).filter(x=>x.name)"""

JS_LINKS = r"""(c)=>{const re=/^\/basketball\/[a-z0-9-]+\/[a-z0-9-]+\/?$/;
 return [...new Set([...document.querySelectorAll('a[href^="/basketball/'+c+'/"]')]
  .map(a=>a.getAttribute('href')).filter(h=>re.test(h)))];}"""


def nh(h):
    return "/" + h.split("?")[0].strip("/") + "/"


def open_page(page, url):
    time.sleep(DELAY)
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    try:
        page.click("#onetrust-accept-btn-handler", timeout=2500)
    except Exception:
        pass
    page.wait_for_timeout(1500)


_LOGO_CACHE = {}


def save_logo(page, url, logos_dir):
    """Atsisiunčia logotipą į turnyro aplanką; ta pati nuoroda per vieną paleidimą siunčiama tik kartą."""
    if not url or url.startswith("data:"):
        return ""
    ext = pathlib.Path(url.split("?")[0]).suffix or ".png"
    name = hashlib.md5(url.encode()).hexdigest()[:12] + ext
    path = logos_dir / name
    if not path.exists():
        try:
            body = _LOGO_CACHE.get(url) or page.request.get(url).body()
            _LOGO_CACHE[url] = body
            path.write_bytes(body)
        except Exception:
            return ""
    return "logos/" + name


def page_logo(page):
    for sel in ["img.heading__logo", ".heading img", "img[class*=logo]"]:
        el = page.query_selector(sel)
        if el:
            return el.get_attribute("src") or ""
    return ""


MORE_CSS = ("a.event__more, button:has-text('Show more matches'), "
            "a:has-text('Show more matches'), [data-testid='wcl-buttonLink']:has-text('Show more')")


def more_button(page):
    return page.locator(MORE_CSS).or_(
        page.get_by_text(re.compile(r"^\s*show more( matches)?\s*$", re.I))).first


def expand_all(page, max_clicks=80, wait_ms=5000):
    """Spaudžia 'Show more matches', kol mygtukas dingsta. Laukia mygtuko pasirodymo (jis atsiranda ne iš karto)."""
    clicks = 0
    for _ in range(max_clicks):
        n = page.locator(".event__match").count()
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        except Exception:
            pass
        btn = more_button(page)
        try:
            btn.wait_for(state="visible", timeout=wait_ms)
            btn.scroll_into_view_if_needed(timeout=3000)
            btn.click(timeout=3000)
        except Exception:
            break
        clicks += 1
        try:
            page.wait_for_function(
                "n => document.querySelectorAll('.event__match').length > n", arg=n, timeout=10000)
        except Exception:
            break  # naujų rungtynių neatsirado - daugiau nėra
    return clicks


def read_rows_scrolling(page, step=800, max_steps=400):
    """Flashscore eilučių turinį (rezultatą, datą) užkrauna tik kai eilutė atsiduria ekrane. Lėtai skrolinam
    iki galo ir kiekviename žingsnyje renkam 'pražydusias' eilutes (jungiam pagal eilutės id)."""
    acc = {}

    def grab():
        for m in page.evaluate(JS_MATCHES):
            k = m.get("id") or f"{m['home']}|{m['away']}|{len(acc)}"
            old = acc.get(k)
            if old is None:
                acc[k] = m
                continue
            for f in ("hs", "as", "time"):
                if not old.get(f) and m.get(f):
                    old[f] = m[f]
            if not old.get("comp") and m.get("comp"):
                old["comp"] = m["comp"]

    try:
        page.evaluate("window.scrollTo(0, 0)")
    except Exception:
        pass
    grab()
    for _ in range(max_steps):
        try:
            page.evaluate(f"window.scrollBy(0, {step})")
            page.wait_for_timeout(250)
            grab()
            if page.evaluate("window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 5"):
                break
        except Exception:
            break
    page.wait_for_timeout(500)
    grab()
    return list(acc.values())


def get_matches(page, url, expand=True, wait_ms=5000, max_clicks=80):
    open_page(page, url)
    try:
        page.wait_for_selector(".event__match", timeout=8000)
    except Exception:
        return []
    if not expand:
        return page.evaluate(JS_MATCHES)
    n0 = page.locator(".event__match").count()
    clicks = expand_all(page, max_clicks=max_clicks, wait_ms=wait_ms)
    n1 = page.locator(".event__match").count()
    rows = read_rows_scrolling(page)
    print(f"  [expand] {url.replace(BASE, '')}: paspausta {clicks}, eilučių {n0} -> {n1}, nuskaityta skrolinant {len(rows)}")
    return rows


def tid(href):
    return href.split("?")[0].strip("/").split("/")[-1]


def same(a, b):
    a, b = a.lower().strip(), b.lower().strip()
    return bool(a and b) and (a == b or a in b or b in a)


def league_ok(c):
    if not c or not c.get("href"):
        return False
    if joint_name(c["href"]):
        return True
    parts = c["href"].strip("/").split("/")
    return parts[1] not in INTL and not any(s in parts[2] for s in SKIP_SLUG)


def season_ok(tstr):
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})?", tstr or "")
    if not m:
        return False
    d, mo = int(m.group(1)), int(m.group(2))
    today = datetime.date.today()
    ystart = today.year if today.month >= 8 else today.year - 1
    if m.group(3):
        y = int(m.group(3))
        y = y + 2000 if y < 100 else y
    else:
        y = ystart if mo >= 8 else ystart + 1
    try:
        dt = datetime.date(y, mo, d)
    except ValueError:
        return False
    return datetime.date(ystart, 8, 1) <= dt <= today


def clean_name(n):
    return re.sub(r"\s*[-–]\s*(play[- ]?offs?|regular season|relegation.*|round.*|group.*|final.*)$",
                  "", n.strip(), flags=re.I)


def team_result(m, team):
    h, a_, t = m["home"].lower(), m["away"].lower(), team.lower()
    mine_home = h == t or (a_ != t and same(h, t))
    try:
        a, b = int(m["hs"]), int(m["as"])
    except ValueError:
        return None
    me, opp = (a, b) if mine_home else (b, a)
    return {"wl": "W" if me > opp else "L", "score": f"{a}:{b}",
            "opponent": m["away"] if mine_home else m["home"],
            "venue": "H" if mine_home else "A",
            "date": m["time"], "pf": me, "pa": opp}



def missing_expected(found_names, expected):
    """Diagnostika: kurių laukiamų komandų pavadinimai neatitinka nė vienos rastos."""
    def toks(s):
        return {w for w in re.sub(r"[^a-z0-9]+", " ", s.lower()).split() if len(w) > 3}
    found = [toks(n) for n in found_names]
    return [e for e in expected if not any(toks(e) & f for f in found)]


# ---------- Komandos iš Sofascore (kai Flashscore neturi lygos) ----------
def api_json(page, url):
    time.sleep(DELAY)
    r = page.goto(url, wait_until="domcontentloaded", timeout=45000)
    if not r or r.status != 200:
        raise RuntimeError(f"HTTP {r.status if r else '?'}")
    return json.loads(page.inner_text("body"))


def fill_sofa(page, entry, key, cfg):
    api = f"https://api.sofascore.com/api/v1/unique-tournament/{cfg['id']}"
    games, rank = [], None
    try:
        season = api_json(page, api + "/seasons")["seasons"][0]
        sid = season["id"]
        entry["note"] = f"Sofascore sezonas: {season.get('year', '?')}"
        found = []
        for pg in range(10):
            d = api_json(page, f"{api}/season/{sid}/events/last/{pg}")
            for e in d.get("events", []):
                hn, an = e["homeTeam"]["name"], e["awayTeam"]["name"]
                if key in (hn + an).lower() and e.get("status", {}).get("type") == "finished":
                    found.append(e)
            if not d.get("hasNextPage"):
                break
        found.sort(key=lambda e: e["startTimestamp"], reverse=True)
        for e in found:
            home = key in e["homeTeam"]["name"].lower()
            a, b = e["homeScore"]["current"], e["awayScore"]["current"]
            me, opp = (a, b) if home else (b, a)
            dt = datetime.datetime.fromtimestamp(e["startTimestamp"])
            games.append({"wl": "W" if me > opp else "L", "score": f"{a}:{b}",
                          "opponent": e["awayTeam"]["name"] if home else e["homeTeam"]["name"],
                          "venue": "H" if home else "A", "date": dt.strftime("%d.%m."),
                          "pf": me, "pa": opp})
        try:
            st = api_json(page, f"{api}/season/{sid}/standings/total")
            for row in st["standings"][0]["rows"]:
                if key in row["team"]["name"].lower():
                    rank = row["position"]
        except Exception:
            pass
    except Exception as ex:
        entry["note"] = f"Sofascore nepavyko ({ex}); naudojamas manual/{key}.json"
    manual = pathlib.Path(f"manual/{key}.json")
    if not games and manual.exists():
        for g in json.loads(manual.read_text(encoding="utf-8")).get("games", []):
            games.append({"wl": "W" if g["pf"] > g["pa"] else "L", "score": f"{g['pf']}:{g['pa']}",
                          "opponent": g.get("opponent", ""), "venue": g.get("venue", ""),
                          "date": g.get("date", ""), "pf": g["pf"], "pa": g["pa"]})
    w = sum(1 for g in games if g["wl"] == "W")
    entry.update(league=cfg["league"], rank=rank, games=games, last5=games[:5],
                 record=f"{w}-{len(games) - w}" if games else "")


# ---------- istorijos išsaugojimas ----------
def season_start():
    today = datetime.date.today()
    return datetime.date(today.year if today.month >= 8 else today.year - 1, 8, 1)


def game_dt(tstr):
    """'17.10. 13:50' arba '17.10.2026 13:50' -> datetime (metai atspėjami pagal sezoną)."""
    m = re.match(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{2,4})?\s*(?:(\d{1,2}):(\d{2}))?", tstr or "")
    if not m:
        return None
    d, mo = int(m.group(1)), int(m.group(2))
    ys = season_start().year
    if m.group(3):
        y = int(m.group(3)); y = y + 2000 if y < 100 else y
    else:
        y = ys if mo >= 8 else ys + 1
    try:
        return datetime.datetime(y, mo, d, int(m.group(4) or 0), int(m.group(5) or 0))
    except ValueError:
        return None


def game_key(g):
    dt = game_dt(g.get("date"))
    return (dt.strftime("%m-%d") if dt else g.get("date", ""), (g.get("opponent") or "").lower(), g.get("score"))


def merge_games(old, new):
    """Sujungia ankstesnio data.json rungtynes su naujai nuskaitytomis: niekada nebeprarandam sezono istorijos."""
    start = season_start()
    merged = {}
    for g in (old or []) + (new or []):  # naujos perrašo senas
        dt = game_dt(g.get("date"))
        if dt and dt.date() < start:
            continue
        merged[game_key(g)] = g
    return sorted(merged.values(), key=lambda g: game_dt(g.get("date")) or datetime.datetime.min, reverse=True)


def load_previous(out):
    f = out / "data.json"
    try:
        return {t["name"]: t.get("games", []) for t in json.loads(f.read_text(encoding="utf-8")).get("teams", [])}
    except Exception:
        return {}



def league_results(page, league_href, cache, expected=0):
    """Visos lygos sezono rungtynės iš lygos rezultatų puslapio (viena antraštė -> patikimas priskyrimas lygai)."""
    if league_href not in cache:
        url = BASE + league_href.rstrip("/") + "/results/"
        raw = []
        for wait in (5000, 15000):  # antras bandymas - su ilgesniu laukimu
            raw = get_matches(page, url, wait_ms=wait)
            if not expected or len(raw) >= expected:
                break
            print(f"  [liga] {league_href}: {len(raw)} iš ~{expected} - kartoju")
        no_time = [m for m in raw if not m["time"]]
        no_name = sum(1 for m in raw if not m["home"] or not m["away"])
        no_score = sum(1 for m in raw if not m["hs"] or not m["as"])
        print(f"  [liga] {league_href}: be datos {len(no_time)}, be pavadinimo {no_name}, be rezultato {no_score}")
        for m in no_time[:1]:
            print("  [liga] pavyzdys be datos:", {k: m[k] for k in ("home", "away", "hs", "as")}, "HTML:", m.get("html", "")[:500])
        ok = [m for m in raw if season_ok(m["time"])]
        bad = [m["time"] for m in raw if not season_ok(m["time"])]
        # senų sezonų datos atmetamos, o eilutės be datos paliekamos (lygos puslapis rodo tik dabartinį sezoną)
        rows = [m for m in raw if not m["time"] or season_ok(m["time"])]
        cache[league_href] = rows
        times = [m["time"] for m in rows if m["time"]]
        print(f"  [liga] {league_href}: eilučių {len(raw)}, praėjo datos filtrą {len(ok)}, imama {len(rows)} "
              f"(pagal lentelę ~{expected}); atmestų datų pavyzdžiai: {sorted(set(bad))[:6]}")
    return cache[league_href]


def team_games_from_league(rows, name):
    n = name.lower().strip()
    mine = [m for m in rows if m["home"].lower().strip() == n or m["away"].lower().strip() == n]
    if not mine:  # pavadinimai šiek tiek skiriasi -> švelnesnis palyginimas
        mine = [m for m in rows if same(m["home"], name) or same(m["away"], name)]
    return [r for r in (team_result(m, name) for m in mine) if r]


def sofa_key(name, sofa):
    n = name.lower()
    return next((k for k in sofa if k in n), None)


# ---------- ateinančių rungtynių tvarkaraštis ----------
def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def parse_fx(tstr):
    """'13.12. 18:00' arba '02.01.2027 18:00' -> naive datetime (laikas toks, kokį rodo Flashscore; naršyklė paleista UTC)."""
    m = re.match(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{2,4})?\s*(?:(\d{1,2}):(\d{2}))?", tstr or "")
    if not m:
        return None
    now = utcnow()
    y = now.year
    if m.group(3):
        y = int(m.group(3)); y = y + 2000 if y < 100 else y
    try:
        dt = datetime.datetime(y, int(m.group(2)), int(m.group(1)), int(m.group(4) or 12), int(m.group(5) or 0))
    except ValueError:
        return None
    if not m.group(3) and dt < now - datetime.timedelta(days=180):
        dt = dt.replace(year=dt.year + 1)  # pvz. gruodį rodomas sausio tvarkaraštis
    return dt


def league_fixtures(page, league_href, cache):
    """Lygos būsimų rungtynių sąrašas (pirmas šaltinis). Pakanka kelių paspaudimų: reikia tik artimiausių dienų."""
    if league_href not in cache:
        try:
            rows = get_matches(page, BASE + league_href.rstrip("/") + "/fixtures/", max_clicks=2)
        except Exception as e:
            print(f"  [tvarkaraštis] {league_href}: klaida {type(e).__name__}")
            rows = []
        rows = [m for m in rows if m.get("time") and not (m.get("hs") or m.get("as"))]
        cache[league_href] = rows
        print(f"  [tvarkaraštis] {league_href}: būsimų rungtynių {len(rows)}")
    return cache[league_href]


def upcoming_for(rows, name, exact=True, days=14):
    now = utcnow()
    lo, hi = now - datetime.timedelta(hours=3), now + datetime.timedelta(days=days)
    n = name.lower().strip()
    out = []
    for m in rows:
        h, a = m["home"].lower().strip(), m["away"].lower().strip()
        if exact:
            if n not in (h, a):
                continue
            home = h == n
        else:
            if same(m["home"], name):
                home = True
            elif same(m["away"], name):
                home = False
            else:
                continue
        dt = parse_fx(m["time"])
        if not dt or dt < lo or dt > hi:
            continue
        out.append({"date": m["time"], "ts": dt.strftime("%Y-%m-%dT%H:%M"),
                    "opponent": m["away"] if home else m["home"], "venue": "H" if home else "A"})
    return out


def merge_fixtures(*lists):
    seen, out = set(), []
    for lst in lists:  # pirmenybė lygos puslapiui, komandos puslapis - atsarginis šaltinis
        for g in lst:
            k = (g["ts"][:10], g["opponent"].lower())
            if k not in seen:
                seen.add(k); out.append(g)
    return sorted(out, key=lambda g: g["ts"])


def load_previous_teams(out):
    try:
        return json.loads((out / "data.json").read_text(encoding="utf-8")).get("teams", [])
    except Exception:
        return []


def league_rows(page, league_href, league_cache):
    """Lygos lentelė ir logotipas - bendri visiems turnyrams, nuskaitomi vieną kartą per paleidimą."""
    if league_href not in league_cache:
        open_page(page, BASE + league_href.rstrip("/") + "/standings/")
        logo_url = page_logo(page)
        try:
            page.wait_for_selector(".ui-table__row", timeout=8000)
        except Exception:
            pass
        league_cache[league_href] = (page.evaluate(JS_STANDINGS), logo_url)
    return league_cache[league_href]


def expected_games(rows):
    try:
        return sum(int(r["cells"][1]) + int(r["cells"][2]) for r in rows) // 2
    except Exception:
        return 0


def refresh_carried(page, e, current, league_cache, lres_cache, lfx_cache):
    """Komanda iškrito iš turnyro lentelės (pvz. turnyras perėjo į kitą etapą), bet jos duomenų nemetam:
    paliekam istoriją ir toliau atnaujinam jos nacionalinės lygos rungtynes."""
    lh, ln = e.get("league_href"), e.get("lname")
    if not lh:  # senas įrašas be nuorodos - ieškom pagal lygos pavadinimą tarp šio paleidimo komandų
        hrefs = {x.get("league_href") for x in current if x.get("league") == e.get("league") and x.get("league_href")}
        if len(hrefs) == 1:
            lh = hrefs.pop()
    if not lh:
        return False
    rows, _ = league_rows(page, lh, league_cache)
    row = next((r for r in rows if ln and r["name"].lower().strip() == ln.lower().strip()), None) \
        or next((r for r in rows if same(r["name"], e["name"])), None)
    if not row:
        return False
    ln = row["name"]
    lg = team_games_from_league(league_results(page, lh, lres_cache, expected_games(rows)), ln)
    e["games"] = merge_games(e.get("games", []), lg)
    e["last5"] = e["games"][:5]
    e["fixtures"] = upcoming_for(league_fixtures(page, lh, lfx_cache), ln)
    e["league_href"], e["lname"] = lh, ln
    e["rank"] = int(re.sub(r"\D", "", row["rank"]) or 0) or None
    c = row["cells"]
    e["record"] = f"{c[1]}-{c[2]}" if len(c) > 2 else e.get("record", "")
    return True


def run_competition(page, cfg, league_cache, country_cache, lres_cache, lfx_cache):
    out = ROOT / cfg["dir"]
    logos = out / "logos"
    logos.mkdir(parents=True, exist_ok=True)
    previous = load_previous(out)
    data = {"title": cfg["title"], "updated": time.strftime("%Y-%m-%d %H:%M"), "comp_logo": "", "teams": []}
    comp_url = BASE + cfg["url"]

    open_page(page, comp_url + "standings/")
    data["comp_logo"] = save_logo(page, page_logo(page), logos)
    try:
        page.wait_for_selector(".ui-table__row", timeout=10000)
    except Exception:
        pass
    seen, teams = set(), []
    for t in page.evaluate(JS_STANDINGS):
        if t["href"] not in seen:
            seen.add(t["href"]); teams.append(t)
    print(f"\n=== {cfg['title']}: komandų rasta {len(teams)}")
    if not teams:
        print("  [KLAIDA] komandų nerasta - data.json paliekamas nepakeistas")
        return
    if cfg["expected"]:
        miss = missing_expected([t["name"] for t in teams], cfg["expected"])
        print(f"  [diag] laukiama {len(cfg['expected'])}, galimai trūksta {len(miss)}: {miss}")

    for t in teams:
        entry = {"name": t["name"], "logo": save_logo(page, t["logo"], logos),
                 "league": None, "league_logo": "", "rank": None,
                 "record": "", "last5": [], "games": [], "fixtures": [], "next": None, "note": "",
                 "href": t["href"]}
        try:
            sk = sofa_key(t["name"], cfg["sofa"])
            if sk:
                fill_sofa(page, entry, sk, cfg["sofa"][sk])
                print(entry["name"], "->", entry["league"], entry["rank"], entry["note"])
                data["teams"].append(entry)
                continue

            url = BASE + t["href"]
            res_m = get_matches(page, url + "results/", expand=False)
            fx_m = get_matches(page, url + "fixtures/", expand=False)
            if not entry["logo"]:
                entry["logo"] = save_logo(page, page_logo(page), logos)
            allm = res_m + fx_m
            found = sorted({m["comp"]["href"] for m in allm if m["comp"]})
            print(f"  [diag] {t['name']}: rezultatų={len(res_m)}, būsimų={len(fx_m)}, lygos={found[:4]}")

            dom = [m for m in allm if league_ok(m["comp"])]
            pool = [m for m in dom if season_ok(m["time"])] or dom
            league_href = LEAGUE_OVERRIDES.get(t["name"])
            league_name = league_href.strip("/").split("/")[-1].upper() if league_href else ""
            if not league_href and pool:
                joint = [m for m in pool if m["comp"] and joint_name(m["comp"]["href"])]
                if joint:  # komanda žaidžia jungtinėje lygoje -> ji ir rodoma
                    league_href = joint[0]["comp"]["href"]
                    league_name = joint_name(league_href)
                else:
                    league_href = Counter(m["comp"]["href"] for m in pool).most_common(1)[0][0]
                    names = [m["comp"]["name"] for m in pool
                             if m["comp"]["href"] == league_href and m["comp"]["name"]]
                    league_name = clean_name(names[0]) if names else league_href.strip("/").split("/")[-1].upper()
            if not league_href:
                countries = [m["comp"]["href"].strip("/").split("/")[1] for m in allm
                             if m["comp"] and m["comp"]["href"].strip("/").split("/")[1] not in INTL]
                if countries:
                    country = Counter(countries).most_common(1)[0][0]
                    if country not in country_cache:
                        open_page(page, f"{BASE}/basketball/{country}/")
                        links = page.evaluate(JS_LINKS, country)
                        country_cache[country] = next((h for h in links if league_ok({"href": h})), "")
                    league_href = country_cache[country]
                    if league_href:
                        league_name = league_href.strip("/").split("/")[-1].replace("-", " ").title()
            if not league_href:
                entry["league"] = "Nežinoma"
                data["teams"].append(entry)
                continue
            entry["league"] = league_name
            entry["league_href"] = league_href

            res = [team_result(m, t["name"]) for m in res_m
                   if m["comp"] and m["comp"]["href"] == league_href and season_ok(m["time"])]
            entry["games"] = [r for r in res if r]
            entry["last5"] = entry["games"][:5]
            started = bool(entry["games"])

            fx = [m for m in fx_m if m["time"]]
            fx = [m for m in fx if m["comp"] and m["comp"]["href"] == league_href] or fx
            if fx:
                m = fx[0]
                home = same(m["home"], t["name"])
                entry["next"] = {"date": m["time"], "opponent": m["away"] if home else m["home"]}

            rows, league_logo_url = league_rows(page, league_href, league_cache)
            entry["league_logo"] = save_logo(page, league_logo_url, logos)
            row = next((r for r in rows if tid(r["href"]) == tid(t["href"])), None)
            lname = row["name"] if row else t["name"]
            entry["lname"] = lname
            expected = expected_games(rows)
            lg_games = team_games_from_league(league_results(page, league_href, lres_cache, expected), lname)
            entry["games"] = merge_games(entry["games"], lg_games)
            entry["last5"] = entry["games"][:5]
            try:  # ateinančios 14 dienų: lygos tvarkaraštis + atsarginis šaltinis (komandos tvarkaraštis)
                from_league = upcoming_for(league_fixtures(page, league_href, lfx_cache), lname)
                team_rows = [m for m in fx_m if m["comp"] and m["comp"]["href"] == league_href] or fx_m
                from_team = upcoming_for(team_rows, t["name"], exact=False)
                entry["fixtures"] = merge_fixtures(from_league, from_team)
            except Exception as e:
                print(f"  [tvarkaraštis] {entry['name']}: {type(e).__name__}")
            if row:
                entry["rank"] = int(re.sub(r"\D", "", row["rank"]) or 0) or None
                c = row["cells"]
                entry["record"] = f"{c[1]}-{c[2]}" if len(c) > 2 else ""
            else:
                entry["note"] = ("Komanda lygos lentelėje nerasta" if started
                                 else "Lygos sezonas dar nepradėtas")
        except Exception as e:
            entry["note"] = f"Klaida: {type(e).__name__}"
        print(entry["name"], "->", entry["league"], entry["rank"], entry["note"])
        data["teams"].append(entry)

    # komandos, kurių šiandien nebėra turnyro lentelėje (pvz. turnyras perėjo į kitą etapą), neišnyksta
    prev_teams = load_previous_teams(out)
    cur_names = {e["name"] for e in data["teams"]}
    carried = [dict(pe) for pe in prev_teams if pe.get("name") and pe["name"] not in cur_names]
    print(f"  [komandos] lentelėje {len(cur_names)}, anksčiau buvo {len(prev_teams)}, perkelta iš istorijos {len(carried)}")
    if prev_teams and len(cur_names) < 0.8 * len(prev_teams):
        print(f"  [ĮSPĖJIMAS] {cfg['title']}: lentelėje dabar mažiau komandų nei anksčiau - trūkstamos paliekamos iš istorijos")
    for e in carried:
        e["carried"] = True
        e["note"] = "Nebėra turnyro lentelėje; rodoma pagal išsaugotus duomenis"
        try:
            ok = refresh_carried(page, e, data["teams"], league_cache, lres_cache, lfx_cache)
            print(f"  [perkelta] {e['name']}: {'lygos duomenys atnaujinti' if ok else 'paliktas senas įrašas'}")
        except Exception as ex:
            print(f"  [perkelta] {e['name']}: {type(ex).__name__}")
        data["teams"].append(e)

    # istorijos išsaugojimas + savitikra
    for entry in data["teams"]:
        before = len(entry["games"])
        entry["games"] = merge_games(previous.get(entry["name"], []), entry["games"])
        entry["last5"] = entry["games"][:5]
        try:
            w, l = map(int, entry["record"].split("-"))
            if w + l > len(entry["games"]):
                print(f"  [TRŪKSTA] {entry['name']}: lentelėje {w + l} rungt., turime {len(entry['games'])}")
        except Exception:
            pass
        if len(entry["games"]) > before:
            print(f"  [istorija] {entry['name']}: nuskaityta {before}, su išsaugota istorija {len(entry['games'])}")

    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    build(str(out))
    print(f"Paruošta: {cfg['dir']}/index.html")


def main():
    wanted = {w.lower().strip() for a in sys.argv[1:] for w in a.replace(",", " ").split() if w.strip()}
    comps = [c for c in COMPETITIONS if not wanted or c["key"] in wanted]
    unknown = wanted - {c["key"] for c in COMPETITIONS}
    if unknown:
        print("Nežinomi turnyrai:", ", ".join(sorted(unknown)), "- galimi:", ", ".join(c["key"] for c in COMPETITIONS))
    if not comps:
        raise SystemExit("Nepasirinktas nė vienas turnyras")
    league_cache, country_cache, lres_cache, lfx_cache = {}, {}, {}, {}
    failed = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(locale="en-US", timezone_id="UTC").new_page()
        for cfg in comps:
            try:  # vieno turnyro klaida nesustabdo kitų
                run_competition(page, cfg, league_cache, country_cache, lres_cache, lfx_cache)
            except Exception as e:
                failed.append(cfg["key"])
                print(f"[KLAIDA] {cfg['title']}: {type(e).__name__}: {e}")
        browser.close()
    if failed:
        print("Nepavyko:", ", ".join(failed))


if __name__ == "__main__":
    main()
