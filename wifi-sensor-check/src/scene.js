// The three 3D scenes: a sensor that comes apart, a room that replays a recording, and a field of every reading.
import {
  ACESFilmicToneMapping, BoxGeometry, CanvasTexture, CapsuleGeometry, CircleGeometry, Color, CylinderGeometry, DirectionalLight, DynamicDrawUsage,
  ExtrudeGeometry, Fog, Group, HemisphereLight, InstancedMesh, MathUtils, Matrix4, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, MeshStandardMaterial, PCFShadowMap,
  PMREMGenerator, Path, PerspectiveCamera, PlaneGeometry, Quaternion, RingGeometry, Scene, Shape, SphereGeometry, SRGBColorSpace, TorusGeometry, Vector3, WebGLRenderer, CatmullRomCurve3,
} from 'three';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';

const {clamp, lerp, smoothstep} = MathUtils;
const ease = (p, a, b) => { const x = clamp((p - a) / (b - a), 0, 1); return x < .5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2; };

function stage(canvas, fov, exposure) {
  const renderer = new WebGLRenderer({canvas, antialias: true, alpha: true, powerPreference: 'low-power'});
  renderer.toneMapping = ACESFilmicToneMapping; renderer.toneMappingExposure = exposure;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = PCFShadowMap;
  const scene = new Scene(), pm = new PMREMGenerator(renderer), camera = new PerspectiveCamera(fov, 1, .1, 60);
  scene.environment = pm.fromScene(new RoomEnvironment(), .04).texture; pm.dispose();
  let w = 0, h = 0;
  const fit = () => {
    const a = canvas.clientWidth, b = canvas.clientHeight; if (!a || !b) return false;
    if (a !== w || b !== h) { w = a; h = b; renderer.setPixelRatio(Math.min(devicePixelRatio || 1, a < 700 ? 1.75 : 2)); renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); }
    return true;
  };
  return {renderer, scene, camera, fit, size: () => [w, h]};
}
const sun = (scene, x, y, z, power, reach, map = 1024) => {
  const l = new DirectionalLight('#fff4e6', power); l.position.set(x, y, z); l.castShadow = true; l.shadow.mapSize.set(map, map); l.shadow.radius = 5; l.shadow.normalBias = .02;
  Object.assign(l.shadow.camera, {left: -reach, right: reach, top: reach, bottom: -reach, near: .5, far: 30}); scene.add(l); return l;
};
const std = (color, roughness = .5, metalness = 0, more = {}) => new MeshStandardMaterial({color, roughness, metalness, ...more});
function solid(geometry, material, x = 0, y = 0, z = 0, parent) { const m = new Mesh(geometry, material); m.position.set(x, y, z); m.castShadow = m.receiveShadow = true; parent?.add(m); return m; }
function rounded(half, r, into = new Shape()) {
  const k = half - r; into.moveTo(-k, -half); into.lineTo(k, -half); into.absarc(k, -k, r, -Math.PI / 2, 0); into.lineTo(half, k); into.absarc(k, k, r, 0, Math.PI / 2);
  into.lineTo(-k, half); into.absarc(-k, k, r, Math.PI / 2, Math.PI); into.lineTo(-half, -k); into.absarc(-k, -k, r, Math.PI, Math.PI * 1.5); return into;
}
const hole = (shape, x, y, r) => shape.holes.push(new Path().absarc(x, y, r, 0, Math.PI * 2, true));
const slab = (shape, depth, bevel = .02, segments = 3) => new ExtrudeGeometry(shape, {depth, bevelEnabled: bevel > 0, bevelSize: bevel, bevelThickness: bevel, bevelSegments: segments, curveSegments: 20});

// ---- the sensor ------------------------------------------------------------
/** Copper lines and pads for the board, drawn once. */
function boardArt() {
  const c = document.createElement('canvas'); c.width = c.height = 1024; const g = c.getContext('2d');
  g.fillStyle = '#12356b'; g.fillRect(0, 0, 1024, 1024); g.strokeStyle = '#2b5ea3'; g.lineWidth = 5; g.lineJoin = 'round';
  let s = 7; const r = () => (s = s * 16807 % 2147483647) / 2147483647;
  for (let i = 0; i < 74; i++) {
    let x = 60 + Math.round(r() * 30) * 30, y = 60 + Math.round(r() * 30) * 30; g.beginPath(); g.moveTo(x, y);
    for (let k = 0; k < 4; k++) { const d = 30 + r() * 130, q = Math.floor(r() * 4) * 2 + (k % 2), a = q * Math.PI / 4; x += Math.cos(a) * d; y += Math.sin(a) * d; g.lineTo(x, y); }
    g.stroke(); g.fillStyle = '#d9a562'; g.beginPath(); g.arc(x, y, 7, 0, 7); g.fill();
  }
  g.fillStyle = '#d9a562'; for (let i = 0; i < 12; i++) g.fillRect(250 + i * 45, 962, 26, 40);
  const t = new CanvasTexture(c); t.colorSpace = SRGBColorSpace; t.anisotropy = 8; t.repeat.set(1 / 2, 1 / 2); t.offset.set(.5, .5); return t;
}

