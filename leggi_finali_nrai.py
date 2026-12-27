#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
leggi_finali_nrai.py
====================
Legge le finali («RESULT OF FINALISTS») dei PDF della federazione indiana (thenrai.in): un numero per riga, con il
progressivo prima dei colpi che lo compongono. Ogni colpo è verificato con i progressivi stampati.
"""

import re

EVENTO = re.compile(r"10\s*M\s+(?:AIR\s+)?(PISTOL|RIFLE)\s+(MEN|WOMEN)\s*\(ISSF\)\s*NATIONAL\s+CHAMPIONSHIP", re.I)
PERIODO = re.compile(r"(\d\d)[-/](\d\d)[-/](\d{4})\s*(?:-|To:?)\s*(\d\d)[-/](\d\d)[-/](\d{4})", re.I)
NUMERO = re.compile(r"^\d{1,3}(?:\.\d+)?$")


def _righe(testo, primo=1):
    """Gli atleti della pagina: numero d'ordine, numero di gara, nome su più righe (con o senza tessera), Stato, numeri."""
    righe = [" ".join(r.split()) for r in testo.split("\n") if r.strip()]
    inizi, n = [], primo
    for i in range(len(righe) - 2):
        if righe[i] == str(n) and re.match(r"^\d{1,5}$", righe[i + 1]) and re.match(r"^[A-Za-z]", righe[i + 2]) \
                and (i == 0 or not NUMERO.match(righe[i - 1])):
            inizi.append(i)
            n += 1
    atleti = []
    for k, i in enumerate(inizi):
        fine = inizi[k + 1] if k + 1 < len(inizi) else len(righe)
        q, parole, numeri = i + 2, [], []
        while q < fine and not NUMERO.match(righe[q]):
            parole.append(righe[q])
            q += 1
        assente = any(p.upper() == "DNS" for p in parole)
        parole = [p for p in parole if p.upper() != "DNS"]
        stato = parole.pop() if len(parole) > 1 else ""
        while q < fine and NUMERO.match(righe[q]):
            numeri.append(round(float(righe[q]) * 10))
            q += 1
        atleti.append({"nome": re.sub(r"\(?SH[MFW]?\w*\d{6,}\)?", "", " ".join(parole)).strip(), "stato": stato,
                       "numeri": numeri, "assente": assente})
    return atleti


def _colpi(n):
    """I colpi da: progressivo, 5 colpi, progressivo, 5 colpi, poi progressivo e 2 colpi, e il totale. None se non torna."""
    if len(n) < 13:
        return None
    colpi = n[1:6]
    torna = sum(colpi) == n[0]
    colpi = colpi + n[7:12]
    torna = torna and sum(colpi) == n[6]
    totale, i = n[6], 12
    while i + 2 < len(n) and 0 < n[i + 1] <= 109 and 0 < n[i + 2] <= 109 and n[i] == totale + n[i + 1] + n[i + 2]:
        colpi += n[i + 1:i + 3]
        totale = n[i]
        i += 3
    if i + 2 < len(n) and 0 < n[i + 1] <= 109 and n[i + 2] == 0 and n[i] == totale + n[i + 1]:
        colpi += [n[i + 1], 0]  # ultimo colpo fuori, o non tirato
        totale = n[i]
        i += 3
    resto = n[i:]
    if len(resto) > 1 and resto[-2] != totale:  # a volte ci sono anche i colpi tirati dopo l'eliminazione
        k = next((k for k in range(12, len(colpi), 2) if sum(colpi[:k]) == resto[-2]), None)
        if k:
            colpi, totale, resto = colpi[:k], resto[-2], [resto[-2]]
    return colpi if torna and totale == sum(colpi) and totale in resto and all(x == totale or x <= 109 for x in resto) else None


def finali(documento):
    """[(numero di pagina, arma, sesso, giorno, atleti)] delle finali del PDF aperto con PyMuPDF. Il giorno della finale
    non c'è: solo il periodo dei campionati, quindi anno (e mese, se è uno solo) con gli altri numeri a zero."""
    trovate = []
    for i, pagina in enumerate(documento):
        testo = pagina.get_text()
        evento = EVENTO.search(" ".join(testo.split()))
        if "FINALIST" not in testo.upper() or not evento:
            continue
        righe = _righe(testo)
        if righe and len(righe) < 8 and i + 1 < len(documento):
            dopo = documento[i + 1].get_text()
            if not EVENTO.search(" ".join(dopo.split())) or "FINALIST" in dopo.upper():
                righe += _righe(dopo, len(righe) + 1)
        atleti = []
        for posto, r in enumerate(righe[:8], 1):
            colpi = [] if posto == 8 and not any(r["numeri"]) else _colpi(r["numeri"])
            if colpi is None:
                break
            parziali = [sum(colpi[:5]), sum(colpi[:10])] + [sum(colpi[:k]) for k in range(12, len(colpi) + 1, 2)]
            atleti.append({"rank": posto, "surname": r["nome"], "first": "", "club": r["stato"], "shots": colpi,
                           "head": parziali if colpi else []})
        p = PERIODO.search(testo)
        giorno = "" if p is None else f"{p.group(3)}-{p.group(2) if p.group(2, 3) == p.group(5, 6) else '00'}-00"
        trovate.append((i + 1, "pistola" if evento.group(1).upper() == "PISTOL" else "carabina",
                        "W" if evento.group(2).upper() == "WOMEN" else "M", giorno, atleti))
    return trovate
