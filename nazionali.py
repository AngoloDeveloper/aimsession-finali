#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
nazionali.py
============
Finali dei campionati nazionali di pistola e carabina 10 m, uomini e donne, da results.sius.com: guarda le gare
più recenti dell'elenco pubblico, riconosce i campionati nazionali assoluti e il loro Paese, e aggiunge a
dati/finali_nazionali.json le finali che si possono rigiocare (24 colpi, 8 finalisti, somme verificate).

Lo chiama aggiorna.py una volta alla settimana. A mano:
    python nazionali.py              # le 40 gare più recenti
    python nazionali.py --pagine 13  # tutto l'elenco (circa 250 gare)

I Campionati Italiani non passano da qui: li cerca italiane.py, e hanno il loro file (finali_italiane.json).
Le finali di altri siti si aggiungono con aggiungi() (vedi il README).
"""

import argparse
import html
import json
import re
import sys
import time
import urllib.parse
from datetime import date, timedelta
from pathlib import Path

import controlla_nuove_finali as controllo
import leggi_finali_pdf_sius as lettore
import scarica_finali_issf as issf

DATI = Path(__file__).resolve().parent / "dati"
FINALI = DATI / "finali_nazionali.json"
STATO = DATI / "nazionali_stato.json"
CONTEGGI = [24, 24, 22, 20, 18, 16, 14]  # colpi dal 1° al 7°
CHIUSA = timedelta(days=45)  # dopo, una gara non si guarda più

# Gare note: Paese, come si riconoscono (nome, luogo e nazione dell'elenco) e come si chiamano nell'app.
NOTE = [
    ("GER", r"^deutsche meisterschaft", "Deutsche Meisterschaften"),
    ("FRA", r"\bCDF 10|championnats? de france 10", "Championnats de France 10 m"),
    ("IND", r"national games.*(india|\bIND\b)", "National Games"),
    ("BRA", r"campeonato brasileiro", "Campeonato Brasileiro"),
    ("ESP", r"campeonato de españa", "Campeonato de España"),
    ("SWE", r"^(nationellt )?SM\b|svenska mästerskap", "Svenska mästerskapen"),
    ("DEN", r"^DM\b.*(danmark|denmark|\bDEN\b)", "Danmarksmesterskaberne"),
    ("KSA", r"^saudi games", "Saudi Games"),
    ("JPN", r"全日本社会人", "All Japan Shakaijin Championships"),
    ("JPN", r"国民スポーツ大会|国民体育大会|国体|国スポ", "National Sports Festival"),
    ("JPN", r"全日本.*選手権", "All Japan Championships"),
    ("TPE", r"national games.*(taiwan|taipei|TPE)", "National Games"),
]
# Un campionato nazionale di un Paese che non è ancora qui sopra: il nome resta quello della gara.
GENERICO = re.compile(r"\bnational (shooting )?championship|\bnationals\b|\bnational games\b|campeonato nacional|"
                      r"championnats? (de|du|d')|meisterschaften|mistrzostwa polski|mistrovstv|majstrovstv|"
                      r"országos bajnokság|državno prvenstvo|prvenstvo (srbije|hrvatske)|norgesmesterskap|\bNM\b|"
                      r"suomen mestaruus|türkiye şampiyona|campionato nazionale", re.I)
NO = re.compile(r"junior|juniorinnen|jugend|youth|cadet|bayer|\bbay\.|bündner|gruppenmeister|mannschaftsmeister|"
                r"verbandsmatch|auflage|knie?nd|winter|regional|リハーサル|ﾘﾊｰｻﾙ|shotgun|trap|skeet|300\s*m|"
                r"\bpara\b|WSPS|deaf|master games|university|FISU|CISM|\bTAR\b|europe|asian|world|nordic|"
                r"international|internacional", re.I)
# Nazione come la scrive l'elenco, se non è già il codice CIO.
NAZIONI = {
    "austria": "AUT", "österreich": "AUT", "switzerland": "SUI", "schweiz": "SUI", "suisse": "SUI", "ch": "SUI",
    "germany": "GER", "bavaria": "GER", "bayern": "GER", "france": "FRA", "spain": "ESP", "españa": "ESP",
    "portugal": "POR", "belgium": "BEL", "netherlands": "NED", "great britain": "GBR", "united kingdom": "GBR",
    "ireland": "IRL", "norway": "NOR", "norge": "NOR", "sweden": "SWE", "sverige": "SWE", "swe": "SWE",
    "finland": "FIN", "suomi": "FIN", "denmark": "DEN", "danmark": "DEN", "poland": "POL", "czech republic": "CZE",
    "czechia": "CZE", "slovakia": "SVK", "hungary": "HUN", "slovenia": "SLO", "croatia": "CRO", "serbia": "SRB",
    "romania": "ROU", "bulgaria": "BUL", "greece": "GRE", "türkiye": "TUR", "turkey": "TUR", "ukraine": "UKR",
    "estonia": "EST", "latvia": "LAT", "lithuania": "LTU", "azerbaijan": "AZE", "georgia": "GEO", "armenia": "ARM",
    "kazakhstan": "KAZ", "uzbekistan": "UZB", "india": "IND", "japan": "JPN", "日本": "JPN", "korea": "KOR",
    "china": "CHN", "chinese taipei": "TPE", "taiwan": "TPE", "thailand": "THA", "malaysia": "MAS",
    "singapore": "SGP", "indonesia": "INA", "philippines": "PHI", "vietnam": "VIE", "iran": "IRI", "qatar": "QAT",
    "oman": "OMA", "kuwait": "KUW", "saudi arabia": "KSA", "egypt": "EGY", "brasil": "BRA", "brazil": "BRA",
    "argentina": "ARG", "peru": "PER", "chile": "CHI", "colombia": "COL", "ecuador": "ECU", "mexico": "MEX",
    "méxico": "MEX", "usa": "USA", "united states": "USA", "canada": "CAN", "australia": "AUS",
    "new zealand": "NZL", "south africa": "RSA",
}

# Prefetture giapponesi (la «società» delle finali giapponesi), in lettere latine.
PREFETTURE = dict(zip(
    "北海道 青森 岩手 宮城 秋田 山形 福島 茨城 栃木 群馬 埼玉 千葉 東京 神奈川 新潟 富山 石川 福井 山梨 長野 岐阜 静岡 愛知 三重 滋賀 京都 "
    "大阪 兵庫 奈良 和歌山 鳥取 島根 岡山 広島 山口 徳島 香川 愛媛 高知 福岡 佐賀 長崎 熊本 大分 宮崎 鹿児島 沖縄".split(),
    "Hokkaido Aomori Iwate Miyagi Akita Yamagata Fukushima Ibaraki Tochigi Gunma Saitama Chiba Tokyo Kanagawa Niigata "
    "Toyama Ishikawa Fukui Yamanashi Nagano Gifu Shizuoka Aichi Mie Shiga Kyoto Osaka Hyogo Nara Wakayama Tottori "
    "Shimane Okayama Hiroshima Yamaguchi Tokushima Kagawa Ehime Kochi Fukuoka Saga Nagasaki Kumamoto Oita Miyazaki "
    "Kagoshima Okinawa".split()))
# Società che i PDF scrivono tutte attaccate o tutte maiuscole: qui come si scrivono davvero.
SOCIETA = {re.sub(r"[\s.]", "", s).casefold(): s for s in (
    "Elva LSK|Narva LSK|Põlva LSK|KL MäLK|Viljandi LK|Pärnumaa LK|Pärnumaa KL|Järvamaa LSK|Kaiu LK|Valga LK|Viimsi LK|"
    "Tamme Laskur|SK Haapsalu|Ülenurme GSK|KJ SK|"  # Estonia
    "Čika Mata|Pančevo|Jagodina|Novi Sad|D.J. Skepo|Radivoj Ćirpanov|Gatos|Niš|Jedinstvo|Akademac|Policajac|Kikinda|"
    "Zemun Centar|Barajevo|Olimpik|Olimp|NBGD Ušće|Oko Sokolovo|Kolubara|Akademija Maksimović|Trstenik|Aleksa Dejović|"
    "Partizan|Resnik|Smederevo|Mladost|Crvena Zvezda|Uljma|Bor|Zvezdara|Živko Relić ZUC|"  # Serbia
    "Bjelovar|Dalmacijacement|Končar-Zagreb|Veliko Trgovišće|Marija Bistrica|Varaždin|Lokomotiva|Lokomotiva-RI|Kustošija|"
    "Zrinjevac|Osijek|Sloboda Mihovljan|Špiro|DVD-Opatija|Bolman|Zelenbor|Alzas|Rovinj|Centar|Trnje|Magnum|Vinkovci"
).split("|")}
_SENZA_SEGNI = str.maketrans("čćšžČĆŠŽ", "ccszCCSZ")
SOCIETA |= {k.translate(_SENZA_SEGNI): s for k, s in SOCIETA.items()}
LUOGHI = {"弘前市": "Hirosaki", "大分県由布市": "Yufu", "鹿児島市": "Kagoshima", "JAEN": "Jaén", "TARBES": "Tarbes"}


def campionato(gara):
    """(codice CIO, nome del campionato) se la gara dell'elenco è un campionato nazionale assoluto."""
    nome = " ".join(gara["name"].replace("*", " ").split())
    tutto = f"{nome} {gara['place']} {gara['nation']}"
    if NO.search(nome):
        return None
    for noc, regola, titolo in NOTE:
        if re.search(regola, tutto, re.I):
            return noc, titolo
    if not GENERICO.search(nome):
        return None
    nazione = gara["nation"].strip()
    noc = NAZIONI.get(nazione.casefold()) or (nazione if re.fullmatch(r"[A-Z]{3}", nazione) else None)
    return (noc, re.sub(r"\s*\b20\d\d\b", "", nome).strip()) if noc and noc != "ITA" else None


