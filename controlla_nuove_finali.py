#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
controlla_nuove_finali.py
=========================
Controllo delle gare nuove: se ci sono finali di pistola o di carabina 10 m uomini o donne che non sono
ancora in finali_p10_issf.json (pistola) o finali_c10_issf.json (carabina), le scarica, le aggiunge e rigenera le finali del gioco dell'app
e i pacchetti da scaricare (pacchetti.py). Guarda due siti:

- l'archivio risultati ISSF (classifiche SIUS in HTML): l'elenco gare dell'anno in corso e del precedente;
- results.sius.com, il servizio risultati della SIUS: le gare ci sono già mentre si svolgono, giorni prima
  che arrivino nell'archivio ISSF. Si guardano le 20 più recenti dell'elenco pubblico, solo le internazionali
  (le stesse che poi finiscono nell'archivio ISSF); la finale si legge dal PDF «Final RankList» con
  leggi_finali_pdf_sius.py (serve PyMuPDF). Quando la stessa finale esce poi nell'archivio ISSF non si
  aggiunge una seconda volta: si riconosce dai colpi del vincitore.
  I Campionati Italiani non sono nell'elenco pubblico (si aprono solo col loro codice): li cerca
  italiane.py, nel giro settimanale.

Lo lancia l'hook di avvio di Claude Code (.claude/settings.local.json) a ogni apertura:
    python controlla_nuove_finali.py --hook
e allora su stdout scrive solo il JSON per l'hook (avviso per l'utente e note per Claude).
Senza --hook scrive cosa fa, per provarlo a mano; con --tutto riguarda subito anche le gare già guardate
nelle ultime 12 ore.

- Salta le giovanili e le gare senza pistola o carabina.
- Una gara finita da più di 30 giorni, o con già le due finali, non si guarda più (stato in
  finali_controllo_stato.json). Quelle più recenti si riguardano al massimo una volta ogni 12 ore:
  i risultati possono uscire dopo, e una finale può arrivare prima dell'altra.
- Al massimo ~25 secondi per sito e specialità a controllo: quello che resta si fa all'apertura dopo.
Solo lettura dei siti, una richiesta ogni ~0.7 s.
"""

import argparse
import html
import json
import re
import sys
import time
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATI = ROOT / "dati"
APP = ROOT.parent / "disag_p10_app" / "assets" / "finals"  # manca nel repository pubblico delle finali
sys.path.insert(0, str(ROOT))
import scarica_finali_issf as issf  # noqa: E402


class Arma:
    """Una specialità: i suoi file, il nome dell'evento nel sito SIUS e la sua parte dello stato."""

    def __init__(self, nome, sigla, evento, italiane, coda):
        self.nome = nome  # come in scarica_finali_issf.WEAPONS
        self.raw = DATI / f"finali_{sigla}_issf.json"
        self.app = APP / f"finali_{sigla}_issf.json"
        self.italiane = DATI / italiane
        self.evento = evento
        self.sius = re.compile(rf"10m {evento} (MEN|WOMEN)", re.I)
        self.coda = coda  # degli id nell'app e delle chiavi dello stato

    def stato(self, chiave):
        return chiave + self.coda


ARMI = [
    Arma("pistola", "p10", "Air Pistol", "finali_italiane.json", ""),
    Arma("carabina", "c10", "Air Rifle", "finali_italiane_c10.json", "-C10"),
]
STATE = DATI / "finali_controllo_stato.json"
LOG = ROOT / "finali_controllo.log"

BUDGET = 25  # secondi, per ciascun sito e ciascuna arma
RECHECK = timedelta(hours=12)
SETTLED = timedelta(days=30)
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
ABBR = {i: m for m, i in MONTHS.items()}
GENDER = {"M": "uomini", "W": "donne"}

SIUS = "https://results.sius.com"
SIUS_EVERY = timedelta(hours=1)  # con --hook l'elenco SIUS (pagina grossa) al massimo una volta l'ora
SIUS_SETTLED = timedelta(days=45)  # dall'inizio della gara: l'elenco SIUS non dice quando finisce
# Gare internazionali, quelle dell'archivio ISSF; non giovanili, paralimpiche, di tiro a volo o a 300 m.
SIUS_WANTED = re.compile(r"ISSF|Olympic|European (Championship|Games)|Asian (Championship|Games)|"
                         r"Championship of the Americas|Pan ?American|African? Championship|Oceania", re.I)
