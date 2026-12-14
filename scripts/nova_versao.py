"""Marca uma versao nova do site (rode antes de publicar uma mudanca na pagina).

Quem abre o site depois disso (inclusive pelo atalho do celular) recebe a pagina nova
na hora, em vez da copia antiga guardada no aparelho.
Uso: python -I scripts/nova_versao.py
"""
import json
import re
import time
from pathlib import Path

raiz = Path(__file__).resolve().parent.parent
build = time.strftime("%Y%m%d%H%M%S")


def marcar(nome, marcadores):
    arq = raiz / nome
    html = arq.read_text(encoding="utf-8")
    for padrao, troca in marcadores:
        html, n = re.subn(padrao, troca, html, count=1)
        if n != 1:
            raise SystemExit(f"Nao achei o marcador de versao {padrao!r} em {nome}")
    arq.write_text(html, encoding="utf-8", newline="\n")


marcar("index.html", [
    (r'var B="[^"]*"', f'var B="{build}"'),
    (r'frases\.js\?v=[^"]*', f"frases.js?v={build}"),
    (r'radar\.js\?v=[^"]*', f"radar.js?v={build}"),
])
marcar("mapa.html", [
    (r'var B="[^"]*"', f'var B="{build}"'),
    (r'radar\.js\?v=[^"]*', f"radar.js?v={build}"),
])
(raiz / "versao.json").write_text(json.dumps({"build": build}) + "\n", encoding="utf-8", newline="\n")
print("versao", build)
