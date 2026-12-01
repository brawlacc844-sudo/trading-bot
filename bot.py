"""Bot di trading virtuale - VERSIONE 1: legge i prezzi reali, tiene il saldo virtuale
e scrive un diario. Ancora NON compra e NON vende (arriva nei prossimi passi)."""
import json
import os
import urllib.request
from datetime import datetime, timezone

SALDO_INIZIALE = 30.0
MONETE = {"BTC": "XBTEUR", "ETH": "ETHEUR", "SOL": "SOLEUR", "ADA": "ADAEUR", "XRP": "XRPEUR"}
FILE_STATO = "stato.json"
FILE_PREZZI = "prezzi.csv"
FILE_DIARIO = "diario.md"


def leggi_prezzo(coppia):
    url = f"https://api.kraken.com/0/public/Ticker?pair={coppia}"
    with urllib.request.urlopen(url, timeout=20) as risposta:
        dati = json.load(risposta)
    if dati.get("error"):
        raise RuntimeError(str(dati["error"]))
    info = list(dati["result"].values())[0]
    return float(info["c"][0])


def carica_stato():
    if os.path.exists(FILE_STATO):
        with open(FILE_STATO, encoding="utf-8") as f:
            return json.load(f)
    return {"saldo_iniziale": SALDO_INIZIALE, "contanti": SALDO_INIZIALE, "monete": {}}


def salva_stato(stato):
    with open(FILE_STATO, "w", encoding="utf-8") as f:
        json.dump(stato, f, indent=2, ensure_ascii=False)


def scrivi_diario(testo):
    nuovo = not os.path.exists(FILE_DIARIO)
    with open(FILE_DIARIO, "a", encoding="utf-8") as f:
        if nuovo:
            f.write("# Diario del bot\n\n")
        f.write(testo + "\n")


def main():
    adesso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    stato = carica_stato()

    prezzi = {}
    for nome, coppia in MONETE.items():
        try:
            prezzi[nome] = leggi_prezzo(coppia)
        except Exception as errore:
            scrivi_diario(f"- {adesso} UTC: non sono riuscito a leggere il prezzo di {nome} ({errore})")

    if not prezzi:
        scrivi_diario(f"- {adesso} UTC: nessun prezzo disponibile, salto questo giro.")
        return

    nuovo_file = not os.path.exists(FILE_PREZZI)
    with open(FILE_PREZZI, "a", encoding="utf-8") as f:
        if nuovo_file:
            f.write("data_utc,moneta,prezzo_eur\n")
        for nome, prezzo in prezzi.items():
            f.write(f"{adesso},{nome},{prezzo}\n")

    valore = stato["contanti"]
    for nome, quantita in stato["monete"].items():
        if nome in prezzi:
            valore += quantita * prezzi[nome]

    salva_stato(stato)
    elenco = ", ".join(f"{n} {p:.2f}€" for n, p in prezzi.items())
    scrivi_diario(f"- {adesso} UTC: valore totale {valore:.2f}€ (contanti {stato['contanti']:.2f}€). Prezzi: {elenco}. Nessuna operazione.")


if __name__ == "__main__":
    main()
