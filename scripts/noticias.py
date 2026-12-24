"""Baixa as noticias por categoria (RSS) e grava noticias.json.

Roda sozinho no GitHub (Actions) algumas vezes por dia e, com o PC ligado, de hora em hora (scripts/robo_pc.py). So usa a biblioteca padrao.
Uso local: python -I scripts/noticias.py noticias.json

Para trocar ou acrescentar sites, edite a lista CATEGORIAS abaixo.
Cada fonte e (nome, endereco do RSS, filtro). O filtro e opcional: se tiver,
so entram noticias cujo titulo combine com ele; com "!" na frente, entram so
as que NAO combinam.
"""
import gzip
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from pathlib import Path

PROMO = r"promo|oferta|cupom|desconto|(?:menor|melhor) pre[cç]o|custo-benef|black friday|baixou|barato|pre[cç]o no ch[aã]o"


LOTERIA = r"mega-?sena|quina|lotof[aá]cil|lotomania|dia de sorte|timemania|dupla sena|super sete|loteria"


def gnews(busca):
    """Endereco do Google Noticias para uma busca (ultimos 3 dias, em portugues)."""
    return ("https://news.google.com/rss/search?q=" + urllib.parse.quote(busca + " when:3d") +
            "&hl=pt-BR&gl=BR&ceid=BR:pt-419")


CATEGORIAS = [
    ("mundo", "Mundo", 8, [
        ("BBC Brasil", "https://feeds.bbci.co.uk/portuguese/rss.xml", None),
        ("g1 Mundo", "https://g1.globo.com/rss/g1/mundo/", None),
        ("DW Brasil", "https://rss.dw.com/rdf/rss-br-all", None),
    ]),
    ("politica", "Política", 8, [
        ("g1 Política", "https://g1.globo.com/rss/g1/politica/", None),
        ("Poder360", "https://www.poder360.com.br/feed/", None),
    ]),
    ("ti", "TI e Segurança", 10, [
        ("CISO Advisor", "https://www.cisoadvisor.com.br/feed/", None),
        ("Tecnoblog", "https://tecnoblog.net/feed/", "!" + PROMO),
        ("Minuto da Segurança", "https://minutodaseguranca.blog.br/feed/", None),
        ("g1 Tecnologia", "https://g1.globo.com/rss/g1/tecnologia/", "!" + PROMO),
    ]),
    ("acoes", "Ações e Mercado", 10, [
        ("Money Times", "https://www.moneytimes.com.br/feed/", None),
        ("Investing.com", "https://br.investing.com/rss/news_25.rss", None),
        ("Seu Dinheiro", "https://www.seudinheiro.com/feed/", None),
        ("InfoMoney", "https://www.infomoney.com.br/feed/", "!" + LOTERIA),
    ]),
    # Noticias da cidade: a pagina mostra so a da cidade escolhida (ids = "blumenau" e "bc")
    ("blumenau", "Blumenau", 8, [
        ("Google Notícias", gnews("Blumenau"), None),
    ]),
    ("bc", "Balneário Camboriú", 10, [
        ("BC Notícias", "https://www.bcnoticias.com.br/feed/", None),
        ("Camboriú News", "https://camboriu.news/feed/", None),
        ("Google Notícias", gnews('"Balneário Camboriú"'), None),
    ]),
]
POR_FONTE = 4
IDADE_MAX = timedelta(days=3)  # noticia mais velha que isso nao entra
TAM_RESUMO = 220
CABECALHO = {"User-Agent": "Mozilla/5.0 (bom-dia)", "Accept": "application/rss+xml,application/xml,text/xml,*/*"}


def limpar(texto):
    texto = re.sub(r"<[^>]+>", " ", texto or "")
    texto = html.unescape(texto)
    return re.sub(r"\s+", " ", texto).strip()


def resumir(texto):
    if len(texto) <= TAM_RESUMO:
        return texto
    corte = texto[:TAM_RESUMO]
    ponto = corte.rfind(". ")
    if ponto > TAM_RESUMO * 0.5:
        return corte[: ponto + 1]
    return corte[: corte.rfind(" ")].rstrip(",;:") + "…"