# Eventi che non sono la finale individuale assoluta: giovanili, master, squadre, paralimpici, a terra, a uomini
# e donne insieme... Le lettere francesi (S1, D1: assoluti) sono le categorie di età.
EVENTO_NO = re.compile(r"junior|jugend|jeune|youth|mix|team|mannschaft|\blag\b|SH\s?\d|para|\bVI\b|VI[SP]\b|CLF|prone|"
                       r"couch|moving|\bRT\b|standard|vitesse|rapid|\b30\b|aufgelegt|stehend auf|MEN ?/ ?WOMEN|"
                       r"veteran|master|\b(CG|CF|JG|JF|MG|MF|D2|D3|S2|S3|[PRF]\dX?)\b|25\s*m|50\s*m|300\s*m", re.I)
SIGLA_NO = re.compile(r"(MT|MTJ|MJ|WJ|60J|MW|MWJ|MIXJ?|T)$|_LAG|STA\b", re.I)


def evento(sigla, titolo):
    """("pistola"|"carabina", "M"|"W") se è la gara individuale assoluta a 10 m, altrimenti None."""
    nome = html.unescape(titolo).rsplit(" - ", 1)[-1].strip()
    codice = re.sub(r"^\d+[-_]", "", sigla)
    if EVENTO_NO.search(nome) or EVENTO_NO.search(codice.replace("-", " ").replace("_", " ")) or SIGLA_NO.search(codice):
        return None
    if not re.search(r"10\s*m", nome, re.I) and not re.match(r"[AL][PRG]|[PC]10", codice):
        return None
    # la sigla vale anche quando il titolo non dice l'arma («10m FINAL DAMAS»)
    if re.search(r"pistol", nome, re.I) or re.match(r"[AL]P|P10", codice):
        arma = "pistola"
    elif re.search(r"rifle|gewehr|carabin|riffel|gevär|luftgev", nome, re.I) or re.match(r"AR|LG|C10", codice):
        arma = "carabina"
    else:
        return None
    if re.search(r"women|damen|\bdam\b|damas|femme|frauen|kvinder|\bD1\b", nome, re.I) or re.match(r"(AP|AR|LP|LG)\d*W$", codice):
        return arma, "W"
    if re.search(r"\bmen\b|herren|\bherr\b|hombres|hommes|mænd|\bS1\b", nome, re.I) or re.match(r"(AP|AR|LP|LG)\d*M?$", codice):
        return arma, "M"
    return None


