/* Radar de chuva: mapa 3D + previsao de 2 h. Usado pela pagina Bom Dia (index.html) e pela pagina so do mapa (mapa.html).
   Espera estas coisas da pagina: $(id), TZ, lugar() e a variavel iniciando. */
async function enderecoDe(lat, lon) {
  const chave = "end:" + lat.toFixed(4) + "," + lon.toFixed(4);
  try { const c = localStorage.getItem(chave); if (c) return c; } catch (e) {}
  try {
    const r = await fetch("https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=18&accept-language=pt-BR&lat=" + lat.toFixed(5) + "&lon=" + lon.toFixed(5));
    if (!r.ok) return null;
    const a = (await r.json()).address || {};
    const rua = a.road || a.pedestrian || a.path || a.residential || "";
    const bairro = a.suburb || a.neighbourhood || a.quarter || a.city_district || "";
    const cid = a.city || a.town || a.village || a.municipality || "";
    const uf = (a["ISO3166-2-lvl4"] || "").split("-")[1] || "";
    const t = [rua ? rua + (a.house_number ? ", " + a.house_number : "") : "", bairro, cid ? cid + (uf ? " - " + uf : "") : ""].filter(Boolean).join(", ");
    if (t) {
      try {
        const velhas = Object.keys(localStorage).filter(k => k.startsWith("end:"));
        if (velhas.length > 30) velhas.slice(0, velhas.length - 30).forEach(k => localStorage.removeItem(k));
        localStorage.setItem(chave, t);
      } catch (e) {}
    }
    return t || null;
  } catch (e) { return null; }
}

