// Widget "Chuva agora" para o app Scriptable (iPhone) — tela de bloqueio e tela inicial.
// Como usar: no Scriptable, crie um script novo, cole este texto e salve (nome: Chuva).
// Depois adicione um widget do Scriptable e, em "Script", escolha "Chuva".
// Em "Parameter" (parametro) escreva: blumenau   ou   bc    (vazio = blumenau).
// Tela de bloqueio: use os formatos retangular, circular ou de uma linha (acima do relógio).
const CIDADE = (args.widgetParameter || "blumenau").trim().toLowerCase();
const URL_DADOS = "https://raw.githubusercontent.com/marcelokielwagen/bom-dia/dados/chuva.json";
const URL_SITE = "https://marcelokielwagen.github.io/bom-dia/";

async function buscar() {
  const r = new Request(URL_DADOS + "?t=" + Date.now());
  r.timeoutInterval = 15;
  return await r.loadJSON();
}

let dados = null, erro = null;
try { dados = await buscar(); } catch (e) { erro = e; }

const c = dados && dados.cidades ? dados.cidades[CIDADE] : null;
const idadeMin = dados ? Math.round((Date.now() - new Date(dados.atualizado).getTime()) / 60000) : null;
const velho = idadeMin !== null && idadeMin > 40;      // dados parados ha muito tempo: avisa
const COR = ["#9aa4b2", "#8fd0f5", "#2f7fd1", "#ffb700", "#e23b2e"];
const ICO = {chovendo: "cloud.rain.fill", chega: "cloud.drizzle.fill", seca: "sun.max.fill"};

const titulo = !c ? "Chuva: sem dados" : (velho ? "⚠️ " : "") + c.titulo;
const sub = !c ? "Abra o app e tente de novo" : (velho ? `dados de ${idadeMin} min atrás` : c.curto);
const cor = c ? COR[c.intensidade || 0] : COR[0];
const nome = c ? c.nome : CIDADE;

const w = new ListWidget();
w.url = URL_SITE;
w.refreshAfterDate = new Date(Date.now() + 10 * 60 * 1000);   // o iPhone decide quando; é só um pedido

const fam = config.widgetFamily;
if (fam === "accessoryInline") {
  w.addText(c ? `${c.estado === "seca" ? "☀️" : "🌧️"} ${titulo}` : "Chuva: sem dados");
} else if (fam === "accessoryCircular") {
  // círculo: minutos até a chuva (ou até parar); "—" se seco
  const m = c && c.minutos !== null && c.minutos !== undefined ? c.minutos : null;
  const t = w.addText(c ? (c.estado === "seca" ? "☀️" : (m === null ? "🌧️" : (m >= 60 ? Math.floor(m / 60) + "h" + String(m % 60).padStart(2, "0") : m + "'"))) : "?");
  t.font = Font.boldSystemFont(20); t.centerAlignText();
  const s = w.addText(c ? (c.estado === "chovendo" ? "para" : c.estado === "chega" ? "chove" : "seco") : "");
  s.font = Font.systemFont(9); s.centerAlignText();
} else if (fam === "accessoryRectangular") {
  const a = w.addText(titulo); a.font = Font.boldSystemFont(14); a.minimumScaleFactor = .7;
  const b = w.addText(sub); b.font = Font.systemFont(12); b.minimumScaleFactor = .7;
  const d = w.addText(nome); d.font = Font.systemFont(10); d.textOpacity = .7;
} else {
  // tela inicial (pequeno/médio): fundo escuro com cor da intensidade
  w.backgroundColor = new Color("#14202e");
  w.setPadding(14, 14, 14, 14);
  const n = w.addText(nome.toUpperCase()); n.font = Font.boldSystemFont(10); n.textColor = new Color("#a3adbd");
  w.addSpacer(6);
  if (c) {
    const im = w.addImage(SFSymbol.named(ICO[c.estado] || "cloud.fill").image);
    im.imageSize = new Size(28, 28); im.tintColor = new Color(cor);
    w.addSpacer(4);
  }
  const a = w.addText(titulo); a.font = Font.boldSystemFont(18); a.textColor = Color.white(); a.minimumScaleFactor = .7;
  const b = w.addText(sub); b.font = Font.systemFont(13); b.textColor = new Color("#a3adbd"); b.minimumScaleFactor = .7;
  if (c && c.tira && fam !== "small") {
    w.addSpacer(8);
    const linha = w.addStack(); linha.spacing = 3;
    c.tira.forEach(v => {
      const q = linha.addStack(); q.size = new Size(14, 10); q.cornerRadius = 3;
      q.backgroundColor = new Color(v ? COR[v] : "#2a3748");
    });
    const e = w.addText("agora → +2 h"); e.font = Font.systemFont(9); e.textColor = new Color("#a3adbd");
  }
}

if (config.runsInWidget) Script.setWidget(w);
else await w.presentMedium();
Script.complete();
