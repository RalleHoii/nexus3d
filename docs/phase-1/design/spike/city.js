// Nexus3d city design spike: one deterministic layout, three visual directions.
// Not product code. ?style=neon | diorama | holo
import * as THREE from "three";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { BokehPass } from "three/addons/postprocessing/BokehPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

const params = new URLSearchParams(location.search);
const STYLE = params.get("style") ?? "neon";
const WIDTH = Number(params.get("w") ?? 1600);
const HEIGHT = Number(params.get("h") ?? 1000);
const data = await (await fetch("./demo.json")).json();

// --- deterministic helpers ---------------------------------------------------------------
function hash(s) {
  let h = 2166136261;
  for (const c of s) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); }
  return h >>> 0;
}
function rng(seed) {
  let a = seed;
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const metric = (name) => rng(hash(name))(); // placeholder "CPU load" 0..1

// --- styles --------------------------------------------------------------------------------
const STYLES = {
  neon: {
    css: { "--fg": "#e8ecff", "--panel": "rgba(9,11,26,.72)", "--line": "rgba(140,160,255,.2)", "--down": "#ff3b5c" },
    background: 0x04050d, fog: [0x070a1c, 0.0095],
    ground: 0x070914, plate: 0x0e1228, road: 0x05060c, lane: 0x2a3170,
    accents: { "app-vps": 0x8b5cff, "edge-vps": 0x00e1ff, homeserver: 0xff2bd6 }, highway: 0xb6ff3b,
    facade: 0x121731, roof: 0x0c1024,
    light: { healthy: 0xffd9a3, degraded: 0xffa51f, down: 0x000000, unknown: 0x30365a },
    status: { healthy: 0x56f0c8, degraded: 0xffa51f, down: 0xff2d55, unknown: 0x5a6185 },
    smoke: 0x5a1830, labelBg: "rgba(8,10,26,.78)", labelFg: "#e8ecff",
    bloom: [1.05, 0.6, 0.18], exposure: 1.15,
  },
  diorama: {
    css: { "--fg": "#2b2420", "--panel": "rgba(255,250,242,.84)", "--line": "rgba(60,40,20,.14)", "--down": "#e5484d" },
    background: 0xf4f1ec, fog: null,
    ground: 0xebe6de, plate: 0xfdfcfa, road: 0xe6e0d6, lane: 0xffffff,
    accents: { "app-vps": 0x5b7cff, "edge-vps": 0x14a38f, homeserver: 0xf0587f }, highway: 0xf2b632,
    facade: null, roof: null,
    light: { healthy: 0x9fc7e8, degraded: 0xf2a23a, down: 0x3a3a3e, unknown: 0xd8d4cc },
    status: { healthy: 0x3fae7a, degraded: 0xf2a23a, down: 0xe5484d, unknown: 0xa8a29a },
    smoke: 0x6b6466, labelBg: "rgba(255,252,246,.92)", labelFg: "#2b2420",
    bloom: null, exposure: 1.0,
  },
  holo: {
    css: { "--fg": "#c8fbff", "--panel": "rgba(0,18,26,.62)", "--line": "rgba(0,229,255,.28)", "--down": "#ff3d6e" },
    background: 0x00050a, fog: [0x00101a, 0.0065],
    ground: 0x010b10, plate: 0x00e5ff, road: 0x00e5ff, lane: 0x00e5ff,
    accents: { "app-vps": 0x7aa8ff, "edge-vps": 0x00e5ff, homeserver: 0x4dffd2 }, highway: 0x00e5ff,
    facade: null, roof: null,
    light: { healthy: 0x00e5ff, degraded: 0xffc23d, down: 0xff3d6e, unknown: 0x1f4450 },
    status: { healthy: 0x00e5ff, degraded: 0xffc23d, down: 0xff3d6e, unknown: 0x1f4450 },
    smoke: 0xff3d6e, labelBg: "rgba(0,22,30,.7)", labelFg: "#c8fbff",
    bloom: [1.0, 0.45, 0.06], exposure: 0.95,
  },
  mono: {
    css: { "--fg": "#111111", "--panel": "rgba(255,255,255,.9)", "--line": "rgba(0,0,0,.18)", "--down": "#000000" },
    background: 0xf6f6f4, fog: null,
    ground: 0xeeeeec, plate: 0xffffff, road: 0xe4e4e1, lane: 0xffffff,
    accents: { "app-vps": 0x1a1a1a, "edge-vps": 0x1a1a1a, homeserver: 0x1a1a1a }, highway: 0x9a9a96,
    facade: null, roof: null,
    light: { healthy: 0xffffff, degraded: 0x8a8a8a, down: 0x111111, unknown: 0xffffff },
    status: { healthy: 0x1a1a1a, degraded: 0x6e6e6e, down: 0x000000, unknown: 0xb4b4b0 },
    smoke: 0x2a2a2a, labelBg: "rgba(255,255,255,.95)", labelFg: "#111111",
    bloom: null, exposure: 1.0,
  },
};
const S = STYLES[STYLE];
const PAPER = STYLE === "diorama" || STYLE === "mono";
const LIGHT_LEGEND = {
  neon: "status: lit = healthy, amber = degraded, dark + red beacon = down, grey = unknown",
  diorama: "status: plain = healthy, amber = degraded, dark + red ring and smoke = down, faded = unknown",
  holo: "status: cyan = healthy, amber = degraded, red with smoke = down, dim = unknown",
  mono: "status without colour: white = healthy, hatched = degraded, black + ring and smoke = down, faint = unknown",
};
document.querySelector("[data-light]").textContent = LIGHT_LEGEND[STYLE]; // light, matte themes with shadows
const MONO = STYLE === "mono";
for (const [k, v] of Object.entries(S.css)) document.documentElement.style.setProperty(k, v);
const col = (hex) => new THREE.Color(hex);

// --- renderer, scene, camera -------------------------------------------------------------
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setSize(WIDTH, HEIGHT);
renderer.toneMapping = PAPER ? THREE.NeutralToneMapping : THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = S.exposure;
if (PAPER) {
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
}
document.body.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = col(S.background);
if (S.fog) scene.fog = new THREE.FogExp2(S.fog[0], S.fog[1]);

// --- layout --------------------------------------------------------------------------------
const resources = data.topology.resources;
const byId = new Map(resources.map((r) => [r.id, r]));
const LAYER = { website: 0, dns_record: 0, certificate: 0, proxy: 1, service: 2, container: 2, vm: 2, database: 3, host: 4 };
const CELL = 5.0;
const zones = [...new Set(resources.map((r) => r.zone).filter(Boolean))].sort();
const districts = [];
for (const zone of zones) {
  const members = resources.filter((r) => r.zone === zone);
  const rows = [0, 1, 2, 3, 4]
    .map((layer) => members.filter((r) => LAYER[r.type] === layer).sort((a, b) => a.name.localeCompare(b.name)))
    .filter((row) => row.length);
  const networks = members.filter((r) => r.type === "network");
  const cols = Math.max(3, ...rows.map((r) => r.length));
  const width = cols * CELL + 2.4;
  const streetGap = networks.length ? CELL * 0.7 : 0;
  const depth = rows.length * CELL + 2.4 + streetGap;
  districts.push({ zone, rows, networks, cols, width, depth });
}
// Districts on a grid (ceil(sqrt(n)) columns), each row centred; avenues between them.
const GAP = 12;
const gridCols = Math.ceil(Math.sqrt(districts.length));
const gridRows = [];
for (let i = 0; i < districts.length; i += gridCols) gridRows.push(districts.slice(i, i + gridCols));
const rowDepth = gridRows.map((row) => Math.max(...row.map((d) => d.depth)));
const totalDepth = rowDepth.reduce((a, b) => a + b, 0) + GAP * (gridRows.length - 1);
let zCursor = totalDepth / 2;
const avenuesZ = [];
gridRows.forEach((row, ri) => {
  const rowWidth = row.reduce((a, d) => a + d.width, 0) + GAP * (row.length - 1);
  let x = -rowWidth / 2;
  const cz = zCursor - rowDepth[ri] / 2;
  row.forEach((d, ci) => {
    d.x = x + d.width / 2;
    d.z = cz + (rowDepth[ri] - d.depth) / 2; // front-aligned within the row
    d.row = ri;
    if (ci < row.length - 1) d.avenueX = x + d.width + GAP / 2;
    x += d.width + GAP;
  });
  zCursor -= rowDepth[ri];
  if (ri < gridRows.length - 1) avenuesZ.push(zCursor - GAP / 2);
  zCursor -= GAP;
});
if (!avenuesZ.length) avenuesZ.push(-totalDepth / 2 - GAP / 2);
const cityWidth = Math.max(...gridRows.map((row) => row.reduce((a, d) => a + d.width, 0) + GAP * (row.length - 1)));
const maxDepth = totalDepth;

const place = new Map(); // id -> { x, z, zone }
for (const d of districts) {
  let z = d.z + d.depth / 2 - 1.2 - CELL / 2; // front row nearest the camera
  for (const row of d.rows) {
    row.forEach((r, j) => {
      const x = d.x + (j - (row.length - 1) / 2) * CELL;
      place.set(r.id, { x, z, zone: d.zone });
    });
    if (row.some((r) => r.type === "service" || r.type === "container") && d.networks.length) {
      d.streetZ = z - CELL / 2 - (CELL * 0.7) / 2;
      z -= CELL * 0.7;
    }
    z -= CELL;
  }
}

// --- textures ------------------------------------------------------------------------------
function windowTexture(seed, lit, kind) {
  const c = document.createElement("canvas");
  c.width = 128; c.height = 256;
  const g = c.getContext("2d");
  const r = rng(seed);
  g.fillStyle = kind === "emissive" ? "#000" : "#fff";
  g.fillRect(0, 0, 128, 256);
  for (let y = 0; y < 10; y++) for (let x = 0; x < 4; x++) {
    const on = r() < lit;
    if (kind === "emissive") {
      if (!on) continue;
      const k = 0.55 + r() * 0.45;
      g.fillStyle = `rgb(${255 * k},${255 * k},${255 * k})`;
    } else {
      g.fillStyle = on ? "#e9edf2" : "#9aa3ad";
    }
    g.fillRect(10 + x * 29, 12 + y * 24, 19, 13);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  if (kind !== "emissive") t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
function hatchTexture(seed) {
  // windows plus diagonal hatching: "degraded" without colour
  const c = document.createElement("canvas");
  c.width = 128; c.height = 256;
  const g = c.getContext("2d");
  g.fillStyle = "#ffffff"; g.fillRect(0, 0, 128, 256);
  g.strokeStyle = "#2e2e2e"; g.lineWidth = 9;
  for (let k = -256; k < 256; k += 24) { g.beginPath(); g.moveTo(k, 0); g.lineTo(k + 256, 256); g.stroke(); }
  const r = rng(seed);
  for (let y = 0; y < 10; y++) for (let x = 0; x < 4; x++) {
    g.fillStyle = r() < 0.5 ? "#ffffff" : "#d9d9d6";
    g.fillRect(10 + x * 29, 12 + y * 24, 19, 13);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
function softDot() {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.45, "rgba(255,255,255,.45)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grad; g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}
const DOT = softDot();
function label(text, { size = 0.9, color = S.labelFg, bg = S.labelBg, weight = 600 } = {}) {
  const c = document.createElement("canvas");
  const g = c.getContext("2d");
  const font = `${weight} 44px "Mona Sans", system-ui, sans-serif`;
  g.font = font;
  const w = Math.ceil(g.measureText(text).width) + 36;
  c.width = w; c.height = 72;
  g.font = font;
  if (bg) {
    g.fillStyle = bg;
    g.beginPath(); g.roundRect(0, 0, w, 72, 16); g.fill();
  }
  g.fillStyle = color; g.textBaseline = "middle";
  g.fillText(text, 18, 38);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  // constant size on screen, like the labels of the console
  const m = new THREE.SpriteMaterial({ map: t, transparent: true, depthWrite: false, fog: false, sizeAttenuation: false });
  const s = new THREE.Sprite(m);
  const px = 0.0115 * size;
  s.scale.set((px * w) / 72, px, 1);
  s.renderOrder = 10;
  return s;
}
function groundText(text, color, size = 2.2) {
  const c = document.createElement("canvas");
  const g = c.getContext("2d");
  const font = `700 96px "Mona Sans", system-ui, sans-serif`;
  g.font = font;
  const w = Math.ceil(g.measureText(text).width) + 40;
  c.width = w; c.height = 140;
  g.font = font; g.fillStyle = color; g.textBaseline = "middle";
  g.fillText(text, 20, 74);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry((size * w) / 140, size),
    new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false }),
  );
  mesh.rotation.x = -Math.PI / 2;
  return mesh;
}
const hexCss = (hex) => "#" + col(hex).getHexString();

// --- materials ---------------------------------------------------------------------------
function facadeMaterials(r, accent, height) {
  const status = r.stale ? "unknown" : r.status;
  const seed = hash(r.name);
  const reps = Math.max(1, height / 2.6);
  if (STYLE === "holo") {
    const fill = new THREE.MeshBasicMaterial({
      color: S.status[status], transparent: true, opacity: status === "unknown" ? 0.04 : 0.09,
      depthWrite: false, side: THREE.DoubleSide,
    });
    return { side: fill, top: fill };
  }
  const lit = { healthy: 0.72, degraded: 0.55, down: 0.0, unknown: 0.12 }[status];
  const emissiveMap = windowTexture(seed, lit, "emissive");
  emissiveMap.repeat.set(1, reps);
  if (STYLE === "neon") {
    const side = new THREE.MeshStandardMaterial({
      color: status === "down" ? 0x0a0b14 : S.facade, roughness: 0.55, metalness: 0.35,
      emissive: S.light[status], emissiveMap, emissiveIntensity: status === "degraded" ? 2.2 : 1.7,
    });
    const top = new THREE.MeshStandardMaterial({ color: S.roof, roughness: 0.7, metalness: 0.2 });
    return { side, top };
  }
  if (MONO) {
    // black and white: status from fill and pattern, never from colour
    const map = status === "degraded" ? hatchTexture(seed) : windowTexture(seed, 0.6, "color");
    map.repeat.set(1, reps);
    const fill = { healthy: 0xffffff, degraded: 0xffffff, down: 0x161616, unknown: 0xffffff }[status];
    const side = new THREE.MeshStandardMaterial({
      color: fill, map: status === "down" ? null : map, roughness: 0.95,
      transparent: status === "unknown", opacity: status === "unknown" ? 0.25 : 1,
    });
    const top = new THREE.MeshStandardMaterial({ color: status === "down" ? 0x0d0d0d : 0xffffff, roughness: 0.95, transparent: status === "unknown", opacity: status === "unknown" ? 0.25 : 1 });
    return { side, top };
  }
  // diorama: painted card models, windows as light glass
  const tint = col(accent).lerp(col(0xffffff), 0.55);
  if (status === "down") tint.lerp(col(0x55535a), 0.75);
  if (status === "unknown") tint.lerp(col(0xdedad2), 0.7);
  const map = windowTexture(seed, 0.6, "color");
  map.repeat.set(1, reps);
  const side = new THREE.MeshStandardMaterial({
    color: tint, map, roughness: 0.85,
    emissive: status === "degraded" ? S.light.degraded : 0x000000, emissiveMap, emissiveIntensity: status === "degraded" ? 0.9 : 0,
    transparent: status === "unknown", opacity: status === "unknown" ? 0.6 : 1,
  });
  const top = new THREE.MeshStandardMaterial({ color: tint.clone().lerp(col(0xffffff), 0.35), roughness: 0.9 });
  return { side, top };
}
function edges(mesh, color, opacity = 1) {
  const e = new THREE.LineSegments(
    new THREE.EdgesGeometry(mesh.geometry, 20),
    new THREE.LineBasicMaterial({ color, transparent: true, opacity }),
  );
  e.position.copy(mesh.position); e.rotation.copy(mesh.rotation); e.scale.copy(mesh.scale);
  return e;
}
function shadowed(o) {
  if (PAPER) o.traverse((m) => { if (m.isMesh) { m.castShadow = true; m.receiveShadow = true; } });
  return o;
}

// --- buildings -----------------------------------------------------------------------------
const city = new THREE.Group();
scene.add(city);
const labels = new THREE.Scene(); // drawn after post-processing, like the console's DOM labels
const FOCUS = params.get("focus") === "incident";
const accentOf = (r) => S.accents[r.zone] ?? S.highway;

function boxBuilding(r, w, h, dpt) {
  const { side, top } = facadeMaterials(r, accentOf(r), h);
  const geo = new THREE.BoxGeometry(w, h, dpt);
  const mesh = new THREE.Mesh(geo, [side, side, top, top, side, side]);
  mesh.position.y = h / 2;
  const g = new THREE.Group();
  g.add(mesh);
  const status = r.stale ? "unknown" : r.status;
  if (STYLE === "holo") g.add(edges(mesh, S.status[status], status === "unknown" ? 0.35 : 0.95));
  if (MONO) g.add(edges(mesh, status === "down" ? 0xffffff : 0x111111, status === "unknown" ? 0.45 : 0.9));
  if (STYLE === "neon" && status === "down") g.add(edges(mesh, S.status.down, 0.55));
  if (STYLE === "neon") {
    // neon roofline in the district colour
    const rim = new THREE.Mesh(
      new THREE.BoxGeometry(w + 0.08, 0.09, dpt + 0.08),
      new THREE.MeshBasicMaterial({ color: status === "down" ? 0x2a0710 : accentOf(r) }),
    );
    rim.position.y = h;
    g.add(rim);
  }
  return { group: g, top: h };
}
function silo(r, h) {
  const status = r.stale ? "unknown" : r.status;
  const { side, top } = facadeMaterials(r, accentOf(r), h);
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.CylinderGeometry(1.35, 1.35, h, 40), [side, top, top]);
  body.position.y = h / 2;
  g.add(body);
  const dome = new THREE.Mesh(new THREE.SphereGeometry(1.35, 40, 16, 0, Math.PI * 2, 0, Math.PI / 2), top);
  dome.position.y = h;
  g.add(dome);
  for (let i = 1; i <= 3; i++) {
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(1.38, 0.06, 8, 48),
      PAPER
        ? new THREE.MeshStandardMaterial({ color: col(accentOf(r)).multiplyScalar(0.8), roughness: 0.6 })
        : new THREE.MeshBasicMaterial({ color: status === "down" ? S.status.down : STYLE === "holo" ? S.status[status] : accentOf(r) }),
    );
    ring.rotation.x = Math.PI / 2;
    ring.position.y = (h * i) / 4;
    g.add(ring);
  }
  if (STYLE === "holo" || (STYLE === "neon" && status === "down")) g.add(edges(body, S.status[status], 0.5));
  if (MONO) g.add(edges(body, status === "down" ? 0xffffff : 0x111111, 0.7));
  return { group: g, top: h + 1.35 };
}
function gate(r) {
  const status = r.stale ? "unknown" : r.status;
  const g = new THREE.Group();
  const mat = STYLE === "holo"
    ? new THREE.MeshBasicMaterial({ color: S.status[status], transparent: true, opacity: 0.16, depthWrite: false })
    : new THREE.MeshStandardMaterial({ color: STYLE === "neon" ? S.facade : MONO ? 0xffffff : col(accentOf(r)).lerp(col(0xffffff), 0.4), roughness: 0.6, metalness: STYLE === "neon" ? 0.4 : 0 });
  for (const sx of [-1.65, 1.65]) {
    const p = new THREE.Mesh(new THREE.BoxGeometry(0.8, 4.2, 0.9), mat);
    p.position.set(sx, 2.1, 0);
    g.add(p);
    if (STYLE === "holo") g.add(edges(p, S.status[status]));
    if (MONO) g.add(edges(p, 0x111111, 0.9));
  }
  const beam = new THREE.Mesh(new THREE.BoxGeometry(4.3, 0.8, 1.1), mat);
  beam.position.y = 4.4;
  g.add(beam);
  if (STYLE === "holo") g.add(edges(beam, S.status[status]));
  if (MONO) g.add(edges(beam, 0x111111, 0.9));
  const sign = new THREE.Mesh(
    new THREE.BoxGeometry(3.2, 0.22, 1.16),
    new THREE.MeshBasicMaterial({ color: PAPER ? col(accentOf(r)) : status === "healthy" ? accentOf(r) : S.status[status] }),
  );
  sign.position.y = 4.4;
  g.add(sign);
  return { group: g, top: 4.8 };
}
function hall(r) {
  const res = boxBuilding(r, 3.7, 2.0, 3.1);
  const status = r.stale ? "unknown" : r.status;
  const mast = new THREE.Mesh(
    new THREE.CylinderGeometry(0.06, 0.09, 2.6, 8),
    new THREE.MeshStandardMaterial({ color: PAPER ? 0x8a8277 : 0x8a93c0, metalness: 0.6, roughness: 0.4 }),
  );
  mast.position.set(1.1, 3.3, 0.6);
  res.group.add(mast);
  const tip = new THREE.Mesh(new THREE.SphereGeometry(0.16, 16, 8), new THREE.MeshBasicMaterial({ color: S.status[status] }));
  tip.position.set(1.1, 4.65, 0.6);
  res.group.add(tip);
  return { group: res.group, top: 4.8 };
}
function lighthouse(r, h) {
  const status = r.stale ? "unknown" : r.status;
  const { side, top } = facadeMaterials(r, accentOf(r), h);
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.85, h, 6), [side, top, top]);
  body.position.y = h / 2;
  g.add(body);
  if (STYLE === "holo") g.add(edges(body, S.status[status]));
  if (MONO) g.add(edges(body, status === "down" ? 0xffffff : 0x111111, 0.9));
  const spire = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.07, 2.2, 6), new THREE.MeshBasicMaterial({ color: 0xb0b8d8 }));
  spire.position.y = h + 1.1;
  g.add(spire);
  const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.28, 20, 10), new THREE.MeshBasicMaterial({ color: S.status[status] }));
  beacon.position.y = h + 0.25;
  g.add(beacon);
  return { group: g, top: h + 2.2 };
}
function mast(r, h) {
  const status = r.stale ? "unknown" : r.status;
  const g = new THREE.Group();
  const m = PAPER
    ? new THREE.MeshStandardMaterial({ color: col(accentOf(r)).lerp(col(0x555555), 0.3), roughness: 0.5 })
    : new THREE.MeshBasicMaterial({ color: STYLE === "holo" ? S.status[status] : 0x6670a8, wireframe: true });
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.45, h, 4, 6), m);
  pole.position.y = h / 2;
  g.add(pole);
  for (let i = 1; i <= 3; i++) {
    const dish = new THREE.Mesh(new THREE.TorusGeometry(0.35 - i * 0.07, 0.03, 6, 20), new THREE.MeshBasicMaterial({ color: PAPER ? 0x8a8277 : accentOf(r) }));
    dish.position.y = (h * i) / 3.6;
    g.add(dish);
  }
  const tip = new THREE.Mesh(new THREE.SphereGeometry(0.17, 16, 8), new THREE.MeshBasicMaterial({ color: S.status[status] }));
  tip.position.y = h + 0.1;
  g.add(tip);
  return { group: g, top: h + 0.3 };
}
function pavilion(r) {
  const status = r.stale ? "unknown" : r.status;
  const { side, top } = facadeMaterials(r, accentOf(r), 1.4);
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.CylinderGeometry(1.0, 1.1, 1.4, 6), [side, top, top]);
  body.position.y = 0.7;
  g.add(body);
  if (STYLE === "holo") g.add(edges(body, S.status[status]));
  if (MONO) g.add(edges(body, 0x111111, 0.9));
  const band = new THREE.Mesh(new THREE.TorusGeometry(1.08, 0.07, 6, 6), new THREE.MeshBasicMaterial({ color: S.status[status] }));
  band.rotation.x = Math.PI / 2;
  band.position.y = 1.45;
  g.add(band);
  return { group: g, top: 1.8 };
}

