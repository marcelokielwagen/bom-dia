"""Le o radar do RainViewer e grava, para uma area de ~840 km em volta de Blumenau, a previsao de
chuva das proximas 2 horas numa grade de pontos (um a cada ~4 km). O widget do iPhone (Scriptable)
descobre onde voce esta e le o ponto mais proximo.

Mesma conta da secao "Chuva agora" do index.html: mede para onde a chuva anda nos ultimos 30 minutos
e projeta para frente. Roda sozinho no GitHub (Actions) a cada 10 minutos. Precisa de numpy e pillow.
Uso local: python -I scripts/chuva.py pasta_de_saida

Arquivos gerados na pasta:
  info.json          hora da atualizacao e do radar
  t_<x>_<y>.json     um por tile do radar (zoom 7): grade 64x64 de pontos, cada um com 25 passos de 5 em 5 min
                     a partir do radar. Cada passo e um caractere: 0 sem chuva, 1..4 chuva certa (fraca..muito forte),
                     a..d chuva so possivel (fraca..muito forte), 9 sem dado/sem radar
"""
import io
import json
import math
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

CENTRO = (-26.9194, -49.0661)          # Blumenau: o bloco de 3x3 tiles fica centrado no tile dela
Z, T, LIM, G = 7, 256, 15, 4           # zoom do radar, tamanho do tile, dBZ minimo de chuva, passo da grade (px)
PASSOS = 25                            # 0..120 min de 5 em 5
DIRS = ["Leste", "Sudeste", "Sul", "Sudoeste", "Oeste", "Noroeste", "Norte", "Nordeste"]


def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "BomDia-chuva/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def mundo(lat, lon):
    n = T * (1 << Z)
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def mosaico(host, quadro, tx0, ty0):
    """Quadro -> matriz 768x768 de dBZ (esquema preto e branco do RainViewer: cinza = dBZ + 32)."""
    tela = Image.new("RGBA", (3 * T, 3 * T), (0, 0, 0, 0))
    pos = [(a, b) for b in range(3) for a in range(3)]

    def um(p):
        a, b = p
        png = baixar(f"{host}{quadro['path']}/{T}/{Z}/{tx0 + a}/{ty0 + b}/0/0_0.png")
        return Image.open(io.BytesIO(png)).convert("RGBA")

    with ThreadPoolExecutor(6) as ex:
        for (a, b), im in zip(pos, ex.map(um, pos)):
            tela.paste(im, (a * T, b * T))
    m = np.asarray(tela, dtype=np.float32)
    return np.where(m[:, :, 3] < 128, -32.0, m[:, :, 0] - 32.0)


def cobertura(tx0, ty0):
    """Matriz 768x768 (True onde o radar NAO enxerga: mascara opaca do RainViewer)."""
    tela = Image.new("RGBA", (3 * T, 3 * T), (0, 0, 0, 255))
    for b in range(3):
        for a in range(3):
            try:
                png = baixar(f"https://tilecache.rainviewer.com/v2/coverage/0/{T}/{Z}/{tx0 + a}/{ty0 + b}/0/0_0.png")
                tela.paste(Image.open(io.BytesIO(png)).convert("RGBA"), (a * T, b * T))
            except Exception as e:
                print(f"cobertura {tx0 + a},{ty0 + b} falhou ({e}); tratando como coberto", file=sys.stderr)
                tela.paste(Image.new("RGBA", (T, T), (0, 0, 0, 0)), (a * T, b * T))
    return np.asarray(tela)[:, :, 3] >= 128


