# Euro-teams
BCL, EuroCup, EuroLeague ir FIBA Europe Cup komandų sekimas jų nacionaliniuose čempionatuose (Flashscore).

- `scraper.py` – vienas scraperis visiems turnyrams (turnyrų sąrašas `COMPETITIONS` viršuje). `python scraper.py bcl fiba` paleidžia tik pasirinktus.
- `bcl/`, `eurocup/`, `euroleague/`, `fiba/` – kiekvieno turnyro `data.json`, `index.html` ir `logos/`.
- `compare.html` – palyginimas ir tiesioginiai susidūrimai tarp turnyrų (skaito `*/data.json`).
- Scraperis sujungia naujus rezultatus su ankstesniu `data.json`, todėl sezono istorija nebeprarandama.
- Žurnale eilutė `[TRŪKSTA]` reiškia, kad lygos lentelėje sužaista daugiau rungtynių nei surinkta.