const tops = new Map();
for (const r of resources) {
  const p = place.get(r.id);
  if (!p) continue;
  const m = metric(r.name);
  let b;
  switch (r.type) {
    case "database": b = silo(r, 3 + m * 2.5); break;
    case "proxy": b = gate(r); break;
    case "host": b = hall(r); break;
    case "website": b = lighthouse(r, 9 + m * 3.5); break;
    case "dns_record": b = mast(r, 5.5 + m); break;
    case "certificate": b = pavilion(r); break;
    default: b = boxBuilding(r, 2.5, 2.5 + m * 8.5, 2.5);
  }
  b.group.position.set(p.x, 0, p.z);
  city.add(shadowed(b.group));
  tops.set(r.id, new THREE.Vector3(p.x, b.top, p.z));
  const status = r.stale ? "unknown" : r.status;
  if (FOCUS || r.type === "host" || (r.stale ? "unknown" : r.status) !== "healthy") {
    const tag = label(r.name, { size: 1.05 });
    tag.position.set(p.x, b.top + 0.9, p.z);
    labels.add(tag);
  }
  if (status === "down") distress(p.x, b.top, p.z, r.id === data.incidents[0]?.suspected_origin_id);
}

// --- status effects ----------------------------------------------------------------------
function distress(x, top, z, origin) {
  const red = S.status.down;
  const beacon = new THREE.Mesh(new THREE.SphereGeometry(origin ? 0.42 : 0.28, 20, 10), new THREE.MeshBasicMaterial({ color: red }));
  beacon.position.set(x, top + 0.35, z);
  city.add(beacon);
  if (!PAPER) {
    const glow = new THREE.PointLight(red, origin ? 22 : 8, origin ? 10 : 6, 2);
    glow.position.set(x, top + 0.8, z);
    city.add(glow);
  }
  const ring = new THREE.Mesh(
    new THREE.RingGeometry(origin ? 2.0 : 1.6, origin ? 2.25 : 1.75, 48),
    new THREE.MeshBasicMaterial({ color: red, transparent: true, opacity: PAPER ? 0.75 : 0.9, side: THREE.DoubleSide }),
  );
  ring.rotation.x = -Math.PI / 2;
  ring.position.set(x, 0.04, z);
  city.add(ring);
  const puffs = origin ? 10 : 6;
  for (let i = 0; i < puffs; i++) {
    const s = new THREE.Sprite(new THREE.SpriteMaterial({
      map: DOT, color: S.smoke, transparent: true, depthWrite: false,
      opacity: (PAPER ? 0.55 : 0.4) * (1 - i / puffs),
      blending: STYLE === "holo" ? THREE.AdditiveBlending : THREE.NormalBlending,
    }));
    const sz = 1.1 + i * (origin ? 0.55 : 0.4);
    s.scale.set(sz, sz, 1);
    s.position.set(x + Math.sin(i * 1.7) * 0.25 + i * 0.12, top + 1 + i * 0.75, z - i * 0.08);
    city.add(s);
  }
}

