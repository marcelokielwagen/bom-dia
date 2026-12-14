"""Robo do aviso de chuva: roda NO SEU COMPUTADOR (a cada 1 hora, pelo Agendador de Tarefas do Windows),
le a previsao de chuva das proximas 2 horas e avisa quando ela MUDA para pior ou para melhor.

Calcula a previsao aqui mesmo, com o radar do RainViewer (scripts/chuva.py, que usa numpy e pillow). Se isso falhar,
usa a previsao pronta do GitHub (a mesma do widget). Nao depende do iPhone nem da pagina. Nao mexe no site e nao envia nada alem do aviso.

Avisa quando:
  - passa a ter chuva chegando (ou comecando a cair) e antes estava seco;
  - a chuva fica forte;
  - a chuva para.
Nao repete o mesmo aviso, e nao avisa por mudancas pequenas (so o horario mudando uns minutos).

Onde avisa:
  - Telegram, se existir o arquivo .env na pasta do projeto com BOMDIA_TELEGRAM_TOKEN e BOMDIA_TELEGRAM_CHAT_ID
    (um bot SO para este projeto). Silencioso, a menos que BOMDIA_SOM=1.
  - Sem isso, mostra um aviso na tela do Windows.

Onde: BOMDIA_LAT / BOMDIA_LON no .env (opcional); sem isso usa Blumenau. BOMDIA_NOME dá o nome do lugar.

Uso:  python -I scripts/avisa_chuva.py            (roda e avisa se precisar)
      python -I scripts/avisa_chuva.py --teste    (so mostra a previsao, sem avisar nem gravar nada)
"""
import json
import math
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BASE = "https://raw.githubusercontent.com/marcelokielwagen/bom-dia/dados/"
Z, T = 7, 256
NOMES = ["Sem chuva", "Chuva fraca", "Chuva moderada", "Chuva forte", "Chuva muito forte"]
ESTADO = RAIZ / "dados_local" / "aviso_chuva.json"


# ---------- Leitura do .env (nunca imprime nada de dentro dele) ----------
def ler_env():
    cfg = dict(os.environ)
    arq = RAIZ / ".env"
    if arq.exists():
        for linha in arq.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                k, v = linha.split("=", 1)
                cfg.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return cfg