def pulito(testo):
    return re.sub(r"\s+", " ", (testo or "").replace("\u3000", " ")).strip()


def nome(cognome, resto):
    """«COGNOME Nome», come nelle classifiche ISSF."""
    cognome, resto = pulito(cognome), pulito(resto)
    if resto and resto == resto.upper() and resto != resto.lower() and len(resto) > 3:
        resto = resto.title()
    return f"{cognome} {resto}".strip()


def finale(noc, titolo, luogo, giorno, arma, sesso, atleti, chiave, fonte):
    """La finale come la vuole l'app, da [atleti] letti con leggi_finali_pdf_sius; None se non è rigiocabile.
    [chiave]: distingue le gare dello stesso Paese nell'identificativo."""
    atleti = sorted(atleti, key=lambda a: a["rank"])
    if len(atleti) != 8 or [a["rank"] for a in atleti] != list(range(1, 9)):
        return None
    if [len(a["shots"]) for a in atleti[:7]] != CONTEGGI or not all(lettore.check(a) for a in atleti[:7]):
        return None
    ottavo = atleti[7]
    if ottavo["shots"] and (len(ottavo["shots"]) != 12 or not lettore.check(ottavo)):
        return None  # senza colpi (non si è presentato) va bene: il suo posto è del tiratore
    if not all(0 <= s <= 109 for a in atleti for s in a["shots"]):
        return None

    def riga(a):
        societa = pulito(a["club"])
        if not a["shots"]:
            societa = societa.replace(" DNS", "")  # il segno dell'assente finisce in mezzo al nome della società
        societa = PREFETTURE.get(societa) or SOCIETA.get(re.sub(r"[\s.]", "", societa).casefold(), societa)
        r = {"r": a["rank"], "n": nome(a["surname"], a["first"]), "c": noc, "s": a["shots"]}
        return {**r, "cl": societa} if societa and societa != noc else r

    righe = [riga(a) for a in atleti]
    if not all(r["n"] for r in righe):
        return None
    luogo = pulito(luogo)
    return {
        "id": f"{noc}-{chiave}-{sesso}" + ("-C10" if arma == "carabina" else ""),
        "competition": f"{LUOGHI.get(luogo, luogo)} {giorno[:4]}".strip(),
        "type": titolo,
        "date": giorno,
        "gender": sesso,
        "n": noc,
        "athletes": righe[:7],
        "replaced": righe[7],
        "arma": arma,
        "fonte": fonte,
    }