// --- ground, districts, streets ------------------------------------------------------------
const groundMat = PAPER
  ? new THREE.MeshStandardMaterial({ color: S.ground, roughness: 0.95 })
  : new THREE.MeshStandardMaterial({ color: S.ground, roughness: 0.9, metalness: 0.1 });
const ground = new THREE.Mesh(new THREE.PlaneGeometry(600, 600), groundMat);
ground.rotation.x = -Math.PI / 2;
ground.position.y = -0.42;
ground.receiveShadow = true;
scene.add(ground);
if (STYLE === "holo") {
  const grid = new THREE.GridHelper(400, 200, 0x00e5ff, 0x00e5ff);
  grid.material.transparent = true; grid.material.opacity = 0.07;
  grid.position.y = -0.4;
  scene.add(grid);
}
for (const d of districts) {
  const accent = S.accents[d.zone];
  const plateMat = STYLE === "holo"
    ? new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.05, depthWrite: false })
    : new THREE.MeshStandardMaterial({ color: S.plate, roughness: PAPER ? 0.95 : 0.8, metalness: STYLE === "neon" ? 0.2 : 0 });
  const plate = new THREE.Mesh(new THREE.BoxGeometry(d.width, 0.4, d.depth), plateMat);
  plate.position.set(d.x, -0.2, d.z);
  plate.receiveShadow = true;
  city.add(plate);
  if (!PAPER || MONO) city.add(edges(plate, accent, STYLE === "holo" ? 0.9 : 0.75));
  else {
    const curb = new THREE.Mesh(new THREE.BoxGeometry(d.width + 0.5, 0.22, d.depth + 0.5), new THREE.MeshStandardMaterial({ color: col(accent).lerp(col(0xffffff), 0.35), roughness: 0.9 }));
    curb.position.set(d.x, -0.32, d.z);
    curb.receiveShadow = true;
    city.add(curb);
  }
  // street grid between lots
  const roadMat = STYLE === "holo"
    ? new THREE.MeshBasicMaterial({ color: S.road, transparent: true, opacity: 0.12, depthWrite: false })
    : new THREE.MeshStandardMaterial({ color: S.road, roughness: 0.9 });
  for (let j = 0; j <= d.cols; j++) {
    const x = d.x + (j - d.cols / 2) * CELL;
    const road = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.02, d.depth - 0.6), roadMat);
    road.position.set(x, 0.01, d.z);
    road.receiveShadow = true;
    city.add(road);
  }
  if (d.streetZ !== undefined) {
    const net = d.networks[0];
    const status = net.stale ? "unknown" : net.status;
    const street = new THREE.Mesh(
      new THREE.BoxGeometry(d.width - 1.2, 0.03, 1.5),
      PAPER
        ? new THREE.MeshStandardMaterial({ color: col(accent).lerp(col(0xffffff), 0.2), roughness: 0.8 })
        : new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: STYLE === "holo" ? 0.35 : 0.5 }),
    );
    street.position.set(d.x, 0.03, d.streetZ);
    city.add(street);
    const t = label(`${net.name}${status === "unknown" ? " · unknown" : ""}`, { size: 0.85 });
    t.position.set(d.x + d.width / 2 - 3.2, 0.9, d.streetZ);
    labels.add(t);
  }
  const name = groundText(d.zone, hexCss(accent), 2.6);
  name.position.set(d.x - d.width / 2 + 0.6 + name.geometry.parameters.width / 2, 0.02, d.z + d.depth / 2 + 1.9);
  city.add(name);
}

