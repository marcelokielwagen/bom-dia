"""Le o radar do RainViewer e grava chuva.json com o aviso "chuva chega em X min" de cada cidade.

Mesma conta que a pagina faz (secao "Chuva agora" do index.html): mede para onde a chuva
anda nos ultimos 30 minutos e projeta ate a cidade. O widget do iPhone (Scriptable) le este arquivo.
Roda sozinho no GitHub (Actions) a cada 10 minutos. Precisa de numpy e pillow.
Uso local: python -I scripts/chuva.py chuva.json
"""
import io
import json
import math
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

CIDADES = {
    "blumenau": {"nome": "Blumenau", "lat": -26.9194, "lon": -49.0661},
    "bc": {"nome": "Balneário Camboriú", "lat": -26.9906, "lon": -48.6348},
}
Z, T, MET, LIM = 7, 256, 128, 15      # zoom do radar, tamanho do tile, meia-janela (px), dBZ minimo de chuva
NOME = ["sem chuva", "chuva fraca", "chuva moderada", "chuva forte", "chuva muito forte"]
DIRS = ["Leste", "Sudeste", "Sul", "Sudoeste", "Oeste", "Noroeste", "Norte", "Nordeste"]


def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "BomDia-chuva/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def mundo(lat, lon):
    n = T * (1 << Z)
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def janela(c):
    wx, wy = mundo(c["lat"], c["lon"])
    ox, oy = math.floor(wx) - MET, math.floor(wy) - MET
    tiles = [(tx, ty) for ty in range(oy // T, (oy + 2 * MET - 1) // T + 1)
             for tx in range(ox // T, (ox + 2 * MET - 1) // T + 1)]
    return {"ox": ox, "oy": oy, "cx": wx - ox, "cy": wy - oy, "tiles": tiles}


def ler_dbz(host, quadro, J):
    """Quadro -> matriz de dBZ (esquema preto e branco do RainViewer: cinza = dBZ + 32)."""
    tela = Image.new("RGBA", (2 * MET, 2 * MET), (0, 0, 0, 0))
    for tx, ty in J["tiles"]:
        png = baixar(f"{host}{quadro['path']}/{T}/{Z}/{tx}/{ty}/0/0_0.png")
        tela.paste(Image.open(io.BytesIO(png)).convert("RGBA"), (tx * T - J["ox"], ty * T - J["oy"]))
    a = np.asarray(tela, dtype=np.float32)
    return np.where(a[:, :, 3] < 128, -32.0, a[:, :, 0] - 32.0)


def deslocamento(novo, velho, gx=0, gy=0, S=16):
    """Quanto a chuva andou entre dois quadros (px): o deslocamento perto do palpite que mais combina."""
    R, c = 80, MET
    f = lambda m: np.where(m >= LIM, m, 0.0)
    a = f(novo[c - R:c + R:2, c - R:c + R:2])
    if (a > 0).sum() < 40:
        return None
    fv = f(velho)
    cand = [(dx, dy) for dy in range(gy - S, gy + S + 1) for dx in range(gx - S, gx + S + 1)
            if abs(dx) + R < MET - 1 and abs(dy) + R < MET - 1]
    cand.sort(key=lambda p: math.hypot(p[0] - gx, p[1] - gy))
    melhor, bx, by = math.inf, gx, gy
    for dx, dy in cand:
        e = np.abs(a - fv[c - R - dy:c + R - dy:2, c - R - dx:c + R - dx:2]).sum()
        if e < melhor - 1e-6:
            melhor, bx, by = e, dx, dy
    return bx, by


def amostra(m, x, y):
    xi, yi, r = round(x), round(y), 2
    if xi < r or yi < r or xi >= 2 * MET - r or yi >= 2 * MET - r:
        return None
    return float(m[yi - r:yi + r + 1, xi - r:xi + r + 1].max())


def nivel(d):
    return 0 if d < LIM else 1 if d < 25 else 2 if d < 35 else 3 if d < 45 else 4


def hm(m):
    return f"{m} min" if m < 60 else f"{m // 60}h" + (f"{m % 60:02d}" if m % 60 else "")


def analisar(mats, J, c):
    n = len(mats) - 1
    ult = mats[n]
    vx = vy = 0.0
    movel = False
    pares = []
    for k in range(n, 0, -1):
        if len(pares) >= 3:
            break
        if mats[k] is not None and mats[k - 1] is not None:
            r = deslocamento(mats[k], mats[k - 1])
            if r:
                pares.append(r)
    if pares:
        ok = [r for r in pares if math.hypot(r[0] - pares[0][0], r[1] - pares[0][1]) <= 3]
        vx, vy, movel = sum(r[0] for r in ok) / len(ok), sum(r[1] for r in ok) / len(ok), True
        if n >= 3 and mats[n - 3] is not None:
            r = deslocamento(ult, mats[n - 3], round(vx * 3), round(vy * 3), 4)
            if r:
                vx, vy = r[0] / 3, r[1] / 3
    serie, limite = [], None
    for t in range(0, 121, 5):
        d = amostra(ult, J["cx"] - vx * t / 10, J["cy"] - vy * t / 10)
        if d is None:
            limite = t
            break
        serie.append(d)
    eco = int((ult[::3, ::3] >= LIM).sum())
    km = 40075.016 * math.cos(math.radians(c["lat"])) / (T * (1 << Z))
    vel = math.hypot(vx, vy) * km * 6
    rumo = DIRS[round(((math.degrees(math.atan2(vy, vx)) + 360) % 360) / 45) % 8]
    return serie, limite, eco, movel, vel, rumo


def texto(serie, limite, eco, movel, vel, rumo):
    niv = [nivel(d) for d in serie]
    desloca = movel and vel >= 3
    mx = lambda de, ate: max([0] + niv[de // 5: ate // 5 + 1])
    estado, minutos, intens, duracao, curto, det = None, None, 0, None, "", ""
    if niv[0] > 0:
        fim = next((i * 5 for i in range(1, len(niv) - 1) if niv[i] == 0 and niv[i + 1] == 0), None)
        estado, intens = "chovendo", niv[0]
        if fim is None:
            frase = f"🌧️ Chovendo agora ({NOME[niv[0]]}), " + ("sem previsão de parar" if limite else "sem sinal de parar nas próximas 2 h")
            curto = "Sem sinal de parar"
        else:
            minutos = max(5, round(fim / 5) * 5)
            intens = mx(0, fim)
            frase = f"🌧️ Chovendo agora — deve parar em ~{hm(minutos)}"
            curto = f"Para em ~{hm(minutos)}"
            det = f"Mais forte nesse período: {NOME[intens]}."
        titulo = "Chovendo agora"
    else:
        ini = next((i for i, x in enumerate(niv) if x > 0), -1)
        if ini > 0:
            fim = ini
            while fim < len(niv) - 1 and not (niv[fim] == 0 and niv[fim + 1] == 0):
                fim += 1
            estado, minutos, intens = "chega", ini * 5, mx(ini * 5, min(fim * 5, 120))
            duracao = None if fim >= len(niv) - 1 else max(10, (fim - ini) * 5)
            frase = f"🌦️ Chuva chega em ~{hm(minutos)}"
            det = (f"Deve ser {NOME[intens]}, e continuar além das próximas 2 h." if duracao is None
                   else f"Deve ser {NOME[intens]}, por uns {hm(duracao)}.")
            titulo = f"Chuva em ~{hm(minutos)}"
            curto = NOME[intens].capitalize() + (f" · ~{hm(duracao)}" if duracao else "")
        elif eco == 0:
            estado, titulo, curto = "seca", "Sem chuva", "Nada no radar (~140 km)"
            frase, det = "😎 Sem chuva num raio de ~140 km", "Nenhum eco de chuva no radar agora."
        elif not desloca:
            estado, titulo, curto = "seca", "Sem chuva agora", "Chuva na região, sem rumo daqui"
            frase, det = "🌤️ Sem chuva aqui agora", "Há chuva na região, mas sem rumo definido para a cidade."
        else:
            estado, titulo, curto = "seca", "Sem chuva em 2 h", "Chuva na região não chega aqui"
            frase = "😎 Sem chuva prevista nas próximas 2 horas"
            det = "Há chuva na região, mas ela não deve chegar aqui nesse período."
    if desloca:
        det += (" " if det else "") + f"Chuva da região se move para {rumo} a ~{(round(vel / 5) * 5) or 5} km/h."
    if limite is not None and limite < 120:
        det += f" Previsão confiável até ~{hm(limite)}."
    return {"estado": estado, "minutos": minutos, "intensidade": intens, "intensidade_nome": NOME[intens],
            "duracao_min": duracao, "titulo": titulo, "curto": curto, "frase": frase, "detalhe": det,
            "tira": [max(niv[b * 2:b * 2 + 2]) if niv[b * 2:b * 2 + 2] else None for b in range(12)]}


def main():
    saida = Path(sys.argv[1] if len(sys.argv) > 1 else "chuva.json")
    mapa = json.loads(baixar("https://api.rainviewer.com/public/weather-maps.json"))
    host, quadros = mapa["host"], mapa["radar"]["past"][-4:]
    resultado = {"atualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "radar_unix": quadros[-1]["time"], "cidades": {}}
    for chave, c in CIDADES.items():
        J = janela(c)
        mats = []
        for q in quadros:
            try:
                mats.append(ler_dbz(host, q, J))
            except Exception as e:
                print(f"{chave}: quadro {q['time']} falhou ({e})", file=sys.stderr)
                mats.append(None)
        if mats[-1] is None:
            print(f"{chave}: sem quadro recente, pulando", file=sys.stderr)
            continue
        r = texto(*analisar(mats, J, c))
        r["nome"] = c["nome"]
        resultado["cidades"][chave] = r
        print(chave, "->", r["titulo"], "/", r["curto"])
    if not resultado["cidades"]:
        raise SystemExit("Nenhuma cidade calculada; mantendo o arquivo antigo")
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