CREDITO = re.compile(r"REUTERS|AFP|\bAP\b|EFE|Getty|Reprodu[cç][aã]o|Divulga[cç][aã]o|Arquivo|Foto:|/", re.I)


def sem_legenda(texto):
    """O g1 comeca o resumo com a legenda da foto e o credito (ex.: REUTERS/Fulano).
    Se achar uma linha curta de credito no inicio, joga fora tudo ate ela."""
    linhas = [l.strip() for l in re.sub(r"<[^>]+>", "\n", texto or "").splitlines() if l.strip()]
    for i, l in enumerate(linhas[:4]):
        if len(l) < 70 and CREDITO.search(l) and i + 1 < len(linhas):
            return "\n".join(linhas[i + 1:])
    return "\n".join(linhas)


def data_iso(texto):
    if not texto:
        return None
    try:
        d = parsedate_to_datetime(texto)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat()


def recente(data):
    """True se a noticia tem data e e dos ultimos dias (IDADE_MAX)."""
    return bool(data) and datetime.now(timezone.utc) - datetime.fromisoformat(data) <= IDADE_MAX


COMUNS = set("para pela pelo como mais sobre apos após entre quem qual veja diz esta este essa esse com que dos das uma nos nas por".split())


def palavras(titulo):
    return {w for w in re.findall(r"\w+", titulo.lower()) if len(w) > 2 and w not in COMUNS}


def repetida(titulo, vistos):
    """True se ja entrou uma noticia com titulo muito parecido (a mesma noticia em outro site)."""
    a = palavras(titulo)
    return any(len(a & b) >= 3 and len(a & b) / min(len(a), len(b)) >= 0.6 for b in vistos)


def filho(el, nome):
    """Acha o primeiro filho pelo nome local (ignora namespaces)."""
    for c in el:
        if c.tag.split("}")[-1] == nome:
            return (c.text or "").strip()
    return ""


_cache = {}


def baixar(url):
    if url not in _cache:
        try:
            req = urllib.request.Request(url, headers=CABECALHO)
            try:
                dados = urllib.request.urlopen(req, timeout=25).read()
            except IncompleteRead:  # a conexao caiu no meio: tenta mais uma vez
                dados = urllib.request.urlopen(req, timeout=25).read()
            if dados[:2] == b"\x1f\x8b":  # alguns sites (g1) mandam compactado sem pedir
                dados = gzip.decompress(dados)
            _cache[url] = dados
        except Exception as e:  # guarda a falha tambem, para nao esperar de novo pelo mesmo site
            _cache[url] = e
    if isinstance(_cache[url], Exception):
        raise _cache[url]
    return _cache[url]


def adiantar(urls):
    """Baixa varios enderecos ao mesmo tempo; quem falhar e tratado depois, por quem for usar."""
    def tentar(url):
        try:
            baixar(url)
        except Exception:
            pass
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(tentar, urls))


def ler_google(url, por_veiculo=2, maximo=8):
    """Google Noticias: o titulo vem como 'Titulo - Veiculo'. Separa os dois, mostra as mais
    novas primeiro e limita por veiculo para nao ficar tudo do mesmo site."""
    raiz = ET.fromstring(baixar(url))
    itens = []
    for it in raiz.iter():
        if it.tag.split("}")[-1] != "item":
            continue
        bruto, link = limpar(filho(it, "title")), filho(it, "link")
        if " - " not in bruto or not link:
            continue
        titulo, veiculo = bruto.rsplit(" - ", 1)
        itens.append({"titulo": titulo.strip(), "resumo": "", "link": link, "fonte": veiculo.strip(),
                      "data": data_iso(filho(it, "pubDate"))})
    itens.sort(key=lambda x: x["data"] or "", reverse=True)
    saida, contagem, vistos = [], {}, set()
    for x in itens:
        chave = x["titulo"].lower()[:50]
        if not recente(x["data"]):
            continue
        if contagem.get(x["fonte"], 0) >= por_veiculo or chave in vistos:
            continue
        contagem[x["fonte"]] = contagem.get(x["fonte"], 0) + 1
        vistos.add(chave)
        saida.append(x)
        if len(saida) >= maximo:
            break
    return saida


