#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scarica_finali_issf.py
======================
Scarica dall'archivio risultati ISSF (www.issf-sports.org, classifiche generate da SIUS)
le finali di pistola (o, con --arma carabina, di carabina) 10 m, uomini e donne, con i colpi di ogni finalista nell'ordine in cui
sono stati sparati. Serve alla "finale storica" dell'app.

Uso:
    python scarica_finali_issf.py                 # dal 2016 a oggi
    python scarica_finali_issf.py --da 2018 --a 2026 --uscita finali.json
    python scarica_finali_issf.py --arma carabina # finali_c10_issf.json

Per ogni anno legge l'elenco delle gare, per ogni gara l'indice dei risultati e, se c'è,
la finale "10m Air Pistol Men/Women". Esclude gare giovanili (Junior, Youth).
Controlla che la somma dei colpi torni con i parziali della classifica.
Solo lettura, una richiesta ogni ~0.7 s. Solo libreria standard.
"""

import argparse
import html
import json
import re
import sys
import time
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://www.issf-sports.org"
UA = "Mozilla/5.0 (finali-p10 per app di allenamento)"
DELAY = 0.7
TIMEOUT = 40  # secondi per richiesta (il controllo all'avvio di Claude Code ne usa meno)
TRIES = 3
EVENT_RE = re.compile(r";;0;(APM|APW|AP60|AP40|AP60M|AP60W|AP40W);(\d);F;I;1;0;(\d)$")
RIFLE_RE = re.compile(r";;0;(ARM|ARW|AR60|AR40|AR60M|AR60W|AR40W);(\d);F;I;1;0;(\d)$")
# Arma: codici degli eventi, parola nell'elenco delle discipline, nome dell'evento nella pagina.
WEAPONS = {
    "pistola": {"re": EVENT_RE, "discipline": "Pistol", "event": "Air Pistol", "raw": "finali_p10_issf.json"},
    "carabina": {"re": RIFLE_RE, "discipline": "Rifle", "event": "Air Rifle", "raw": "finali_c10_issf.json"},
}
SKIP_TYPES = re.compile(r"junior|youth", re.I)

_last = 0.0


class FetchError(OSError):
    """Pagina non scaricata (rete o sito non raggiungibile)."""


def get(url, tries=None, strict=False, binary=False):
    """Testo della pagina; "" se non si scarica (con [strict] solleva FetchError).
    Con [binary] i byte così come sono (per i PDF)."""
    global _last
    tries = tries or TRIES
    for attempt in range(tries):
        wait = DELAY - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = r.read()
                return data if binary else data.decode("utf-8", errors="replace")
        except OSError as e:
            if attempt == tries - 1:
                print(f"  ERRORE {url}: {e}", file=sys.stderr)
                if strict:
                    raise FetchError(f"{url}: {e}") from e
                return b"" if binary else ""
            time.sleep(3)
    return b"" if binary else ""


def text(fragment):
    t = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(t).replace("\xa0", " ")).strip()


# ----------------------------------------------------------------- elenco gare e indice

def competitions(year, strict=False):
    s = get(f"{BASE}/competitions/results?view=cListYear&y={year}", strict=strict)
    out = []
    for m in re.finditer(r'<a href="/competitions/results\?view=comp&amp;compId=(\d+)&amp;y=\d+">(.*?)</a>', s, re.S):
        card = m.group(2)
        h3 = re.search(r"<h3>(.*?)</h3>", card, re.S)
        divs = re.findall(r"<div>(.*?)</div>", card, re.S)
        out.append({
            "compId": int(m.group(1)),
            "title": text(h3.group(1)) if h3 else "",
            "type": text(divs[0]) if divs else "",
            "dates": text(divs[1]) if len(divs) > 1 else "",
            "disciplines": text(card.split("border-t")[-1]) if "border-t" in card else "",
        })
    return out


def final_codes(comp_id, strict=False, weapon="pistola"):
    s = get(f"{BASE}/competitions/{comp_id}/results", strict=strict)
    codes = []
    for h in sorted(set(re.findall(rf'/competitions/{comp_id}/results/([0-9a-f]+)"', s))):
        try:
            code = bytes.fromhex(h).decode()
        except ValueError:
            continue
        if WEAPONS[weapon]["re"].search(code):
            codes.append((h, code))
    return codes


# ----------------------------------------------------------------- pagina della finale

class TableParser(HTMLParser):
    """Righe della tabella dei risultati: elenco di celle (testo, colspan)."""

    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell, self.in_table, self.depth = [], None, None, False, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and "result_xml_resulttable" in (a.get("class") or ""):
            self.in_table, self.depth = True, 1
            return
        if not self.in_table:
            return
        if tag == "table":
            self.depth += 1
        elif tag == "tr":
            self.row = []
        elif tag == "td" and self.row is not None:
            self.cell = {"text": "", "colspan": int(a.get("colspan") or 1)}
        elif tag == "a" and self.cell is not None and a.get("href", "").startswith("/athletes/"):
            self.cell["athlete"] = a["href"].rsplit("/", 1)[-1]

    def handle_endtag(self, tag):
        if not self.in_table:
            return
        if tag == "td" and self.cell is not None and self.row is not None:
            self.cell["text"] = re.sub(r"\s+", " ", self.cell["text"].replace("\xa0", " ")).strip()
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
        elif tag == "table":
            self.depth -= 1
            if self.depth == 0:
                self.in_table = False

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"] += data


def tenths(s):
    try:
        return round(float(s) * 10)
    except ValueError:
        return None


def parse_final(s):
    p = TableParser()
    p.feed(s)
    athletes, cur = [], None
    for row in p.rows:
        if not row:
            continue
        first = row[0]
        if first["colspan"] == 1 and re.fullmatch(r"\d+", first["text"]) and len(row) >= 5:
            name_cell = next((c for c in row if c.get("athlete")), row[2])
            idx = row.index(name_cell)
            stages = [tenths(c["text"]) for c in row[idx + 2:] if re.fullmatch(r"\d+\.\d", c["text"])]
            cur = {
                "rank": int(first["text"]),
                "name": name_cell["text"],
                "athleteId": name_cell.get("athlete"),
                "noc": row[idx + 1]["text"],
                "stages": stages[:-1] if len(stages) > 1 else stages,  # l'ultimo è il totale
                "total": stages[-1] if stages else None,
                "remarks": row[-2]["text"] if len(row) >= 2 else "",
                "grid": [],
            }
            athletes.append(cur)
        elif cur is not None and first["colspan"] >= 2 and len(row) > 1:
            cur["grid"].append([c["text"] for c in row[1:]])
    for a in athletes:
        cols = max((len(r) for r in a["grid"]), default=0)
        shots = []
        for j in range(cols):
            for r in a["grid"]:
                if j < len(r) and re.fullmatch(r"\d+\.\d", r[j]):
                    shots.append(tenths(r[j]))
        a["shots"] = shots
        a["columns"] = [
            [tenths(r[j]) for r in a["grid"] if j < len(r) and re.fullmatch(r"\d+\.\d", r[j])] for j in range(cols)
        ]
        a["columns"] = [c for c in a["columns"] if c]
        del a["grid"]
        # Controllo: i parziali della classifica sono le somme cumulative delle colonne.
        cum, ok = 0, True
        for j, col in enumerate(a["columns"]):
            cum += sum(col)
            if j < len(a["stages"]) and a["stages"][j] is not None and a["stages"][j] != cum:
                ok = False
        a["checked"] = ok and (a["total"] is None or a["total"] == sum(shots))
    head = {}
    m = re.search(r"<h2>Results</h2><h2>(.*?)</h2><h3>(.*?)</h3><p[^>]*>(.*?)</p>", s, re.S)
    if m:
        head = {"event": text(m.group(1)), "phase": text(m.group(2)), "when": text(m.group(3))}
    return head, athletes


def eligible(c, weapon="pistola"):
    """Gara da guardare: non giovanile e con l'arma [weapon] (se l'elenco dice le discipline)."""
    if SKIP_TYPES.search(c["type"]) or SKIP_TYPES.search(c["title"]):
        return False
    return not c["disciplines"] or WEAPONS[weapon]["discipline"] in c["disciplines"]


def finals_of(c, year, log=print, strict=False, weapon="pistola"):
    """Le finali 10m Air Pistol (o Air Rifle, con [weapon] «carabina») uomini e donne (non giovanili, non a squadre) della gara [c]."""
    out = []
    for h, code in final_codes(c["compId"], strict=strict, weapon=weapon):
        s = get(f"{BASE}/competitions/{c['compId']}/results/{h}", strict=strict)
        head, athletes = parse_final(s)
        if not athletes or WEAPONS[weapon]["event"] not in head.get("event", ""):
            log(f"  saltata {c['title']} {code}: {head.get('event') or 'nessuna tabella'}")
            continue
        if re.search(r"junior|team|mixed", head.get("event", ""), re.I):
            continue
        gender = "W" if "Women" in head["event"] else "M"
        winner_shots = max(len(a["shots"]) for a in athletes)
        bad = [a["name"] for a in athletes if not a["checked"]]
        out.append({
            "compId": c["compId"],
            "year": year,
            "competition": c["title"],
            "type": c["type"],
            "dates": c["dates"],
            "event": head.get("event"),
            "gender": gender,
            "when": head.get("when"),
            "code": code,
            "phase": head.get("phase"),
            "url": f"{BASE}/competitions/{c['compId']}/results/{h}",
            "shotsWinner": winner_shots,
            "unchecked": bad,
            "athletes": athletes,
        })
        log(f"  {c['type']} - {c['title']}: {head.get('event')} ({len(athletes)} finalisti, "
            f"{winner_shots} colpi al vincitore{', NON TORNA: ' + ', '.join(bad) if bad else ''})")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--da", type=int, default=2016)
    ap.add_argument("--a", type=int, default=datetime.now().year)
    ap.add_argument("--arma", choices=sorted(WEAPONS), default="pistola")
    ap.add_argument("--uscita", help="predefinito: finali_p10_issf.json o finali_c10_issf.json")
    args = ap.parse_args()
    args.uscita = args.uscita or WEAPONS[args.arma]["raw"]
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass

    def log(msg):
        print(msg, flush=True)

    finals = []
    for year in range(args.da, args.a + 1):
        comps = competitions(year)
        print(f"{year}: {len(comps)} gare", flush=True)
        for c in comps:
            if eligible(c, args.arma):
                finals.extend(finals_of(c, year, log=log, weapon=args.arma))
        Path(args.uscita).write_text(json.dumps(finals, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Finali trovate: {len(finals)} -> {args.uscita}")


if __name__ == "__main__":
    main()
