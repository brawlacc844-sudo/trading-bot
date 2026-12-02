"""Bot di trading VIRTUALE - VERSIONE 2.

Cosa fa ogni ora:
1. legge i prezzi e lo storico reale da Kraken (gratis, nessun conto necessario)
2. analizza ogni cripto (trend, slancio, RSI, volatilita') e le da' un punteggio da -1 a +1
3. decide da solo se comprare, vendere o non fare niente, rispettando le regole di sicurezza
4. scrive ogni decisione in italiano nel file diario.md e lo stato in riepilogo.md

I soldi sono tutti VIRTUALI: il bot non e' collegato a nessun conto.
"""
import json
import math
import os
import urllib.request
from datetime import datetime, timezone

# ---------------- IMPOSTAZIONI (le puoi cambiare) ----------------
SALDO_INIZIALE = 30.0        # euro virtuali iniziali
GIORNI_PROVA = 30            # durata della prova
SOGLIA_META = 0.50           # non scendere sotto il 50% del saldo iniziale...
MARGINE_ECCEZIONE = 0.30     # ...salvo eccezione, fino a un massimo di -30% di quella meta'
COMMISSIONE = 0.004          # 0,4% per operazione (come Kraken)
SLIPPAGE = 0.001             # 0,1% di scarto sul prezzo, per realismo
MONETE = {"BTC": "XBTEUR", "ETH": "ETHEUR", "SOL": "SOLEUR", "ADA": "ADAEUR", "XRP": "XRPEUR"}

SCENARIO_CROLLO = 0.20       # il bot si chiede sempre: "e se una cripto perdesse il 20%?"
MAX_PER_MONETA = 0.35        # al massimo il 35% del saldo su una sola cripto
MAX_INVESTITO = 0.80         # al massimo l'80% del saldo investito (il resto resta in contanti)
MIN_ORDINE = 2.0             # niente operazioni sotto i 2 euro
STOP_TRAILING = 0.08         # vendi se il prezzo cala dell'8% dal massimo raggiunto
SOGLIA_ACQUISTO = 0.35       # punteggio minimo per comprare
SOGLIA_ECCEZIONE = 0.75      # punteggio minimo per l'eccezione (sforare la meta')
SOGLIA_VENDITA = -0.25       # sotto questo punteggio si vende tutto
# -----------------------------------------------------------------

FILE_STATO = "stato.json"
FILE_PREZZI = "prezzi.csv"
FILE_DIARIO = "diario.md"
FILE_RIEPILOGO = "riepilogo.md"
API = "https://api.kraken.com/0/public"


def ora():
    return datetime.now(timezone.utc)


# ---------------- DATI DA KRAKEN ----------------
def chiedi(url):
    with urllib.request.urlopen(url, timeout=20) as risposta:
        dati = json.load(risposta)
    if dati.get("error"):
        raise RuntimeError(str(dati["error"]))
    return dati["result"]


def leggi_prezzo(coppia):
    risultato = chiedi(f"{API}/Ticker?pair={coppia}")
    return float(list(risultato.values())[0]["c"][0])


def leggi_chiusure(coppia):
    """Prezzi di chiusura orari (ultimi ~30 giorni), senza l'ora ancora in corso."""
    risultato = chiedi(f"{API}/OHLC?pair={coppia}&interval=60")
    righe = [v for k, v in risultato.items() if k != "last"][0]
    return [float(r[4]) for r in righe[:-1]]


# ---------------- ANALISI ----------------
def media(v, n):
    return sum(v[-n:]) / n


def rsi(v, n=14):
    diffe = [v[i] - v[i - 1] for i in range(len(v) - n, len(v))]
    su = sum(d for d in diffe if d > 0) / n
    giu = sum(-d for d in diffe if d < 0) / n
    if giu == 0:
        return 100.0
    return 100 - 100 / (1 + su / giu)


def volatilita_giornaliera(v):
    r = [v[i] / v[i - 1] - 1 for i in range(len(v) - 48, len(v))]
    m = sum(r) / len(r)
    dev = math.sqrt(sum((x - m) ** 2 for x in r) / len(r))
    return dev * math.sqrt(24)


def limita(x, a=-1.0, b=1.0):
    return max(a, min(b, x))


