#!/usr/bin/env python3
"""
ELMET / semis — récupération des barres horaires via Twelve Data.
Tourne dans un GitHub Action (réseau de GitHub, pas la liste blanche du cloud Claude).
La clé API est lue depuis la variable d'environnement TWELVEDATA_API_KEY
(stockée dans les "Secrets" du repo GitHub — jamais en clair dans le code).

Pour chaque symbole : télécharge jusqu'à 5000 barres 1h (≈ 2 ans) en CSV
et écrit data/<SYMBOLE>_1h.csv. Ce fichier sert À LA FOIS au suivi live
et au backtest (historique).
"""
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API_KEY = os.environ.get("TWELVEDATA_API_KEY", "").strip()
SYMBOLS = ["SOXL", "SOXX"]          # ajoute "NVDA","AMD","AVGO","MU" si besoin plus tard
INTERVAL = "1h"
OUTPUTSIZE = 5000                    # max plan gratuit ; ~2 ans d'horaire
BASE = "https://api.twelvedata.com/time_series"

if not API_KEY:
    print("ERREUR : TWELVEDATA_API_KEY absente de l'environnement.", file=sys.stderr)
    sys.exit(1)


def fetch(symbol: str) -> str:
    params = {
        "symbol": symbol,
        "interval": INTERVAL,
        "outputsize": OUTPUTSIZE,
        "apikey": API_KEY,
        "format": "CSV",
        "delimiter": ",",
        "timezone": "America/New_York",   # heures de séance US, lisibles
    }
    url = BASE + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as r:
        body = r.read().decode("utf-8", "replace")
    # Twelve Data renvoie une erreur en JSON (pas en CSV) en cas de pépin
    head = body.lstrip()[:1]
    if head == "{":
        raise RuntimeError(f"{symbol}: réponse API inattendue -> {body[:300]}")
    if "datetime" not in body.splitlines()[0].lower():
        raise RuntimeError(f"{symbol}: en-tête CSV inattendu -> {body[:200]}")
    return body


def main() -> int:
    os.makedirs("data", exist_ok=True)
    ok = []
    for i, sym in enumerate(SYMBOLS):
        if i:
            time.sleep(10)   # respecte 8 req/min du plan gratuit
        try:
            csv_text = fetch(sym)
        except Exception as e:  # noqa: BLE001
            print(f"ECHEC {sym}: {e}", file=sys.stderr)
            return 1
        path = os.path.join("data", f"{sym}_{INTERVAL}.csv")
        with open(path, "w", encoding="utf-8") as f:
            f.write(csv_text)
        nlines = csv_text.count("\n")
        print(f"OK {sym}: {nlines} lignes -> {path}")
        ok.append(sym)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with open(os.path.join("data", "last_update.txt"), "w", encoding="utf-8") as f:
        f.write(f"{stamp}\nsymbols={','.join(ok)}\ninterval={INTERVAL}\n")
    print(f"Horodatage: {stamp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
