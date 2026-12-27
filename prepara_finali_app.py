#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
prepara_finali_app.py
=====================
Dal file scaricato con scarica_finali_issf.py prepara le finali per la "finale storica"
dell'app (disag_p10_app/assets/finals/finali_p10_issf.json).

Tiene solo le finali che si possono rigiocare colpo per colpo con la finale dell'app:
  - formato ISSF a 24 colpi (dal 2017): 2 serie da 5 colpi, poi 14 colpi singoli,
    eliminazioni dal 12° colpo, ogni 2 colpi;
  - finale in un solo turno (nel 2022 c'erano fase di classifica + scontri a punti: esclusa);
  - 8 finalisti, con i colpi dal 1° al 7° classificato completi (24, 24, 22, 20, 18, 16, 14)
    e somme verificate con i parziali ufficiali.
L'8° classificato viene tolto: al suo posto gareggia il tiratore dell'app.

Uso:  python prepara_finali_app.py finali_p10_issf.json [--italiane finali_italiane.json]

Con --arma carabina prepara finali_c10_issf.json (di solito con --italiane finali_italiane_c10.json).
Con --italiane aggiunge le finali dei Campionati Italiani lette dai PDF SIUS con
leggi_finali_pdf_sius.py (stesso formato a 24 colpi), separate da quelle internazionali.
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

DATI = Path(__file__).resolve().parent / "dati"
FINALS = DATI.parent.parent / "disag_p10_app" / "assets" / "finals"
# Per arma: file dell'app e coda degli id (la stessa gara ha una finale di pistola e una di carabina).
ARMI = {"pistola": ("finali_p10_issf.json", ""), "carabina": ("finali_c10_issf.json", "-C10")}
EXPECTED = [24, 24, 22, 20, 18, 16, 14]
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
MESI = {m: i for i, m in enumerate("GEN FEB MAR APR MAG GIU LUG AGO SET OTT NOV DIC".split(), 1)}
MESI.update({m.upper(): i for m, i in MONTHS.items()})

# Sezioni UITS e gruppi sportivi come compaiono nelle classifiche SIUS (spesso a capo).
SEZIONI = {
    "CS CC": "CS Carabinieri", "CARABINIERI": "CS Carabinieri", "CSCARABINIERI": "CS Carabinieri",
    "CSESERCITO": "CS Esercito", "CS ESERCITO": "CS Esercito", "ESERCITO": "CS Esercito",
    "FF.GG.": "Fiamme Gialle", "FFGG": "Fiamme Gialle", "FF.OO.": "Fiamme Oro", "FFOO": "Fiamme Oro",
    "GR.SP.FIAMMEORO": "Fiamme Oro", "AERONAUTICA": "Aeronautica", "MARINA": "Marina Militare",
    "NOVILIGURE": "Novi Ligure", "LASPEZIA": "La Spezia", "REGGIOCALABRIA": "Reggio Calabria",
    "GARDONEVT": "Gardone V.T.", "CAPRINOVER": "Caprino Veronese", "CAPRINOVERONESE": "Caprino Veronese",
    "REGGIOEMILIA": "Reggio Emilia", "PONTESANPIETRO": "Ponte San Pietro", "SANREMO": "Sanremo",
    "MARINAMIL": "Marina Militare", "G.S.MARINA": "Marina Militare", "GSMAR.MIL": "Marina Militare",
    "GSM.MILITARE": "Marina Militare", "APPIANOSM": "Appiano San Michele", "SANMARINO": "San Marino",
    "VITTORIOVTO": "Vittorio Veneto", "BUSTOARSIZ": "Busto Arsizio",
    "LAMEZIATERME": "Lamezia Terme", "CASTELFRANCOVENETO": "Castelfranco Veneto",
}


FONTE = "Risultati ufficiali ISSF (www.issf-sports.org) e UITS (www.uits.it, results.sius.com), classifiche SIUS"


def sezione(raw):
    key = re.sub(r"\s+", " ", raw or "").strip()
    if not key:
        return None
    if key.upper() in SEZIONI:
        return SEZIONI[key.upper()]
    if key.replace(" ", "").upper() in SEZIONI:
        return SEZIONI[key.replace(" ", "").upper()]
    m = re.match(r"(.+?)\((.+)\)$", key)  # "BENEVENTO(TREVISO)": sezione (gruppo)
    if m:
        return f"{sezione(m.group(1))} ({sezione(m.group(2))})"
    return key.title()


def nome(surname, first):
    """ "MALDINI", "FEDERICO NILO" -> "MALDINI Federico Nilo" (come nelle classifiche ISSF)."""
    first = " ".join(w.capitalize() for w in (first or "").split())
    return f"{surname.strip()} {first}".strip()


def data_it(when, year):
    m = re.match(r"(\d{1,2}) ([A-Z]{3}) (\d{4})", (when or "").upper())
    if not m or m.group(2) not in MESI:
        return f"{year}-01-01"
    return f"{int(m.group(3)):04d}-{MESI[m.group(2)]:02d}-{int(m.group(1)):02d}"


def italiane(path, skipped, coda=""):
    out = []
    for f in json.loads(Path(path).read_text(encoding="utf-8")):
        athletes = f["athletes"]
        counts = [len(a["shots"]) for a in athletes[:7]]
        label = f"{f['year']} Campionati Italiani {f['place']} {f['gender']}"
        if not f["checked"]:
            skipped.append(f"{label}: somme che non tornano"); continue
        if len(athletes) != 8 or counts != EXPECTED:
            skipped.append(f"{label}: {len(athletes)} finalisti, colpi {counts}"); continue
        def a(x):
            return {"r": x["rank"], "n": nome(x["surname"], x["first"]), "c": "ITA",
                    "cl": sezione(x["club"]), "s": x["shots"]}
        out.append({
            "id": f"ITA{f['year']}-{f['gender']}{coda}",
            "competition": f"{f['place']} {f['year']}",
            "type": "Campionati Italiani",
            "date": data_it(f["when"], f["year"]),
            "gender": f["gender"],
            "n": "ITA",
            "athletes": [a(x) for x in athletes[:7]],
            "replaced": a(athletes[7]),
        })
    return out


def iso_date(when, year):
    m = re.match(r"(\d{1,2}) (\w{3}) (\d{4})", when or "")
    if not m:
        return f"{year}-01-01"
    return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"


def rigiocabili(arma, raw=None, italiane_file=None):
    """Le finali di [arma] che l'app può rigiocare, internazionali e italiane, e il motivo di quelle escluse."""
    nome_file, coda = ARMI[arma]
    raw = json.loads((Path(raw) if raw else DATI / nome_file).read_text(encoding="utf-8"))
    finals, skipped = [], []
    for f in raw:
        why = None
        athletes = sorted(f["athletes"], key=lambda a: a["rank"])
        if not f["code"].endswith(";0"):
            why = "finale in più turni (formato 2022)"
        elif f["shotsWinner"] != 24:
            why = f"formato a {f['shotsWinner']} colpi"
        elif len(athletes) != 8:
            why = f"{len(athletes)} finalisti"
        elif [len(a["shots"]) for a in athletes[:7]] != EXPECTED:
            why = "colpi incompleti " + str([len(a["shots"]) for a in athletes[:7]])
        elif f["unchecked"]:
            why = "somme che non tornano"
        if why:
            skipped.append(f"{f['year']} {f['type']} {f['competition']} {f['gender']}: {why}")
            continue
        last = athletes[7]
        finals.append({
            "id": f"{f['compId']}-{f['gender']}{coda}",
            "competition": f["competition"],
            "type": f["type"],
            "date": iso_date(f["when"], f["year"]),
            "gender": f["gender"],
            "athletes": [{"r": a["rank"], "n": a["name"], "c": a["noc"], "s": a["shots"]} for a in athletes[:7]],
            "replaced": {"r": last["rank"], "n": last["name"], "c": last["noc"], "s": last["shots"]},
        })
    if italiane_file:
        finals.extend(italiane(italiane_file, skipped, coda))
    finals.sort(key=lambda x: x["date"], reverse=True)
    return finals, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("issf", nargs="?", help="predefinito: finali_p10_issf.json o finali_c10_issf.json")
    ap.add_argument("--arma", choices=sorted(ARMI), default="pistola")
    ap.add_argument("--italiane", help="finali dei Campionati Italiani (leggi_finali_pdf_sius.py)")
    args = ap.parse_args()
    out = FINALS / ARMI[args.arma][0]
    finals, skipped = rigiocabili(args.arma, args.issf, args.italiane)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "source": FONTE,
        "generated": datetime.now().strftime("%Y-%m-%d"),
        "finals": finals,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Finali per l'app: {len(finals)} -> {out}")
    by = {}
    for x in finals:
        k = (x.get("n", "issf"), x["date"][:4], x["gender"])
        by[k] = by.get(k, 0) + 1
    for k in sorted(by):
        print(f"  {'italiane' if k[0] == 'ITA' else 'internaz.'} {k[1]} {'uomini' if k[2] == 'M' else 'donne '}: {by[k]}")
    print(f"Escluse: {len(skipped)}")
    for s in skipped:
        print("  " + s)


if __name__ == "__main__":
    main()