// --- wg-mesh highway -----------------------------------------------------------------------
const mesh = resources.find((r) => r.type === "network" && !r.zone);
if (mesh) {
  const hwMat = PAPER
    ? new THREE.MeshStandardMaterial({ color: MONO ? 0xd6d6d2 : 0xd9cdb8, roughness: 0.9 })
    : new THREE.MeshBasicMaterial({ color: S.highway, transparent: true, opacity: STYLE === "holo" ? 0.2 : 0.12 });
  const laneMat = new THREE.MeshBasicMaterial({ color: PAPER ? 0xffffff : S.highway, transparent: true, opacity: PAPER ? 1 : 0.55 });
  const carMat = new THREE.SpriteMaterial({ map: DOT, color: MONO ? 0x3a3a3a : PAPER ? 0xfff6d8 : S.highway, transparent: true, depthWrite: false, blending: PAPER ? THREE.NormalBlending : THREE.AdditiveBlending });
  const r = rng(7);
  const segments = []; // [x1, z1, x2, z2]
  for (const z of avenuesZ) segments.push([-cityWidth / 2 - 6, z, cityWidth / 2 + 6, z]);
  for (const d of districts) {
    if (d.avenueX === undefined) continue;
    const near = avenuesZ.reduce((a, b) => (Math.abs(b - d.z) < Math.abs(a - d.z) ? b : a));
    segments.push([d.avenueX, d.z + d.depth / 2 + 2, d.avenueX, near]);
  }
  for (const [x1, z1, x2, z2] of segments) {
    const horizontal = z1 === z2;
    const len = horizontal ? Math.abs(x2 - x1) : Math.abs(z2 - z1);
    const road = new THREE.Mesh(new THREE.BoxGeometry(horizontal ? len : 3, 0.05, horizontal ? 3 : len), hwMat);
    road.position.set((x1 + x2) / 2, 0, (z1 + z2) / 2);
    road.receiveShadow = true;
    scene.add(road);
    for (let s = 0; s < len; s += 2.4) {
      const dash = new THREE.Mesh(new THREE.BoxGeometry(horizontal ? 1.2 : 0.14, 0.06, horizontal ? 0.14 : 1.2), laneMat);
      const k = s / len;
      dash.position.set(x1 + (x2 - x1) * k, 0.04, z1 + (z2 - z1) * k);
      scene.add(dash);
    }
    for (let i = 0; i < len / 3.2; i++) {
      const car = new THREE.Sprite(carMat);
      car.scale.set(0.75, 0.75, 1);
      const k = r(), side = r() < 0.5 ? -0.75 : 0.75;
      car.position.set(x1 + (x2 - x1) * k + (horizontal ? 0 : side), 0.35, z1 + (z2 - z1) * k + (horizontal ? side : 0));
      scene.add(car);
    }
  }
  const tag = label(`${mesh.name} · network`, { size: 1.1 });
  tag.position.set(-cityWidth / 2 - 1, 1.4, avenuesZ[0]);
  labels.add(tag);
}

