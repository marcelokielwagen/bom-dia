// Widget "Chuva agora" para o app Scriptable (iPhone): descobre onde você está e mostra
// quando a chuva começa ou termina, com a linha do tempo das próximas 2 horas.
// Como usar: no Scriptable, crie um script novo, cole este texto e salve (nome: Chuva).
// Adicione um widget do Scriptable (tela inicial ou de bloqueio) e escolha o script "Chuva".
// Na primeira vez, libere a localização para o Scriptable (de preferência "Sempre").
// Parameter (opcional): deixe vazio para usar a sua posição, ou escreva  blumenau  /  bc  para fixar a cidade.

const BASE = "https://raw.githubusercontent.com/marcelokielwagen/bom-dia/dados/";
const SITE = "https://marcelokielwagen.github.io/bom-dia/";
const FIXAS = {blumenau: {nome: "Blumenau", lat: -26.9194, lon: -49.0661}, bc: {nome: "Balneário Camboriú", lat: -26.9906, lon: -48.6348}};

// ==== NUCLEO (sem nada do iPhone; testado fora dele) ====
const Z = 7, T = 256;
const NOMES = ["Sem chuva", "Chuva fraca", "Chuva moderada", "Chuva forte", "Chuva muito forte"];
const CORES = ["#5b6573", "#4fb3ff", "#1e90ff", "#ffb700", "#ff4d3d"];

function mundo(lat, lon) {
  const n = T * (1 << Z), s = Math.sin(lat * Math.PI / 180);
  return {x: (lon + 180) / 360 * n, y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n};
}
// Arquivo do tile e posição na grade para uma coordenada
function celula(lat, lon) {
  const w = mundo(lat, lon), tx = Math.floor(w.x / T), ty = Math.floor(w.y / T);
  return {tx, ty, arquivo: `t_${tx}_${ty}.json`, px: w.x - tx * T, py: w.y - ty * T};
}
// Série de passos (de 5 em 5 min) do ponto, já descontando o tempo desde o radar.
// Códigos: 0 sem chuva · 1..4 chuva certa (fraca..muito forte) · 5..8 só possível (fraca..muito forte) · 9 sem dado
function serieDoPonto(tile, px, py, agoraMs) {
  const i = Math.min(tile.n - 1, Math.max(0, Math.floor(px / tile.g))), j = Math.min(tile.n - 1, Math.max(0, Math.floor(py / tile.g)));
  const s = tile.tab[tile.idx[j * tile.n + i]].split("").map(ch => ch === "9" ? 9 : ch >= "a" ? ch.charCodeAt(0) - 97 + 5 : Number(ch));
  const passos = Math.max(0, Math.min(6, Math.round((agoraMs / 1000 - tile.radar) / 300)));
  return {niveis: s.slice(passos), atrasoMin: Math.round((agoraMs / 1000 - tile.radar) / 60)};
}
const hm = m => Math.floor(m / 60) + ":" + String(m % 60).padStart(2, "0");
// Resume a série: título, texto da direita e quando muda
function resumo(c) {
  if (c[0] === 9) return {estado: "semradar", nivel: 0, titulo: "Sem radar aqui", rotulo: "Fora da", valor: "cobertura", min: null};
  const ate = c.findIndex(x => x === 9), alcance = ate < 0 ? c.length : ate;
  const certo = c.map(x => x >= 1 && x <= 4 ? x : 0), poss = c.map(x => x >= 5 && x <= 8 ? x - 4 : 0);
  const pico = (v, de, fim) => Math.max(0, ...v.slice(de, fim + 1));
  const semChuva3 = (k) => certo[k] === 0 && certo[k + 1] === 0 && certo[k + 2] === 0;   // 15 min seguidos sem chuva certa
  if (certo[0] > 0) {
    let fim = -1;
    for (let k = 1; k < alcance - 2; k++) if (semChuva3(k)) { fim = k; break; }
    const nivel = Math.max(certo[0], pico(certo, 0, fim < 0 ? alcance - 1 : fim));
    return fim < 0 ? {estado: "chovendo", nivel, titulo: NOMES[nivel], rotulo: "Sem previsão", valor: "de parar", min: null}
                   : {estado: "chovendo", nivel, titulo: NOMES[nivel], rotulo: "Termina em", valor: hm(Math.max(5, fim * 5)), min: fim * 5};
  }
  const ini = certo.findIndex((x, k) => k < alcance && x > 0);
  if (ini > 0) {
    let fim = ini; while (fim < alcance - 2 && !semChuva3(fim)) fim++;
    const nivel = pico(certo, ini, Math.min(fim, alcance - 1));
    return {estado: "chega", nivel, titulo: NOMES[nivel], rotulo: "Começa em", valor: hm(ini * 5), min: ini * 5};
  }
  const ip = poss.findIndex((x, k) => k < alcance && x > 0);
  if (ip > 0) return {estado: "possivel", nivel: pico(poss, ip, Math.min(ip + 6, alcance - 1)), titulo: "Possível chuva", rotulo: "Talvez em", valor: hm(ip * 5), min: ip * 5};
  return {estado: "seca", nivel: 0, titulo: "Sem chuva", rotulo: "Próximas 2 h", valor: "secas", min: null};
}
// ==== FIM DO NUCLEO ====

