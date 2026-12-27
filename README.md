# AimSession – finali storiche

Le finali di pistola e carabina 10 m che l'app AimSession fa rigiocare: gare internazionali e campionati
nazionali, colpo per colpo, dalle classifiche ufficiali pubblicate.

## I pacchetti

- `pacchetti/index.json` è il catalogo: per ogni pacchetto la versione (impronta SHA-256 del file), il giorno
  dell'ultimo cambiamento, la grandezza e quante finali ha.
- `pacchetti/INT.json` ha le finali internazionali, `pacchetti/ITA.json` i Campionati Italiani, gli altri i
  campionati nazionali di un Paese (codice CIO: `GER`, `FRA`...).

L'app legge il catalogo una volta alla settimana e scarica un pacchetto solo se la versione è diversa da quella che
ha. I Paesi si scaricano la prima volta solo quando il tiratore lo chiede.

## Come si aggiornano

`python aggiorna.py` (serve `pip install pymupdf`), ogni lunedì con GitHub Actions:

1. `controlla_nuove_finali.py`: finali internazionali, dall'archivio ISSF e da results.sius.com;
2. `nazionali.py`: campionati nazionali assoluti, da results.sius.com;
3. `italiane.py`: Campionati Italiani, da results.sius.com; la gara non è nell'elenco pubblico e il suo codice si prende
   dai link delle notizie UITS (`python italiane.py --codice <codice>` se un anno il link non c'è);
4. `federazioni.py`: campionati nazionali dai siti delle federazioni che li pubblicano in PDF (quello indiano si legge con
   `leggi_finali_nrai.py`);
5. `pacchetti.py`: rifà i pacchetti e il catalogo.

Entrano solo le finali che si possono rigiocare: 24 colpi, 8 finalisti, i colpi di tutti e le somme che tornano con
i parziali ufficiali.

## Aggiungere a mano la finale di un altro sito

Un sito che rifiuta i programmi non si scarica in automatico.

Si leggono gli atleti dal PDF con `leggi_finali_pdf_sius.parse_final_page`, si passano a `nazionali.finale()` (che la
rifiuta se non è rigiocabile), poi `nazionali.aggiungi([...])` e `python pacchetti.py`.

## Fonti

ISSF (issf-sports.org), SIUS (results.sius.com), UITS (uits.it) e le federazioni nazionali: l'indirizzo di ogni
finale nazionale è nel campo `fonte` di `dati/finali_nazionali.json`.
