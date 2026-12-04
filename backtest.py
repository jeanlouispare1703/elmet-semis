#!/usr/bin/env python3
"""
ELMET / semis — backtest horaire d'une stratégie de CONFLUENCE.

Lit un CSV OHLCV horaire (format Twelve Data : datetime,open,high,low,close,volume),
calcule Chaikin Money Flow, MACD et RSI, teste une règle de confluence
LONG / CASH, et sort des métriques honnêtes avec validation OUT-OF-SAMPLE
(walk-forward) pour éviter le sur-apprentissage.

RÈGLE (par défaut) — on est LONG uniquement si TOUT est aligné haussier :
  - histogramme MACD > 0            (direction)
  - RSI > seuil (défaut 50)          (momentum)
  - CMF > 0                          (flux acheteur)
  - clôture > EMA(20)                (structure de prix)
Sinon : CASH. Entrée/sortie À L'OUVERTURE DE LA BOUGIE SUIVANTE (zéro lookahead),
avec coûts (commission + slippage) appliqués à chaque changement de position.

Usage :
  python backtest.py data/SOXL_1h.csv
  python backtest.py data/SOXL_1h.csv --cmf 20 --macd 12 26 9 --rsi 14 --rsi-th 50 --ema 20 --cost-bps 5
"""
import argparse
import sys
import numpy as np
import pandas as pd


# ----------------------- indicateurs -----------------------
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()

def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0.0)
    dn = (-d).clip(lower=0.0)
    rs = up.ewm(alpha=1 / n, adjust=False).mean() / dn.ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + rs)

def macd_hist(close: pd.Series, fast=12, slow=26, signal=9) -> pd.Series:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line - sig

def cmf(df: pd.DataFrame, n: int = 20) -> pd.Series:
    hl = (df["high"] - df["low"]).replace(0, np.nan)
    mfm = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / hl
    mfv = (mfm * df["volume"]).fillna(0.0)
    return mfv.rolling(n).sum() / df["volume"].rolling(n).sum().replace(0, np.nan)


# ----------------------- données -----------------------
def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    if "datetime" not in df.columns:
        raise SystemExit(f"Colonne 'datetime' absente. Colonnes: {list(df.columns)}")
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.sort_values("datetime").reset_index(drop=True)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)


# ----------------------- stratégie -----------------------
def signal(df: pd.DataFrame, p: dict) -> pd.Series:
    h = macd_hist(df["close"], *p["macd"])
    r = rsi(df["close"], p["rsi"])
    c = cmf(df, p["cmf"])
    e = ema(df["close"], p["ema"])
    long_ok = (h > 0) & (r > p["rsi_th"]) & (c > 0) & (df["close"] > e)
    return long_ok.astype(int)   # 1 = long, 0 = cash


def run(df: pd.DataFrame, p: dict, cost_bps: float) -> dict:
    """Backtest sans lookahead : décision en t, exécutée à l'open de t+1."""
    sig = signal(df, p)
    pos = sig.shift(1).fillna(0)                      # position détenue sur la barre t
    # rendement de la barre = open(t)->open(t+1) pour coller à l'exécution à l'open
    nxt_open = df["open"].shift(-1)
    bar_ret = (nxt_open / df["open"] - 1.0).fillna(0.0)
    gross = pos * bar_ret
    trades = pos.diff().abs().fillna(pos.abs())       # 1 à chaque entrée/sortie
    cost = trades * (cost_bps / 1e4)
    net = gross - cost
    eq = (1 + net).cumprod()
    return {"equity": eq, "net": net, "pos": pos, "trades": int(trades.sum()),
            "bar_ret": bar_ret}


def metrics(res: dict, df: pd.DataFrame, bars_per_year=1750) -> dict:
    net = res["net"]
    eq = res["equity"]
    n = len(net)
    if n < 10 or eq.iloc[-1] <= 0:
        return {"total_ret": float(eq.iloc[-1] - 1), "cagr": float("nan"),
                "sharpe": float("nan"), "maxdd": float("nan"), "winrate": float("nan"),
                "pf": float("nan"), "trades": res["trades"], "exposure": float(res["pos"].mean()),
                "bh": float((df['close'].iloc[-1] / df['close'].iloc[0]) - 1)}
    years = n / bars_per_year
    cagr = eq.iloc[-1] ** (1 / years) - 1 if years > 0 else float("nan")
    sharpe = (net.mean() / net.std() * np.sqrt(bars_per_year)) if net.std() > 0 else float("nan")
    dd = (eq / eq.cummax() - 1).min()
    active = net[res["pos"] > 0]
    wins = active[active > 0].sum()
    losses = -active[active < 0].sum()
    pf = (wins / losses) if losses > 0 else float("inf")
    winrate = (active > 0).mean() if len(active) else float("nan")
    bh = (df["close"].iloc[-1] / df["close"].iloc[0]) - 1
    return {"total_ret": float(eq.iloc[-1] - 1), "cagr": float(cagr), "sharpe": float(sharpe),
            "maxdd": float(dd), "winrate": float(winrate), "pf": float(pf),
            "trades": res["trades"], "exposure": float(res["pos"].mean()), "bh": float(bh)}