async function pegarJSON(arquivo) {
  const r = new Request(BASE + arquivo + "?t=" + Math.floor(Date.now() / 60000));
  r.timeoutInterval = 20;
  return await r.loadJSON();
}

// Onde estou: GPS (aproximado, rápido); se falhar, usa o último lugar conhecido
async function onde() {
  const fm = FileManager.local(), arq = fm.joinPath(fm.documentsDirectory(), "chuva_local.json");
  const param = (args.widgetParameter || "").trim().toLowerCase();
  if (FIXAS[param]) return FIXAS[param];
  try {
    Location.setAccuracyToHundredMeters();   // GPS preciso (~100 m)
    const l = await Location.current();
    let nome = "Aqui";
    try { const g = await Location.reverseGeocode(l.latitude, l.longitude, "pt_BR"); nome = g[0].locality || g[0].subAdministrativeArea || nome; } catch (e) {}
    const p = {nome, lat: l.latitude, lon: l.longitude};
    fm.writeString(arq, JSON.stringify(p));
    return p;
  } catch (e) {
    if (fm.fileExists(arq)) return JSON.parse(fm.readString(arq));
    return FIXAS.blumenau;
  }
}

// Linha do tempo: barras de 5 em 5 min, com traços e horas a cada 30 min
function desenharLinha(r, largura, altura, comHoras) {
  const dc = new DrawContext();
  dc.size = new Size(largura, altura); dc.opaque = false; dc.respectScreenScale = true;
  const topo = 4, base = altura - (comHoras ? 34 : 4), alto = base - topo, passos = 24, w = largura / passos;
  const agora = new Date(), inicio = agora.getTime();
  if (comHoras) {
    dc.setFont(Font.systemFont(26)); dc.setTextColor(new Color("#8e8e93"));
    for (let m = 0; m <= 120; m++) {
      const t = new Date(inicio + m * 60000);
      if (t.getMinutes() % 30 !== 0) continue;
      const x = Math.round(m / 120 * (largura - 2)) + 1;
      dc.setFillColor(new Color("#3a3f4a")); dc.fillRect(new Rect(x, topo, 2, alto));
      const txt = String(t.getHours()).padStart(2, "0") + ":" + String(t.getMinutes()).padStart(2, "0");
      dc.drawTextInRect(txt, new Rect(Math.min(x - 8, largura - 90), altura - 30, 110, 30));
    }
  }
  r.niveis.slice(0, passos).forEach((v, k) => {
    if (v === 9 || v === 0) return;
    const poss = v >= 5, nv = poss ? v - 4 : v;
    const h = alto * (0.22 + 0.2 * nv) * (poss ? 0.7 : 1);
    dc.setFillColor(new Color(CORES[nv], poss ? 0.4 : 1));
    const p = new Path(); p.addRoundedRect(new Rect(k * w + 2, base - h, w - 4, h), 4, 4); dc.addPath(p); dc.fillPath();
  });
  if (!r.niveis.slice(0, passos).some(v => v > 0 && v !== 9)) {   // seco: um tracinho no chão
    dc.setFillColor(new Color("#3a3f4a")); dc.fillRect(new Rect(0, base - 3, largura, 3));
  }
  return dc.getImage();
}

// ----- Monta o widget -----
const lugar = await onde();
let r = null, aviso = "", atraso = 0;
try {
  const c = celula(lugar.lat, lugar.lon), tile = await pegarJSON(c.arquivo);
  const s = serieDoPonto(tile, c.px, c.py, Date.now());
  atraso = s.atrasoMin; r = {...resumo(s.niveis), niveis: s.niveis};
  if (atraso > 40) aviso = `⚠️ dados de ${atraso} min atrás`;
} catch (e) {
  aviso = String(e).includes("404") || String(e).includes("Parse") ? "Fora da área coberta" : "Sem conexão agora";
}

