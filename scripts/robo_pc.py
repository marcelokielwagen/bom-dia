"""Robo do PC: reforco do robo do GitHub, rodado pelo Agendador de Tarefas do Windows a cada 10 minutos.

Por que existe: o GitHub atrasa muito as tarefas agendadas (a chuva rodava ~5 vezes por dia) e alguns
sites (AlertaBlu, INMET, CISO Advisor, BC Noticias) nao respondem a ele, mas respondem a um PC no Brasil.

  chuva e aeroporto: toda vez, na branch "dados" (sempre um unico commit)
  noticias, bolsas e rio: quando o que esta no ar tem mais de 55 minutos

Trabalha numa copia propria do projeto (pasta .robo, fora do git), para nunca mexer nos arquivos em edicao.
So publica dados; usa os programas que ja estao publicados na branch main. Registro em .robo/registro.txt.
Instalar ou reinstalar a tarefa: scripts/instalar_robo_pc.ps1
"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BASE = RAIZ / ".robo"
COPIA = BASE / "copia"
REGISTRO = BASE / "registro.txt"
PYTHON = str(Path(sys.executable).with_name("python.exe"))
AUTOR = ["-c", "user.name=Robo do PC", "-c", "user.email=robo-pc@users.noreply.github.com"]
IDADE_NOTICIAS = 55 * 60


def anotar(texto):
    linhas = REGISTRO.read_text(encoding="utf-8").splitlines()[-400:] if REGISTRO.exists() else []
    linhas.append(f"{datetime.now():%d/%m %H:%M:%S} {texto}")
    REGISTRO.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def rodar(*cmd, pasta=COPIA, limite=180, **ambiente):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "PYTHONUTF8": "1", **ambiente}
    r = subprocess.run(cmd, cwd=pasta, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=limite, creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:
        raise RuntimeError(f"{' '.join(cmd[:4])}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r


def preparar():
    if not (COPIA / ".git").exists():
        origem = rodar("git", "remote", "get-url", "origin", pasta=RAIZ).stdout.strip()
        rodar("git", "clone", "-q", "--single-branch", "--branch", "main", origem, str(COPIA), pasta=BASE)
    rodar("git", "fetch", "-q", "origin", "main")
    rodar("git", "reset", "-q", "--hard", "origin/main")


def chuva():
    with tempfile.TemporaryDirectory() as tmp:
        saida = Path(tmp) / "dados"
        rodar(PYTHON, "-I", "scripts/chuva.py", str(saida))
        rodar(PYTHON, "-I", "scripts/metar.py", str(saida))
        indice = {"GIT_INDEX_FILE": str(Path(tmp) / "indice")}  # monta o commit sem trocar de branch
        rodar("git", f"--work-tree={saida}", "add", "-A", ".", pasta=saida, GIT_DIR=str(COPIA / ".git"), **indice)
        arvore = rodar("git", "write-tree", **indice).stdout.strip()
        commit = rodar("git", *AUTOR, "commit-tree", arvore, "-m", "Chuva").stdout.strip()
        rodar("git", "push", "-q", "--force", "origin", f"{commit}:refs/heads/dados")
    anotar("chuva ok")


def noticias():
    feito = datetime.fromisoformat(json.loads((COPIA / "noticias.json").read_text(encoding="utf-8"))["atualizado"])
    if (datetime.now(timezone.utc) - feito).total_seconds() < IDADE_NOTICIAS:
        return
    r = rodar(PYTHON, "-I", "scripts/noticias.py", "noticias.json", limite=300)
    rodar("git", "add", "noticias.json", "graficos.json")
    rodar("git", *AUTOR, "commit", "-q", "-m", "Atualiza noticias")
    rodar("git", "push", "-q", "origin", "HEAD:main")  # se o GitHub gravou antes, falha e tenta na proxima
    anotar("noticias ok" + (" | " + r.stderr.strip().replace("\n", " | ") if r.stderr.strip() else ""))


def main():
    BASE.mkdir(exist_ok=True)
    try:
        preparar()
    except Exception as e:
        anotar(f"sem acesso ao GitHub: {e}")
        return 1
    erro = 0
    for parte in (chuva, noticias):  # uma parte com problema nao impede a outra
        try:
            parte()
        except Exception as e:
            anotar(f"FALHOU {parte.__name__}: {e}")
            erro = 1
    return erro


if __name__ == "__main__":
    sys.exit(main())