// --- dependency arcs ---------------------------------------------------------------------
for (const e of data.topology.relations) {
  if (e.type === "runs_on" || e.type === "member_of") continue;
  const from = byId.get(e.from_id), to = byId.get(e.to_id);
  if (!from || !to || to.type === "network" || from.id === to.id) continue;
  const a = tops.get(from.id), b = tops.get(to.id);
  if (!a || !b) continue;
  const status = to.stale ? "unknown" : to.status;
  const broken = status === "down" || status === "degraded";
  const dist = a.distanceTo(b);
  const mid = a.clone().lerp(b, 0.5);
  mid.y = Math.max(a.y, b.y) + 1.5 + dist * 0.28;
  const curve = new THREE.QuadraticBezierCurve3(a.clone().setY(a.y - 0.2), mid, b.clone().setY(b.y - 0.2));
  const color = MONO ? (broken ? 0x000000 : 0x8c8c88) : broken ? S.status[status] : PAPER ? col(accentOf(from)).multiplyScalar(0.75) : accentOf(from);
  const tube = new THREE.Mesh(
    new THREE.TubeGeometry(curve, 64, MONO ? (broken ? 0.11 : 0.045) : PAPER ? 0.07 : 0.045, 6),
    PAPER
      ? new THREE.MeshStandardMaterial({ color, roughness: 0.6 })
      : new THREE.MeshBasicMaterial({ color, transparent: true, opacity: broken ? 0.95 : 0.55 }),
  );
  city.add(shadowed(tube));
  // traffic: dots heading to the dependency, bunched up where it is broken
  const ts = broken ? [0.55, 0.66, 0.74, 0.8, 0.85] : [0.18, 0.42, 0.66, 0.9];
  for (const t of ts) {
    const s = new THREE.Sprite(new THREE.SpriteMaterial({
      map: DOT, color: MONO ? 0x111111 : broken ? S.status[status] : 0xffffff,
      transparent: true, depthWrite: false,
      blending: PAPER ? THREE.NormalBlending : THREE.AdditiveBlending,
    }));
    const sz = PAPER ? 0.32 : 0.5;
    s.scale.set(sz, sz, 1);
    s.position.copy(curve.getPoint(t));
    city.add(s);
  }
}