def leggi(percorso, predefinito):
    try:
        return json.loads(percorso.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return predefinito


def aggiungi(nuove):
    """Aggiunge (o corregge) finali in finali_nazionali.json; ritorna quelle che prima non c'erano."""
    tutte = {f["id"]: f for f in leggi(FINALI, [])}
    colpi = {(f["n"], f["arma"], f["gender"], tuple(f["athletes"][0]["s"])): f["id"] for f in tutte.values()}
    aggiunte = []
    for f in nuove:
        gemella = colpi.get((f["n"], f["arma"], f["gender"], tuple(f["athletes"][0]["s"])))
        if gemella not in (None, f["id"]):
            continue  # la stessa finale, già presa da un'altra pagina
        if f["id"] not in tutte:
            aggiunte.append(f)
        tutte[f["id"]] = f
    ordine = sorted(tutte.values(), key=lambda f: (f["n"], f["date"], f["id"]))
    testo = "[\n" + ",\n".join(json.dumps(f, ensure_ascii=False) for f in ordine) + "\n]\n"
    if not FINALI.exists() or FINALI.read_text(encoding="utf-8") != testo:
        FINALI.write_text(testo, encoding="utf-8", newline="\n")
    return aggiunte


def leggi_pdf(contenuto):
    import pymupdf
    for pagina in pymupdf.open(stream=contenuto, filetype="pdf"):
        atleti = lettore.parse_final_page(pagina)
        if atleti:
            return atleti
    return []


def eventi(pagina):
    """Gli eventi della pagina di una gara: {sigla: nome}."""
    trovati = {html.unescape(s): html.unescape(t)
               for s, t in re.findall(r'ShootEvent=([^"&]+)"[^>]*?title="([^"]*)"', pagina)}
    for celle in controllo.sius_grid(pagina)[1]:
        if len(celle) >= 4:
            trovati.setdefault(celle[2], celle[3])
    return trovati


def classifica_finale(gara, sigla):
    """(indirizzo del PDF, giorno) della classifica della finale di un evento; None se non è ancora pubblicata."""
    documenti = issf.get(f"{controllo.SIUS}/ShootEvent.aspx?Championship={gara}"
                         f"&ShootEvent={urllib.parse.quote(sigla)}", strict=True)
    for percorso, celle in zip(*controllo.sius_grid(documenti)):
        if (percorso.lower().endswith(".pdf") and len(celle) >= 3 and celle[1] == "RankList"
                and re.fullmatch(r"finale?s?", celle[0].strip(), re.I)):
            return (f"{controllo.SIUS}/DownloadFile.aspx?Championship={gara}"
                    f"&FileName={urllib.parse.quote(percorso, safe='/')}", controllo.sius_day(celle[2]))
    return None


def elenco(pagine):
    """Le gare dell'elenco pubblico, dalle più recenti; 20 per pagina."""
    prima = issf.get(f"{controllo.SIUS}/Championships.aspx", strict=True)
    altra = re.search(r'<a class="dxp-num" href="([^"]+)">2</a>', prima)
    gare = []
    for n in range(1, pagine + 1):
        testo = prima if n == 1 else issf.get(controllo.SIUS + html.unescape(altra.group(1)).replace("page2", f"page{n}"), strict=True)
        chiavi, righe = controllo.sius_grid(testo)
        if not chiavi or len(chiavi) != len(righe):
            raise RuntimeError(f"elenco SIUS non riconosciuto (pagina {n})")
        gare += [{"id": k.lower(), "start": r[0], "name": r[1], "place": r[2], "nation": r[3] if len(r) > 3 else ""}
                 for k, r in zip(chiavi, righe) if controllo.GUID.fullmatch(k) and len(r) >= 3]
        if altra is None:
            break
    return gare


def cerca(pagine=2, log=print, tempo=600):
    """Guarda le gare recenti e aggiunge le finali nazionali nuove; ritorna quelle aggiunte."""
    inizio, oggi = time.time(), date.today()
    stato = leggi(STATO, {})
    nuove, aggiunte = [], []
    try:
        _guarda(elenco(pagine), stato, nuove, log, lambda: time.time() - inizio > tempo, oggi)
    finally:  # se il sito smette di rispondere a metà, quello che è già letto non si perde
        aggiunte += aggiungi(nuove)
        STATO.write_text(json.dumps(stato, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return aggiunte


def _guarda(gare, stato, nuove, log, scaduto, oggi):
    for gara in gare:
        riconosciuta = campionato(gara)
        fatto = stato.get(gara["id"], {})
        if riconosciuta is None or fatto.get("chiusa"):
            continue
        if scaduto():
            log("tempo finito: il resto alla prossima volta")
            break
        noc, titolo = riconosciuta
        log(f"{noc} {gara['start']} {gara['name']} ({gara['place']})")
        pagina = issf.get(f"{controllo.SIUS}/Events.aspx?Championship={gara['id']}", strict=True)
        fatti = set(fatto.get("eventi", []))
        for sigla, nome_evento in eventi(pagina).items():
            tipo = evento(sigla, nome_evento)
            if tipo is None or sigla in fatti:
                continue
            documento = classifica_finale(gara["id"], sigla)
            if documento is None:
                continue
            url, giorno = documento
            giorno = giorno or controllo.sius_day(gara["start"])
            f = finale(noc, titolo, gara["place"], giorno.isoformat(), *tipo,
                       leggi_pdf(issf.get(url, strict=True, binary=True)), gara["id"][:8], url)
            log(f"   {sigla}: {'finale letta' if f else 'finale non rigiocabile'}")
            if f:  # se non si legge si riprova finché la gara è recente: può uscire una classifica corretta
                fatti.add(sigla)
                nuove.append(f)
        partenza = controllo.sius_day(gara["start"])
        stato[gara["id"]] = {"gara": pulito(gara["name"]), "eventi": sorted(fatti),
                             "chiusa": partenza is not None and oggi - partenza > CHIUSA}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pagine", type=int, default=2)
    ap.add_argument("--tempo", type=int, default=600, help="secondi al massimo")
    a = ap.parse_args()
    sys.stdout.reconfigure(errors="replace")
    print("Aggiunte:", [f["id"] for f in cerca(a.pagine, tempo=a.tempo)])