export function device(canvas) {
  const {renderer, scene, camera, fit, size} = stage(canvas, 26, 1.05);
  const key = sun(scene, -4, 7, 7, 2.3, 5, 2048); scene.add(key.target); scene.fog = new Fog('#125562', 100, 200); const rim = new DirectionalLight('#7fe0e6', 1.6); rim.position.set(6, 1, -5); scene.add(rim);
  const tilt = new Group(), body = new Group(); tilt.add(body); scene.add(tilt);
  const shell = new MeshPhysicalMaterial({color: '#f4f6f3', roughness: .42, clearcoat: .35, clearcoatRoughness: .4}), steel = std('#c9d0d2', .28, 1), copper = std('#e08a55', .3, 1), chip = std('#15191c', .55), gold = std('#e2b46c', .32, 1), seal = std('#ff6a48', .75);
  const parts = {}, part = (name, home, away, order) => { const g = new Group(); g.userData = {home, away, order}; g.position.z = home; body.add(g); return parts[name] = g; };

  const cover = part('cover', .1, 3.25, 0), face = rounded(1.13, .36);
  face.holes.push(new Path().absarc(0, 0, .56, 0, Math.PI * 2, true)); solid(slab(face, .06, .045, 5), shell, 0, 0, .17, cover);
  { const cap = new Shape().absarc(0, 0, .425, 0, Math.PI * 2); for (let a = 0; a < 3; a++) for (let i = 0; i < 6 + a * 6; i++) { const q = i / (6 + a * 6) * Math.PI * 2, d = .1 + a * .1; hole(cap, Math.cos(q) * d, Math.sin(q) * d, .02); } solid(slab(cap, .05, .02), shell, 0, 0, .16, cover); }
  { const wall = rounded(1.17, .4); wall.holes.push(rounded(1.08, .32, new Path())); solid(slab(wall, .32, .008), shell, 0, 0, -.14, cover); }

  const ring = part('ring', .16, 2.4, 1), glow = new MeshStandardMaterial({color: '#3fcf9f', emissive: '#2fd49c', emissiveIntensity: 1, roughness: .4});
  { const s = new Shape().absarc(0, 0, .555, 0, Math.PI * 2); hole(s, 0, 0, .455); solid(slab(s, .1, .004), glow, 0, 0, 0, ring); const base = new Shape().absarc(0, 0, .66, 0, Math.PI * 2); hole(base, 0, 0, .46); solid(slab(base, .02, .004), std('#dfe7e6', .5), 0, 0, -.03, ring); }

  const antenna = part('antenna', .09, 1.6, 2);
  solid(slab(rounded(.98, .26), .012, .004), new MeshPhysicalMaterial({color: '#ffc078', roughness: .35, transparent: true, opacity: .74, side: 2}), 0, 0, 0, antenna);
  { const bar = (x, y, w, h) => solid(new BoxGeometry(w, h, .022), copper, x, y, .024, antenna), n = 9, top = .74; for (const side of [-1, 1]) for (let i = 0; i < n; i++) { const y = top - i * .185; bar(side * .47, y, .62, .055); if (i < n - 1) bar(side * (i % 2 ? .1875 : .7525) , y - .0925, .055, .24); } bar(0, .74, .4, .055); bar(0, -.74, .4, .055); solid(new CylinderGeometry(.07, .07, .05, 24).rotateX(Math.PI / 2), gold, 0, -.74, .03, antenna); }

  const can = part('can', .015, .85, 3);
  { const lid = rounded(.36, .05); for (let i = -2; i <= 2; i++) for (let k = -2; k <= 2; k++) hole(lid, i * .11, k * .11, .024); solid(slab(lid, .012, .008), steel, -.36, .3, .055, can); const side = rounded(.365, .055); side.holes.push(rounded(.345, .04, new Path())); solid(slab(side, .1, .002), steel, -.36, .3, -.05, can); }

  const board = part('board', -.08, .02, 9);
  { const s = rounded(1, .27); for (const x of [-1, 1]) for (const y of [-1, 1]) hole(s, x * .82, y * .82, .065); const art = boardArt(); solid(slab(s, .045, .004), [std('#b4c2de', .42, .1, {map: art}), std('#0d2850', .6)], 0, 0, 0, board);
    for (const x of [-1, 1]) for (const y of [-1, 1]) { const r = solid(new RingGeometry(.066, .105, 28), gold, x * .82, y * .82, .051, board); r.castShadow = false; }
    const pack = (x, y, w, h, d = .05, m = chip) => solid(new RoundedBoxGeometry(w, h, d, 2, .012), m, x, y, .05 + d / 2, board);
    pack(-.36, .3, .4, .4); pack(.4, .24, .5, .5, .06); pack(-.1, -.45, .3, .22, .045); pack(.62, -.4, .2, .3, .09, steel); pack(0, -.93, .34, .22, .12, steel); pack(-.62, -.42, .22, .14, .07, steel);
    for (const [cx, cy, half, n] of [[-.36, .3, .2, 9], [.4, .24, .25, 11]]) for (let q = 0; q < 4; q++) for (let i = 0; i < n; i++) { const u = (i / (n - 1) - .5) * half * 1.7, v = half + .025, [x, y] = [[u, v], [v, u], [u, -v], [-v, u]][q]; const pin = solid(new BoxGeometry(q % 2 ? .06 : .018, q % 2 ? .018 : .06, .014), gold, cx + x, cy + y, .058, board); pin.castShadow = false; }
    const dot = solid(new CircleGeometry(.02, 16), std('#7f8b90'), .22, .42, .112, board); dot.castShadow = false;
    const tan = std('#b98a5a', .6), white = std('#e8ecea', .5); for (let i = 0; i < 26; i++) { const x = -.85 + (i * 37 % 100) / 100 * 1.7, y = [-.68, -.22, .66, -.6][i % 4] + (i * 13 % 7) * .016; if (Math.abs(x) < .24 && y < -.3 || x > .48 && y < -.18) continue; pack(x, y, .07, .04, .035, i % 3 ? tan : white); } }

  const gasket = part('gasket', -.12, -.85, 8);
  { const s = rounded(1.06, .31); s.holes.push(rounded(.985, .25, new Path())); solid(slab(s, .04, .012), seal, 0, 0, 0, gasket); }
  const back = part('back', -.24, -1.7, 7);
  { solid(slab(rounded(1.13, .37), .05, .03), shell, 0, 0, -.02, back); const lip = rounded(1.05, .3); lip.holes.push(rounded(1, .27, new Path())); solid(slab(lip, .09, .004), shell, 0, 0, .05, back); for (const x of [-1, 1]) for (const y of [-1, 1]) solid(new CylinderGeometry(.1, .11, .12, 24).rotateX(Math.PI / 2), shell, x * .82, y * .82, .1, back); for (let i = -3; i <= 3; i++) solid(new RoundedBoxGeometry(1, .05, .02, 1, .008), std('#cfd8d8', .6), 0, i * .13, .068, back); }
  const screws = part('screws', -.33, -2.7, 6);
  for (const x of [-1, 1]) for (const y of [-1, 1]) { const g = new Group(); g.position.set(x * .82, y * .82, 0); solid(new CylinderGeometry(.085, .075, .05, 6).rotateX(Math.PI / 2), steel, 0, 0, 0, g); solid(new CylinderGeometry(.04, .034, .36, 16).rotateX(Math.PI / 2), steel, 0, 0, .19, g); for (let k = 0; k < 7; k++) solid(new TorusGeometry(.042, .009, 6, 18), steel, 0, 0, .1 + k * .038, g); screws.add(g); }

  // What each layer does, shown when it comes forward. Beads are Wi-Fi, as in the room further down.
  const bead = new MeshBasicMaterial({fog: false}), pale = new Color('#8fe6ea'), hot = new Color('#ff8a6b'), dim = new Color('#2f7986'), lit = new Color('#03b66b'), slate = new Color('#c4d8d8');
  const m4 = new Matrix4(), spot = new Vector3(), tint = new Color(), still = new Quaternion();
  const swarm = (geometry, count, parent, material = bead) => { const m = new InstancedMesh(geometry, material, count); m.instanceMatrix.setUsage(DynamicDrawUsage); m.frustumCulled = false; m.setColorAt(0, pale); parent.add(m); return m; };
  const air = new Group(), EACH = 34, waves = swarm(new SphereGeometry(.026, 10, 8), 3 * EACH, air), panes = [0, 1].map(() => { const g = new Mesh(new RoundedBoxGeometry(.9, .035, .9, 2, .015), new MeshPhysicalMaterial({color: '#d8efee', roughness: .35, transparent: true, opacity: .34, fog: false})); air.add(g); return g; });
  scene.add(air); let routes = [], routed = '';
  /** Three ways in: straight, off the ceiling and off the floor. x and y are half the view at that depth. */
  function route(x, y) {
    const id = `${x.toFixed(2)} ${y.toFixed(2)}`; if (id === routed) return; routed = id;
    const px = Math.min(1.95, x * .78), up = Math.min(1.75, y * .7), from = [x + 2.6, .35, 1.2];
    routes = [[from, [px, .22, .75], [.3, .1, .06]], [from, [px, up, .25], [.1, .42, .06]], [from, [px * .92, -up * .92, .5], [.05, -.36, .06]]].map(p => new CatmullRomCurve3(p.map(q => new Vector3(...q)), false, 'catmullrom', .12));
    panes[0].position.set(px, up + .06, .25); panes[0].rotation.set(.1, 0, -.12); panes[1].position.set(px * .92, -up * .92 - .06, .5); panes[1].rotation.set(-.1, 0, .12);
  }
  // Eight stretches of time on their way to the radio. Two of the eight, a quarter, hold enough packets.
  const SLOTS = 8, GRID = [-1.5, -.5, .5, 1.5].flatMap(y => [-1.5, -.5, .5, 1.5].map(x => [x * .098, y * .098])).filter(([x, y]) => Math.hypot(x, y) < .2), packs = Array.from({length: SLOTS}, (_, j) => (j % 4 ? [GRID[(j * 5) % GRID.length], GRID[(j * 5 + 7) % GRID.length]].slice(0, j % 3 ? 2 : 1) : GRID).map(g => [j, ...g])).flat();
  const intake = new Group(), packets = swarm(new RoundedBoxGeometry(.066, .066, .066, 2, .012), packs.length, intake, new MeshStandardMaterial({roughness: .4, emissive: '#2c8f96', emissiveIntensity: .5, fog: false})), slots = swarm(new TorusGeometry(.25, .009, 8, 56), SLOTS, intake); board.add(intake);
  const [across, upward] = [[[-3.7, 2.1, 1.5], [-2.2, 1.35, 1], [-1.1, .72, .56], [-.36, .3, .2]], [[-.5, -4, 1.5], [-1, -2.2, 1.15], [-.85, -.7, .7], [-.36, .3, .2]]].map(c => new CatmullRomCurve3(c.map(p => new Vector3(...p))));
  // Readings from the sample, standing on the board, and the trigger as a sheet across them.
  const BARS = 44, chart = new Group(), bars = swarm(new BoxGeometry(1, 1, 1).translate(0, 0, .5), BARS, chart, new MeshStandardMaterial({roughness: .45})); bars.castShadow = true; board.add(chart); let readings = new Array(BARS).fill(.2);
  const sheet = new Mesh(new PlaneGeometry(2.06, .5), new MeshBasicMaterial({color: '#ff6a48', transparent: true, opacity: .4, fog: false, side: 2, depthWrite: false})), rail = new Mesh(new BoxGeometry(2.06, .016, .016), new MeshBasicMaterial({color: '#ff9b82', fog: false})); rail.position.y = -.25; sheet.add(rail); chart.add(sheet); chart.position.set(0, -.36, .05); { const plinth = solid(new RoundedBoxGeometry(1.98, .34, .03, 2, .012), std('#0b1f3f', .7), 0, 0, .012, chart); plinth.castShadow = false; }

  const anchors = {cover: [0, 1.17, .1], ring: [.1, -.66, 0], antenna: [0, .98, 0], can: [-.08, -.06, .06], board: [0, 1, 0], gasket: [.1, -1.06, 0], back: [0, 1.13, 0], screws: [-.82, -.9, 0]}, v = new Vector3();
  const near3 = (x, a, b) => smoothstep(x, a, b), wants = new Matrix4(), inv = new Matrix4(), q0 = new Quaternion(), p0 = new Vector3(), s0 = new Vector3(), one = new Vector3(1, 1, 1), pose = new Group(), T = Math.tan(MathUtils.degToRad(13)) * 2;
  /** Takes a part out of the stack to where pose is, by k. */
  const bring = (g, k) => { if (k <= 0) { g.quaternion.copy(still); g.scale.copy(one); g.position.x = g.position.y = 0; return; } pose.updateMatrix(); wants.multiplyMatrices(inv, pose.matrix).decompose(p0, q0, s0); g.position.lerp(p0, k); g.quaternion.copy(still).slerp(q0, k); g.scale.copy(one).lerp(s0, k); };
  const wideness = {cover: 1.32, ring: .68, antenna: 1.14, can: .3, board: 1.17, gasket: 1.24, back: 1.32, screws: 1.05};
  let turn = 0;
  /** open and close are 0-1. step 1-2 is the antenna, 2-3 the radio, 3-4 the processor. clock is seconds. Returns where each label goes. */
  function draw({open, step, close, sway = 0, look = [0, 0], shift = [0, 0], zoom = 1, clock = 0}) {
    if (!fit()) return null; const [w, h] = size(), wide = w > 820;
    const out = near3(step, .72, 1.08) * (1 - near3(step, 3.8, 4.1)), ant = near3(step, .72, 1.08) * (1 - near3(step, 1.74, 2.02)), brd = near3(step, 1.8, 2.14) * (1 - near3(step, 3.8, 4.1));
    for (const g of Object.values(parts)) { const {home, away, order} = g.userData, k = Math.min(ease(open, order * .035, .62 + order * .035), 1 - ease(close, (9 - order) * .03, .7 + (9 - order) * .03)); g.position.set(0, 0, lerp(home, away, k)); if (g === screws) for (const s of g.children) s.rotation.z = k * 9; }
    const k = Math.min(ease(open, 0, 1), 1 - ease(close, 0, 1)); turn = lerp(-.52, -1.02, k);
    const tower = wide ? 0 : k * (1 - out);          // on a tall screen the stack stands up while its parts are named
    tilt.rotation.set(lerp(lerp(.2, .36, k), -.98, tower) + look[1] * .16, lerp(turn, 0, tower) + sway + look[0] * .3, lerp(lerp(.05, .1, k), .62, tower));
    const near = wide ? lerp(9.2, 14.4, k) : lerp(12.5, lerp(22, 16.2, tower), k), far = near / zoom / Math.min(1, wide ? Math.max(.72, camera.aspect / 1.6) : camera.aspect / .52);
    camera.position.set(0, 0, far); camera.setViewOffset(w, h, -lerp(shift[0], -.15, tower) * w, -lerp(shift[1], -.03, tower) * h, w, h);
    // the stack steps back while one layer is out
    const back = far * (wide ? 1.75 : 1.35); tilt.position.set((wide ? .17 : 0) * back * T * camera.aspect * out, (wide ? .215 : .17) * back * T * out, (far - back) * out); scene.fog.near = lerp(100, back - 6, Math.min(1, out * 3)); scene.fog.far = lerp(200, back + 9, Math.min(1, out * 3));
    tilt.updateMatrixWorld(true); inv.copy(body.matrixWorld).invert();
    const reach = Math.max(2 / (T * (wide ? .5 : .3)), 2 / (T * camera.aspect * (wide ? .3 : .62))), Y = T * reach, X = Y * camera.aspect, z = far - reach;
    pose.scale.setScalar(1); pose.position.set(-.05 * X, (wide ? -.03 : .02) * Y, z); pose.rotation.set(.12 + look[1] * .12, .5 + look[0] * .22, 0); bring(antenna, ant);
    air.visible = ant > .02; if (air.visible) { air.position.copy(pose.position); route(X * (.5 - shift[0]) + .05 * X, Y / 2); }
    pose.position.set(wide ? -.02 * X : .06 * X, (wide ? -.12 : -.03) * Y, z); pose.quaternion.setFromAxisAngle(spot.set(1, 0, 0), -.98 + look[1] * .1).multiply(q0.setFromAxisAngle(spot.set(0, 0, 1), .42 + look[0] * .2)); bring(board, brd);
    const lift = .11 + .72 * (1 - near3(step, 2.76, 3.02)); pose.position.add(spot.set(0, 0, lift).applyQuaternion(pose.quaternion)); bring(can, brd);
    key.target.position.set(0, 0, z * out); key.position.set(-4, 7, 7 + z * out);

    if (air.visible) {
      const stir = Math.max(0, Math.sin(clock * 1.1)) ** 2; let n = 0; const near1 = near3(ant, .5, 1);
      routes.forEach((r, i) => { for (let j = 0; j < EACH; j++, n++) { const q = (j / EACH + clock * .11) % 1; r.getPointAt(q, spot); const move = i === 1 ? stir * Math.sin(q * Math.PI) : 0; spot.y += Math.sin(q * 40 + clock * 9) * .09 * move; spot.z += Math.cos(q * 34 + clock * 8) * .07 * move; const s = near1 * smoothstep(q, 0, .1) * (1 - smoothstep(q, .96, 1)) * 1.1; waves.setMatrixAt(n, m4.makeScale(s, s, s).setPosition(spot)); waves.setColorAt(n, tint.copy(pale).lerp(hot, move)); } });
      waves.instanceMatrix.needsUpdate = waves.instanceColor.needsUpdate = true; for (const p of panes) p.scale.setScalar(Math.max(.001, near1));
    }
    copper.emissive.set('#ff8a50'); copper.emissiveIntensity = ant * (.16 + .1 * Math.sin(clock * 3.2));
    const flow = near3(step, 1.98, 2.2) * (1 - near3(step, 2.72, 2.92)); intake.visible = flow > .01;
    if (intake.visible) {
      const where = j => (j / SLOTS + clock * .045) % 1, edge = q => flow * smoothstep(q, 0, .12) * (1 - smoothstep(q, .9, 1));
            for (let j = 0; j < SLOTS; j++) { const q = where(j), e = edge(q) * (1 - smoothstep(q, .72, 1) * .6), path = wide ? across : upward; path.getPointAt(q, spot); path.getTangentAt(q, v); q0.setFromUnitVectors(p0.set(0, 0, 1), v); slots.setMatrixAt(j, m4.compose(spot, q0, s0.setScalar(Math.max(e, .0001)))); slots.setColorAt(j, j % 4 ? dim : pale); packs.forEach(([k, a, b], i) => { if (k !== j) return; packets.setMatrixAt(i, m4.compose(p0.set(a * e, b * e, 0).applyQuaternion(q0).add(spot), q0, s0)); packets.setColorAt(i, j % 4 ? slate : pale); }); }
      for (const m of [packets, slots]) m.instanceMatrix.needsUpdate = m.instanceColor.needsUpdate = true;
    }
    const up = near3(step, 2.94, 3.2) * (1 - near3(step, 3.76, 3.92)); chart.visible = up > .01;
    if (chart.visible) {
      const level = lerp(.86, .12, near3(step, 3.2, 3.74)); chart.scale.set(1, 1, 1.3); sheet.position.z = lerp(1.5, level, up); sheet.material.opacity = .4 * up; chart.children.at(-1).scale.x = Math.max(up, .01);
      readings.forEach((r, i) => { const z = Math.max(.02, r) * ease(up, i / BARS * .4, .6 + i / BARS * .4); bars.setMatrixAt(i, m4.makeScale(.03, .2, Math.max(z, .001)).setPosition((i / (BARS - 1) - .5) * 1.84, 0, 0)); bars.setColorAt(i, r >= level ? lit : slate); });
      bars.instanceMatrix.needsUpdate = bars.instanceColor.needsUpdate = true;
    }
    glow.emissiveIntensity = lerp(1, .45, k); renderer.render(scene, camera);
    const at = {}; for (const [name, a] of [...Object.entries(anchors), ['lid', [-.36, .66, .07]]]) { v.set(...a).applyMatrix4((parts[name] ?? can).matrixWorld).project(camera); at[name] = [(v.x + 1) / 2 * w, (1 - v.y) / 2 * h]; } if (!wide) for (const n in wideness) { v.set(Math.cos(.62) * wideness[n], -Math.sin(.62) * wideness[n], 0).applyMatrix4(parts[n].matrixWorld).project(camera); at[n] = [(v.x + 1) / 2 * w, (1 - v.y) / 2 * h]; } return at;
  }
  /** Readings from 0 to 1, spread over the chart on the board. */
  const read = list => { readings = Array.from({length: BARS}, (_, i) => { const a = Math.floor(i * list.length / BARS), b = Math.max(a + 1, Math.floor((i + 1) * list.length / BARS)); return Math.max(...list.slice(a, b)); }); };
  return {draw, read};
}

