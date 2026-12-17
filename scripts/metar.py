"""Le o ultimo boletim METAR do aeroporto de Navegantes (SBNF) e grava metar.json,
usado pela pagina em Balneario Camboriu ("Medido em Navegantes as ...").

Se o servico falhar, nao grava nada e sai sem erro: a pagina so deixa de mostrar a linha.
Uso: python -I scripts/metar.py pasta_de_saida
"""
import json
import sys
import urllib.request
from pathlib import Path

URL = "https://aviationweather.gov/api/data/metar?ids=SBNF&format=json&hours=3"
NOS_PARA_KMH = 1.852


def main():
    pasta = Path(sys.argv[1])
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "bom-dia/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            m = max(json.load(r), key=lambda x: x["obsTime"])
        vento = m.get("wspd")
        dados = {"hora": int(m["obsTime"]), "temp": round(float(m["temp"])),
                 "vento_kmh": None if vento is None else round(float(vento) * NOS_PARA_KMH),
                 # graus de onde o vento vem; None quando o boletim diz "variavel"
                 "vento_graus": m["wdir"] if isinstance(m.get("wdir"), int) else None}
    except Exception as e:
        print("METAR indisponivel:", e)
        return
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "metar.json").write_text(json.dumps(dados), encoding="utf-8", newline="\n")
    print("metar:", dados)


if __name__ == "__main__":
    main()
