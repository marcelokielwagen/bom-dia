"""Le os boletins do aeroporto de Navegantes (SBNF) e grava metar.json, usado pela pagina em Balneario Camboriu:
o METAR (medido agora) e o TAF (previsao da aviacao para as proximas ~24 h).

Se um dos servicos falhar, grava so o outro e sai sem erro: a pagina deixa de mostrar aquela linha.
Uso: python -I scripts/metar.py pasta_de_saida
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

BASE = "https://aviationweather.gov/api/data/"
NOS_PARA_KMH = 1.852


def baixar(caminho):
    req = urllib.request.Request(BASE + caminho, headers={"User-Agent": "bom-dia/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def medido():
    m = max(baixar("metar?ids=SBNF&format=json&hours=3"), key=lambda x: x["obsTime"])
    vento = m.get("wspd")
    return {"hora": int(m["obsTime"]), "temp": round(float(m["temp"])),
            "vento_kmh": None if vento is None else round(float(vento) * NOS_PARA_KMH),
            # graus de onde o vento vem; None quando o boletim diz "variavel"
            "vento_graus": m["wdir"] if isinstance(m.get("wdir"), int) else None}


def tipo_chuva(wx):
    if "TS" in wx:
        return "trovoada"
    if re.search("RA|SH", wx):
        return "chuva"
    return "garoa" if "DZ" in wx else None


def periodos(fcsts):
    """Trechos do TAF com chuva. TEMPO e PROB sao "possivel"; o resto e "previsto"."""
    saida, atual = [], ""
    for f in fcsts:
        mudanca, wx = f.get("fcstChange"), f.get("wxString")
        passageiro = mudanca in ("TEMPO", "PROB") or bool(f.get("probability"))
        if not passageiro:
            # um BECMG que so muda o vento mantem o tempo anterior; "NSW" (fim do fenomeno) limpa
            atual = wx if wx or mudanca != "BECMG" else atual
            wx = atual
        tipo = tipo_chuva(wx or "")
        if tipo:
            saida.append({"de": f["timeFrom"], "ate": f["timeTo"], "tipo": tipo, "possivel": passageiro,
                          "perto": "VC" in wx})
    return sorted(saida, key=lambda p: p["de"])


def previsao():
    t = baixar("taf?ids=SBNF&format=json")[0]
    temps = {x["maxOrMin"]: x["surfaceTemp"] for f in t["fcsts"] for x in (f.get("temp") or [])}
    return {"de": t["validTimeFrom"], "ate": t["validTimeTo"], "min": temps.get("MIN"), "max": temps.get("MAX"),
            "chuva": periodos(t["fcsts"])}


def main():
    pasta = Path(sys.argv[1])
    dados = {}
    try:
        dados = medido()
    except Exception as e:
        print("METAR indisponivel:", e)
    try:
        dados["taf"] = previsao()
    except Exception as e:
        print("TAF indisponivel:", e)
    if not dados:
        return
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "metar.json").write_text(json.dumps(dados), encoding="utf-8", newline="\n")
    print("metar:", dados)


if __name__ == "__main__":
    main()