SIUS_SKIP = re.compile(r"junior|youth|shotgun|300\s*m|\bpara\b|WSPS|running|moving|lapua|champions league", re.I)
GUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def end_date(dates):
    """Ultimo giorno della gara da «27 Sep - 13 Oct 2026» (None se non si capisce)."""
    m = re.search(r"(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})\s*$", dates or "")
    if not m or m.group(2) not in MONTHS:
        return None
    return date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def label(f):
    where = " [dal sito SIUS]" if f.get("source") == "sius" else ""
    arma = "carabina " if "Rifle" in (f.get("event") or "") else "pistola "
    return f"{f['competition']} ({f['type']}), {arma}{GENDER.get(f['gender'], f['gender'])}{where}"


def signature(f):
    """Per riconoscere la stessa finale presa dai due siti: sesso e colpi del vincitore."""
    first = min(f["athletes"], key=lambda a: a["rank"], default=None)
    return (f["gender"], tuple(first["shots"])) if first and first.get("shots") else None


def squeeze(s):
    return re.sub(r"\s+", " ", s).strip().casefold()


# ----------------------------------------------------------------- archivio ISSF

def check_issf(arma, raw, state, r, log, everything):
    """Archivio ISSF: aggiunge a [raw] le finali nuove (conti in [r])."""
    started = time.time()
    have = {(f["compId"], f["gender"]) for f in raw} | {(f["issfCompId"], f["gender"]) for f in raw if "issfCompId" in f}
    twins = {signature(f): f for f in raw if f.get("source") == "sius"}
    seen = state.setdefault(arma.stato("gare"), {})
    now = datetime.now()
    today = now.date()
    for year in (today.year - 1, today.year):
        for c in issf.competitions(year, strict=True):
            key = str(c["compId"])
            info = seen.get(key, {})
            if info.get("chiusa"):
                continue
            end = end_date(c["dates"])
            found = {g for (cid, g) in have if cid == c["compId"]}
            settled = end is not None and today - end > SETTLED
            if not issf.eligible(c, arma.nome) or found == {"M", "W"} or (settled and found):
                seen[key] = {"gara": c["title"], "chiusa": True}
                continue
            last = info.get("controllata")
            if not everything and last and now - datetime.fromisoformat(last) < RECHECK:
                continue
            if time.time() - started > BUDGET:
                r["left"] += 1
                continue
            r["checked"] += 1
            for f in issf.finals_of(c, year, log=log, strict=True, weapon=arma.nome):
                if (f["compId"], f["gender"]) in have:
                    continue
                twin = twins.get(signature(f))
                if twin is not None:  # già presa dal sito SIUS: resta quella, col numero della gara ISSF accanto
                    twin["issfCompId"] = f["compId"]
                    log(f"  {c['title']} {f['gender']}: c'è già, presa dal sito SIUS")
                else:
                    raw.append(f)
                    r["added"].append(f)
                have.add((f["compId"], f["gender"]))
            found = {g for (cid, g) in have if cid == c["compId"]}
            seen[key] = {"gara": c["title"], "controllata": now.isoformat(timespec="seconds"),
                         "chiusa": found == {"M", "W"} or settled}


# ----------------------------------------------------------------- sito SIUS (results.sius.com)

def sius_grid(page):
    """Prima griglia della pagina: i codici delle righe e tutte le righe (celle di testo), nello stesso ordine."""
    m = re.search(r"'keys':\[(.*?)\]", page, re.S)
    keys = re.findall(r"'((?:[^'\\]|\\.)*)'", m.group(1)) if m else []
    rows = [[issf.text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r'<tr[^>]*class="dxgvDataRow[^"]*"[^>]*>(.*?)</tr>', page, re.S)]
    return [k.replace("\\\\", "/").replace("\\", "/") for k in keys], rows


def sius_day(text):
    """ "04.12.2026 17:30" -> data (None se non si capisce)."""
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})", text or "")
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    except ValueError:
        return None