def deslocamento(novo, velho, cx, cy, gx=0, gy=0, S=16):
    """Quanto a chuva andou entre dois quadros (px) perto do ponto (cx,cy): o deslocamento que mais combina."""
    R, (H, W) = 80, novo.shape
    f = lambda m: np.where(m >= LIM, m, 0.0)
    a = f(novo[cy - R:cy + R:2, cx - R:cx + R:2])
    if (a > 0).sum() < 40:
        return None
    fv = f(velho)
    cand = [(dx, dy) for dy in range(gy - S, gy + S + 1) for dx in range(gx - S, gx + S + 1)
            if cy - R - dy >= 0 and cy + R - dy <= H and cx - R - dx >= 0 and cx + R - dx <= W]
    if not cand:
        return None
    cand.sort(key=lambda p: math.hypot(p[0] - gx, p[1] - gy))
    melhor, bx, by = math.inf, gx, gy
    for dx, dy in cand:
        e = np.abs(a - fv[cy - R - dy:cy + R - dy:2, cx - R - dx:cx + R - dx:2]).sum()
        if e < melhor - 1e-6:
            melhor, bx, by = e, dx, dy
    return bx, by


def velocidade(mats, cx, cy):
    """Velocidade da chuva (px a cada 10 min) perto de (cx,cy): passos de 10 min, refinados com 30 min."""
    n = len(mats) - 1
    pares = []
    for k in range(n, 0, -1):
        if len(pares) >= 3:
            break
        if mats[k] is not None and mats[k - 1] is not None:
            r = deslocamento(mats[k], mats[k - 1], cx, cy)
            if r:
                pares.append(r)
    if not pares:
        return None
    ok = [r for r in pares if math.hypot(r[0] - pares[0][0], r[1] - pares[0][1]) <= 3]
    vx, vy = sum(r[0] for r in ok) / len(ok), sum(r[1] for r in ok) / len(ok)
    if n >= 3 and mats[n - 3] is not None:
        r = deslocamento(mats[n], mats[n - 3], cx, cy, round(vx * 3), round(vy * 3), 4)
        if r:
            vx, vy = r[0] / 3, r[1] / 3
    return vx, vy


def maximo5(m):
    """Maior valor numa janela de 5x5 ao redor de cada pixel (borda = sem dado)."""
    H, W = m.shape
    p = np.pad(m, 2, constant_values=-32.0)
    out = np.full_like(m, -32.0)
    for j in range(5):
        for i in range(5):
            out = np.maximum(out, p[j:j + H, i:i + W])
    return out