def ler_fonte(nome, url, filtro):
    if "news.google.com" in url:
        return ler_google(url)
    raiz = ET.fromstring(baixar(url))
    itens = [e for e in raiz.iter() if e.tag.split("}")[-1] == "item"]
    saida = []
    for it in itens:
        titulo = limpar(filho(it, "title"))
        link = filho(it, "link")
        if not titulo or not link:
            continue
        if filtro:  # "!" na frente = excluir o que combina
            achou = re.search(filtro.lstrip("!"), titulo, re.I)
            if bool(achou) == filtro.startswith("!"):
                continue
        data = data_iso(filho(it, "pubDate") or filho(it, "date"))
        if not recente(data):
            continue
        resumo = resumir(limpar(sem_legenda(filho(it, "description"))))
        if resumo.lower().startswith(titulo.lower()[:40]):
            resumo = ""
        saida.append({
            "titulo": titulo,
            "resumo": resumo,
            "link": link,
            "fonte": nome,
            "data": data,
        })
        if len(saida) >= POR_FONTE:
            break
    return saida


def montar_categoria(fontes, total, vistos, antigas):
    """antigas = noticias que ja estavam no arquivo. Se um site recusar este robo (o GitHub e bloqueado
    por alguns), valem as que o outro robo tinha conseguido, enquanto forem recentes."""
    por_fonte, nomes = [], {nome for nome, _, _ in fontes}
    for nome, url, filtro in fontes:
        try:
            por_fonte.append(ler_fonte(nome, url, filtro))
        except Exception as e:  # uma fonte fora do ar nao derruba as outras
            print(f"Falhou {nome}: {e}", file=sys.stderr)
            google = "news.google.com" in url  # no Google Noticias a fonte gravada e o veiculo
            por_fonte.append([n for n in antigas if recente(n.get("data")) and
                              (n["fonte"] not in nomes if google else n["fonte"] == nome)])
    # intercala as fontes: 1a de cada, 2a de cada...
    lista = []
    for i in range(max([len(x) for x in por_fonte] or [0])):
        for itens in por_fonte:
            if len(lista) < total and i < len(itens) and not repetida(itens[i]["titulo"], vistos):
                vistos.append(palavras(itens[i]["titulo"]))
                lista.append(itens[i])
    return lista


def ibovespa():
    """Pontos e variacao do Ibovespa no dia (Yahoo Finance). Se falhar, devolve None."""
    try:
        req = urllib.request.Request("https://query1.finance.yahoo.com/v8/finance/chart/%5EBVSP?range=1d&interval=1d",
                                     headers={"User-Agent": "Mozilla/5.0"})
        meta = json.loads(urllib.request.urlopen(req, timeout=20).read())["chart"]["result"][0]["meta"]
        atual, anterior = meta["regularMarketPrice"], meta["chartPreviousClose"]
        return {"pontos": round(atual), "variacao": round((atual / anterior - 1) * 100, 2),
                "hora": datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc).isoformat()}
    except Exception as e:
        print(f"Falhou Ibovespa: {e}", file=sys.stderr)
        return None


# Bolsas e acoes que aparecem na pagina: (id, nome, grupo, simbolo no Yahoo Finance).
# Para trocar um banco ou acrescentar uma acao, e so mexer nesta lista.
BOLSAS = [
    ("sp500", "S&P 500", "indices", "^GSPC"),
    ("nasdaq", "Nasdaq", "indices", "^IXIC"),
    ("dow", "Dow Jones", "indices", "^DJI"),
    ("nikkei", "Nikkei 225", "indices", "^N225"),
    ("dax", "DAX (Alemanha)", "indices", "^GDAXI"),
    ("itub", "Itaú", "bancos", "ITUB4.SA"),
    ("bbdc", "Bradesco", "bancos", "BBDC4.SA"),
    ("bbas", "Banco do Brasil", "bancos", "BBAS3.SA"),
]


