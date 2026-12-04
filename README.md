# ELMET semis — pipeline données horaires + backtest

Récupère automatiquement les barres **horaires** (SOXL, SOXX) via Twelve Data
grâce à un **GitHub Action** (qui, lui, a accès au réseau), les publie en CSV
dans ce repo, et sert de source à l'analyse technique intraday et au backtest.

## Architecture

```
GitHub Action (cron horaire, séance US)
      │  appelle Twelve Data (clé = secret GitHub)
      ▼
  data/SOXL_1h.csv , data/SOXX_1h.csv   ← commit auto dans ce repo (public)
      │
      ▼
Tâche Claude (lecture du repo)  → calcule CMF/MACD/RSI → analyse + alertes
Backtest (backtest.py)          → lit les mêmes CSV → valide les réglages
```

## Mise en place (une seule fois)

1. **Créer le repo** sur github.com → « New repository » → nom ex. `elmet-semis`,
   visibilité **Public**, sans README (on pousse les fichiers fournis).
2. **Déposer les fichiers** de ce dossier à la racine du repo
   (`fetch_data.py`, `backtest.py`, `requirements.txt`, `.gitignore`,
   et le dossier `.github/workflows/update-data.yml`).
3. **Ajouter la clé API en secret** : repo → *Settings* → *Secrets and variables*
   → *Actions* → *New repository secret*
   - Name : `TWELVEDATA_API_KEY`
   - Secret : ta clé Twelve Data (celle régénérée)
4. **Autoriser l'écriture** : *Settings* → *Actions* → *General* →
   *Workflow permissions* → cocher **Read and write permissions** → *Save*.
5. **Tester** : onglet *Actions* → workflow « Mise à jour données semis » →
   *Run workflow*. Au bout d'une minute, `data/SOXL_1h.csv` doit apparaître.

Ensuite le workflow tourne tout seul, toutes les heures en séance US.

## Backtest (dans l'environnement Claude ou en local)

```
pip install -r requirements.txt
python backtest.py data/SOXL_1h.csv                      # réglages par défaut + walk-forward
python backtest.py data/SOXL_1h.csv --rsi-th 55 --ema 50 # tester d'autres réglages
```

Règle testée : LONG si (histogramme MACD>0) ET (RSI>seuil) ET (CMF>0) ET
(clôture>EMA), sinon CASH. Exécution à l'ouverture de la bougie suivante
(zéro lookahead), coûts inclus. Le **walk-forward** valide hors échantillon :
c'est la somme des rendements OUT-OF-SAMPLE qui dit si l'edge est réel.

## Réglages par défaut

CMF 20 · MACD 12-26-9 · RSI 14 (seuil 50) · EMA 20 · coûts 5 bps/trade.

## Sécurité

La clé API ne vit **que** dans les secrets GitHub, jamais dans le code ni les CSV.
Les CSV ne contiennent que des cotations publiques.