def main():
    pasta = Path(sys.argv[1] if len(sys.argv) > 1 else "chuva")
    pasta.mkdir(parents=True, exist_ok=True)
    mapa = json.loads(baixar("https://api.rainviewer.com/public/weather-maps.json"))
    host, quadros = mapa["host"], mapa["radar"]["past"][-4:]
    wx, wy = mundo(*CENTRO)
    tx0, ty0 = int(wx // T) - 1, int(wy // T) - 1

    mats = []
    for q in quadros:
        try:
            mats.append(mosaico(host, q, tx0, ty0))
        except Exception as e:
            print(f"quadro {q['time']} falhou ({e})", file=sys.stderr)
            mats.append(None)
    if mats[-1] is None:
        raise SystemExit("Sem quadro recente; mantendo os arquivos antigos")
    ult = mats[-1]
    H, W = ult.shape
    M = maximo5(ult)
    sem_radar = cobertura(tx0, ty0)

    # velocidade em cada tile; onde nao ha chuva para medir, usa a media dos outros
    vel = {}
    for b in range(3):
        for a in range(3):
            vel[(a, b)] = velocidade(mats, a * T + T // 2, b * T + T // 2)
    validas = [v for v in vel.values() if v]
    media = (sum(v[0] for v in validas) / len(validas), sum(v[1] for v in validas) / len(validas)) if validas else (0.0, 0.0)
    km_px = 40075.016 * math.cos(math.radians(CENTRO[0])) / (T * (1 << Z))

    n = T // G
    idx = np.arange(n)
    # velocidade de cada tile (sem chuva para medir -> media) e grade 3x3 para interpolar sem saltos nas bordas
    VXg = np.array([[(vel[(a, b)] or media)[0] for a in range(3)] for b in range(3)])
    VYg = np.array([[(vel[(a, b)] or media)[1] for a in range(3)] for b in range(3)])

    def interp(g, X, Y):
        fx, fy = np.clip((X - T / 2) / T, 0, 2 - 1e-6), np.clip((Y - T / 2) / T, 0, 2 - 1e-6)
        i0, j0 = fx.astype(int), fy.astype(int)
        u, w = fx - i0, fy - j0
        return (g[j0, i0] * (1 - u) * (1 - w) + g[j0, i0 + 1] * u * (1 - w) + g[j0 + 1, i0] * (1 - u) * w + g[j0 + 1, i0 + 1] * u * w)

    # imagem integral da chuva (>= LIM) para medir "que parte da vizinhanca esta com chuva" (probabilidade)
    II = np.pad(np.cumsum(np.cumsum((ult >= LIM).astype(np.float64), 0), 1), ((1, 0), (1, 0)))

    def fracao(xi, yi, r):
        x1, x2 = np.clip(xi - r, 0, W), np.clip(xi + r + 1, 0, W)
        y1, y2 = np.clip(yi - r, 0, H), np.clip(yi + r + 1, 0, H)
        area = np.maximum((x2 - x1) * (y2 - y1), 1)
        return (II[y2, x2] - II[y1, x2] - II[y2, x1] + II[y1, x1]) / area

    CH = np.array(list("01234abcd9"))
    for b in range(3):
        for a in range(3):
            v = vel[(a, b)] or media
            X = a * T + (idx[None, :] + 0.5) * G + np.zeros((n, 1))
            Y = b * T + (idx[:, None] + 0.5) * G + np.zeros((1, n))
            VX, VY = interp(VXg, X, Y), interp(VYg, X, Y)
            niveis = np.full((PASSOS, n, n), 9, dtype=np.uint8)
            for s in range(PASSOS):
                k = s * 5 / 10
                xi = np.round(X - VX * k).astype(int)
                yi = np.round(Y - VY * k).astype(int)
                dentro = (xi >= 2) & (yi >= 2) & (xi < W - 2) & (yi < H - 2)
                xc, yc = np.clip(xi, 0, W - 1), np.clip(yi, 0, H - 1)
                d = M[yc, xc]
                lev = (d >= 15).astype(np.uint8) + (d >= 25) + (d >= 35) + (d >= 45)
                if s == 0:
                    cod = lev                                    # agora: o que o radar mostra
                else:
                    # quanto mais longe no tempo, maior a vizinhanca olhada: com a chuva em >= 50% dela e "certo",
                    # entre 20% e 50% e "possivel" (codigos 5..8)
                    p = fracao(xc, yc, int(round(2 + s * 5 / 10)))
                    cod = np.where(p >= 0.5, lev, np.where(p >= 0.2, np.maximum(lev, 1) + 4, 0)).astype(np.uint8)
                niveis[s] = np.where(dentro, cod, 9)
            niveis[:, sem_radar[np.clip(np.round(Y).astype(int), 0, H - 1), np.clip(np.round(X).astype(int), 0, W - 1)]] = 9
            linhas = niveis.reshape(PASSOS, n * n).T
            unicos, inv = np.unique(linhas, axis=0, return_inverse=True)
            kmh = math.hypot(*v) * km_px * 6
            rumo = DIRS[round(((math.degrees(math.atan2(v[1], v[0])) + 360) % 360) / 45) % 8]
            dados = {"tx": tx0 + a, "ty": ty0 + b, "g": G, "n": n, "passo": 5, "radar": quadros[-1]["time"],
                     "vento": {"kmh": round(kmh), "rumo": rumo, "medido": bool(vel[(a, b)])},
                     "tab": ["".join(CH[u]) for u in unicos], "idx": [int(i) for i in inv.reshape(-1)]}
            (pasta / f"t_{tx0 + a}_{ty0 + b}.json").write_text(json.dumps(dados, separators=(",", ":")), encoding="utf-8", newline="\n")
            print(f"t_{tx0 + a}_{ty0 + b}: {len(unicos)} padroes, chuva {round(kmh)} km/h {rumo}" + ("" if vel[(a, b)] else " (media)"))
    info = {"atualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "radar": quadros[-1]["time"],
            "tiles": {"x0": tx0, "y0": ty0, "largura": 3, "altura": 3}}
    (pasta / "info.json").write_text(json.dumps(info), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