// ---------- Chuva agora: radar do RainViewer + previsao propria (movimento da chuva) ----------
// Pega as imagens do radar das ultimas 2 horas, mede para onde a chuva anda e projeta ate a cidade.
(function () {
  const Z = 7, T = 256, MET = 128;            // zoom maximo do radar, tamanho do tile, meia-janela de analise (px)
  const LIM = 15;                             // dBZ minimo para contar como chuva
  const KMPX = c => 40075.016 * Math.cos(c.lat * Math.PI / 180) / (T * (1 << Z));
  let host = "", quadros = [], pedido = 0, anim = null, estado = null;

  const mundo = (lat, lon) => {
    const n = T * (1 << Z), s = Math.sin(lat * Math.PI / 180);
    return {x: (lon + 180) / 360 * n, y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n};
  };
  const img = (url, cors) => new Promise(res => {
    const i = new Image(); if (cors) i.crossOrigin = "anonymous";
    i.onload = () => res(i); i.onerror = () => res(null); i.src = url;
  });
  const hm = m => m < 60 ? m + " min" : Math.floor(m / 60) + "h" + (m % 60 ? String(m % 60).padStart(2, "0") : "");
  const hora = ts => new Date(ts * 1000).toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit", timeZone: TZ});
  const mmh = d => Math.pow(Math.pow(10, d / 10) / 200, 0.625);
  const nivel = d => d < LIM ? 0 : d < 25 ? 1 : d < 35 ? 2 : d < 45 ? 3 : 4;
  const NOME = ["sem chuva", "chuva fraca", "chuva moderada", "chuva forte", "chuva muito forte"];
  const COR = ["", "#8fd0f5", "#2f7fd1", "#ffb700", "#e23b2e"];

  // tiles que cobrem a janela de analise ao redor da cidade
  function janela(c) {
    const w = mundo(c.lat, c.lon), ox = Math.floor(w.x) - MET, oy = Math.floor(w.y) - MET;
    const tiles = [];
    for (let ty = Math.floor(oy / T); ty <= Math.floor((oy + 2 * MET - 1) / T); ty++)
      for (let tx = Math.floor(ox / T); tx <= Math.floor((ox + 2 * MET - 1) / T); tx++) tiles.push({tx, ty});
    return {ox, oy, cx: w.x - ox, cy: w.y - oy, tiles};
  }
  const urlRadar = (q, t, cor) => `${host}${q.path}/${T}/${Z}/${t.tx}/${t.ty}/${cor ? "2/1_0" : "0/0_0"}.png`;

  // Quadro -> matriz de dBZ (esquema "preto e branco" do RainViewer: tom de cinza = dBZ + 32)
  async function lerDbz(q, J) {
    const imgs = await Promise.all(J.tiles.map(t => img(urlRadar(q, t, false), true)));
    if (imgs.some(i => !i)) return null;
    const cv = document.createElement("canvas"); cv.width = cv.height = 2 * MET;
    const g = cv.getContext("2d", {willReadFrequently: true});
    J.tiles.forEach((t, k) => g.drawImage(imgs[k], t.tx * T - J.ox, t.ty * T - J.oy));
    const px = g.getImageData(0, 0, 2 * MET, 2 * MET).data, out = new Float32Array(4 * MET * MET);
    for (let i = 0; i < out.length; i++) out[i] = px[i * 4 + 3] < 128 ? -32 : px[i * 4] - 32;
    return out;
  }

  // Quanto a chuva andou entre dois quadros (em px): testa deslocamentos perto do palpite (gx,gy) e fica com o que mais combina
  function deslocamento(novo, velho, gx = 0, gy = 0, S = 16) {
    const W = 2 * MET, R = 80, c = MET, f = v => v >= LIM ? v : 0;
    let n = 0;
    for (let y = c - R; y < c + R; y += 2) for (let x = c - R; x < c + R; x += 2) if (novo[y * W + x] >= LIM) n++;
    if (n < 40) return null;
    const cand = [];
    for (let dy = gy - S; dy <= gy + S; dy++) for (let dx = gx - S; dx <= gx + S; dx++)
      if (Math.abs(dx) + R < MET - 1 && Math.abs(dy) + R < MET - 1) cand.push([dx, dy]);
    cand.sort((p, q) => Math.hypot(p[0] - gx, p[1] - gy) - Math.hypot(q[0] - gx, q[1] - gy));
    let melhor = Infinity, bx = gx, by = gy;
    for (const [dx, dy] of cand) {
      let e = 0;
      for (let y = c - R; y < c + R; y += 2) for (let x = c - R; x < c + R; x += 2)
        e += Math.abs(f(novo[y * W + x]) - f(velho[(y - dy) * W + (x - dx)]));
      if (e < melhor - 1e-6) { melhor = e; bx = dx; by = dy; }
    }
    return {dx: bx, dy: by};
  }

  // dBZ maximo perto de um ponto da matriz (null se estiver fora da janela)
  function amostra(m, x, y) {
    const W = 2 * MET, xi = Math.round(x), yi = Math.round(y), r = 2;
    if (xi < r || yi < r || xi >= W - r || yi >= W - r) return null;
    let mx = -32;
    for (let j = -r; j <= r; j++) for (let i = -r; i <= r; i++) mx = Math.max(mx, m[(yi + j) * W + xi + i]);
    return mx;
  }

  function analisar(mats, J) {
    const n = mats.length - 1, ult = mats[n];
    let v = {x: 0, y: 0}, movel = false;
    // 1) passo de 10 min (aguenta chuva rapida), media dos pares que concordam
    const p = [];
    for (let k = n; k >= 1 && p.length < 3; k--) if (mats[k] && mats[k - 1]) { const r = deslocamento(mats[k], mats[k - 1]); if (r) p.push(r); }
    if (p.length) {
      const ref = p[0], ok = p.filter(r => Math.hypot(r.dx - ref.dx, r.dy - ref.dy) <= 3);
      v = {x: ok.reduce((s, r) => s + r.dx, 0) / ok.length, y: ok.reduce((s, r) => s + r.dy, 0) / ok.length}; movel = true;
      // 2) refina com 30 min (mais fino para chuva lenta)
      if (n >= 3 && mats[n - 3]) {
        const r = deslocamento(ult, mats[n - 3], Math.round(v.x * 3), Math.round(v.y * 3), 4);
        if (r) v = {x: r.dx / 3, y: r.dy / 3};
      }
    }
    const serie = [];                         // dBZ previsto na cidade de 5 em 5 min
    let limite = null;
    for (let t = 0; t <= 120; t += 5) {
      const k = t / 10, d = amostra(ult, J.cx - v.x * k, J.cy - v.y * k);
      if (d === null) { limite = t; break; }
      serie.push(d);
    }
    // existe chuva em algum lugar da janela?
    let eco = 0;
    for (let i = 0; i < ult.length; i += 3) if (ult[i] >= LIM) eco++;
    return {v, movel, serie, limite, eco};
  }

  function texto(r, c) {
    const s = r.serie, niv = s.map(nivel), km = KMPX(c);
    const vel = Math.hypot(r.v.x, r.v.y) * km * 6;                 // km/h
    const dirs = ["Leste", "Sudeste", "Sul", "Sudoeste", "Oeste", "Noroeste", "Norte", "Nordeste"];
    const ang = (Math.atan2(r.v.y, r.v.x) * 180 / Math.PI + 360) % 360;
    const rumo = dirs[Math.round(ang / 45) % 8];
    const deslocando = r.movel && vel >= 3;
    let frase, det = "";
    const max = (de, ate) => Math.max(0, ...niv.slice(de / 5, ate / 5 + 1));
    if (niv[0] > 0) {
      let fim = null;
      for (let i = 1; i < niv.length - 1; i++) if (niv[i] === 0 && niv[i + 1] === 0) { fim = i * 5; break; }
      const nome = NOME[max(0, fim ?? 120)];
      frase = fim === null
        ? (r.limite ? `🌧️ Chovendo agora (${NOME[niv[0]]}), sem previsão de parar` : `🌧️ Chovendo agora (${NOME[niv[0]]}), sem sinal de parar nas próximas 2 h`)
        : `🌧️ Chovendo agora — deve parar em ~${hm(Math.max(5, Math.round(fim / 5) * 5))}`;
      if (fim !== null) det = `Mais forte nesse período: ${nome}.`;
    } else {
      const ini = niv.findIndex(x => x > 0);
      if (ini > 0) {
        let fim = ini; while (fim < niv.length - 1 && !(niv[fim] === 0 && niv[fim + 1] === 0)) fim++;
        const dur = (fim - ini) * 5, nome = NOME[max(ini * 5, Math.min(fim * 5, 120))];
        frase = `🌦️ Chuva chega em ~${hm(ini * 5)}`;
        det = fim >= niv.length - 1 ? `Deve ser ${nome}, e continuar além das próximas 2 h.` : `Deve ser ${nome}, por uns ${hm(Math.max(10, dur))}.`;
      } else if (r.eco === 0) {
        frase = "😎 Sem chuva num raio de ~140 km"; det = "Nenhum eco de chuva no radar agora.";
      } else if (!deslocando && r.eco > 0) {
        frase = "🌤️ Sem chuva aqui agora"; det = "Há chuva na região, mas sem rumo definido para a cidade.";
      } else {
        frase = "😎 Sem chuva prevista nas próximas 2 horas";
        det = "Há chuva na região, mas ela não deve chegar aqui nesse período.";
      }
    }
    if (deslocando) det += (det ? " " : "") + `Chuva da região se move para ${rumo} a ~${Math.round(vel / 5) * 5 || 5} km/h.`;
    if (r.limite && r.limite < 120) det += ` Previsão confiável até ~${hm(r.limite)}.`;
    return {frase, det, niv};
  }

  function tira(niv) {
    const el = $("radar-tira"); el.innerHTML = "";
    for (let b = 0; b < 12; b++) {
      const v = niv.slice(b * 2, b * 2 + 2), d = document.createElement("i");
      if (!v.length) { d.style.opacity = ".25"; }
      else { const m = Math.max(...v); if (m > 0) d.style.background = COR[m]; }
      d.title = `${hm(b * 10)} → ` + (v.length ? NOME[Math.max(...v)] : "sem dados");
      el.appendChild(d);
    }
    $("radar-previsao").hidden = false;
  }

  // ----- Mapa e player (passado de 2 h + previsao de 2 h) -----
  // Cores no estilo "azul universal" do RainViewer: dBZ -> RGBA
  // azul claro (chuva fraca) -> azul bem escuro (chuva muito forte); a transparencia diminui com a intensidade
  const PARADAS = [[15,140,200,255,150],[20,105,180,252,185],[25,64,150,240,210],[30,34,115,220,228],[35,22,86,190,240],[40,14,58,155,250],[45,9,36,118,255],[50,6,22,88,255],[60,22,8,64,255]];
  const PAL = (() => {
    const p = new Uint8ClampedArray(4 * 100);
    for (let d = LIM; d < 100; d++) {
      let a = PARADAS[0], b = PARADAS[PARADAS.length - 1];
      for (let i = 0; i < PARADAS.length - 1; i++) if (d >= PARADAS[i][0] && d <= PARADAS[i + 1][0]) { a = PARADAS[i]; b = PARADAS[i + 1]; break; }
      const t = b[0] === a[0] ? 0 : Math.min(1, Math.max(0, (d - a[0]) / (b[0] - a[0])));
      for (let k = 0; k < 4; k++) p[d * 4 + k] = a[k + 1] + (b[k + 1] - a[k + 1]) * t;
    }
    return p;
  })();
  function pintar(dbz) {
    const W = 2 * MET, cv = document.createElement("canvas"); cv.width = cv.height = W;
    const g = cv.getContext("2d"), im = g.createImageData(W, W);
    for (let i = 0; i < dbz.length; i++) { const d = Math.round(dbz[i]); if (d >= LIM) { const o = Math.min(d, 99) * 4; im.data[i * 4] = PAL[o]; im.data[i * 4 + 1] = PAL[o + 1]; im.data[i * 4 + 2] = PAL[o + 2]; im.data[i * 4 + 3] = PAL[o + 3]; } }
    g.putImageData(im, 0, 0);
    return cv;
  }

  // Mosaico 3x3 tiles do quadro mais recente (a chuva que ainda vai entrar na janela vem de fora dela)
  async function lerMosaico(q, J) {
    const cxm = J.ox + J.cx, cym = J.oy + J.cy, mx0 = Math.floor(cxm / T) - 1, my0 = Math.floor(cym / T) - 1, tiles = [];
    for (let b = 0; b < 3; b++) for (let a = 0; a < 3; a++) tiles.push({tx: mx0 + a, ty: my0 + b, a, b});
    const imgs = await Promise.all(tiles.map(t => img(urlRadar(q, t, false), true)));
    if (imgs.some(i => !i)) return null;
    const N = 3 * T, cv = document.createElement("canvas"); cv.width = cv.height = N;
    const g = cv.getContext("2d", {willReadFrequently: true});
    tiles.forEach((t, k) => g.drawImage(imgs[k], t.a * T, t.b * T));
    const px = g.getImageData(0, 0, N, N).data, out = new Float32Array(N * N);
    for (let i = 0; i < out.length; i++) out[i] = px[i * 4 + 3] < 128 ? -32 : px[i * 4] - 32;
    return {dbz: out, N, offx: J.ox - mx0 * T, offy: J.oy - my0 * T};
  }
  // O radar enxerga este ponto? (mascara de cobertura do RainViewer: opaco = sem radar)
  async function semCobertura(J) {
    const wx = J.ox + J.cx, wy = J.oy + J.cy, tx = Math.floor(wx / T), ty = Math.floor(wy / T);
    const im = await img(`https://tilecache.rainviewer.com/v2/coverage/0/${T}/${Z}/${tx}/${ty}/0/0_0.png`, true);
    if (!im) return false;
    const cv = document.createElement("canvas"); cv.width = cv.height = T;
    const g = cv.getContext("2d", {willReadFrequently: true}); g.drawImage(im, 0, 0);
    return g.getImageData(Math.min(T - 1, Math.floor(wx - tx * T)), Math.min(T - 1, Math.floor(wy - ty * T)), 1, 1).data[3] >= 128;
  }

  // ----- Mapa 3D (MapLibre + mapa vetorial OpenFreeMap): as letras sao desenhadas pelo motor, entao acompanham o zoom -----
  const ZOOM_INI = 9.6, CID_ATE = 12.4;      // a cidade some depois do 3o clique no "+" (9,6 -> 12,6)
  const lonDe = x => x / (T * (1 << Z)) * 360 - 180;
  const latDe = y => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / (T * (1 << Z))))) * 180 / Math.PI;
  const cantos = J => { const x0 = J.ox, x1 = J.ox + 2 * MET, y0 = J.oy, y1 = J.oy + 2 * MET; return [[lonDe(x0), latDe(y0)], [lonDe(x1), latDe(y0)], [lonDe(x1), latDe(y1)], [lonDe(x0), latDe(y1)]]; };
  // opacidade da chuva: forte de longe, mais leve ao aproximar (para nao cobrir ruas e bairros)
  const OP = ["interpolate", ["linear"], ["zoom"], 8, .9, 12, .8, 15, .7, 18, .62];
  const OP3 = ["interpolate", ["linear"], ["zoom"], 8, .5, 12, .42, 15, .36, 18, .32];   // no 3D o chao fica so com uma "sombra" da chuva
  const OP_NUV = ["interpolate", ["linear"], ["zoom"], 6, .8, 9, .65, 12, .15];
  const GOES = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/GOES-East_ABI_GeoColor/default/GoogleMapsCompatible_Level7/{z}/{y}/{x}.png";
  const SAT = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
  const INI = window.RADAR_INICIAL || {};   // a pagina so do mapa abre ja em satelite + 3D
  let mapa = null, mapaPronto = null, marcador = null, modoSat = !!INI.sat, modo3d = !!INI.d3, nuvens = false, seq = 0;
  const HORAS = INI.horas || 2, NF = HORAS * 6;   // quadros de previsao: 1 a cada 10 min
  const zoomIni = () => modo3d ? 11.6 : ZOOM_INI, margem = () => ({top: 0, left: 0, right: 0, bottom: INI.margemBaixo || 0});

  function carregarLib() {
    if (window.maplibregl) return Promise.resolve();
    return window._mlp || (window._mlp = new Promise((ok, falha) => {
      const l = document.createElement("link"); l.rel = "stylesheet"; l.href = "https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css"; document.head.appendChild(l);
      const s = document.createElement("script"); s.src = "https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js";
      s.onload = ok; s.onerror = () => { window._mlp = null; falha(new Error("biblioteca do mapa")); }; document.head.appendChild(s);
    }));
  }
  // Ajusta o estilo "liberty": cidade so nos primeiros zooms, bairros e ruas maiores e mais legiveis, satelite e nuvens escondidos
  function ajustarEstilo(st) {
    const L = id => st.layers.find(l => l.id === id);
    const tam = (...p) => ["interpolate", ["linear"], ["zoom"], ...p];
    for (const id of ["label_city", "label_city_capital", "label_town"]) {
      const l = L(id); if (!l) continue;
      l.maxzoom = CID_ATE;
      l.layout["text-size"] = tam(7, 14, 10, 17, 12.4, 20);
      l.paint["text-halo-width"] = 2; l.paint["text-color"] = "#0b1622";
    }
    for (const id of ["label_other", "label_village"]) {
      const l = L(id); if (!l) continue;
      l.minzoom = 10.5; delete l.maxzoom;
      Object.assign(l.layout, {"text-font": ["Noto Sans Bold"], "text-transform": "none", "text-letter-spacing": 0.01, "text-max-width": 7, "text-padding": 4,
        "text-size": tam(10.5, 13, 13, 16, 16, 21)});
      Object.assign(l.paint, {"text-color": "#12263a", "text-halo-color": "rgba(255,255,255,.95)", "text-halo-width": 2.2, "text-halo-blur": .5});
    }
    for (const [id, mz] of [["highway-name-major", 12.5], ["highway-name-minor", 14.2], ["highway-name-path", 15.5]]) {
      const l = L(id); if (!l) continue;
      l.minzoom = mz; l.layout["text-size"] = tam(12, 12, 14, 14, 17, 19);
      l.paint["text-color"] = "#2b3a4a"; l.paint["text-halo-color"] = "rgba(255,255,255,.95)"; l.paint["text-halo-width"] = 2;
    }
    const b3 = L("building-3d"); if (b3) b3.minzoom = 13;
    st.sources.sat = {type: "raster", tiles: [SAT], tileSize: 256, maxzoom: 19, attribution: "Esri"};
    st.sources.dem = {type: "raster-dem", tiles: ["https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"], encoding: "terrarium", tileSize: 256, maxzoom: 14, attribution: "Mapzen/AWS"};
    st.sources.goes = {type: "raster", tiles: [GOES], tileSize: 256, maxzoom: 7, attribution: "NASA GIBS"};
    const antes = st.layers.findIndex(l => l.id === "building");
    st.layers.splice(antes, 0, {id: "sat", type: "raster", source: "sat", layout: {visibility: "none"}, paint: {"raster-fade-duration": 300}});
    st.layers.splice(antes + 1, 0, {id: "relevo", type: "hillshade", source: "dem", layout: {visibility: "none"},
      paint: {"hillshade-exaggeration": .55, "hillshade-shadow-color": "#0a1220", "hillshade-highlight-color": "#ffffff", "hillshade-accent-color": "#223046", "hillshade-illumination-direction": 315}});
    const aq = st.layers.findIndex(l => l.id === "waterway_line_label");
    st.layers.splice(aq, 0, {id: "nuvens", type: "raster", source: "goes", layout: {visibility: "none"}, paint: {"raster-opacity": OP_NUV, "raster-fade-duration": 400}});
    return st;
  }
  function garantirMapa(c) {
    if (mapaPronto) return mapaPronto;
    mapaPronto = (async () => {
      const [, estilo] = await Promise.all([carregarLib(), fetch("https://tiles.openfreemap.org/styles/liberty").then(r => r.json())]);   // biblioteca e estilo baixam juntos
      const st = ajustarEstilo(estilo);
      const m = new maplibregl.Map({container: "radar-gl", style: st, center: [c.lon, c.lat], zoom: zoomIni(), pitch: modo3d ? 60 : 0, bearing: modo3d ? -12 : 0, padding: margem(), minZoom: 7.5, maxZoom: 18.5, maxPitch: 75,
        pitchWithRotate: false, dragRotate: false, attributionControl: false, fadeDuration: 250});
      m.touchZoomRotate.disableRotation();
      m.addControl(new maplibregl.ScaleControl({unit: "metric"}), "bottom-left");
      await new Promise((ok, falha) => { m.once("load", ok); m.once("error", e => { if (!m.loaded()) falha(e.error); }); });
      mapa = m; m.addLayer(nuv3d, "waterway_line_label"); return m;
    })().catch(e => { mapaPronto = null; throw e; });
    return mapaPronto;
  }
  // imagem do quadro: ampliada e suavizada para nao aparecer em "quadradinhos" quando se aproxima
  // ----- Desenho da chuva: campo suavizado (bicubico) + textura de nuvem + paleta azul + relevo falso (luz) -----
  const NQ = 2 * 2 * MET, MESH = 96;                  // imagem de saida (px) e malha das nuvens 3D
  let _fbm = null;
  function fbm() {
    if (_fbm) return _fbm;
    const n = NQ, out = new Float32Array(n * n);
    let tot = 0;
    for (const [r, p] of [[6, 1], [14, .8], [30, .6], [66, .45], [140, .3]]) {
      tot += p;
      const g = new Float32Array((r + 1) * (r + 1)); for (let i = 0; i < g.length; i++) g[i] = Math.random();
      for (let y = 0; y < n; y++) {
        const fy = y / n * r, y0 = fy | 0, ty = fy - y0, sy = ty * ty * (3 - 2 * ty);
        for (let x = 0; x < n; x++) {
          const fx = x / n * r, x0 = fx | 0, tx = fx - x0, sx = tx * tx * (3 - 2 * tx);
          const a = g[y0 * (r + 1) + x0], b = g[y0 * (r + 1) + x0 + 1], c = g[(y0 + 1) * (r + 1) + x0], d = g[(y0 + 1) * (r + 1) + x0 + 1];
          out[y * n + x] += p * ((a + (b - a) * sx) * (1 - sy) + (c + (d - c) * sx) * sy);
        }
      }
    }
    for (let i = 0; i < out.length; i++) out[i] = Math.max(-1, Math.min(1, (out[i] / tot - 0.5) * 3.4));
    return _fbm = out;
  }
  // dBZ -> cor (azul clarinho = fraca ... azul bem escuro/roxo = muito forte); a transparencia some nas bordas
  const STOPS = [[12,190,228,255,0],[16,165,218,255,115],[21,118,190,255,170],[27,72,160,255,205],[33,44,122,248,224],[39,32,92,226,238],[45,26,62,190,248],[51,22,40,146,255],[58,40,24,110,255]];
  const LUT = (() => {
    const t = new Uint8ClampedArray(256 * 4);
    for (let i = 0; i < 256; i++) {
      const d = 10 + i / 4; let a = STOPS[0], b = STOPS[STOPS.length - 1];
      for (let k = 0; k < STOPS.length - 1; k++) if (d >= STOPS[k][0] && d <= STOPS[k + 1][0]) { a = STOPS[k]; b = STOPS[k + 1]; break; }
      const u = d <= STOPS[0][0] ? 0 : d >= STOPS[STOPS.length - 1][0] ? 1 : (d - a[0]) / (b[0] - a[0]);
      const s = u * u * (3 - 2 * u);
      for (let c = 0; c < 4; c++) t[i * 4 + c] = a[c + 1] + (b[c + 1] - a[c + 1]) * s;
    }
    return t;
  })();
  function renderQuadro(dbz) {
    const W = 2 * MET, n = NQ, R = n / W;
    // 1) chao suave nas bordas + desfoque leve (binomial 2x) para tirar a cara de "quadradinho" do radar
    let s = new Float32Array(W * W);
    for (let i = 0; i < s.length; i++) s[i] = dbz[i] < 8 ? 4 : dbz[i];
    for (let rep = 0; rep < 2; rep++) {
      const t = new Float32Array(W * W);
      for (let y = 0; y < W; y++) for (let x = 0; x < W; x++) {
        const xm = Math.max(0, x - 1), xp = Math.min(W - 1, x + 1);
        t[y * W + x] = (s[y * W + xm] + 2 * s[y * W + x] + s[y * W + xp]) / 4;
      }
      for (let y = 0; y < W; y++) {
        const ym = Math.max(0, y - 1), yp = Math.min(W - 1, y + 1);
        for (let x = 0; x < W; x++) s[y * W + x] = (t[ym * W + x] + 2 * t[y * W + x] + t[yp * W + x]) / 4;
      }
    }
    // 2) ampliacao bicubica (Catmull-Rom)
    const pesos = (u) => [-.5 * u * u * u + u * u - .5 * u, 1.5 * u * u * u - 2.5 * u * u + 1, -1.5 * u * u * u + 2 * u * u + .5 * u, .5 * u * u * u - .5 * u * u];
    const xi = new Int16Array(n * 4), xw = new Float32Array(n * 4);
    for (let x = 0; x < n; x++) {
      const f = (x + .5) / R - .5, x0 = Math.floor(f), w = pesos(f - x0);
      for (let k = 0; k < 4; k++) { xi[x * 4 + k] = Math.min(W - 1, Math.max(0, x0 - 1 + k)); xw[x * 4 + k] = w[k]; }
    }
    const g = new Float32Array(n * n), ru = fbm();
    for (let y = 0; y < n; y++) {
      const f = (y + .5) / R - .5, y0 = Math.floor(f), w = pesos(f - y0);
      const r0 = Math.min(W - 1, Math.max(0, y0 - 1)) * W, r1 = Math.min(W - 1, Math.max(0, y0)) * W, r2 = Math.min(W - 1, Math.max(0, y0 + 1)) * W, r3 = Math.min(W - 1, Math.max(0, y0 + 2)) * W;
      for (let x = 0; x < n; x++) {
        let v = 0;
        for (let k = 0; k < 4; k++) { const c = xi[x * 4 + k]; v += xw[x * 4 + k] * (w[0] * s[r0 + c] + w[1] * s[r1 + c] + w[2] * s[r2 + c] + w[3] * s[r3 + c]); }
        // 3) textura de nuvem: o ruido mexe na intensidade so onde ja tem chuva
        const m = Math.min(1, Math.max(0, (v - 8) / 12));
        g[y * n + x] = v + ru[y * n + x] * 7 * m;
      }
    }
    // 4) cor + luz vindo do canto superior esquerdo (da volume as nuvens)
    const cv = document.createElement("canvas"); cv.width = cv.height = n;
    const cx = cv.getContext("2d"), im = cx.createImageData(n, n), d = im.data;
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
      const i = y * n + x, v = g[i];
      if (v < 10) continue;
      const gx = (g[y * n + Math.min(n - 1, x + 2)] - g[y * n + Math.max(0, x - 2)]) / 4, gy = (g[Math.min(n - 1, y + 2) * n + x] - g[Math.max(0, y - 2) * n + x]) / 4;
      const luz = Math.min(1.28, Math.max(.74, 1 + .22 * (gx + gy))), li = Math.min(255, Math.max(0, Math.round((v - 10) * 4))) * 4;
      d[i * 4] = Math.min(255, LUT[li] * luz); d[i * 4 + 1] = Math.min(255, LUT[li + 1] * luz); d[i * 4 + 2] = Math.min(255, LUT[li + 2] * luz); d[i * 4 + 3] = LUT[li + 3];
    }
    cx.putImageData(im, 0, 0);
    // altura das nuvens 3D: mais intensidade = torre mais alta
    const h = new Float32Array((MESH + 1) * (MESH + 1));
    for (let j = 0; j <= MESH; j++) for (let i = 0; i <= MESH; i++) {
      const v = g[Math.min(n - 1, Math.round(j * (n - 1) / MESH)) * n + Math.min(n - 1, Math.round(i * (n - 1) / MESH))];
      h[j * (MESH + 1) + i] = Math.pow(Math.min(1, Math.max(0, (v - 12) / 46)), 1.15) * 3600;
    }
    return {cv, h};
  }
  function camadaQuadro(E, i) {
    const f = E.frames[i]; if (!f || !f.dbz) return null;
    const id = "rq-" + E.id + "-" + i;
    if (!mapa.getSource(id)) {
      if (!f.url) { const r = renderQuadro(f.dbz); f.cv = r.cv; f.h = r.h; f.url = r.cv.toDataURL("image/png"); }
      mapa.addSource(id, {type: "image", url: f.url, coordinates: cantos(E.J)});
      mapa.addLayer({id, type: "raster", source: id, paint: {"raster-opacity": 0, "raster-opacity-transition": {duration: 380, delay: 0}, "raster-resampling": "linear"}}, "waterway_line_label");
      E.camadas.push(id);
    }
    return id;
  }

  // ----- Nuvens 3D (WebGL): a chuva vira uma "folha" de nuvem flutuando acima do vale, mais alta onde a chuva e mais forte -----
  // So aparece com o mapa inclinado (botao 3D) e some quando voce chega bem perto (ai vale a chuva desenhada no chao).
  const VS3 = `#version 300 es
in vec2 a_uv; in float a_h;
uniform mat4 u_m; uniform vec2 u_o; uniform vec2 u_s; uniform float u_base; uniform float u_mz;
out vec2 v_uv; out float v_h;
void main() { v_uv = a_uv; v_h = a_h; vec2 p = u_o + a_uv * u_s; gl_Position = u_m * vec4(p, (u_base + a_h) * u_mz, 1.0); }`;
  const FS3 = `#version 300 es
precision mediump float;
in vec2 v_uv; in float v_h; uniform sampler2D u_t; uniform float u_a; out vec4 o;
void main() { vec4 c = texture(u_t, v_uv); float s = .86 + .3 * clamp(v_h / 3600., 0., 1.); o = vec4(c.rgb * s, c.a) * u_a; }`;
  const nuv3d = {
    id: "nuvens3d", type: "custom", renderingMode: "3d", ok: false, cur: null, prev: null, t0: 0, J: null, prog: null, dados: new WeakMap(),
    onAdd(m, gl) {
      if (typeof WebGL2RenderingContext === "undefined" || !(gl instanceof WebGL2RenderingContext)) return;
      const sh = (t, src) => { const s = gl.createShader(t); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
      try {
        const p = gl.createProgram(); gl.attachShader(p, sh(gl.VERTEX_SHADER, VS3)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS3)); gl.linkProgram(p);
        if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
        this.prog = p; this.loc = {uv: gl.getAttribLocation(p, "a_uv"), h: gl.getAttribLocation(p, "a_h")};
        this.u = Object.fromEntries(["u_m", "u_o", "u_s", "u_base", "u_mz", "u_t", "u_a"].map(k => [k, gl.getUniformLocation(p, k)]));
        const n = MESH + 1, uv = new Float32Array(n * n * 2), idx = new Uint32Array(MESH * MESH * 6);
        for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) { uv[(j * n + i) * 2] = i / MESH; uv[(j * n + i) * 2 + 1] = j / MESH; }
        let k = 0;
        for (let j = 0; j < MESH; j++) for (let i = 0; i < MESH; i++) { const a = j * n + i; idx.set([a, a + 1, a + n, a + 1, a + n + 1, a + n], k); k += 6; }
        this.bUV = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.bUV); gl.bufferData(gl.ARRAY_BUFFER, uv, gl.STATIC_DRAW);
        this.bIdx = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.bIdx); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
        this.nIdx = idx.length; this.ok = true;
      } catch (e) { console.warn("nuvens 3D indisponiveis:", e); }
    },
    quadro(gl, f) {
      let d = this.dados.get(f); if (d) return d;
      const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.bUV); gl.enableVertexAttribArray(this.loc.uv); gl.vertexAttribPointer(this.loc.uv, 2, gl.FLOAT, false, 0, 0);
      const bh = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, bh); gl.bufferData(gl.ARRAY_BUFFER, f.h, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(this.loc.h); gl.vertexAttribPointer(this.loc.h, 1, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.bIdx); gl.bindVertexArray(null);
      const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, f.cv);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      d = {vao, tex}; this.dados.set(f, d); return d;
    },
    mostrar(J, f) {
      if (!this.ok) return;
      this.J = J;
      if (f === this.cur) return;
      this.prev = this.cur; this.cur = f && f.cv ? f : null; this.t0 = performance.now();
      if (mapa) mapa.triggerRepaint();
    },
    alfa() {
      const z = mapa.getZoom(), p = mapa.getPitch();
      return .92 * Math.min(1, Math.max(0, (p - 18) / 22)) * (1 - Math.min(1, Math.max(0, (z - 12.6) / 1.6)));
    },
    render(gl, matrix) {
      if (!this.ok || !this.J || (!this.cur && !this.prev)) return;
      const A = this.alfa(); if (A <= 0.01) return;
      const k = Math.min(1, (performance.now() - this.t0) / 420), c = cantos(this.J);
      const tl = maplibregl.MercatorCoordinate.fromLngLat(c[0]), tr = maplibregl.MercatorCoordinate.fromLngLat(c[1]), bl = maplibregl.MercatorCoordinate.fromLngLat(c[3]);
      const mz = maplibregl.MercatorCoordinate.fromLngLat(mapa.getCenter()).meterInMercatorCoordinateUnits();
      gl.useProgram(this.prog);
      gl.uniformMatrix4fv(this.u.u_m, false, matrix); gl.uniform2f(this.u.u_o, tl.x, tl.y); gl.uniform2f(this.u.u_s, tr.x - tl.x, bl.y - tl.y);
      gl.uniform1f(this.u.u_base, 2300); gl.uniform1f(this.u.u_mz, mz); gl.uniform1i(this.u.u_t, 0);
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.disable(gl.CULL_FACE); gl.depthMask(false);
      for (const [f, a] of [[this.prev, (1 - k) * A], [this.cur, (this.prev ? k : 1) * A]]) {
        if (!f || a <= 0.005) continue;
        const d = this.quadro(gl, f);
        gl.uniform1f(this.u.u_a, a); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, d.tex);
        gl.bindVertexArray(d.vao); gl.drawElements(gl.TRIANGLES, this.nIdx, gl.UNSIGNED_INT, 0);
      }
      gl.bindVertexArray(null); gl.depthMask(true);
      if (k < 1) mapa.triggerRepaint();
    }
  };

  function limparQuadros(E) {
    if (!E || !mapa) return;
    for (const id of E.camadas) { if (mapa.getLayer(id)) mapa.removeLayer(id); if (mapa.getSource(id)) mapa.removeSource(id); }
    E.camadas = [];
  }
  function vistaInicial(animar) {
    const E = estado; if (!E || !mapa) return;
    const op = {center: [E.c.lon, E.c.lat], zoom: zoomIni(), pitch: modo3d ? 60 : 0, bearing: modo3d ? -12 : 0, padding: margem()};
    if (animar) mapa.flyTo({...op, duration: 1400, essential: true}); else mapa.jumpTo(op);
  }
  function marcarPonto(c) {
    if (marcador) marcador.remove();
    const el = document.createElement("div"); el.className = "meu-ponto" + (c.gps ? " gps" : "");
    marcador = new maplibregl.Marker({element: el}).setLngLat([c.lon, c.lat]).addTo(mapa);
  }
  function alternar(id, ligado) { const b = $(id); b.setAttribute("aria-pressed", ligado ? "true" : "false"); }
  function aplicarModos() {
    if (!mapa) return;
    mapa.setLayoutProperty("sat", "visibility", modoSat ? "visible" : "none");
    mapa.setLayoutProperty("building", "visibility", modoSat ? "none" : "visible");
    mapa.setLayoutProperty("nuvens", "visibility", nuvens ? "visible" : "none");
    mapa.setLayoutProperty("relevo", "visibility", modoSat || modo3d ? "visible" : "none");
    try { mapa.setTerrain(modo3d ? {source: "dem", exaggeration: 1.3} : null); } catch (e) {}
    alternar("radar-sat", modoSat); alternar("radar-3d", modo3d);
    // sobre o satelite as letras ficam brancas com contorno escuro
    for (const id of ["label_city", "label_city_capital", "label_town", "label_other", "label_village", "highway-name-major", "highway-name-minor", "highway-name-path"]) {
      if (!mapa.getLayer(id)) continue;
      mapa.setPaintProperty(id, "text-color", modoSat ? "#ffffff" : (id.startsWith("highway") ? "#2b3a4a" : id.startsWith("label_c") || id === "label_town" ? "#0b1622" : "#12263a"));
      mapa.setPaintProperty(id, "text-halo-color", modoSat ? "rgba(0,0,0,.8)" : "rgba(255,255,255,.95)");
    }
  }
  $("radar-mais").addEventListener("click", () => mapa && mapa.zoomIn({duration: 450}));
  $("radar-menos").addEventListener("click", () => mapa && mapa.zoomOut({duration: 450}));
  $("radar-centro").addEventListener("click", () => vistaInicial(true));
  $("radar-sat").addEventListener("click", () => { modoSat = !modoSat; alternar("radar-sat", modoSat); aplicarModos(); });
  $("radar-nuv").addEventListener("click", () => { nuvens = !nuvens; alternar("radar-nuv", nuvens); aplicarModos(); });
  $("radar-3d").addEventListener("click", () => {
    if (!mapa) return; modo3d = !modo3d; aplicarModos();
    mapa.easeTo({pitch: modo3d ? 60 : 0, bearing: modo3d ? -12 : 0, zoom: modo3d ? Math.max(mapa.getZoom(), 12.5) : mapa.getZoom(), duration: 1100});
    if (estado) desenhar(estado.atual);
  });

  function desenhar(i) {
    const E = estado; if (!E || !mapa) return;
    const f = E.frames[i];
    E.atual = i; $("radar-barra").value = i;
    const id = f && f.dbz ? camadaQuadro(E, i) : null;
    for (const c of E.camadas) mapa.setPaintProperty(c, "raster-opacity", c === id ? (modo3d ? OP3 : OP) : 0);
    nuv3d.mostrar(E.J, id ? f : null);
    const previsao = f.tipo === "f", tag = $("radar-tag");
    tag.className = "radar-tag" + (previsao ? " prev" : "");
    tag.textContent = previsao ? `PREVISÃO · ${hora(f.time)} (+${hm(f.min)})` : (i === E.agora ? `AGORA · radar das ${hora(f.time)}` : `RADAR · ${hora(f.time)}`);
    $("radar-rel").textContent = previsao ? `Previsão para ${hora(f.time)} — estimativa` : `Radar das ${hora(f.time)}` + (i === E.agora ? " (mais recente)" : "");
  }

  // Carrega o resto do passado (so quando alguem aperta play ou mexe na barra) e gera os 12 quadros de previsao
  async function prepararTudo() {
    const E = estado;
    if (!E) return false;
    if (!E.carregando) E.carregando = (async () => {
      await Promise.all(E.frames.map(async (f, i) => { if (f.tipo === "p" && !f.dbz) f.dbz = await lerDbz(E.quadros[i], E.J); }));
      const Wd = 2 * MET, v = E.res ? E.res.v : {x: 0, y: 0}, ult = E.frames[E.agora];
      let fonte = await lerMosaico(E.quadros[E.agora], E.J);
      if (!fonte) fonte = {dbz: ult.dbz, N: Wd, offx: 0, offy: 0};
      for (let k = 1; k <= NF; k++) {
        const sx = Math.round(v.x * k), sy = Math.round(v.y * k), out = new Float32Array(Wd * Wd).fill(-32);
        for (let y = 0; y < Wd; y++) {
          const yy = fonte.offy + y - sy; if (yy < 0 || yy >= fonte.N) continue;
          for (let x = 0; x < Wd; x++) { const xx = fonte.offx + x - sx; if (xx >= 0 && xx < fonte.N) out[y * Wd + x] = fonte.dbz[yy * fonte.N + xx]; }
        }
        E.frames.push({tipo: "f", min: k * 10, time: ult.time + k * 600, dbz: out, cv: null});
      }
      E.prontos = true;
    })();
    await E.carregando;
    return estado === E;
  }
  const ICONE = {
    play: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>',
    pausa: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>',
    carregando: '<svg class="girando" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" stroke="#fff" stroke-width="3" stroke-dasharray="30 20" stroke-linecap="round"/></svg>'};
  function icone(qual) { const b = $("radar-play"); b.innerHTML = ICONE[qual]; b.setAttribute("aria-label", qual === "pausa" ? "Pausar" : qual === "play" ? "Animar o radar" : "Carregando"); }
  function parar() { if (anim) { clearTimeout(anim); anim = null; } icone("play"); }
  async function animar() {
    if (anim) { parar(); return; }
    icone("carregando");
    if (!await prepararTudo()) { icone("play"); return; }
    icone("pausa");
    let i = 0;
    const passo = () => {
      desenhar(i);
      const N = estado.frames.length, atraso = (i === estado.agora || i === N - 1) ? 1100 : 450;
      i = (i + 1) % N;
      anim = setTimeout(passo, atraso);
    };
    passo();
  }

  window.carregarRadar = async function (recentrar) {
    const meu = ++pedido, c = lugar();
    parar();
    garantirMapa(c).catch(() => {});   // ja vai carregando o mapa enquanto le o radar
    $("radar-frase").textContent = "Lendo o radar…"; $("radar-previsao").hidden = true;
    $("radar-det").textContent = c.gps ? "📍 buscando o endereço…" : "📍 " + c.nome;
    if (c.gps) enderecoDe(c.lat, c.lon).then(t => { if (meu === pedido) $("radar-det").textContent = "📍 " + (t || "sua localização"); });
    try {
      const r = await fetch("https://api.rainviewer.com/public/weather-maps.json", {cache: "no-store"});
      const d = await r.json();
      if (meu !== pedido) return;
      host = d.host; quadros = d.radar.past.slice(-12);
      const J = janela(c), ult = quadros.length - 1;
      const [sem, ...mats] = await Promise.all([semCobertura(J), ...quadros.slice(-4).map(q => lerDbz(q, J))]);
      if (meu !== pedido) return;
      let m;
      try { m = await garantirMapa(c); } catch (e) { $("radar-rel").textContent = "Não consegui carregar o mapa agora."; throw e; }
      if (meu !== pedido) return;
      const mesmo = estado && Math.hypot(estado.J.ox - J.ox, estado.J.oy - J.oy) < 1;   // mesmo lugar: mantem o zoom que a pessoa escolheu
      limparQuadros(estado);
      estado = {id: ++seq, camadas: [], J, c, gps: c.gps, quadros, agora: ult, res: null, frames: quadros.map(q => ({tipo: "p", time: q.time, dbz: null, cv: null})), prontos: false, carregando: null, atual: ult};
      mats.forEach((x, k) => { estado.frames[ult - 3 + k].dbz = x; });
      marcarPonto(c); aplicarModos();
      if (!mesmo || recentrar) vistaInicial(!!marcador && m.loaded() && estado.id > 1);
      $("radar-barra").max = 11 + NF; $("radar-barra").value = ult;
      desenhar(ult);
      if (sem) { $("radar-frase").textContent = "Sem cobertura de radar neste local"; return; }
      if (!mats[mats.length - 1]) throw new Error("sem quadro recente");
      const res = analisar(mats, J), tx = texto(res, c);
      estado.res = res;
      $("radar-frase").textContent = tx.frase; tira(tx.niv);
    } catch (e) {
      if (meu === pedido) { $("radar-frase").textContent = "Não consegui ler o radar agora. Tente de novo em alguns minutos."; }
    }
  };
  $("radar-play").addEventListener("click", () => { if (estado) animar(); });
  $("radar-barra").addEventListener("input", async e => {
    parar();
    const i = Number(e.target.value), E = estado;
    if (!E) return;
    if (i > E.agora || !E.prontos) { $("radar-rel").textContent = "Carregando…"; if (!await prepararTudo()) return; }
    if (E.frames[i]) desenhar(i);
  });
  setInterval(() => { if (document.visibilityState === "visible" && !anim) window.carregarRadar(); }, 5 * 60 * 1000);
  if (!iniciando) window.carregarRadar();
})();