# ---------- Nucleo: igual ao do widget (scripts/widget_chuva.js) ----------
def mundo(lat, lon):
    n = T * (1 << Z)
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def celula(lat, lon):
    x, y = mundo(lat, lon)
    tx, ty = int(x // T), int(y // T)
    return tx, ty, f"t_{tx}_{ty}.json", x - tx * T, y - ty * T


def serie_do_ponto(tile, px, py, agora):
    i = min(tile["n"] - 1, max(0, int(px // tile["g"])))
    j = min(tile["n"] - 1, max(0, int(py // tile["g"])))
    s = [9 if c == "9" else (ord(c) - 97 + 5 if c >= "a" else int(c)) for c in tile["tab"][tile["idx"][j * tile["n"] + i]]]
    passos = max(0, min(6, round((agora - tile["radar"]) / 300)))
    return s[passos:], round((agora - tile["radar"]) / 60)


def resumo(c):
    """Devolve {estado, nivel, min}. estado: semradar | chovendo | chega | possivel | seca"""
    if c[0] == 9:
        return {"estado": "semradar", "nivel": 0, "min": None, "para": None}
    alcance = c.index(9) if 9 in c else len(c)
    certo = [x if 1 <= x <= 4 else 0 for x in c]
    poss = [x - 4 if 5 <= x <= 8 else 0 for x in c]
    pico = lambda v, de, fim: max([0] + v[de:fim + 1])
    sem3 = lambda k: certo[k:k + 3] == [0, 0, 0]   # 15 min seguidos sem chuva certa
    if certo[0] > 0:
        fim = -1
        for k in range(1, alcance - 2):
            if sem3(k):
                fim = k
                break
        nivel = max(certo[0], pico(certo, 0, alcance - 1 if fim < 0 else fim))
        return {"estado": "chovendo", "nivel": nivel, "min": 0, "para": None if fim < 0 else fim * 5}
    ini = next((k for k, x in enumerate(certo) if k < alcance and x > 0), -1)
    if ini > 0:
        fim = ini
        while fim < alcance - 2 and not sem3(fim):
            fim += 1
        return {"estado": "chega", "nivel": pico(certo, ini, min(fim, alcance - 1)), "min": ini * 5, "para": None}
    ip = next((k for k, x in enumerate(poss) if k < alcance and x > 0), -1)
    if ip > 0:
        return {"estado": "possivel", "nivel": pico(poss, ip, min(ip + 6, alcance - 1)), "min": ip * 5, "para": None}
    return {"estado": "seca", "nivel": 0, "min": None, "para": None}


# ---------- O que mudou? ----------
def decidir(antes, agora_r):
    """Compara a situacao anterior com a de agora. Devolve (texto, importante) ou None se nao ha o que avisar."""
    e0 = antes.get("estado") if antes else None
    e1, n1 = agora_r["estado"], agora_r["nivel"]
    n0 = antes.get("nivel", 0) if antes else 0
    chuva = lambda e: e in ("chovendo", "chega")
    if e1 == "semradar":
        return None
    if chuva(e1) and not chuva(e0):
        if e1 == "chovendo":
            tx = f"🌧️ {NOMES[n1]} começando agora."
            if agora_r["para"] is not None:
                tx += f" Deve parar em ~{agora_r['para']} min."
        else:
            tx = f"☂️ {NOMES[n1]} chega em ~{agora_r['min']} min (por volta das {hora_em(agora_r['min'])})."
        return tx, n1 >= 3
    if chuva(e1) and chuva(e0) and n1 >= 3 and n0 < 3:
        return f"⛈️ A chuva vai ficar forte: {NOMES[n1].lower()}.", True
    if e1 == "possivel" and e0 in (None, "seca"):
        return f"🌦️ Possível chuva por volta das {hora_em(agora_r['min'])} (ainda incerto).", False
    if e1 in ("seca", "possivel") and chuva(e0):
        return "🌤️ A chuva passou: sem chuva prevista nas próximas 2 horas.", False
    return None


def hora_em(minutos):
    return (datetime.now() + timedelta(minutes=minutos)).strftime("%H:%M")


# ---------- Avisos ----------
def telegram(cfg, texto, com_som):
    dados = urllib.parse.urlencode({"chat_id": cfg["BOMDIA_TELEGRAM_CHAT_ID"], "text": texto, "disable_notification": "false" if com_som else "true"}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{cfg['BOMDIA_TELEGRAM_TOKEN']}/sendMessage", data=dados)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status == 200


def aviso_windows(titulo, texto):
    ps = ("Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing;"
          "$n = New-Object System.Windows.Forms.NotifyIcon; $n.Icon = [System.Drawing.SystemIcons]::Information; $n.Visible = $true;"
          f"$n.ShowBalloonTip(15000, '{titulo}', '{texto.replace(chr(39), '')}', 'Info'); Start-Sleep -Seconds 16; $n.Dispose()")
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], creationflags=0x08000000)


def avisar(cfg, texto, importante):
    if cfg.get("BOMDIA_TELEGRAM_TOKEN") and cfg.get("BOMDIA_TELEGRAM_CHAT_ID"):
        som = cfg.get("BOMDIA_SOM", "0") == "1"
        return telegram(cfg, f"{texto}", som)
    aviso_windows("Aviso de chuva", texto)
    return True


# ---------- Principal ----------
def pegar(arquivo):
    req = urllib.request.Request(BASE + arquivo + "?t=" + str(int(time.time() // 60)), headers={"User-Agent": "BomDia-aviso/1.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def ler_tile(arquivo):
    """Gera a previsao AQUI (le o radar direto do RainViewer com scripts/chuva.py). Se nao der, usa a do GitHub."""
    pasta = RAIZ / "dados_local" / "radar"
    try:
        subprocess.run([sys.executable, "-I", str(RAIZ / "scripts" / "chuva.py"), str(pasta)], check=True, timeout=240,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return json.loads((pasta / arquivo).read_text(encoding="utf-8")), "local"
    except Exception as e:
        print("Radar local falhou (", type(e).__name__, "), usando o do GitHub")
        return pegar(arquivo), "github"


def principal(teste):
    cfg = ler_env()
    lat = float(cfg.get("BOMDIA_LAT", -26.9194))
    lon = float(cfg.get("BOMDIA_LON", -49.0661))
    nome = cfg.get("BOMDIA_NOME", "Blumenau")
    estado = {}
    if ESTADO.exists():
        try:
            estado = json.loads(ESTADO.read_text(encoding="utf-8"))
        except Exception:
            estado = {}
    try:
        tx, ty, arquivo, px, py = celula(lat, lon)
        agora = time.time()
        tile, fonte = ler_tile(arquivo)
        niveis, atraso = serie_do_ponto(tile, px, py, agora)
        r = resumo(niveis)
        if atraso > 45:
            raise RuntimeError(f"dados do radar com {atraso} min de atraso")
    except Exception as e:
        if teste:
            print("Falhou:", e)
            return 1
        estado["falhas"] = estado.get("falhas", 0) + 1
        print("Falhou:", e)
        if estado["falhas"] == 3:   # problema de verdade: avisa uma vez, com som
            try:
                avisar({**cfg, "BOMDIA_SOM": "1"}, f"⚠️ Aviso de chuva: não consegui ler o radar 3 vezes seguidas ({e}).", True)
            except Exception:
                pass
        gravar(estado)
        return 1
    print(f"{nome}: {r['estado']} · nível {r['nivel']} · em {r['min']} min · para em {r['para']} min · radar de {atraso} min atrás ({fonte})")
    if teste:
        return 0
    decisao = decidir(estado.get("ultimo"), r)
    if decisao:
        texto, importante = decisao
        try:
            avisar(cfg, f"{nome}: {texto}", importante)
            print("Avisei:", texto)
        except Exception as e:
            print("Não consegui avisar:", e)
            estado["falhas"] = estado.get("falhas", 0) + 1
            gravar(estado)
            return 1
    if r["estado"] != "semradar":
        estado["ultimo"] = {"estado": r["estado"], "nivel": r["nivel"], "quando": datetime.now().isoformat(timespec="minutes")}
    estado["falhas"] = 0
    gravar(estado)
    return 0


def gravar(estado):
    ESTADO.parent.mkdir(exist_ok=True)
    ESTADO.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(principal("--teste" in sys.argv))