def bolsas():
    """Preco e variacao do dia de cada item de BOLSAS. O que falhar fica de fora."""
    saida = []
    for cid, nome, grupo, simbolo in BOLSAS:
        try:
            req = urllib.request.Request(
                "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(simbolo) + "?range=1d&interval=1d",
                headers={"User-Agent": "Mozilla/5.0"})
            meta = json.loads(urllib.request.urlopen(req, timeout=20).read())["chart"]["result"][0]["meta"]
            atual, anterior = meta["regularMarketPrice"], meta["chartPreviousClose"]
            saida.append({"id": cid, "nome": nome, "grupo": grupo, "simbolo": simbolo, "preco": round(atual, 2),
                          "variacao": round((atual / anterior - 1) * 100, 2)})
        except Exception as e:
            print(f"Falhou {nome}: {e}", file=sys.stderr)
    return saida


NOVELA = "Quem Ama Cuida"
GRADE_GLOBO = "https://redeglobo.globo.com/sc/nsctv/programacao/"  # NSC TV, a Globo de Santa Catarina


def novela():
    """Horarios dos proximos dias da novela na grade da Globo em SC. A pagina da grade traz os
    dados dentro do proprio HTML. Se falhar, devolve None (e o programa mantem o valor antigo)."""
    try:
        pagina = html.unescape(baixar(GRADE_GLOBO).decode("utf-8", "replace"))
        achados = re.findall(r'"contentType":"[^"]*","duration":"(\d+):(\d+):\d+"[^{}]*?"name":"' + re.escape(NOVELA) +
                             r'".*?"scheduledDate":"(\d{4}-\d\d-\d\d)T(\d\d:\d\d)', pagina)
        exibicoes = sorted({(d, ini, int(h) * 60 + int(m)) for h, m, d, ini in achados})
        if not exibicoes:
            return None
        return {"nome": NOVELA, "canal": "TV Globo",
                "exibicoes": [{"data": d, "inicio": ini, "duracao": dur} for d, ini, dur in exibicoes]}
    except Exception as e:
        print(f"Falhou novela: {e}", file=sys.stderr)
        return None


CIDADES_IBGE = {"blumenau": "4202404", "bc": "4202008"}  # codigos do IBGE de cada cidade


AVISOS_INMET = "https://apiprevmet3.inmet.gov.br/avisos/ativos"


def alertas_inmet():
    """Avisos oficiais do INMET (chuva forte, tempestade etc.) que valem para cada cidade.
    Avisos do mesmo tipo e gravidade em dias seguidos viram um so (do primeiro ao ultimo dia)."""
    try:
        dados = json.loads(baixar(AVISOS_INMET))
        saida = {}
        for cidade, ibge in CIDADES_IBGE.items():
            grupos = {}
            for periodo in ("hoje", "futuro"):
                for a in dados.get(periodo, []):
                    if a.get("encerrado") or ibge not in str(a.get("geocodes", "")).split(","):
                        continue
                    riscos = a.get("riscos") or []
                    if isinstance(riscos, str):
                        riscos = [riscos]
                    g = grupos.setdefault((a.get("descricao"), a.get("severidade")), {
                        "tipo": a.get("descricao"), "severidade": a.get("severidade"), "cor": a.get("aviso_cor"),
                        "inicio": a["inicio"], "fim": a["fim"], "riscos": [limpar(r) for r in riscos][:2]})
                    g["inicio"], g["fim"] = min(g["inicio"], a["inicio"]), max(g["fim"], a["fim"])
            saida[cidade] = sorted(grupos.values(), key=lambda g: g["inicio"])
        return saida
    except Exception as e:
        print(f"Falhou alertas do INMET: {e}", file=sys.stderr)
        return None


RIO_URL = "https://alertablu.blumenau.sc.gov.br/d/nivel-do-rio"
FAIXAS_RIO = [(3, "Normalidade"), (4, "Observação"), (6, "Atenção"), (8, "Alerta")]  # acima de 8 m: Alerta máximo