// ---- the room --------------------------------------------------------------
export function room(canvas) {
  const {renderer, scene, camera, fit, size} = stage(canvas, 24, 1);
  scene.environmentIntensity = .55; scene.add(new HemisphereLight('#ffffff', '#b9c9c6', .7)); sun(scene, 5, 9, 4, 2.4, 6, 2048);
  const paint = std('#eef2ee', .9), wood = std('#c99a6b', .7), pale = std('#e2c8a4', .65), cloth = std('#ff6a48', .9), leaf = std('#1c7a5c', .8), white = new MeshPhysicalMaterial({color: '#f8faf8', roughness: .4, clearcoat: .3}), ink = std('#0f4a57', .7), skin = std('#f0b48c', .7), metal = std('#5b6b70', .4, .8), rug = std('#8fc7bd', .95);
  const items = [], piece = (from, order) => { const g = new Group(); g.userData = {from, order}; scene.add(g); items.push(g); return g; };
  const box = (w, h, d, m, x, y, z, p, r = .03) => solid(new RoundedBoxGeometry(w, h, d, 3, Math.min(r, w / 2.01, h / 2.01, d / 2.01)), m, x, y, z, p);

  const floor = piece([0, -3, 0], 0); box(6.3, .18, 5.3, std('#d3dcda', .9), 0, -.11, 0, floor); for (let i = 0; i < 14; i++) box(6, .03, .345, i % 3 ? pale : std('#dabd96', .65), 0, 0, -2.4 + i * .37, floor, .008);
  const left = piece([-4, 0, 0], 1); box(.12, 2.6, 5.2, paint, -3.07, 1.3, 0, left, .02); box(.05, .12, 5, white, -2.99, .08, 0, left, .01);
  const rear = piece([0, 0, -4], 2); box(6.26, 2.6, .12, paint, 0, 1.3, -2.57, rear, .02); box(6, .12, .05, white, 0, .08, -2.49, rear, .01);
  { const x = .9; box(1.7, 1.25, .06, white, x, 1.6, -2.5, rear); for (const s of [-1, 1]) solid(new PlaneGeometry(.72, 1.08), new MeshStandardMaterial({color: '#bfe6ee', emissive: '#a9dbe6', emissiveIntensity: .45, roughness: .2}), x + s * .39, 1.6, -2.465, rear).castShadow = false; }
  { const door = piece([-4, 0, 0], 3); box(.06, 2.05, .92, pale, -3, 1.03, 1.5, door); solid(new SphereGeometry(.045, 16, 12), metal, -2.94, 1, 1.86, door); }
  { const r = piece([0, 3, 0], 4), m = solid(new CylinderGeometry(1.25, 1.25, .025, 64), rug, .1, .028, .25, r); m.scale.z = .78; }
  const sofa = piece([3, 1, 0], 5); { box(.95, .3, 2.1, cloth, 2.35, .28, -.75, sofa, .1); box(.28, .72, 2.1, cloth, 2.8, .52, -.75, sofa, .12); for (const s of [-1, 1]) box(.95, .46, .22, cloth, 2.35, .42, -.75 + s * 1.05, sofa, .1); for (const s of [-1, 1]) box(.66, .14, .88, std('#ff8468', .9), 2.28, .48, -.75 + s * .46, sofa, .06); }
  { const t = piece([0, 3, 0], 6); solid(new CylinderGeometry(.42, .42, .05, 48), wood, .35, .4, .1, t); for (let i = 0; i < 3; i++) { const a = i * 2.1; solid(new CylinderGeometry(.022, .016, .4, 12), wood, .35 + Math.cos(a) * .28, .2, .1 + Math.sin(a) * .28, t); } solid(new CylinderGeometry(.05, .042, .1, 20), white, .45, .475, .02, t); }
  const shelf = piece([0, 3, 0], 7); { box(1.25, .66, .4, wood, -2, .38, -2.24, shelf); for (const s of [-1, 1]) box(.58, .54, .03, pale, -2 + s * .3, .38, -2.03, shelf, .01); box(.46, .09, .28, white, -2.1, .77, -2.24, shelf, .04); for (const s of [-1, 0, 1]) solid(new CylinderGeometry(.014, .014, .36, 10), white, -2.1 + s * .17, .97, -2.34, shelf); solid(new CylinderGeometry(.09, .07, .16, 20), cloth, -1.6, .79, -2.24, shelf); for (let i = 0; i < 7; i++) { const l = solid(new SphereGeometry(.09, 12, 10), leaf, -1.6 + Math.cos(i * 2.4) * .08, .95 + i * .025, -2.24 + Math.sin(i * 2.4) * .08, shelf); l.scale.set(.7, 1.5, .7); } }
  { const l = piece([0, 3, 0], 8); solid(new CylinderGeometry(.17, .19, .03, 32), metal, 2.55, .03, -2.1, l); solid(new CylinderGeometry(.014, .014, 1.45, 10), metal, 2.55, .75, -2.1, l); solid(new CylinderGeometry(.15, .26, .3, 36), new MeshStandardMaterial({color: '#fff3dc', emissive: '#ffd9a0', emissiveIntensity: .5}), 2.55, 1.5, -2.1, l); }
  const lamp = new MeshStandardMaterial({color: '#dfe7e6', emissive: '#12805c', emissiveIntensity: 0}), mount = piece([-3, 0, 0], 9), sensorAt = new Vector3(-2.93, 1.5, .35);
  { box(.09, .3, .3, white, -2.96, 1.5, .35, mount, .06); const t = solid(new TorusGeometry(.085, .014, 10, 36).rotateY(Math.PI / 2), lamp, -2.912, 1.5, .35, mount); t.castShadow = false; }
  const halo = new Mesh(new RingGeometry(.9, 1, 48).rotateY(Math.PI / 2), new MeshBasicMaterial({transparent: true, opacity: 0, side: 2, depthWrite: false})); halo.position.copy(sensorAt); halo.position.x += .03; scene.add(halo);

  // Wi-Fi: beads that run from the router to the sensor, some by way of a wall or the sofa
  const from = new Vector3(-2.1, 1.12, -2.3), paths = [[[-2.2, 1.45, -1]], [[0, 1.25, -2.42]], [[2.6, 1.05, -.9], [.2, 1.2, .6]], [[1.4, .5, 1.6]], [[-.6, 2.3, .2]]].map(mid => new CatmullRomCurve3([from, ...mid.map(m => new Vector3(...m)), sensorAt], false, 'centripetal')), each = 46;
  const lengths = paths.map(p => p.getLength()), beads = new InstancedMesh(new SphereGeometry(.025, 10, 8), new MeshBasicMaterial(), paths.length * each); beads.instanceMatrix.setUsage(DynamicDrawUsage); beads.frustumCulled = false; scene.add(beads);

  // the person
  const person = new Group(), limbs = {}; scene.add(person);
  { solid(new SphereGeometry(.125, 28, 22), skin, 0, 1.6, 0, person); solid(new SphereGeometry(.132, 28, 14, 0, 7, 0, 1.5), ink, 0, 1.615, -.012, person); const trunk = solid(new CapsuleGeometry(.165, .36, 8, 24), std('#f4f6f3', .85), 0, 1.16, 0, person); trunk.scale.z = .72;
    const joint = (name, x, y, r, a, b, m, m2) => { const top = new Group(), low = new Group(); top.position.set(x, y, 0); solid(new CapsuleGeometry(r, a - r, 6, 16), m, 0, -a / 2, 0, top); low.position.y = -a; solid(new CapsuleGeometry(r * .86, b - r, 6, 16), m2, 0, -b / 2, 0, low); top.add(low); person.add(top); limbs[name] = [top, low]; if (name[0] === 'l') solid(new RoundedBoxGeometry(.1, .07, .23, 2, .03), white, 0, -b - .015, .05, low); };
    joint('l1', -.09, .87, .075, .4, .4, ink, ink); joint('l2', .09, .87, .075, .4, .4, ink, ink); joint('a1', -.215, 1.36, .05, .28, .26, std('#f4f6f3', .85), skin); joint('a2', .215, 1.36, .05, .28, .26, std('#f4f6f3', .85), skin); }
  const mark = new Mesh(new RingGeometry(.3, .4, 56).rotateX(-Math.PI / 2), new MeshBasicMaterial({transparent: true, opacity: .95, depthWrite: false})); scene.add(mark);
  const track = new CatmullRomCurve3([[-2.2, 1.7], [-1.2, 1.95], [.6, 1.75], [1.75, 1.35], [1.35, .55], [1.2, -.7], [.7, -1.75], [-.6, -1.7], [-1.7, -1.2], [-1.35, .1], [-2.1, .9]].map(([x, z]) => new Vector3(x, .035, z)), true, 'centripetal');
  const seat = new Vector3(2.18, .035, -.75), here = new Vector3(), next = new Vector3(), m4 = new Matrix4(), tint = new Color(), base = new Color(), hot = new Color();
  let sit = 0, there = 0, facing = 0, reading = 0, first = true;
  /** what: 'empty' | 'still' | 'walking' | ''. walked: seconds of walking so far. clock: wall time. */
  function draw({built, what, walked, on, level, colors, clock, dt, calm, look = [0, 0], turned = 0}) {
    if (!fit()) return; const [w, h] = size(), snap = first || calm ? 1 : 1 - Math.exp(-dt * 7); first = false;
    for (const g of items) { const {from: f, order} = g.userData, k = 1 - ease(built, order * .055, .42 + order * .055); g.position.set(f[0] * k, f[1] * k, f[2] * k); g.visible = k < .995; g.scale.setScalar(Math.max(.001, 1 - k * .25)); }
    const settled = ease(built, .85, 1), inside = what === 'walking' || what === 'still' ? 1 : 0; there = lerp(there, inside * settled, snap); sit = lerp(sit, what === 'still' ? 1 : 0, snap);
    const u = (walked * .16 / track.getLength() + .12) % 1; track.getPointAt(u, next); const ahead = track.getTangentAt(u), aim = lerp(Math.atan2(ahead.x, ahead.z), -Math.PI / 2, sit); next.lerp(seat, sit);
    here.copy(next); facing += Math.atan2(Math.sin(aim - facing), Math.cos(aim - facing)) * snap; person.position.copy(here); person.rotation.y = facing; person.scale.setScalar(Math.max(.001, there)); person.visible = there > .02; person.position.y -= sit * .32;
    const stride = what === 'walking' ? 1 : 0, swing = Math.sin(walked * .16 * 5.2) * .62 * stride * (1 - sit);
    for (const [n, s] of [['l1', 1], ['l2', -1]]) { limbs[n][0].rotation.x = lerp(swing * s, -1.5, sit); limbs[n][1].rotation.x = lerp(Math.max(0, -swing * s) * 1.1 + .05, 1.5, sit); }
    for (const [n, s] of [['a1', -1], ['a2', 1]]) { limbs[n][0].rotation.x = lerp(swing * s * .8, -.7, sit); limbs[n][1].rotation.x = -.35 - sit * .5; }
    const verdict = what === 'walking' ? on ? colors.hit : colors.miss : on ? colors.false : null;
    mark.position.set(here.x, .055, here.z); mark.visible = what === 'walking' && there > .5; mark.scale.setScalar(calm ? 1 : 1 + Math.sin(clock * 5) * .06); if (verdict) { mark.material.color.set(verdict); halo.material.color.set(verdict); }
    lamp.emissive.set(on ? what === 'walking' ? colors.hit : colors.false : '#000'); lamp.emissiveIntensity = on ? 2.2 : 0; const beat = calm ? .35 : clock * .9 % 1; halo.visible = !!on && settled > .5; halo.scale.setScalar(.18 + beat * .45); halo.material.opacity = (1 - beat) * .9;
    reading = lerp(reading, Math.min(level, 3), calm ? 1 : 1 - Math.exp(-dt * 9)); base.set('#1496a8'); hot.set('#ff4a26'); let n = 0;
    paths.forEach((p, i) => { for (let k = 0; k < each; k++, n++) {
      const q = ((k / each + (calm ? 0 : clock * .55 / lengths[i])) % 1 + 1) % 1; p.getPointAt(q, next); const bell = Math.sin(q * Math.PI), shake = reading * .075 * bell; next.y += Math.sin(q * 38 + i * 2 + clock * 11) * shake; next.x += Math.cos(q * 31 + i + clock * 9) * shake * .6;
      const s = settled * (.45 + bell * .75); m4.makeScale(s, s, s).setPosition(next); beads.setMatrixAt(n, m4); beads.setColorAt(n, tint.copy(base).lerp(hot, clamp(reading * bell * .5, 0, .8)));
    } }); beads.instanceMatrix.needsUpdate = beads.instanceColor.needsUpdate = true;
    const a = .72 + turned + look[0] * .22 + (1 - settled) * .35, tall = w < 680, d = 17 / Math.min(1, camera.aspect / (tall ? 1.16 : 1.95)); if (tall) camera.setViewOffset(w, h, 0, -h * .15, w, h); else camera.setViewOffset(w, h, -w * .085, -h * .01, w, h); camera.position.set(Math.sin(a) * d * .87, d * .52 + look[1] * -1.2, Math.cos(a) * d * .87); camera.lookAt(0, .62, 0); renderer.render(scene, camera);
  }
  return {draw};
}

