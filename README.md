# Bom Dia

Página do dia para **Blumenau** e **Balneário Camboriú**:

| Parte | De onde vem |
|---|---|
| Resumo do dia no topo: aviso grave do INMET, temperatura, chuva, rio, faturas e feriado | Calculado na página com os dados abaixo |
| Previsão de hoje hora a hora, gráfico da temperatura e a semana | [Open-Meteo](https://open-meteo.com/), buscada ao abrir a página (sempre atual) |
| Chuva agora: mapa do radar (últimas 2 h + previsão de 2 h, com play e botão "Onde estou") e aviso "chuva chega em X min" (calculado na própria página) | [RainViewer](https://www.rainviewer.com/) + mapa do OpenStreetMap, buscado ao abrir a página |
| Em Balneário Camboriú: temperatura e vento medidos no aeroporto de Navegantes e a previsão da aviação para ~24 h | Boletins METAR e TAF (aviationweather.gov), lido pelo robô junto com a chuva |
| Rio Itajaí-Açu em Blumenau, avisos do INMET e notícias de segurança em português | AlertaBlu, INMET e sites brasileiros, pelo robô |
| Gráficos (dia, semana, mês, ano) ao tocar nos índices, bancos, dólar, euro e Bitcoin | Yahoo Finance, gravado pelo robô em `graficos.json` |
| Ranking diário dos 10 países mais atacados (computador, navegação, e-mail, rede, ransomware) | Kaspersky Cyberthreat Map, lido pelo robô |
| Fechamento e vencimento das faturas dos cartões | Calculado na página (lista `CARTOES` em `index.html`) |
| Cotações (dólar, euro, bitcoin) ao vivo; Ibovespa pelo robô | AwesomeAPI e Yahoo Finance |
| Horário da novela Quem Ama Cuida | Grade da Globo (NSC TV), pelo robô |
| Frase motivacional, frase e cor do dia de Câncer | `frases.js` — troca sozinha a cada dia |
| Notícias em 4 abas: Mundo, Política, TI e Segurança, Ações e Mercado | Vários sites (lista em `scripts/noticias.py`); só as dos últimos 3 dias, sem repetir. Os robôs rodam `scripts/noticias.py` e gravam `noticias.json` |

## Arquivos

| Arquivo | O que é |
|---|---|
| `index.html` | A página |
| `frases.js` | Listas de frases (edite à vontade) |
| `noticias.json` | Notícias resumidas (gerado automaticamente) |
| `scripts/noticias.py` | Baixa as notícias. Uso local: `python -I scripts/noticias.py noticias.json` |
| `.github/workflows/` | Agendas do GitHub (chuva e notícias): são a reserva quando o PC está desligado |
| `scripts/robo_pc.py` | Robô do PC: a cada 10 min atualiza chuva e aeroporto; de hora em hora, notícias, bolsas e rio. Registro em `.robo/registro.txt` |
| `scripts/instalar_robo_pc.ps1` | Cria a tarefa "BomDia Robo" no Agendador do Windows |

Desenvolvido por Claude Opus 5.5 e 5.6.