def rio_blumenau():
    """Nivel do rio Itajai-Acu em Blumenau, lido da pagina do AlertaBlu (Defesa Civil de Blumenau),
    que lista uma leitura por hora. Se a pagina mudar ou sair do ar, devolve None."""
    try:
        pagina = baixar(RIO_URL).decode("utf-8", "replace")
        texto = re.sub(r"\s+", " ", html.unescape(re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", pagina, flags=re.S)))
        vistos, pontos = set(), []  # a pagina lista da leitura mais nova para a mais antiga
        for d, m, a, hora, nivel in re.findall(r"(\d\d)/(\d\d)/(\d{4}) (\d\d:\d\d) (\d+,\d+) (?:\d+,\d+|-)", texto):
            quando = f"{a}-{m}-{d} {hora}"
            if quando not in vistos:
                vistos.add(quando)
                pontos.append((quando, float(nivel.replace(",", "."))))
        if len(pontos) < 4:
            return None
        pontos = pontos[:48][::-1]  # agora da mais antiga para a mais nova
        nivel, antes = pontos[-1][1], pontos[-4][1]
        dif = round(nivel - antes, 2)
        return {"nivel": nivel, "leitura": pontos[-1][0],
                "estagio": next((nome for lim, nome in FAIXAS_RIO if nivel < lim), "Alerta máximo"),
                "tendencia": "subindo" if dif >= 0.05 else "descendo" if dif <= -0.05 else "estável",
                "variacao3h": dif, "historico": [n for _, n in pontos[-24:]], "link": "https://alertablu.blumenau.sc.gov.br/"}
    except Exception as e:
        print(f"Falhou nivel do rio: {e}", file=sys.stderr)
        return None


FILTRO_SEGURANCA = (r"seguran[cç]a|golpe|invas|vazamento|ataque|hacker|ransomware|malware|vulnerab|falha|phishing"
                    r"|fraude|ciber|senha|privacidade|criptografia")
FONTES_SEGURANCA = [
    ("CISO Advisor", "https://www.cisoadvisor.com.br/feed/", None),
    ("The Hack", "https://thehack.com.br/feed/", None),
    ("TecMundo", "https://rss.tecmundo.com.br/feed", FILTRO_SEGURANCA),
    ("Oficina da Net", "https://www.oficinadanet.com.br/rss/seguranca", FILTRO_SEGURANCA),
]
INGLES = re.compile(r"\b(the|and|with|how|your|new|is|are|of)\b", re.I)


def seguranca():
    """Noticias de seguranca digital SO EM PORTUGUES: as mais novas entre varias fontes brasileiras."""
    itens = []
    for nome, url, filtro in FONTES_SEGURANCA:
        try:
            itens += ler_fonte(nome, url, filtro)
        except Exception as e:
            print(f"Falhou {nome} (seguranca): {e}", file=sys.stderr)
    vistos, saida = set(), []
    for x in sorted(itens, key=lambda n: n["data"] or "", reverse=True):
        chave = x["titulo"].lower()[:50]
        if chave in vistos or INGLES.search(x["titulo"]):
            continue
        vistos.add(chave)
        saida.append(x)
    return saida[:5] or None


PERIODOS = (("1d", "5m"), ("5d", "30m"), ("1mo", "1d"), ("1y", "1wk"))  # dia, semana, mes, ano


def serie_yahoo(simbolo, periodo, intervalo):
    """Serie de precos [[momento, preco], ...] e fechamento anterior de um simbolo do Yahoo Finance."""
    req = urllib.request.Request(
        "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(simbolo) +
        f"?range={periodo}&interval={intervalo}", headers={"User-Agent": "Mozilla/5.0"})
    r = json.loads(urllib.request.urlopen(req, timeout=20).read())["chart"]["result"][0]
    pontos = [[t, c] for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]) if c is not None]
    return pontos, r["meta"].get("chartPreviousClose")


