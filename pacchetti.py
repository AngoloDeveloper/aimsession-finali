#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pacchetti.py
============
Dai dati in dati/ scrive i pacchetti che l'app scarica (pacchetti/): INT.json con le finali internazionali,
ITA.json con i Campionati Italiani, uno per ogni altro Paese (GER.json, FRA.json...) e il catalogo index.json.

La versione di un pacchetto è l'impronta SHA-256 del suo file: stesse finali, stessa versione, ovunque lo si
prepari. L'app scarica un pacchetto solo se la sua versione è diversa da quella che ha, e lo accetta solo se
l'impronta torna. «updated» è il giorno in cui il contenuto è cambiato l'ultima volta.

Dentro al progetto dell'app aggiorna anche quello che l'app ha già dentro: le finali internazionali e italiane
e il catalogo (disag_p10_app/assets/finals).

Uso:  python pacchetti.py
"""

import hashlib
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import prepara_finali_app as prepara

QUI = Path(__file__).resolve().parent
PACCHETTI = QUI / "pacchetti"
ITALIANE = {"pistola": "finali_italiane.json", "carabina": "finali_italiane_c10.json"}
CHIAVE = {"pistola": "pistol", "carabina": "rifle"}


def scrivi(percorso, testo):
    """Scrive solo se il contenuto cambia; ritorna True se è cambiato."""
    dati = testo.encode("utf-8")
    if percorso.exists() and percorso.read_bytes() == dati:
        return False
    percorso.parent.mkdir(parents=True, exist_ok=True)
    percorso.write_bytes(dati)
    return True


def finali():
    """{codice del pacchetto: {"pistol": [...], "rifle": [...]}}, le più recenti prima."""
    tutte = defaultdict(lambda: {"pistol": [], "rifle": []})
    for arma, italiane in ITALIANE.items():
        for f in prepara.rigiocabili(arma, italiane_file=prepara.DATI / italiane)[0]:
            tutte[f.get("n", "INT")][CHIAVE[arma]].append(f)
    for f in json.loads((prepara.DATI / "finali_nazionali.json").read_text(encoding="utf-8")):
        tutte[f["n"]][CHIAVE[f["arma"]]].append({k: v for k, v in f.items() if k not in ("arma", "fonte")})
    for p in tutte.values():
        for elenco in p.values():
            elenco.sort(key=lambda f: (f["date"], f["id"]), reverse=True)
    return tutte


def prepara_tutto(log=print):
    """Rifà pacchetti e catalogo; ritorna i codici dei pacchetti cambiati."""
    indice = PACCHETTI / "index.json"
    prima = {}
    if indice.exists():
        prima = {p["id"]: p for p in json.loads(indice.read_text(encoding="utf-8"))["packages"]}
    voci, cambiati, tutte = [], [], finali()
    for codice in sorted(tutte):
        p = tutte[codice]
        testo = json.dumps({"format": 1, "id": codice, **p}, ensure_ascii=False, separators=(",", ":"))
        dati = testo.encode("utf-8")
        versione = hashlib.sha256(dati).hexdigest()
        vecchia = prima.get(codice, {})
        nuova = vecchia.get("version") != versione
        if nuova:
            cambiati.append(codice)
        scrivi(PACCHETTI / f"{codice}.json", testo)
        voci.append({"id": codice, "version": versione,
                     "updated": date.today().isoformat() if nuova else vecchia["updated"],
                     "bytes": len(dati), "pistol": len(p["pistol"]), "rifle": len(p["rifle"])})
        log(f"{codice}: {len(p['pistol'])} di pistola, {len(p['rifle'])} di carabina, {len(dati) // 1024} KB"
            + (" - CAMBIATO" if nuova else ""))
    catalogo = json.dumps({"format": 1, "packages": voci}, ensure_ascii=False, indent=1) + "\n"
    scrivi(indice, catalogo)
    if prepara.FINALS.exists():  # nel progetto dell'app: quello che ha già dentro
        scrivi(prepara.FINALS / "catalogo.json", catalogo)
        for arma, chiave in CHIAVE.items():
            dentro = sorted(tutte["INT"][chiave] + tutte["ITA"][chiave], key=lambda f: f["date"], reverse=True)
            file = prepara.FINALS / prepara.ARMI[arma][0]
            if not file.exists() or json.loads(file.read_text(encoding="utf-8"))["finals"] != dentro:
                scrivi(file, json.dumps({"source": prepara.FONTE, "generated": date.today().isoformat(),
                                         "finals": dentro}, ensure_ascii=False, separators=(",", ":")))
    return cambiati


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    prepara_tutto()