def analizza(c):
    """Da' un punteggio da -1 (molto debole) a +1 (molto forte) a una cripto."""
    if len(c) < 200:
        return None
    trend = media(c, 24) / media(c, 168) - 1
    slancio = c[-1] / c[-25] - 1
    forza = rsi(c)
    vol = volatilita_giornaliera(c)

    s_trend = limita(trend / 0.03)
    s_slancio = limita(slancio / 0.05)
    if forza >= 75:
        s_rsi = -0.8
    elif forza >= 65:
        s_rsi = -0.2
    elif forza >= 45:
        s_rsi = 0.4
    elif forza >= 30:
        s_rsi = 0.0
    else:
        s_rsi = 0.2
    volatile = vol > 0.07
    penalita = 0.2 if volatile else 0.0

    punteggio = limita(0.45 * s_trend + 0.35 * s_slancio + 0.20 * s_rsi - penalita)
    accordo = sum(1 for s in (s_trend, s_slancio, s_rsi) if s > 0)
    testo = (
        f"trend {'rialzista' if trend > 0 else 'ribassista'} ({trend * 100:+.1f}%), "
        f"ultime 24h {slancio * 100:+.1f}%, RSI {forza:.0f}, "
        f"oscillazione giornaliera {vol * 100:.1f}%"
        + (" (troppo nervosa)" if volatile else "")
    )
    return {"score": punteggio, "accordo": accordo, "volatile": volatile, "testo": testo}


# ---------------- STATO E DIARIO ----------------
def carica_stato(adesso):
    stato = {}
    if os.path.exists(FILE_STATO):
        with open(FILE_STATO, encoding="utf-8") as f:
            stato = json.load(f)
    predefiniti = {
        "saldo_iniziale": SALDO_INIZIALE,
        "contanti": SALDO_INIZIALE,
        "monete": {},
        "inizio": adesso.isoformat(),
        "minimo": None,
        "n_operazioni": 0,
        "n_eccezioni": 0,
        "ultimo_giorno": "",
        "chiusa": False,
    }
    for chiave, valore in predefiniti.items():
        stato.setdefault(chiave, valore)
    return stato


def salva_stato(stato):
    with open(FILE_STATO, "w", encoding="utf-8") as f:
        json.dump(stato, f, indent=2, ensure_ascii=False)


def scrivi_diario(testo):
    nuovo = not os.path.exists(FILE_DIARIO)
    with open(FILE_DIARIO, "a", encoding="utf-8") as f:
        if nuovo:
            f.write("# Diario del bot\n\n")
        f.write(testo + "\n")


def valore_posizioni(stato, prezzi):
    totale = 0.0
    for nome, pos in stato["monete"].items():
        totale += pos["qty"] * prezzi.get(nome, pos.get("ultimo_prezzo", 0.0))
    return totale


def valore_totale(stato, prezzi):
    return stato["contanti"] + valore_posizioni(stato, prezzi)


def zona_di(equity, pavimento, limite):
    if equity <= limite + 1e-9:
        return "limite"
    if equity <= pavimento:
        return "sotto la meta'"
    return "normale"


# ---------------- OPERAZIONI VIRTUALI ----------------
def vendi(stato, nome, frazione, prezzo, motivo, adesso):
    pos = stato["monete"][nome]
    if frazione < 0.999 and pos["qty"] * prezzo * (1 - frazione) < 1.0:
        frazione = 1.0
    qty = pos["qty"] * frazione
    incasso = qty * prezzo * (1 - SLIPPAGE) * (1 - COMMISSIONE)
    costo_parte = pos["costo"] * frazione
    stato["contanti"] += incasso
    stato["n_operazioni"] += 1
    esito = incasso - costo_parte
    if frazione >= 0.999:
        del stato["monete"][nome]
        quanto = "tutto"
    else:
        pos["qty"] -= qty
        pos["costo"] -= costo_parte
        quanto = f"il {frazione * 100:.0f}%"
    scrivi_diario(
        f"- **{adesso:%Y-%m-%d %H:%M} UTC - VENDITA di {nome}**: vendo {quanto} ({incasso:.2f}€ incassati, "
        f"{'guadagno' if esito >= 0 else 'perdita'} di {abs(esito):.2f}€ su questa parte). Perche': {motivo}"
    )


def compra(stato, nome, euro, prezzo, motivo, adesso, eccezione, caduta_peggiore):
    qty = (euro * (1 - COMMISSIONE)) / (prezzo * (1 + SLIPPAGE))
    stato["contanti"] -= euro
    stato["n_operazioni"] += 1
    pos = stato["monete"].setdefault(nome, {"qty": 0.0, "costo": 0.0, "max_prezzo": prezzo})
    pos["qty"] += qty
    pos["costo"] += euro
    pos["max_prezzo"] = max(pos["max_prezzo"], prezzo)
    pos["ultimo_prezzo"] = prezzo
    etichetta = "ACQUISTO IN ECCEZIONE" if eccezione else "ACQUISTO"
    if eccezione:
        stato["n_eccezioni"] += 1
    scrivi_diario(
        f"- **{adesso:%Y-%m-%d %H:%M} UTC - {etichetta} di {nome}**: spendo {euro:.2f}€. Perche': {motivo}. "
        f"Prudenza: se {nome} e le altre cripto crollassero subito del {SCENARIO_CROLLO * 100:.0f}%, "
        f"il saldo scenderebbe a circa {caduta_peggiore:.2f}€."
        + (" Sto usando l'ECCEZIONE perche' il segnale e' fortissimo e tutti gli indicatori concordano." if eccezione else "")
    )