def multiplicar(a, b):
    """Multiplica duas series: para cada ponto de a, usa o ultimo valor de b ate aquele momento."""
    saida, j, ultimo = [], 0, (b[0][1] if b else None)
    for t, v in a:
        while j < len(b) and b[j][0] <= t:
            ultimo = b[j][1]
            j += 1
        if ultimo is not None:
            saida.append([t, v * ultimo])
    return saida


# (simbolo no Yahoo, nome, casas decimais). O Bitcoin em reais e calculado: Bitcoin em dolar x dolar.
SERIES_EXTRAS = [("USDBRL=X", "Dólar", 3), ("EURBRL=X", "Euro", 3)]


def graficos():
    """Series de preco (dia, semana, mes e ano) do Ibovespa, dos indices, dos bancos, do dolar, do euro e do Bitcoin,
    para os graficos da pagina. O navegador nao consegue pedir isso direto ao Yahoo, entao o robo grava em graficos.json."""
    pedidos = [("^BVSP", "Ibovespa", 2)] + [(simb, nome, 2) for _, nome, _, simb in BOLSAS] + SERIES_EXTRAS + \
              [("BTC-USD", "Bitcoin (dólar)", 2)]
    bruto = {simbolo: {} for simbolo, _, _ in pedidos}

    def buscar(pedido):
        simbolo, nome, periodo, intervalo = pedido
        try:
            return simbolo, periodo, serie_yahoo(simbolo, periodo, intervalo)
        except Exception as e:
            print(f"Falhou grafico {nome} {periodo}: {e}", file=sys.stderr)
            return simbolo, periodo, None

    with ThreadPoolExecutor(4) as ex:  # poucos por vez, para o Yahoo nao recusar
        for simbolo, periodo, serie in ex.map(buscar, [(s, n, p, i) for s, n, _ in pedidos for p, i in PERIODOS]):
            if serie:
                bruto[simbolo][periodo] = serie
    series = {}
    for simbolo, nome, casas in pedidos:
        if simbolo == "BTC-USD":
            continue
        item = {"nome": nome}
        for periodo, (pontos, anterior) in bruto[simbolo].items():
            item[periodo] = [[t, round(v, casas)] for t, v in pontos]
            if periodo == "1d":
                item["anterior"] = anterior
        if any(per in item for per, _ in PERIODOS):
            series[simbolo] = item
    # Bitcoin em reais
    btc, dolar = bruto.get("BTC-USD", {}), bruto.get("USDBRL=X", {})
    item = {"nome": "Bitcoin"}
    for periodo, _ in PERIODOS:
        if periodo in btc and periodo in dolar:
            item[periodo] = [[t, round(v)] for t, v in multiplicar(btc[periodo][0], dolar[periodo][0])]
            if periodo == "1d" and btc[periodo][1] and dolar[periodo][1]:
                item["anterior"] = round(btc[periodo][1] * dolar[periodo][1])
    if any(per in item for per, _ in PERIODOS):
        series["BTC-BRL"] = item
    return series or None


KASPERSKY_PAGINA = "https://cybermap.kaspersky.com/stats"
KASPERSKY_DADOS = "https://sm-cybermap-mediaprod.smweb.tech/data/securelist/"
# oas = ameacas no computador, wav = navegacao na web, mav = e-mail, ids = ataques de rede, rmw = ransomware
TIPOS_ATAQUE = ("oas", "wav", "mav", "ids", "rmw")