def sius_type(name):
    """ "15th Asian Championship **" -> "Asian Championships", come li chiama l'archivio ISSF."""
    t = re.sub(r"\s+", " ", name.split("**")[0]).strip()
    t = re.sub(r"^\d+(st|nd|rd|th) ", "", t)
    t = re.sub(r" (RP|R/P|Rifle ?/ ?Pistol)$", "", t)
    return re.sub(r"Championship$", "Championships", t)


def sius_championships():
    """Le gare più recenti dell'elenco pubblico (la prima pagina: 20)."""
    keys, rows = sius_grid(issf.get(f"{SIUS}/Championships.aspx", strict=True))
    if not keys or len(keys) != len(rows):
        raise RuntimeError(f"elenco delle gare non riconosciuto ({len(keys)} codici, {len(rows)} righe)")
    return [{"id": k.lower(), "start": cells[0], "name": cells[1], "place": cells[2]}
            for k, cells in zip(keys, rows) if GUID.fullmatch(k) and len(cells) >= 3]


def sius_events(page, arma):
    """Gli eventi 10 m dell'arma uomini e donne della gara (non giovanili, non a squadre): {sigla: nome}."""
    found = {}
    for abbr, title in re.findall(r'ShootEvent=([^"&]+)"[^>]*?title="([^"]*)"', page):
        name = html.unescape(title).rsplit(" - ", 1)[-1].strip()
        if arma.sius.fullmatch(name):
            found[html.unescape(abbr)] = name
    for cells in sius_grid(page)[1]:  # la tabella degli eventi: campo, data e stato, sigla, nome...
        if len(cells) >= 4 and arma.sius.fullmatch(cells[3]):
            found.setdefault(cells[2], cells[3])
    return found


def sius_final(c, abbr, event, log, arma):
    """La finale dell'evento [abbr] della gara [c], scritta come quelle di scarica_finali_issf.
    None se la classifica della finale non è ancora pubblicata o non si legge."""
    import pymupdf  # qui dentro: senza PyMuPDF il controllo dell'archivio ISSF funziona lo stesso
    import leggi_finali_pdf_sius as lettore

    page = issf.get(f"{SIUS}/ShootEvent.aspx?Championship={c['id']}&ShootEvent={urllib.parse.quote(abbr)}", strict=True)
    keys, rows = sius_grid(page)  # i documenti: fase, tipo, data e ora; il codice è il percorso del PDF
    final = next(((k, cells) for k, cells in zip(keys, rows)
                  if k.lower().endswith(".pdf") and len(cells) >= 3 and cells[1] == "RankList"
                  and "final" in (cells[0] + k).lower() and "qual" not in (cells[0] + k).lower()), None)
    if final is None:
        return None
    path, cells = final
    url = f"{SIUS}/DownloadFile.aspx?Championship={c['id']}&FileName={urllib.parse.quote(path, safe='/')}"
    athletes = []
    try:
        for p in pymupdf.open(stream=issf.get(url, strict=True, binary=True), filetype="pdf"):
            athletes = lettore.parse_final_page(p)
            if athletes:
                break
    except issf.FetchError:
        raise
    except Exception as e:  # un PDF rovinato o fatto in un altro modo non ferma le altre gare
        log(f"  {c['name']} {abbr}: classifica della finale non letta ({e})")
        return None
    if not athletes:
        log(f"  {c['name']} {abbr}: classifica della finale non letta ({path})")
        return None
    athletes.sort(key=lambda a: a["rank"])
    day = sius_day(cells[2]) or sius_day(c["start"])
    year = day.year if day else date.today().year
    hour = re.search(r"\d{1,2}:\d{2}", cells[2])
    gender = "W" if "WOMEN" in event.upper() else "M"
    return {
        "compId": f"sius-{c['id'][:8]}",
        "source": "sius",
        "siusId": c["id"],
        "year": year,
        "competition": f"{c['place']} {year}",
        "type": sius_type(c["name"]),
        "dates": c["start"],
        "event": f"10m {arma.evento} " + ("Women" if gender == "W" else "Men"),
        "gender": gender,
        "when": (f"{day.day:02d} {ABBR[day.month]} {day.year}" if day else "")
                + (f" , Start time {hour.group(0)}" if hour else ""),
        "code": f";;0;{abbr};1;F;I;1;0;0",
        "phase": "Final",
        "url": url,
        "shotsWinner": max(len(a["shots"]) for a in athletes),
        "unchecked": [a["surname"] for a in athletes if not lettore.check(a)],
        "athletes": [{
            "rank": a["rank"],
            "name": f"{a['surname']} {a['first']}".strip(),
            "athleteId": None,
            "noc": a["club"],
            "stages": a["head"][:-1],
            "total": a["head"][-1] if a["head"] else None,
            "remarks": "",
            "shots": a["shots"],
            "checked": lettore.check(a),
        } for a in athletes],
    }