# ---------------- PROGRAMMA PRINCIPALE ----------------
def scrivi_riepilogo(stato, prezzi, analisi, adesso, giorno_n, zona):
    equity = valore_totale(stato, prezzi)
    ini = stato["saldo_iniziale"]
    righe = [
        "# Riepilogo del bot (VIRTUALE)",
        "",
        f"Aggiornato: {adesso:%Y-%m-%d %H:%M} UTC - giorno {min(giorno_n, GIORNI_PROVA)} di {GIORNI_PROVA}",
        "",
        f"- **Valore totale: {equity:.2f}€** (partenza {ini:.2f}€, {(equity / ini - 1) * 100:+.1f}%)",
        f"- Contanti: {stato['contanti']:.2f}€",
        f"- Zona di sicurezza: {zona} (meta' = {ini * SOGLIA_META:.2f}€, limite assoluto = "
        f"{ini * SOGLIA_META * (1 - MARGINE_ECCEZIONE):.2f}€)",
        f"- Operazioni fatte: {stato['n_operazioni']} (di cui in eccezione: {stato['n_eccezioni']})",
        "",
        "## Cosa possiedo",
    ]
    if stato["monete"]:
        for nome, pos in stato["monete"].items():
            valore = pos["qty"] * prezzi.get(nome, pos.get("ultimo_prezzo", 0.0))
            righe.append(f"- {nome}: valgono {valore:.2f}€ (pagati {pos['costo']:.2f}€, {valore - pos['costo']:+.2f}€)")
    else:
        righe.append("- Niente: tutto in contanti.")
    righe += ["", "## Punteggi di oggi (da -1 a +1)"]
    for nome, a in sorted(analisi.items(), key=lambda x: -x[1]["score"]):
        righe.append(f"- {nome}: {a['score']:+.2f} - {a['testo']}")
    with open(FILE_RIEPILOGO, "w", encoding="utf-8") as f:
        f.write("\n".join(righe) + "\n")