def _abrir(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130 Safari/537.36"})
    return urllib.request.urlopen(req, timeout=30)


def ataques_kaspersky(antigo):
    """Ranking diario dos paises mais atacados, do mapa de ameacas da Kaspersky (% dos usuarios atacados em cada pais,
    por tipo de ameaca, na ultima semana e no ultimo mes). Guarda tambem o ranking do dia anterior para mostrar quem
    subiu ou desceu. Se a fonte falhar, devolve None (e o programa mantem o valor antigo)."""
    try:
        pagina = _abrir(KASPERSKY_PAGINA).read().decode("utf-8", "replace")
        achou = re.search(r"window\.countriesObjs\s*=\s*(\[.*?\]);", pagina, re.S)
        paises = {str(x["id"]): x["iso2"] for x in json.loads(achou.group(1)) if x.get("iso2")}
        tipos, data = {}, None
        for tipo in TIPOS_ATAQUE:
            tipos[tipo] = {}
            for periodo in ("w", "m"):
                with _abrir(f"{KASPERSKY_DADOS}country_{tipo}_{periodo}.json") as r:
                    dados = json.loads(r.read())
                    if data is None and r.headers.get("Last-Modified"):
                        data = parsedate_to_datetime(r.headers["Last-Modified"]).astimezone(timezone.utc).strftime("%Y-%m-%d")
                ranking = sorted(((float(v), paises[k]) for k, v in dados.items() if k in paises), reverse=True)
                br = next((i for i, (_, iso) in enumerate(ranking) if iso == "BR"), None)
                tipos[tipo][periodo] = {
                    "top": [[iso, v] for v, iso in ranking[:15]],
                    "br": {"pos": br + 1, "de": len(ranking), "pct": ranking[br][0]} if br is not None else None}
        data = data or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        anterior = antigo.get("ataques") or {}
        if anterior.get("data") == data:  # mesmo dia da fonte: o "ontem" ja guardado continua valendo
            ontem = anterior.get("ontem")
        elif anterior.get("tipos"):  # a fonte atualizou: o ranking que estava vira o "ontem"
            ontem = {"data": anterior.get("data"),
                     "tipos": {t: {pe: {"top": v["top"]} for pe, v in d.items()} for t, d in anterior["tipos"].items()}}
        else:
            ontem = None
        return {"fonte": "Kaspersky Cyberthreat Map", "data": data, "tipos": tipos, "ontem": ontem}
    except Exception as e:
        print(f"Falhou ranking de ataques: {e}", file=sys.stderr)
        return None


def main(destino):
    antigo = {}  # se alguma fonte cair, mantem o que ja estava no arquivo
    try:
        with open(destino, encoding="utf-8") as f:
            antigo = json.load(f)
    except (OSError, ValueError):
        pass
    adiantar({url for _, _, _, fontes in CATEGORIAS for _, url, _ in fontes} | {url for _, url, _ in FONTES_SEGURANCA} |
             {GRADE_GLOBO, AVISOS_INMET, RIO_URL})
    antigas = {c["id"]: c["noticias"] for c in antigo.get("categorias", [])}
    vistos, categorias = [], []
    for cid, nome, total, fontes in CATEGORIAS:
        noticias = montar_categoria(fontes, total, vistos, antigas.get(cid, []))
        print(f"{nome}: {len(noticias)} noticias")
        categorias.append({"id": cid, "nome": nome, "noticias": noticias})
    if not any(c["noticias"] for c in categorias):
        print("Nenhuma noticia baixada; mantendo o arquivo anterior.", file=sys.stderr)
        return 1
    nov = novela() or antigo.get("novela")
    bol = bolsas() or antigo.get("bolsas")
    alertas = alertas_inmet() or antigo.get("alertas")
    rio = rio_blumenau() or antigo.get("rio")
    seg = seguranca() or antigo.get("seguranca")
    atq = ataques_kaspersky(antigo) or antigo.get("ataques")
    with open(destino, "w", encoding="utf-8") as f:
        json.dump({"atualizado": datetime.now(timezone.utc).isoformat(), "ibovespa": ibovespa(), "novela": nov,
                   "bolsas": bol, "alertas": alertas, "rio": rio, "seguranca": seg, "ataques": atq, "categorias": categorias},
                  f, ensure_ascii=False, indent=1)
    gr = graficos()
    if gr:  # se o Yahoo falhar, o graficos.json anterior continua valendo
        with open(Path(destino).with_name("graficos.json"), "w", encoding="utf-8") as f:
            json.dump({"atualizado": datetime.now(timezone.utc).isoformat(), "series": gr}, f, ensure_ascii=False,
                      separators=(",", ":"))
    print(f"Gravado em {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "noticias.json"))