// ---- every reading, and the trigger ------------------------------------------
export function field(canvas) {
  const {renderer, scene, camera, fit, size} = stage(canvas, 24, 1.05), WIDE = 9, TALL = 2.1;
  scene.environmentIntensity = .28; scene.add(new HemisphereLight('#e8ffff', '#0c4350', .7)); sun(scene, -5, 9, 5, 2.6, 7, 2048);
  const base = solid(new RoundedBoxGeometry(1, .14, 1, 3, .05), std('#155a68', .8), 0, -.08, 0, scene); base.castShadow = false;
  const sheet = new Group(), pane = new Mesh(new PlaneGeometry(1, 1).rotateX(-Math.PI / 2), new MeshBasicMaterial({color: '#ff7a5c', transparent: true, opacity: .15, side: 2, depthWrite: false})), rim = new MeshBasicMaterial({color: '#ff9b82'}), rims = [0, 1, 2, 3].map(() => new Mesh(new BoxGeometry(1, 1, 1), rim)); sheet.add(pane, ...rims); scene.add(sheet);
  let blocks = null, rows = [], bins = 0, deep = 1, gap = 1, top = 1, height = null; const m4 = new Matrix4(), v = new Vector3(), inks = Object.fromEntries(Object.entries({hit: '#0fb56f', miss: '#ff5533', false: '#f0a511', quiet: '#4a8894', skip: '#1a6170'}).map(([k, c]) => [k, new Color(c)]));
  /** list: one {values, states} per recording, first in front. peak: the reading at full height. */
  function load(list, peak) {
    const n = list[0].values.length; rows = list; top = peak; gap = Math.min(.52, 6.4 / list.length); deep = gap * list.length;
    if (!blocks || blocks.count !== list.length * n) { if (blocks) { scene.remove(blocks); blocks.dispose(); } bins = n; blocks = new InstancedMesh(new BoxGeometry(1, 1, 1).translate(0, .5, 0), std('#fff', .55), list.length * n); blocks.castShadow = blocks.receiveShadow = true; blocks.frustumCulled = false; scene.add(blocks); }
    base.scale.set(WIDE + .5, 1, deep + .35); pane.scale.set(WIDE + .7, 1, deep + .55);
    rims.forEach((r, i) => { const s = i % 2 ? 1 : -1, x = (WIDE + .7) / 2, z = (deep + .55) / 2; i < 2 ? (r.scale.set(WIDE + .7, .04, .04), r.position.set(0, 0, s * z)) : (r.scale.set(.04, .04, deep + .55), r.position.set(s * x, 0, 0)); });
  }
  /** level: the trigger, or null. built 0-1 raises the field. Returns where the labels go, and whether the sheet is still moving. */
  function draw({built, level, dt, calm, look = [0, 0], turned = 0}) {
    if (!rows.length || !fit()) return null; const [w, h] = size(), narrow = w < 680;
        let n = 0; rows.forEach((r, i) => { const z = deep / 2 - gap * (i + .5); for (let j = 0; j < bins; j++, n++) { const k = ease(built, j / bins * .45 + i / rows.length * .15, .4 + j / bins * .45 + i / rows.length * .15), y = (r.states[j] === 'skip' ? .012 : Math.max(.05, Math.min(r.values[j] / top, 1.06) * TALL)) * Math.max(k, .004); blocks.setMatrixAt(n, m4.makeScale(WIDE / bins * .74, y, gap * .46).setPosition(((j + .5) / bins - .5) * WIDE, 0, z)); blocks.setColorAt(n, inks[r.states[j]]); } });
    blocks.instanceMatrix.needsUpdate = blocks.instanceColor.needsUpdate = true;
    const want = level == null ? null : Math.min(level / top, 1.12) * TALL; sheet.visible = want != null && built > .02; let moving = false;
    if (want != null) { height = height == null || calm ? want : lerp(height, want, 1 - Math.exp(-dt * 14)); moving = Math.abs(height - want) > .002; sheet.position.y = height + (1 - ease(built, .4, 1)) * 2.4; pane.material.opacity = .15 * ease(built, .35, .9); }
    const a = -.5 + turned + look[0] * .12 + (1 - built) * -.25, e = .5 + look[1] * .05, side = narrow ? 0 : Math.min(130, w * .18), room = [1.95 * (1 - side / w), 1.86];
    // stand just far enough back that the whole field fits, however it is turned
    let d = 20, box; camera.clearViewOffset();
    for (let pass = 0; pass < 3; pass++) {
      camera.position.set(Math.sin(a) * Math.cos(e) * d, Math.sin(e) * d, Math.cos(a) * Math.cos(e) * d); camera.lookAt(0, .6, 0); camera.updateMatrixWorld(); box = [9, -9, 9, -9];
      for (const x of [-1, 1]) for (const y of [-.12, TALL * 1.08]) for (const z of [-1, 1]) { v.set(x * (WIDE + .7) / 2, y, z * (deep + .55) / 2).project(camera); box = [Math.min(box[0], v.x), Math.max(box[1], v.x), Math.min(box[2], v.y), Math.max(box[3], v.y)]; }
      if (pass < 2) d *= Math.max((box[1] - box[0]) / room[0], (box[3] - box[2]) / room[1]);
    }
    camera.setViewOffset(w, h, (box[0] + box[1]) / 4 * w + side / 2, -(box[2] + box[3]) / 4 * h, w, h); renderer.render(scene, camera);
    const put = (x, y, z) => { v.set(x, y, z).project(camera); return [(v.x + 1) / 2 * w, (1 - v.y) / 2 * h]; }, x = WIDE / 2;
    return {moving, trigger: want == null ? null : put(-x - .35, sheet.position.y, (deep + .55) / 2), first: put(x + .55, 0, deep / 2 - gap / 2), last: put(x + .55, 0, -deep / 2 + gap / 2)};
  }
  return {load, draw};
}
