#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
aggiorna.py
===========
Il giro settimanale: cerca le finali nuove, internazionali (archivio ISSF e sito SIUS) e nazionali (sito SIUS,
Campionati Italiani dalle notizie UITS e siti delle federazioni), e rifà i pacchetti dell'app. Lo lancia GitHub ogni lunedì (.github/workflows/aggiorna.yml); a mano:
    python aggiorna.py
Un sito che non risponde non ferma gli altri: si riprova la settimana dopo. In quel caso esce con codice 1,
dopo aver salvato quello che ha trovato.
"""

import json
import sys
from datetime import date

import controlla_nuove_finali as controllo
import federazioni
import italiane
import nazionali
import pacchetti


def main():
    sys.stdout.reconfigure(errors="replace")
    errori = []
    controllo.BUDGET = 600  # senza lo stato dei controlli di prima ci sono da guardare due anni di gare
    aggiunte, guardate, rimaste, _, problemi = controllo.check(print, everything=True)
    errori += problemi
    nuove = [controllo.label(f) for f in aggiunte]
    try:
        nuove += [f["id"] for f in nazionali.cerca()]
    except Exception as e:  # sito cambiato o irraggiungibile
        errori.append(f"nazionali: {e}")
    aggiunte, problemi = italiane.cerca()
    nuove += aggiunte
    errori += problemi
    aggiunte, problemi = federazioni.cerca()
    nuove += [f["id"] for f in aggiunte]
    errori += problemi
    cambiati = pacchetti.prepara_tutto()
    # una riga nuova ogni settimana: GitHub spegne i lavori programmati dei progetti fermi da 60 giorni
    (pacchetti.QUI / "dati" / "ultimo_aggiornamento.json").write_text(json.dumps(
        {"giorno": date.today().isoformat(), "guardate": guardate, "rimaste": rimaste, "nuove": nuove,
         "pacchetti": cambiati, "errori": errori}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Finali nuove: {nuove or 'nessuna'}. Pacchetti cambiati: {cambiati or 'nessuno'}. Errori: {errori or 'nessuno'}")
    return 1 if errori else 0


if __name__ == "__main__":
    sys.exit(main())
