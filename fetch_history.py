#!/usr/bin/env python3
"""
ELMET / semis - Reconstitution de 10 ans d'historique HORAIRE (SOXL, SOXX).
Source : Alpha Vantage, fonction TIME_SERIES_INTRADAY avec le paramètre "month"
(un mois d'historique par requête, barres de 5 minutes). Les barres de 5 min sont
ensuite regroupées en barres d'1 heure alignées sur 09:30 (09:30, 10:30 ... 15:30),
exactement comme les barres Twelve Data déjà présentes dans le repo.

La clé est lue dans la variable d'environnement ALPHAVANTAGE_API_KEY (secret GitHub).
Le script est REPRENABLE : il saute les mois déjà téléchargés et s'arrête proprement
quand le quota gratuit (25 requêtes/jour) est atteint. Il peut donc tourner chaque jour
jusqu'à ce que tout l'historique soit récupéré.

Sorties :
  data/history/<SYMBOLE>/<AAAA-MM>.csv   un fichier horaire par mois
  data/<SYMBOLE>_1h_10y.csv              fichier fusionné (ordre décroissant, comme Twelve Data)
  data/history/status.txt                état d'avancement
"""
import glob
import io
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date

import pandas as pd

API_KEY = os.environ.get("ALPHAVANTAGE_API_KEY", "").strip()
SYMBOLS = ["SOXL", "SOXX"]
START = (2016, 12)           # 10 ans en arrière à partir de décembre 2026
MAX_REQUESTS_PER_RUN = 260   # plan Premium : pas de plafond quotidien (SOXL + SOXX = ~242 mois)
PAUSE_SECONDS = 1            # Premium : 75 requêtes / minute
HIST = os.path.join("data", "history")


def months():
    y, m = START
    today = date.today()
    while (y, m) <= (today.year, today.month):
        yield f"{y:04d}-{m:02d}"
        m += 1
        if m == 13:
            y, m = y + 1, 1


def fetch_month(symbol, month):
    params = {
        "function": "TIME_SERIES_INTRADAY", "symbol": symbol, "interval": "5min",
        "month": month, "outputsize": "full", "extended_hours": "false",
        "adjusted": "true", "datatype": "csv", "apikey": API_KEY,
    }
    url = "https://www.alphavantage.co/query?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=90) as r:
        return r.read().decode("utf-8", "replace")


def to_hourly(csv_text):
    """5 min -> 1 h ancrée à 09:30. Lève ValueError si la réponse n'est pas un CSV de barres."""
    head = csv_text.lstrip()[:1]
    if head == "{" or "timestamp" not in csv_text.splitlines()[0].lower():
        raise ValueError(csv_text[:300])
    d = pd.read_csv(io.StringIO(csv_text))
    d["timestamp"] = pd.to_datetime(d["timestamp"])
    d = d.sort_values("timestamp")
    mins = d["timestamp"].dt.hour * 60 + d["timestamp"].dt.minute - (9 * 60 + 30)
    d = d[(mins >= 0) & (mins < 390)].copy()               # séance régulière 09:30-16:00
    d["day"] = d["timestamp"].dt.normalize()
    d["slot"] = mins[d.index] // 60
    g = d.groupby(["day", "slot"])
    out = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                close=("close", "last"), volume=("volume", "sum")).reset_index()
    out["datetime"] = out["day"] + pd.to_timedelta(9 * 60 + 30 + out["slot"] * 60, unit="m")
    return out[["datetime", "open", "high", "low", "close", "volume"]]


def merge(symbol):
    files = sorted(glob.glob(os.path.join(HIST, symbol, "*.csv")))
    if not files:
        return None
    h = pd.concat([pd.read_csv(f, parse_dates=["datetime"]) for f in files])
    td_path = os.path.join("data", f"{symbol}_1h.csv")          # Twelve Data (récent)
    if os.path.exists(td_path):
        t = pd.read_csv(td_path, parse_dates=["datetime"])
        h = pd.concat([h, t])                                    # Twelve Data prioritaire
        h = h.assign(prio=[0] * (len(h) - len(t)) + [1] * len(t))
        h = h.sort_values(["datetime", "prio"]).drop_duplicates("datetime", keep="last").drop(columns="prio")
    h = h.sort_values("datetime", ascending=False)               # ordre décroissant
    h.to_csv(os.path.join("data", f"{symbol}_1h_10y.csv"), index=False)
    return h


def main():
    if not API_KEY:
        print("ERREUR : ALPHAVANTAGE_API_KEY absente.", file=sys.stderr)
        return 1
    done_calls, stop = 0, False
    for sym in SYMBOLS:
        os.makedirs(os.path.join(HIST, sym), exist_ok=True)
        for mo in months():
            path = os.path.join(HIST, sym, f"{mo}.csv")
            if os.path.exists(path):
                continue
            if done_calls >= MAX_REQUESTS_PER_RUN:
                stop = True
                break
            if done_calls:
                time.sleep(PAUSE_SECONDS)
            done_calls += 1
            try:
                hourly = to_hourly(fetch_month(sym, mo))
            except ValueError as e:
                print(f"ARRET {sym} {mo} : réponse sans barres -> {e}", file=sys.stderr)
                stop = True
                break
            hourly.to_csv(path, index=False)
            print(f"OK {sym} {mo}: {len(hourly)} barres horaires")
        if stop:
            break
    lines = []
    for sym in SYMBOLS:
        h = merge(sym)
        n_months = len(glob.glob(os.path.join(HIST, sym, "*.csv")))
        if h is not None:
            lines.append(f"{sym}: {n_months}/{len(list(months()))} mois, {len(h)} barres, "
                         f"{h.datetime.min()} -> {h.datetime.max()}")
    with open(os.path.join(HIST, "status.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