def check_sius(arma, raw, state, r, log, everything):
    """Sito SIUS: aggiunge a [raw] le finali che l'archivio ISSF non ha ancora (conti in [r])."""
    started = time.time()
    now = datetime.now()
    today = now.date()
    last = state.get(arma.stato("sius_elenco"))
    if not everything and last and now - datetime.fromisoformat(last) < SIUS_EVERY:
        note = "sito SIUS già guardato da meno di un'ora"
        if note not in r["notes"]:
            r["notes"].append(note)
        return
    seen = state.setdefault(arma.stato("sius"), {})
    known = {signature(f) for f in raw}
    for c in sius_championships():
        info = seen.get(c["id"], {})
        if info.get("chiusa"):
            continue
        title = " ".join(f"{c['name']} {c['place']}".replace("*", " ").split())
        if not SIUS_WANTED.search(c["name"]) or SIUS_SKIP.search(c["name"]):
            seen[c["id"]] = {"gara": title, "chiusa": True}
            continue
        last = info.get("controllata")
        if not everything and last and now - datetime.fromisoformat(last) < RECHECK:
            continue
        if time.time() - started > BUDGET:
            r["left"] += 1
            continue
        r["checked"] += 1
        page = issf.get(f"{SIUS}/Events.aspx?Championship={c['id']}", strict=True)
        head = re.search(r"<title>(.*?)</title>", page, re.S)
        if not head or squeeze(issf.text(head.group(1))) != squeeze(f"{c['name']} {c['place']}"):
            raise RuntimeError(f"il codice {c['id']} dell'elenco non apre «{title}»")
        events = sius_events(page, arma)
        done = set(info.get("finali", []))
        for abbr, event in events.items():
            gender = "W" if "WOMEN" in event.upper() else "M"
            if gender in done:
                continue
            f = sius_final(c, abbr, event, log, arma)
            if f is None:
                continue
            done.add(gender)
            if signature(f) in known:  # c'è già, dall'archivio ISSF
                continue
            raw.append(f)
            known.add(signature(f))
            r["added"].append(f)
            bad = f["unchecked"]
            log(f"  SIUS - {title}: {f['event']} ({len(f['athletes'])} finalisti, {f['shotsWinner']} colpi al "
                f"vincitore{', NON TORNA: ' + ', '.join(bad) if bad else ''})")
        start = sius_day(c["start"])
        settled = start is not None and today - start > SIUS_SETTLED
        missing = not events and "ShootEvent=" in page  # eventi già pubblicati, e questa specialità non c'è
        seen[c["id"]] = {"gara": title, "controllata": now.isoformat(timespec="seconds"), "finali": sorted(done),
                         "chiusa": done == {"M", "W"} or settled or missing}
    state[arma.stato("sius_elenco")] = now.isoformat(timespec="seconds")


# ----------------------------------------------------------------- controllo