const w = new ListWidget();
w.url = SITE + "mapa.html#" + lugar.lat.toFixed(4) + "," + lugar.lon.toFixed(4);   // abre so o mapa do tempo, ja no seu ponto (o que vem depois do "#" nao vai para o servidor)
w.refreshAfterDate = new Date(Date.now() + 10 * 60 * 1000);   // pedido; quem decide é o iPhone
const fam = config.widgetFamily || "medium";
const icone = r ? (r.estado === "semradar" ? "antenna.radiowaves.left.and.right.slash" : r.estado === "seca" ? "sun.max.fill" : r.estado === "possivel" ? "cloud.sun.rain.fill" : r.nivel >= 3 ? "cloud.heavyrain.fill" : r.nivel === 2 ? "cloud.rain.fill" : "cloud.drizzle.fill") : "exclamationmark.triangle.fill";

if (fam === "accessoryInline") {
  w.addText(r ? `${r.estado === "seca" ? "☀️" : r.estado === "possivel" ? "🌦️" : "🌧️"} ${r.estado === "seca" ? "Sem chuva em 2 h" : r.rotulo + " " + r.valor}` : "Chuva: " + aviso);
} else if (fam === "accessoryCircular") {
  const t = w.addText(r ? (r.estado === "seca" ? "☀️" : (r.min === null ? "🌧️" : (r.min >= 60 ? hm(r.min) : r.min + "'"))) : "?");
  t.font = Font.boldSystemFont(20); t.centerAlignText();
  const s = w.addText(r ? (r.estado === "chovendo" ? "para" : r.estado === "chega" ? "chove" : r.estado === "possivel" ? "talvez" : "seco") : "");
  s.font = Font.systemFont(9); s.centerAlignText();
} else if (fam === "accessoryRectangular") {
  // tela de bloqueio: como está agora, quando muda e de que hora é o radar
  const agoraTxt = !r ? aviso : r.estado === "chovendo" ? "Agora: " + r.titulo.toLowerCase() : r.estado === "semradar" ? "Sem radar aqui" : "Agora: sem chuva";
  const mudaTxt = !r ? "" : r.estado === "chovendo" ? (r.min === null ? "Sem previsão de parar" : "Termina em " + r.valor)
    : r.estado === "chega" ? "Começa em " + r.valor : r.estado === "possivel" ? "Talvez chova em " + r.valor
    : r.estado === "seca" ? "Sem chuva em 2 h" : "";
  const a = w.addText(agoraTxt); a.font = Font.systemFont(12); a.minimumScaleFactor = .7; a.lineLimit = 1;
  if (mudaTxt) { const b = w.addText(mudaTxt); b.font = Font.boldSystemFont(16); b.minimumScaleFactor = .6; b.lineLimit = 1; }
  const radarHora = new Date(Date.now() - atraso * 60000).toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit"});
  const d = w.addText(lugar.nome + (r ? " · radar " + radarHora : "")); d.font = Font.systemFont(10); d.textOpacity = .7; d.lineLimit = 1;
} else {
  w.backgroundColor = new Color("#000000"); w.setPadding(14, 16, 12, 16);
  const topo = w.addStack(); topo.centerAlignContent();
  const ic = topo.addImage(SFSymbol.named(icone).image); ic.imageSize = new Size(34, 34); ic.tintColor = new Color(r ? CORES[r.nivel] : "#8e8e93");
  topo.addSpacer(10);
  const esq = topo.addStack(); esq.layoutVertically();
  const t = esq.addText(r ? r.titulo : "Chuva"); t.font = Font.boldSystemFont(20); t.textColor = Color.white(); t.minimumScaleFactor = .7; t.lineLimit = 1;
  const c = esq.addText(lugar.nome); c.font = Font.systemFont(14); c.textColor = new Color("#8e8e93"); c.lineLimit = 1;
  topo.addSpacer();
  if (r) {
    const dir = topo.addStack(); dir.layoutVertically();
    const a = dir.addText(r.rotulo); a.font = Font.systemFont(14); a.textColor = new Color("#8e8e93"); a.rightAlignText();
    const b = dir.addText(r.valor); b.font = Font.systemFont(20); b.textColor = Color.white(); b.rightAlignText();
  }
  w.addSpacer();
  if (r) {
    const radarHora = new Date(Date.now() - atraso * 60000).toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit"});
    const d = w.addText("Radar das " + radarHora); d.font = Font.systemFont(12); d.textColor = new Color("#8e8e93");
  }
  if (aviso) { const av = w.addText(aviso); av.font = Font.systemFont(11); av.textColor = new Color("#ffb700"); }
}

if (config.runsInWidget) Script.setWidget(w);
else await w.presentMedium();
Script.complete();