// --- light ---------------------------------------------------------------------------------
if (STYLE === "neon") {
  scene.add(new THREE.HemisphereLight(0x3a4bb0, 0x05060f, 0.55));
  const moon = new THREE.DirectionalLight(0x8ea2ff, 0.9);
  moon.position.set(-30, 40, 20);
  scene.add(moon);
  for (const d of districts) {
    const l = new THREE.PointLight(S.accents[d.zone], 16, 22, 1.8);
    l.position.set(d.x, 6, d.z + 2);
    scene.add(l);
  }
} else if (PAPER) {
  scene.add(new THREE.HemisphereLight(MONO ? 0xffffff : 0xfff8f0, MONO ? 0xd4d4d4 : 0xd8d0c4, 1.25));
  const sun = new THREE.DirectionalLight(MONO ? 0xffffff : 0xffe7c4, 2.4);
  sun.position.set(28, 42, 26);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  const sc = sun.shadow.camera;
  sc.left = -45; sc.right = 45; sc.top = 40; sc.bottom = -40; sc.near = 1; sc.far = 140;
  sun.shadow.bias = -0.0004;
  sun.shadow.radius = 6;
  scene.add(sun);
} else {
  scene.add(new THREE.AmbientLight(0x0a3040, 1));
}

// --- camera & post -------------------------------------------------------------------------
const fov = STYLE === "diorama" ? 28 : 34;
const camera = new THREE.PerspectiveCamera(fov, WIDTH / HEIGHT, 0.5, 600);
const target = new THREE.Vector3(0, 0, 0);
const elevation = THREE.MathUtils.degToRad(Number(params.get("elev") ?? 42));
const azimuth = THREE.MathUtils.degToRad(Number(params.get("az") ?? 14));
const dir = new THREE.Vector3(Math.cos(elevation) * Math.sin(azimuth), Math.sin(elevation), Math.cos(elevation) * Math.cos(azimuth));
// find the closest distance at which every district corner (and a building height) is in view
const corners = [];
for (const d of districts) for (const sx of [-1, 1]) for (const sz of [-1, 1]) for (const y of [0, 8]) {
  corners.push(new THREE.Vector3(d.x + (sx * d.width) / 2, y, d.z + (sz * d.depth) / 2));
}
const margin = Number(params.get("margin") ?? 0.9);
if (params.get("focus") === "incident") {
  // close-up of the incident's origin, as the camera fly-to would end
  const origin = place.get(data.incidents[0].suspected_origin_id);
  target.set(origin.x - 6, 1.5, origin.z + 6);
  camera.position.copy(target).addScaledVector(dir, Number(params.get("dist") ?? 58));
  camera.lookAt(target);
} else {
  let dist = 20;
  for (; dist < 400; dist += 1) {
    camera.position.copy(target).addScaledVector(dir, dist);
    camera.lookAt(target);
    camera.updateMatrixWorld();
    if (corners.every((c) => { const v = c.clone().project(camera); return Math.abs(v.x) < margin && Math.abs(v.y) < margin; })) break;
  }
}

const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
if (S.bloom) composer.addPass(new UnrealBloomPass(new THREE.Vector2(WIDTH, HEIGHT), ...S.bloom));
if (STYLE === "diorama") {
  composer.addPass(new BokehPass(scene, camera, {
    focus: camera.position.distanceTo(target), aperture: 0.00045, maxblur: 0.0018,
  }));
}
composer.addPass(new OutputPass());
renderer.autoClear = false;
for (let i = 0; i < 3; i++) {
  renderer.clear();
  composer.render();
  renderer.clearDepth();
  renderer.render(labels, camera);
}
window.__ready = true;