def check(log, everything=False):
    """Cerca e aggiunge le finali nuove nei due siti. Ritorna (aggiunte, controllate, rimaste, note, errori)."""
    issf.TIMEOUT, issf.TRIES = 12, 2  # all'avvio non si aspetta a lungo
    pages = {}  # le due specialità guardano le stesse pagine: si scaricano una volta sola
    fetch = issf.get

    def cached(url, **kw):
        if url not in pages:
            pages[url] = fetch(url, **kw)
        return pages[url]

    issf.get = cached
    state = load_json(STATE, {})
    r = {"added": [], "checked": 0, "left": 0, "notes": []}
    errors = []
    down = set()  # siti che non rispondono: con la seconda specialità non si aspettano di nuovo
    for arma in ARMI:
        raw = load_json(arma.raw, [])
        before = json.dumps(raw, ensure_ascii=False, indent=1)
        for site, part in (("archivio ISSF", check_issf), ("sito SIUS", check_sius)):
            if site in down:
                continue
            try:
                part(arma, raw, state, r, log, everything)
            except Exception as e:  # un sito che non risponde (o che è cambiato) non ferma l'altro
                down.add(site)
                errors.append(f"{site}: {e}")
                log(f"ERRORE {site}: {e}")
        after = json.dumps(raw, ensure_ascii=False, indent=1)
        if after != before:
            arma.raw.write_text(after, encoding="utf-8")
    issf.get = fetch
    state["ultimo_controllo"] = datetime.now().isoformat(timespec="seconds")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return r["added"], r["checked"], r["left"], r["notes"], errors


def rebuild(log):
    """Rifà i pacchetti e le finali dentro all'app (pacchetti.py)."""
    import pacchetti
    pacchetti.prepara_tutto(log)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hook", action="store_true", help="uscita JSON per l'hook di Claude Code")
    ap.add_argument("--tutto", action="store_true", help="riguarda subito anche le gare guardate da meno di 12 ore")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(errors="replace")  # nomi con lettere che la console non ha
    except AttributeError:
        pass
    lines = []

    def log(msg):
        lines.append(str(msg))
        if not args.hook:
            print(msg, flush=True)

    result = {}
    try:
        added, checked, left, notes, errors = check(log, everything=args.tutto)
        in_game, out_game = [], []
        if added:
            rebuild(log)
            for arma in ARMI:
                mine = [f for f in added if arma.evento in (f.get("event") or "")]
                ids = {f["id"] for f in load_json(arma.app, {}).get("finals", [])}
                for f in mine:
                    (in_game if f"{f['compId']}-{f['gender']}{arma.coda}" in ids else out_game).append(f)
        tail = f" Restano {left} gare da guardare all'apertura dopo." if left else ""
        tail += "".join(f" ({n})" for n in notes)
        failed = f" Non riuscito: {'; '.join(errors)}." if errors else ""
        if added:
            names = "; ".join(label(f) for f in in_game) or "nessuna"
            skipped = "; ".join(label(f) for f in out_game)
            msg = (f"Finali nuove: {len(added)} salvate. Nel gioco delle finali: {names}."
                   + (f" Non rigiocabili (formato diverso o dati incompleti): {skipped}." if skipped else "") + tail + failed)
            result = {
                "systemMessage": msg,
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": (
                        msg + " Aggiornati i file finali_p10_issf.json (pistola) o finali_c10_issf.json (carabina), anche in disag_p10_app/assets/finals "
                        "(non compilato, non committato). Dillo all'utente all'inizio della risposta; per verificare "
                        "le finali nuove serve test/historical_final_test.dart, da eseguire solo quando l'utente lo "
                        "permette (regola: niente compilazioni senza richiesta)."
                    ),
                },
            }
        else:
            result = {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": f"Controllo finali fatto all'avvio (archivio ISSF e sito SIUS): nessuna finale "
                                         f"nuova ({checked} gare riguardate).{tail}{failed}",
                },
            }
            if errors:
                result["systemMessage"] = f"Controllo finali non riuscito del tutto: {'; '.join(errors)}"
    except Exception as e:  # rete assente, sito cambiato...: non deve fermare Claude Code
        log(f"ERRORE: {e}")
        result = {"systemMessage": f"Controllo finali non riuscito: {e}"}
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now().isoformat(timespec='seconds')}\n" + "\n".join(lines)
                    + ("\n" if lines else "") + json.dumps(result, ensure_ascii=False) + "\n")
    except OSError:
        pass
    if args.hook:
        print(json.dumps(result))  # in ASCII: si legge con qualsiasi codifica della console
    else:
        print(result.get("systemMessage") or result.get("hookSpecificOutput", {}).get("additionalContext", ""))


if __name__ == "__main__":
    main()