def main():
    adesso = ora()
    stato = carica_stato(adesso)
    ini = stato["saldo_iniziale"]
    pavimento = ini * SOGLIA_META
    limite = pavimento * (1 - MARGINE_ECCEZIONE)

    prezzi, chiusure = {}, {}
    for nome, coppia in MONETE.items():
        try:
            chiusure[nome] = leggi_chiusure(coppia)
            try:
                prezzi[nome] = leggi_prezzo(coppia)
            except Exception:
                prezzi[nome] = chiusure[nome][-1]
        except Exception as errore:
            scrivi_diario(f"- {adesso:%Y-%m-%d %H:%M} UTC: non riesco a leggere {nome} ({errore}).")
    if not prezzi:
        scrivi_diario(f"- {adesso:%Y-%m-%d %H:%M} UTC: nessun dato disponibile, salto questo giro.")
        return

    nuovo_file = not os.path.exists(FILE_PREZZI)
    with open(FILE_PREZZI, "a", encoding="utf-8") as f:
        if nuovo_file:
            f.write("data_utc,moneta,prezzo_eur\n")
        for nome, prezzo in prezzi.items():
            f.write(f"{adesso:%Y-%m-%d %H:%M},{nome},{prezzo}\n")

    for nome, pos in stato["monete"].items():
        if nome in prezzi:
            pos["ultimo_prezzo"] = prezzi[nome]
            pos["max_prezzo"] = max(pos["max_prezzo"], prezzi[nome])

    analisi = {n: a for n, a in ((n, analizza(c)) for n, c in chiusure.items()) if a}
    inizio = datetime.fromisoformat(stato["inizio"])
    giorni = (adesso - inizio).total_seconds() / 86400
    giorno_n = int(giorni) + 1

    equity = valore_totale(stato, prezzi)
    stato["minimo"] = equity if stato["minimo"] is None else min(stato["minimo"], equity)
    zona = zona_di(equity, pavimento, limite)

    # ---- fine della prova ----
    if giorni >= GIORNI_PROVA:
        if not stato["chiusa"]:
            stato["chiusa"] = True
            scrivi_diario(
                f"\n## FINE DELLA PROVA DI {GIORNI_PROVA} GIORNI\n"
                f"- Partenza: {ini:.2f}€ - Arrivo: {equity:.2f}€ ({(equity / ini - 1) * 100:+.1f}%)\n"
                f"- Punto piu' basso toccato: {stato['minimo']:.2f}€\n"
                f"- Operazioni: {stato['n_operazioni']} (in eccezione: {stato['n_eccezioni']})\n"
                f"- Il bot ora non fa piu' operazioni. Valuta tu se continuare.\n"
            )
        scrivi_riepilogo(stato, prezzi, analisi, adesso, giorno_n, zona)
        salva_stato(stato)
        return

    # ---- VENDITE ----
    for nome in list(stato["monete"]):
        if nome not in prezzi:
            continue
        pos = stato["monete"][nome]
        prezzo = prezzi[nome]
        a = analisi.get(nome)
        if prezzo <= pos["max_prezzo"] * (1 - STOP_TRAILING):
            vendi(stato, nome, 1.0, prezzo,
                  f"il prezzo e' sceso piu' dell'{STOP_TRAILING * 100:.0f}% dal massimo raggiunto: freno di sicurezza per non perdere di piu'", adesso)
        elif a and a["score"] <= SOGLIA_VENDITA:
            vendi(stato, nome, 1.0, prezzo, f"il segnale e' diventato molto debole ({a['score']:+.2f}): {a['testo']}", adesso)

    equity = valore_totale(stato, prezzi)
    zona = zona_di(equity, pavimento, limite)
    if zona == "limite":
        in_mano = {n: analisi[n]["score"] for n in stato["monete"] if n in analisi}
        if in_mano:
            peggiore = min(in_mano, key=in_mano.get)
            if in_mano[peggiore] < 0:
                vendi(stato, peggiore, 0.5, prezzi[peggiore],
                      f"sono al limite di sicurezza ({equity:.2f}€): tra quelle che ho, {peggiore} e' la meno promettente "
                      f"({in_mano[peggiore]:+.2f}: {analisi[peggiore]['testo']}), ne vendo meta'", adesso)

    # ---- ACQUISTI ----
    equity = valore_totale(stato, prezzi)
    zona = zona_di(equity, pavimento, limite)
    if zona != "limite":
        candidate = sorted(
            [(n, a) for n, a in analisi.items() if a["score"] >= SOGLIA_ACQUISTO and n in prezzi],
            key=lambda x: -x[1]["score"],
        )
        acquisti = 0
        for nome, a in candidate:
            if acquisti >= 2:
                break
            equity = valore_totale(stato, prezzi)
            valore_inv = valore_posizioni(stato, prezzi)
            valore_mia = stato["monete"].get(nome, {}).get("qty", 0.0) * prezzi[nome]
            rischio = SCENARIO_CROLLO * valore_inv
            eccez_ok = a["score"] >= SOGLIA_ECCEZIONE and a["accordo"] == 3 and not a["volatile"]
            cap_norm = (equity - rischio - pavimento) / SCENARIO_CROLLO
            cap_ecc = (equity - rischio - limite) / SCENARIO_CROLLO
            cap_rischio = max(cap_norm, cap_ecc) if eccez_ok else cap_norm
            euro = min(
                cap_rischio,
                MAX_PER_MONETA * equity - valore_mia,
                MAX_INVESTITO * equity - valore_inv,
                stato["contanti"],
            )
            if euro < MIN_ORDINE:
                continue
            usa_eccezione = euro > cap_norm + 1e-9
            caduta = equity - SCENARIO_CROLLO * (valore_inv + euro)
            compra(stato, nome, euro, prezzi[nome],
                   f"punteggio {a['score']:+.2f} (soglia {SOGLIA_ACQUISTO}): {a['testo']}",
                   adesso, usa_eccezione, caduta)
            acquisti += 1

    # ---- RIEPILOGO GIORNALIERO ----
    equity = valore_totale(stato, prezzi)
    zona = zona_di(equity, pavimento, limite)
    stato["minimo"] = min(stato["minimo"], equity)
    oggi = f"{adesso:%Y-%m-%d}"
    if stato["ultimo_giorno"] != oggi:
        stato["ultimo_giorno"] = oggi
        if analisi:
            migliore = max(analisi, key=lambda n: analisi[n]["score"])
            peggiore = min(analisi, key=lambda n: analisi[n]["score"])
            nota = (f"la piu' forte e' {migliore} ({analisi[migliore]['score']:+.2f}), "
                    f"la piu' debole {peggiore} ({analisi[peggiore]['score']:+.2f})")
        else:
            nota = "storico insufficiente per analizzare"
        scrivi_diario(
            f"\n### Giorno {giorno_n}/{GIORNI_PROVA} ({oggi})\n"
            f"- Valore totale {equity:.2f}€ ({(equity / ini - 1) * 100:+.1f}% rispetto a {ini:.2f}€), contanti {stato['contanti']:.2f}€, "
            f"zona di sicurezza: {zona}. Mercato: {nota}.\n"
        )

    scrivi_riepilogo(stato, prezzi, analisi, adesso, giorno_n, zona)
    salva_stato(stato)


if __name__ == "__main__":
    main()
