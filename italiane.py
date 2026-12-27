#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
italiane.py
===========
Finali dei Campionati Italiani assoluti di pistola e carabina 10 m, uomini e donne. I risultati sono su
results.sius.com, ma la gara non è nell'elenco pubblico: si apre solo col suo codice, che cambia ogni anno e che la
UITS mette nei link delle sue notizie. Si guardano le notizie dell'ultimo mese (il notiziario RSS di uits.it), si
prendono i codici, si tengono quelli dei Campionati Italiani e si aggiungono le finali che si possono rigiocare a
dati/finali_italiane.json (pistola) e dati/finali_italiane_c10.json (carabina).

Lo chiama aggiorna.py una volta alla settimana. A mano:
    python italiane.py                      # le notizie dell'ultimo mese
    python italiane.py --codice <codice>    # una gara di cui si conosce già il codice

Una finale che c'è già non si tocca. Se un anno la UITS non mette il link, si usa --codice o leggi_finali_pdf_sius.py.
"""

import argparse
import html
import json
import re
import sys
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

import controlla_nuove_finali as controllo
import leggi_finali_pdf_sius as lettore
import nazionali
import scarica_finali_issf as issf

NOTIZIE = "https://www.uits.it/homepage/news.feed?type=rss"
STATO = nazionali.DATI / "italiane_stato.json"
INDIETRO = timedelta(days=31)  # più di una settimana: se un lunedì il sito non risponde si recupera dopo
PAGINE = 12  # al massimo; una pagina ha una decina di notizie
CODICE = re.compile(r"results\.sius\.com/[^\"'<>\s]*?Championship=([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.I)
TITOLO = re.compile(r"^campionati italiani\b", re.I)
TITOLO_NO = re.compile(r"junior|giovan|ragazz|alliev|paralimp|\bpara\b|regional|squadre|invernal|universit", re.I)
SIGLA = re.compile(r"([PC])10([UD])[MW]?")  # P10U, C10D; non P10JU (juniores), P10MU (master), C10U_R1 (paralimpici)
EVENTO_NO = re.compile(r"junior|master|\bSH\d|\bR\d\b|\bP\d\b", re.I)


def codici(oggi):
    """I codici delle gare SIUS nei link delle notizie recenti, dalle più nuove."""
    trovati = []
    for n in range(PAGINE):
        testo = issf.get(NOTIZIE + (f"&start={n * 10}" if n else ""), strict=True)
        giorni = [parsedate_to_datetime(g).date() for g in re.findall(r"<pubDate>(.*?)</pubDate>", testo)]
        if not giorni:
            if n:
                break
            raise RuntimeError("notiziario UITS non riconosciuto")
        # i link stanno nel testo della notizia, che nel notiziario può essere scritto con le entità HTML
        trovati += [c.lower() for c in CODICE.findall(html.unescape(testo))]
        if max(giorni) < oggi - INDIETRO:
            break
    return list(dict.fromkeys(trovati))


def sede(titolo):
    """ "CAMPIONATI ITALIANI 2026 10m FIERA DI ROMA" -> "Roma" """
    t = re.sub(r"^campionati italiani|\b20\d\d\b|\b10\s*m\b|\bfiera di\b", " ", titolo, flags=re.I)
    return " ".join(t.replace("*", " ").strip(" -,").split()).title()


def finale(gara, sigla, luogo):
    """La finale dell'evento, scritta come in finali_italiane.json; None se non c'è ancora o non è rigiocabile."""
    documento = nazionali.classifica_finale(gara, sigla)
    if documento is None:
        return None
    url, giorno = documento
    atleti = sorted(nazionali.leggi_pdf(issf.get(url, strict=True, binary=True)), key=lambda a: a["rank"])
    # i controlli sono gli stessi delle altre finali nazionali
    if giorno is None or nazionali.finale("ITA", "Campionati Italiani", luogo, giorno.isoformat(), "", "", atleti, "", url) is None:
        return None
    mese = controllo.ABBR[giorno.month].upper()
    return {"year": giorno.year, "place": luogo, "gender": "M" if SIGLA.fullmatch(sigla).group(2) == "U" else "W",
            "when": f"{giorno.day} {mese} {giorno.year}", "source": url, "checked": all(map(lettore.check, atleti[:7])),
            "athletes": atleti}


def guarda(gara, fatto, oggi, log):
    """Le finali nuove della gara: ({arma: [finali]}, stato della gara)."""
    pagina = issf.get(f"{controllo.SIUS}/Events.aspx?Championship={gara}", strict=True)
    m = re.search(r"<title>(.*?)</title>", pagina, re.S)
    titolo = issf.text(m.group(1)) if m else ""
    if not titolo:
        raise RuntimeError(f"la gara {gara} non si apre")
    if not TITOLO.search(titolo) or TITOLO_NO.search(titolo):
        return {}, {"gara": titolo, "chiusa": True}  # un'altra gara: non si guarda più
    log(f"ITA {titolo}")
    nuove, fatti = {}, set(fatto.get("eventi", []))
    for sigla, nome in nazionali.eventi(pagina).items():
        s = SIGLA.fullmatch(sigla)
        if s is None or sigla in fatti or EVENTO_NO.search(nome.rsplit(" - ", 1)[-1]):
            continue
        f = finale(gara, sigla, sede(titolo))
        log(f"   {sigla}: {'finale letta' if f else 'finale non ancora pubblicata, o non rigiocabile'}")
        if f:
            fatti.add(sigla)
            nuove.setdefault("pistola" if s.group(1) == "P" else "carabina", []).append(f)
    visto = fatto.get("trovata", oggi.isoformat())
    return nuove, {"gara": titolo, "trovata": visto, "eventi": sorted(fatti),
                   "chiusa": len(fatti) == 4 or oggi - date.fromisoformat(visto) > nazionali.CHIUSA}


def aggiungi(arma, nuove):
    """Aggiunge le finali degli anni che mancano; ritorna gli identificativi di quelle aggiunte."""
    file = nazionali.DATI / lettore.USCITE[arma]
    tutte = json.loads(file.read_text(encoding="utf-8"))
    aggiunte = []
    for f in nuove:
        if any((g["year"], g["gender"]) == (f["year"], f["gender"]) for g in tutte):
            continue
        tutte.append(f)
        aggiunte.append(f"ITA{f['year']}-{f['gender']}" + ("-C10" if arma == "carabina" else ""))
    if aggiunte:
        file.write_text(json.dumps(tutte, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return aggiunte


def cerca(altri=(), log=print):
    """Cerca le finali nuove; ritorna (identificativi aggiunti, errori)."""
    oggi = datetime.now().date()
    stato = nazionali.leggi(STATO, {})
    errori, aggiunte = [], []
    gare = [c.lower() for c in altri]
    if not gare:
        try:
            gare = codici(oggi)
        except Exception as e:  # senza notizie si guardano comunque le gare già trovate
            errori.append(f"notizie UITS: {e}")
        gare += [c for c in stato if c not in gare]
    for gara in gare:
        fatto = stato.get(gara, {})
        if fatto.get("chiusa") and not altri:
            continue
        try:
            nuove, stato[gara] = guarda(gara, {} if altri else fatto, oggi, log)
            for arma, finali in nuove.items():
                aggiunte += aggiungi(arma, finali)
        except Exception as e:
            errori.append(f"Campionati Italiani, {gara}: {e}")
    STATO.write_text(json.dumps(stato, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    for e in errori:
        log(f"ERRORE {e}")
    return aggiunte, errori


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--codice", action="append", default=[], help="codice SIUS della gara (si può ripetere)")
    a = ap.parse_args()
    sys.stdout.reconfigure(errors="replace")
    trovate, problemi = cerca(a.codice)
    print("Aggiunte:", trovate or "nessuna")
    sys.exit(1 if problemi else 0)
