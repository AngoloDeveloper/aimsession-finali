#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
federazioni.py
==============
Finali dei campionati nazionali che non sono su results.sius.com ma sul sito della federazione, in PDF: guarda le
pagine dei risultati, scarica i documenti nuovi del campionato nazionale e aggiunge a dati/finali_nazionali.json le
finali di 10 m che si possono rigiocare (vedi nazionali.py).

Lo chiama aggiorna.py una volta alla settimana. A mano:
    python federazioni.py            # l'anno in corso e quello prima
    python federazioni.py --anni 3   # anche più indietro, finché le pagine li elencano

Una richiesta alla volta, con un nome che dice che è un programma. I siti che non vogliono programmi non si mettono
qui: le loro finali, semmai, si aggiungono a mano.
"""

import argparse
import html
import json
import re
import sys
import urllib.parse
from datetime import date

import nazionali
import scarica_finali_issf as issf

STATO = nazionali.DATI / "federazioni_stato.json"

# Paese, nome del campionato, pagine da guardare ({anno} se una per anno), il documento giusto (nome del file e testo
# del collegamento) e dove sta scritto l'anno: nel "nome" del file, nell'"indirizzo" o nel "testo" del collegamento.
FONTI = [
    ("SUI", "Schweizermeisterschaften",
     ["https://www.swissshooting.ch/de/resultate/?competitionKey=b50e8461-ba09-4528-992c-94f0ba348907&year={anno}"],
     r"rangliste|resultatbuch", "nome"),
    ("AUT", "Österreichische Staatsmeisterschaften",
     ["https://www.zielsport.at/sport/ergebnisse/luftpistole", "https://www.zielsport.at/sport/ergebnisse/luftgewehr"],
     r"^(?!.*(medai|mix|jugend)).*(oestm|[-_]stm)[^/]*\.pdf", "nome"),
    ("POR", "Campeonato Nacional", ["https://fptiro.pt/resultados-issf/"],
     r"campeonato_nacional_[pc]10_(homens|senhoras|\d{4})", "nome"),
    ("SRB", "Prvenstvo Srbije", ["https://serbianshooting.rs/rezultati.htm"], r"^PS (A SRI|SRI A) 10m", "indirizzo"),
    ("EST", "Eesti meistrivõistlused", ["https://laskurliit.ee/tulemused-{anno}/"],
     r"^(?!.*(juun|seen|noor)).*(eesti (mv|meistriv)\S* õhk|EMV-ohk)", "indirizzo"),
    ("CRO", "Prvenstvo Hrvatske", ["https://hss-csf.hr/Public/UcitajRezultate.aspx?uvjet="],
     r"^(?!.*(junior|kadet|veteran)).* (PH|prvenstvo hrvatske)\b.*(10 ?m|zra[cč]).*senior", "testo"),
]
# La federazione indiana ha una pagina per gara e i suoi PDF hanno un'altra impaginazione (leggi_finali_nrai.py).
NRAI = "https://www.thenrai.in/"
MESI = {m: i for i, nomi in enumerate(
    ("jan jän", "feb", "mar mär", "apr", "may mai", "jun", "jul", "aug", "sep", "oct okt", "nov", "dec dez"), 1)
    for m in nomi.split()}
GIORNO = re.compile(r"(\d{1,2})(?:\.(\d{2})\.| ([A-Za-zä]{3})[a-zä]* )(\d{4}),? *(?:START ?TIME|STARTZEIT)", re.I)
NO = re.compile(r"junior|jung|jugend|senior(?!i\b|ke\b|sk)|mla[đd]|master|veteran|schüler|mix|mist[ao]|team|mannschaft|equipa|adaptado|tacca|"
                r"para|\bSH ?\d|versehrt|aufgelegt|auflage|qualifi", re.I)


def pagina_finale(testo):
    """(arma, sesso, giorno, luogo) se il [testo] è quello di una finale individuale assoluta a 10 m."""
    righe = [r.strip() for r in testo.split("\n") if r.strip()]
    dove = next(((i, m) for i, r in enumerate(righe[:15]) for m in [GIORNO.search(r)] if m), None)
    if dove is None:
        return None
    i, m = dove
    testa = "\n".join(righe[:i])
    if NO.search(testa) or not re.search(r"final", testa, re.I):
        return None
    arma = ("pistola" if re.search(r"pistol|pištolj", testa, re.I) else
            "carabina" if re.search(r"gewehr|rifle|carabina|puška", testa, re.I) else None)
    donne = re.search(r"frauen|women|damen|senhoras|mulheres|seniorke", testa, re.I)
    uomini = re.search(r"männer|\bmen\b|herren|homens|seniori\b", testa, re.I)
    mese = int(m.group(2)) if m.group(2) else MESI.get(m.group(3).lower())
    if arma is None or bool(donne) == bool(uomini) or mese is None or re.search(r"\b(25|50|300) ?m\b", testa, re.I):
        return None
    luogo = {"CDN Jamor": "Lisboa"}.get(righe[i - 1], righe[i - 1])
    if re.search(r"final|10 ?m", luogo, re.I):
        luogo = ""  # il PDF non dice dove
    return arma, "W" if donne else "M", date(int(m.group(4)), mese, int(m.group(1))).isoformat(), luogo


def leggi_libro(noc, titolo, contenuto, url, log=print, luogo=""):
    """Le finali rigiocabili di un PDF: un libro dei risultati intero o una sola finale. [luogo]: se il PDF non lo dice."""
    import pymupdf
    import leggi_finali_pdf_sius as lettore
    trovate = []
    for pagina in pymupdf.open(stream=contenuto, filetype="pdf"):
        tipo = pagina_finale(pagina.get_text(sort=True))
        if tipo is None:
            continue
        arma, sesso, giorno, dove = tipo
        f = nazionali.finale(noc, titolo, dove or luogo, giorno, arma, sesso, lettore.parse_final_page(pagina), giorno[:4], url)
        log(f"   pagina {pagina.number + 1}, {arma} {sesso} {giorno}: {'finale letta' if f else 'non rigiocabile'}")
        if f:
            trovate.append(f)
    return trovate


def documenti(pagina, base, regola, anni, dove="nome"):
    """{indirizzo: testo} dei PDF che rispondono alla [regola] e portano uno degli [anni] ([dove]: vedi FONTI)."""
    trovati = {}
    # l'elenco croato è un JSON con le stesse due cose di un collegamento: testo e indirizzo
    pagina = re.sub(r'"text":\s*"([^"]*)",\s*"adresa":\s*"([^"]*)"', r'<a href="\2">\1</a>', pagina)
    for href, testo in re.findall(r'<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', pagina, re.S | re.I):
        url = urllib.parse.urljoin(base, html.unescape(href).strip())
        nome, testo = urllib.parse.unquote(url.rsplit("/", 1)[-1]), issf.text(testo)
        url = urllib.parse.quote(url, safe=":/?&=%")
        qui = {"nome": nome, "indirizzo": url, "testo": testo}[dove]
        anno = any(re.search(rf"(?<!\d)({a}|{a % 100}(?=-l))(?!\d)", qui) for a in anni)
        if anno and re.search(regola, f"{nome} {testo}", re.I):
            trovati.setdefault(url, testo)
    return trovati


def india(stato, log=print):
    """Le finali dei campionati indiani: dalla pagina dei risultati alle gare di pistola e carabina, ai loro PDF."""
    import pymupdf
    import leggi_finali_nrai as nrai
    collegamento = re.compile(r"""<a[^>]+href=["']([^"']+)["'][^>]*>(.*?)</a>""", re.S | re.I)
    lette = []
    for href, gara in collegamento.findall(issf.get(NRAI + "results.aspx", strict=True)):
        gara = issf.text(gara)
        if not re.search(r"^\d+(ST|ND|RD|TH) NATIONAL SHOOTING CHAMPIONSHIP COMP.*(RIFLE|PISTOL)", gara, re.I):
            continue
        for pdf, testo in collegamento.findall(issf.get(urllib.parse.urljoin(NRAI, html.unescape(href)), strict=True)):
            url, testo = urllib.parse.urljoin(NRAI, html.unescape(pdf)), issf.text(testo)
            if not url.lower().endswith(".pdf") or url in stato or not re.search(r"\bair\b", testo, re.I) \
                    or re.search(r"^(?!.*individual).*team|mix|para|SH ?\d|junior|youth|leading|master|IPC", testo, re.I):
                continue
            log(f"IND {url} ({testo})")
            stato[url] = []
            for pagina, arma, sesso, giorno, atleti in nrai.finali(
                    pymupdf.open(stream=issf.get(url, strict=True, binary=True), filetype="pdf")):
                luogo = next((c.title() for c in ("BHOPAL", "NEW DELHI", "PUNE", "THIRUVANANTHAPURAM", "DEHRADUN")
                              if re.search(c, gara, re.I)), "India")
                f = nazionali.finale("IND", "National Championships", luogo, giorno, arma, sesso, atleti, giorno[:4], url) \
                    if giorno else None
                log(f"   pagina {pagina}, {arma} {sesso} {giorno}: {'finale letta' if f else 'non rigiocabile'}")
                if f:
                    lette.append(f)
                    stato[url].append(f["id"])
    return nazionali.aggiungi(lette)


def cerca(log=print, anni=2):
    """Guarda le pagine delle federazioni; ritorna (finali aggiunte, errori). Una che non risponde non ferma le altre."""
    questi = [date.today().year - i for i in range(anni)]
    stato = nazionali.leggi(STATO, {})
    aggiunte, errori = [], []

    def fonte(noc, titolo, pagine, regola, dove):
        for url in dict.fromkeys(p.format(anno=a) for p in pagine for a in questi):
            for pdf, testo in documenti(issf.get(url, strict=True), url, regola, questi, dove).items():
                if pdf in stato:
                    continue
                log(f"{noc} {pdf}")
                # «Prvenstvo Hrvatske…, Osijek, 10. - 11.02.2024.»: il luogo è prima del giorno
                luogo = re.search(r", ([^,\d]+), \d[\d. -]*20\d\d\.?$", testo)
                lette = leggi_libro(noc, titolo, issf.get(pdf, strict=True, binary=True), pdf, log,
                                    luogo.group(1) if luogo else "")
                aggiunte.extend(nazionali.aggiungi(lette))
                stato[pdf] = [f["id"] for f in lette]

    for noc, prova in [(f[0], lambda f=f: fonte(*f)) for f in FONTI] + [("IND", lambda: aggiunte.extend(india(stato, log)))]:
        try:
            prova()
        except Exception as e:  # sito cambiato o irraggiungibile, PDF rovinato
            errori.append(f"{noc}: {e}")
            log(f"ERRORE {noc}: {e}")
    STATO.write_text(json.dumps(stato, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return aggiunte, errori


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--anni", type=int, default=2)
    sys.stdout.reconfigure(errors="replace")
    print("Aggiunte:", [f["id"] for f in cerca(anni=ap.parse_args().anni)[0]])