def fmt(m: dict) -> str:
    def pct(x): return f"{x*100:6.1f}%" if x == x else "   n.d."
    pf = m["pf"]
    pfs = "   inf" if pf == float("inf") else (f"{pf:6.2f}" if pf == pf else "   n.d.")
    return (f"rendement {pct(m['total_ret'])} | CAGR {pct(m['cagr'])} | Sharpe {m['sharpe']:5.2f} "
            f"| maxDD {pct(m['maxdd'])} | winrate {pct(m['winrate'])} | PF {pfs} "
            f"| trades {m['trades']:4d} | exposition {pct(m['exposure'])} || buy&hold {pct(m['bh'])}")


# ----------------------- walk-forward -----------------------
def walk_forward(df: pd.DataFrame, grid: list, cost_bps: float, folds=4):
    """Optimise IN-SAMPLE sur chaque tranche, valide OUT-OF-SAMPLE sur la suivante."""
    idx = np.array_split(np.arange(len(df)), folds + 1)
    oos_rets = []
    print(f"\n=== WALK-FORWARD ({folds} passages, coûts {cost_bps} bps) ===")
    for k in range(folds):
        tr = df.iloc[idx[k][0]: idx[k][-1] + 1]
        te = df.iloc[idx[k + 1][0]: idx[k + 1][-1] + 1].reset_index(drop=True)
        best, best_m = None, None
        for p in grid:
            m = metrics(run(tr.reset_index(drop=True), p, cost_bps), tr.reset_index(drop=True))
            score = m["sharpe"] if m["sharpe"] == m["sharpe"] else -9
            if best is None or score > best[0]:
                best, best_m = (score, p), m
        p = best[1]
        mo = metrics(run(te, p, cost_bps), te)
        oos_rets.append(mo["total_ret"])
        print(f"  Fold {k+1}: meilleur IN-SAMPLE "
              f"RSI>{p['rsi_th']} MACD{p['macd']} CMF{p['cmf']} EMA{p['ema']}")
        print(f"           OUT-OF-SAMPLE -> {fmt(mo)}")
    print(f"  Somme des rendements OUT-OF-SAMPLE : {sum(oos_rets)*100:.1f}%  "
          f"(c'est CE chiffre qui compte, pas l'in-sample)")


def default_grid() -> list:
    g = []
    for rsi_th in (45, 50, 55):
        for macd in ((12, 26, 9), (8, 21, 5)):
            for cmf_n in (20, 21):
                for ema_n in (20, 50):
                    g.append({"macd": macd, "rsi": 14, "rsi_th": rsi_th,
                              "cmf": cmf_n, "ema": ema_n})
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--cmf", type=int, default=20)
    ap.add_argument("--macd", type=int, nargs=3, default=[12, 26, 9])
    ap.add_argument("--rsi", type=int, default=14)
    ap.add_argument("--rsi-th", type=float, default=50)
    ap.add_argument("--ema", type=int, default=20)
    ap.add_argument("--cost-bps", type=float, default=5.0, help="commission+slippage par trade")
    ap.add_argument("--no-wf", action="store_true", help="sauter le walk-forward")
    a = ap.parse_args()

    df = load(a.csv)
    print(f"Données : {len(df)} barres  du {df['datetime'].iloc[0]}  au  {df['datetime'].iloc[-1]}")

    p = {"macd": tuple(a.macd), "rsi": a.rsi, "rsi_th": a.rsi_th, "cmf": a.cmf, "ema": a.ema}
    print(f"\n=== RÉGLAGES DEMANDÉS : MACD{p['macd']} RSI{p['rsi']}>{p['rsi_th']} "
          f"CMF{p['cmf']} EMA{p['ema']} | coûts {a.cost_bps} bps ===")
    print("  " + fmt(metrics(run(df, p, a.cost_bps), df)))
    print("  (comparer 'rendement' à 'buy&hold' ET regarder maxDD/Sharpe, pas seulement le rendement)")

    if not a.no_wf:
        walk_forward(df, default_grid(), a.cost_bps)
        print("\nSi les rendements OUT-OF-SAMPLE sont positifs et réguliers -> l'edge tient.")
        print("S'ils sont négatifs ou erratiques alors que l'in-sample brille -> sur-apprentissage.")


if __name__ == "__main__":
    sys.exit(main())
