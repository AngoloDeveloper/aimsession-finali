#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
leggi_finali_pdf_sius.py
========================
Legge le classifiche ufficiali SIUS delle finali di pistola (o carabina) 10 m ("RISULTATI FINALI -
PISTOLA A 10m UOMINI/DONNE") dai PDF dei Campionati Italiani: libri risultati UITS
oppure il singolo PDF della finale scaricato da results.sius.com.

Per ogni finalista: posto, cognome, nome, sezione e i colpi nell'ordine di tiro (serie 1,
serie 2, poi i colpi singoli a coppie). Ogni finale viene controllata con i parziali
stampati (totali delle serie, progressivi dopo ogni coppia, totale).

Uso:  python leggi_finali_pdf_sius.py --anno 2024 --sede Bologna libro.pdf [altri.pdf ...]
      --uscita finali_italiane.json   (aggiunge o sostituisce le finali di quell'anno)
      --arma carabina             (finali di carabina 10 m, in finali_italiane_c10.json)
Richiede PyMuPDF (import pymupdf).
"""

import argparse
import json
import re
import sys
from pathlib import Path

import pymupdf

DEC = re.compile(r"^\d{1,3}[.,]\d$")
INT = re.compile(r"^\d{1,4}$")
# Titolo della finale per ciascuna arma ("PISTOLA A 10m UOMINI", "CARABINA m10 DONNE").
TITLES = {arma: re.compile(parola + r" (?:A )?(?:10\s*m|m\s*10)\s+(UOMINI|DONNE)\s*$", re.M)
          for arma, parola in (("pistola", "PISTOLA"), ("carabina", "CARABINA"))}
USCITE = {"pistola": "finali_italiane.json", "carabina": "finali_italiane_c10.json"}


def tenths(t):
    return round(float(t.replace(",", ".")) * 10)


def cluster(values, tol=6.0):
    """Centri dei gruppi di valori vicini (colonne della tabella)."""
    centers = []
    for v in sorted(values):
        if centers and v - centers[-1][-1] <= tol:
            centers[-1].append(v)
        else:
            centers.append([v])
    return [sum(c) / len(c) for c in centers]


def parse_final_page(page):
    words = [w[:5] for w in page.get_text("words")]
    # Riga dell'intestazione della tabella ("Cl" ... "Totale"): i finalisti stanno sotto.
    head = [w for w in words if w[4] in ("Cl", "Rk")]
    top = min((w[1] for w in head), default=0)
    ints = [w for w in words if INT.match(w[4]) and w[1] > top + 5]
    if not ints:
        return []
    left = min(w[0] for w in ints)
    ranks = sorted([w for w in ints if abs(w[0] - left) < 4 and int(w[4]) <= 8], key=lambda w: w[1])
    # Fine della tabella: la legenda.
    legend = min((w[1] for w in words if w[4] in ("Legenda", "Legend")), default=1e9)
    athletes = []
    for i, r in enumerate(ranks):
        y0 = r[1] - 1.5
        y1 = ranks[i + 1][1] - 1.5 if i + 1 < len(ranks) else legend
        block = [w for w in words if y0 <= w[1] < y1]
        decs = [w for w in block if DEC.match(w[4])]
        first_dec_x = min((w[0] for w in decs), default=1e9)
        head_line = sorted([w for w in decs if abs(w[1] - r[1]) < 2], key=lambda w: w[0])
        shots = [w for w in decs if w[1] > r[1] + 2]
        # Nome e sezione stanno nelle prime righe del finalista (sotto possono esserci note).
        texts = [w for w in block if re.search(r"[^\W\d_]", w[4]) and w[0] < first_dec_x and w[0] > r[0] + 10
                 and w[1] < r[1] + 30]
        athletes.append({"rank": int(r[4]), "y": r[1], "head": head_line, "shots": shots, "texts": texts})
    if not athletes:
        return []
    # Colonne dei colpi su tutta la pagina: 2 della prima fase (5 colpi) + 7 di coppie.
    centers = cluster([(w[0] + w[2]) / 2 for a in athletes for w in a["shots"]])
    # Confine fra nome e sezione: l'intestazione "Sez" (o Club / Società / NOC) della tabella.
    sez = [w for w in words if w[4] in ("Sez", "Sez.", "Sezione", "Club", "Società", "NOC", "Nat") and w[1] <= top + 2]
    club_x = (min(w[0] for w in sez) - 8) if sez else 190
    out = []
    for a in athletes:
        cols = [[] for _ in centers]
        for w in a["shots"]:
            cx = (w[0] + w[2]) / 2
            j = min(range(len(centers)), key=lambda k: abs(centers[k] - cx))
            cols[j].append(w)
        for c in cols:
            c.sort(key=lambda w: w[1])
        shots = [tenths(w[4]) for c in cols[:2] for w in c]
        pairs = [[tenths(w[4]) for w in c] for c in cols[2:] if c]
        for p in pairs:
            shots.extend(p)
        # Nome: righe nella colonna del nome; sezione: il resto (righe spezzate unite).
        name_lines, club_lines = {}, {}
        for w in sorted(a["texts"], key=lambda w: (w[1], w[0])):
            target = name_lines if w[0] < club_x else club_lines
            target.setdefault(round(w[1]), []).append(w[4])
        lines = [" ".join(v) for _, v in sorted(name_lines.items())]
        surname = lines[0] if lines else ""
        first = " ".join(lines[1:]) if len(lines) > 1 else ""
        club = "".join(" ".join(v) if i == 0 else "".join(v) for i, (_, v) in enumerate(sorted(club_lines.items())))
        head_vals = [tenths(w[4]) for w in a["head"]]
        out.append({
            "rank": a["rank"],
            "surname": surname,
            "first": first,
            "club": club.strip(),
            "shots": shots,
            "head": head_vals,
            "pairs": len(pairs),
        })
    return out


def check(a):
    """Controllo con i parziali stampati: serie 1, serie 2, progressivi a coppie, totale."""
    s, h = a["shots"], a["head"]
    if len(s) < 10 or len(h) < 2:
        return len(s) == 0 and False
    if sum(s[:5]) != h[0] or sum(s[:10]) != h[1]:
        return False
    total = sum(s)
    if h[-1] != total:
        return False
    cum = sum(s[:10])
    progress = []
    for i in range(10, len(s), 2):
        cum += sum(s[i:i + 2])
        progress.append(cum)
    # Nell'intestazione: S1, S2, i progressivi (escluso l'ultimo, che è il totale), il totale.
    middle = h[2:-1]
    return middle == progress[:-1] or middle == progress


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf", nargs="+")
    ap.add_argument("--anno", type=int, required=True)
    ap.add_argument("--sede", required=True)
    ap.add_argument("--data-uomini", default="")
    ap.add_argument("--data-donne", default="")
    ap.add_argument("--arma", choices=sorted(TITLES), default="pistola")
    ap.add_argument("--uscita", help="predefinito: finali_italiane.json o finali_italiane_c10.json")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass

    found = []
    for path in args.pdf:
        doc = pymupdf.open(path)
        for pno in range(doc.page_count):
            page = doc[pno]
            text = page.get_text()
            if not re.search(r"RISULTATI FINALI|FINAL RESULTS", text) or args.arma.upper() not in text:
                continue
            m = TITLES[args.arma].search(text)
            if not m:
                continue  # juniores, master, ragazzi...
            gender = "M" if m.group(1) == "UOMINI" else "W"
            when = re.search(r"(\d{1,2}) (GEN|FEB|MAR|APR|MAG|GIU|LUG|AGO|SET|OTT|NOV|DIC|[A-Z]{3}) (\d{4})", text)
            athletes = parse_final_page(page)
            ok = [check(a) for a in athletes]
            counts = [len(a["shots"]) for a in sorted(athletes, key=lambda a: a["rank"])]
            print(f"{Path(path).name} p.{pno + 1}: {m.group(0).strip()} - {len(athletes)} finalisti, colpi {counts}, "
                  f"controllo {'OK' if all(ok) else 'NON TORNA: ' + str([a['surname'] for a, k in zip(athletes, ok) if not k])}")
            found.append({
                "year": args.anno,
                "place": args.sede,
                "gender": gender,
                "when": when.group(0) if when else "",
                "source": f"{Path(path).name} p.{pno + 1}",
                "checked": all(ok),
                "athletes": sorted(athletes, key=lambda a: a["rank"]),
            })
    out = Path(args.uscita) if args.uscita else Path(__file__).resolve().parent / "dati" / USCITE[args.arma]
    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else []
    data = [f for f in data if f["year"] != args.anno] + found
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(found)} finali dell'anno {args.anno} -> {out}")


if __name__ == "__main__":
    main()
