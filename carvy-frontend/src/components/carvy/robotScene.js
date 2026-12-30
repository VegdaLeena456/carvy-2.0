import * as THREE from 'three';
import {
  ORB_COLOR_KEYS,
  ORB_PALETTES,
  resolveOrbVisual,
} from '../../lib/orbPalettes';

const STATE_KEYS = [
  'idle',
  'listening',
  'thinking',
  'speaking',
  'sleeping',
  'error',
  'waiting_for_approval',
];

const TAU = Math.PI * 2;
const WHITE = new THREE.Color(0xffffff);
const EYE_BLUE = new THREE.Color(0x38bdf8);
const EYE_MINT = new THREE.Color(0x67e8f9);
const EYE_LAVENDER = new THREE.Color(0xa5b4fc);
const EYE_OFFSET_X = 0.3;
const EYE_OFFSET_Y = 0.08;
const BROW_OFFSET_Y = 0.26;
const BROW_ARC = Math.PI * 0.5;
const BROW_RADIUS = 0.13;

function colorFromRgb(rgb) {
  return new THREE.Color().setRGB(
    rgb[0] / 255,
    rgb[1] / 255,
    rgb[2] / 255,
    THREE.SRGBColorSpace
  );
}

const PALETTE_COLORS = Object.fromEntries(
  Object.entries(ORB_PALETTES).map(([key, palette]) => [
    key,
    {
      c1: colorFromRgb(palette.c1),
      c2: colorFromRgb(palette.c2),
      c3: colorFromRgb(palette.c3),
      c4: colorFromRgb(palette.c4),
    },
  ])
);

function makeGlowTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  const gradient = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  gradient.addColorStop(0, 'rgba(255,255,255,1)');
  gradient.addColorStop(0.25, 'rgba(255,255,255,0.85)');
  gradient.addColorStop(0.55, 'rgba(255,255,255,0.28)');
  gradient.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 128, 128);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

function roundedRectShape(width, height, radius) {
  const w = width / 2;
  const h = height / 2;
  const r = Math.min(radius, w, h);
  const shape = new THREE.Shape();
  shape.moveTo(-w + r, -h);
  shape.lineTo(w - r, -h);
  shape.quadraticCurveTo(w, -h, w, -h + r);
  shape.lineTo(w, h - r);
  shape.quadraticCurveTo(w, h, w - r, h);
  shape.lineTo(-w + r, h);
  shape.quadraticCurveTo(-w, h, -w, h - r);
  shape.lineTo(-w, -h + r);
  shape.quadraticCurveTo(-w, -h, -w + r, -h);
  return shape;
}

function roundedBoxGeometry(width, height, depth, radius, bevel = 0.05) {
  const b = Math.min(bevel, width / 4, height / 4, depth / 4);
  const shape = roundedRectShape(
    width - b * 2,
    height - b * 2,
    Math.max(0.02, radius - b)
  );
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: Math.max(0.01, depth - b * 2),
    steps: 1,
    curveSegments: 12,
    bevelEnabled: true,
    bevelThickness: b,
    bevelSize: b,
    bevelSegments: 4,
  });
  geometry.center();
  return geometry;
}

function blobGeometry(w, h, d, power = 2.5) {
  const g = new THREE.SphereGeometry(1, 64, 48);
  const p = g.attributes.position;
  const e = 2 / power;
  const f = (v) => Math.sign(v) * Math.pow(Math.abs(v), e);
  for (let i = 0; i < p.count; i += 1) {
    p.setXYZ(i, (f(p.getX(i)) * w) / 2, (f(p.getY(i)) * h) / 2, (f(p.getZ(i)) * d) / 2);
  }
  g.computeVertexNormals();
  return g;
}

function clamp(value, min = 0, max = 1) {
  return Math.min(max, Math.max(min, value || 0));
}

function mixColor(target, a, b, t) {
  return target.copy(a).lerp(b, t);
}

export function createRobotScene(canvas, { size = 175 } = {}) {
  const reduced =
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
  const motion = reduced ? 0.28 : 1;

  const renderer = new THREE.WebGLRenderer({
    canvas,
    alpha: true,
    antialias: true,
    powerPreference: 'high-performance',
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(size, size, false);
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 40);
  camera.position.set(0, 0.12, 9.7);
  camera.lookAt(0, -0.02, 0);

  const glowTexture = makeGlowTexture();
  const tempColor = new THREE.Color();
  const tempColorB = new THREE.Color();

  const hemi = new THREE.HemisphereLight(0xdff7ff, 0x17122d, 1.25);
  scene.add(hemi);

  const keyLight = new THREE.DirectionalLight(0xfff7ed, 2.35);
  keyLight.position.set(-3.4, 4.6, 5.6);
  scene.add(keyLight);

  const fillLight = new THREE.DirectionalLight(0xbbeeff, 0.9);
  fillLight.position.set(3.8, 1.2, 3.6);
  scene.add(fillLight);

  const glowLightA = new THREE.PointLight(0x22d3ee, 14, 11, 2);
  glowLightA.position.set(2.8, 1.5, 3.2);
  scene.add(glowLightA);

  const glowLightB = new THREE.PointLight(0x8b5cf6, 14, 11, 2);
  glowLightB.position.set(-2.9, 1.2, -2.3);
  scene.add(glowLightB);

  const glowLightC = new THREE.PointLight(0x38bdf8, 7, 9, 2);
  glowLightC.position.set(0, -2.3, 2.4);
  scene.add(glowLightC);

  const auraMaterial = new THREE.SpriteMaterial({
    map: glowTexture,
    color: 0x22d3ee,
    transparent: true,
    opacity: 0.3,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const aura = new THREE.Sprite(auraMaterial);
  aura.position.set(0, 0.02, -1.7);
  aura.scale.set(5.7, 5.7, 1);
  scene.add(aura);

  const pearlMaterial = new THREE.MeshPhysicalMaterial({
    color: 0xe9f2ff,
    roughness: 0.27,
    metalness: 0.08,
    clearcoat: 0.6,
    clearcoatRoughness: 0.22,
  });
  const jointMaterial = new THREE.MeshPhysicalMaterial({
    color: 0xbfd0e2,
    roughness: 0.3,
    metalness: 0.34,
    clearcoat: 0.45,
    clearcoatRoughness: 0.24,
  });
  const graphiteMaterial = new THREE.MeshPhysicalMaterial({
    color: 0x172033,
    roughness: 0.28,
    metalness: 0.72,
    clearcoat: 0.4,
    clearcoatRoughness: 0.22,
  });
  const screenFrameMaterial = new THREE.MeshPhysicalMaterial({
    color: 0x0b1322,
    roughness: 0.2,
    metalness: 0.58,
    clearcoat: 0.8,
    clearcoatRoughness: 0.12,
  });
  const screenMaterial = new THREE.MeshPhysicalMaterial({
    color: 0x020611,
    emissive: 0x0b1a33,
    emissiveIntensity: 0.5,
    roughness: 0.16,
    metalness: 0.35,
    clearcoat: 1,
    clearcoatRoughness: 0.08,
  });

  const eyeMaterial = new THREE.MeshBasicMaterial({
    color: 0x67e8f9,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  const eyeCoreMaterial = new THREE.MeshBasicMaterial({
    color: 0xf5fdff,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  const eyeSparkMaterial = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  const eyeArcMaterial = new THREE.MeshBasicMaterial({
    color: 0x67e8f9,
    transparent: true,
    opacity: 0,
    depthWrite: false,
    toneMapped: false,
  });
  const eyeHaloMaterial = new THREE.SpriteMaterial({
    map: glowTexture,
    color: 0x22d3ee,
    transparent: true,
    opacity: 0.7,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
    toneMapped: false,
  });
  const browMaterial = new THREE.MeshBasicMaterial({
    color: 0x67e8f9,
    transparent: true,
    opacity: 0.3,
    depthWrite: false,
    toneMapped: false,
  });
  const mouthBarMaterial = new THREE.MeshBasicMaterial({
    color: 0x7dd3fc,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  const mouthArcMaterial = new THREE.MeshBasicMaterial({
    color: 0x7dd3fc,
    transparent: true,
    opacity: 0,
    depthWrite: false,
    toneMapped: false,
  });
  const mouthOpenMaterial = new THREE.MeshBasicMaterial({
    color: 0xf472b6,
    transparent: true,
    opacity: 0,
    depthWrite: false,
    toneMapped: false,
  });
  const mouthHaloMaterial = new THREE.SpriteMaterial({
    map: glowTexture,
    color: 0xf472b6,
    transparent: true,
    opacity: 0.1,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
    toneMapped: false,
  });
  const faceGlowMaterial = new THREE.MeshBasicMaterial({
    map: glowTexture,
    color: 0x22d3ee,
    transparent: true,
    opacity: 0.15,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const glassShineMaterial = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0.12,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const cheekMaterial = new THREE.SpriteMaterial({
    map: glowTexture,
    color: 0xfb7185,
    transparent: true,
    opacity: 0.4,
    depthWrite: false,
    depthTest: false,
    toneMapped: false,
  });
  const lashes = [];

  const robotRoot = new THREE.Group();
  scene.add(robotRoot);

  const bodyGroup = new THREE.Group();
  bodyGroup.position.y = -0.9;
  robotRoot.add(bodyGroup);

  const torso = new THREE.Mesh(
    blobGeometry(1.46, 1.26, 1.04),
    pearlMaterial
  );
  bodyGroup.add(torso);

  const chestPlate = new THREE.Mesh(
    roundedBoxGeometry(0.76, 0.56, 0.14, 0.28, 0.05),
    graphiteMaterial
  );
  chestPlate.position.set(0, 0.02, 0.49);
  bodyGroup.add(chestPlate);

  const chestCoreMaterial = new THREE.MeshStandardMaterial({
    color: 0xdffbff,
    emissive: 0x22d3ee,
    emissiveIntensity: 1.5,
    roughness: 0.24,
    metalness: 0.12,
  });
  const chestCore = new THREE.Mesh(
    new THREE.SphereGeometry(0.102, 28, 20),
    chestCoreMaterial
  );
  chestCore.position.set(0, 0.05, 0.57);
  bodyGroup.add(chestCore);

  const chestRingMaterial = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.8,
    toneMapped: false,
  });
  const chestRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.16, 0.017, 8, 40),
    chestRingMaterial
  );
  chestRing.position.set(0, 0.05, 0.573);
  bodyGroup.add(chestRing);

  const chestGlowMaterial = new THREE.SpriteMaterial({
    map: glowTexture,
    color: 0x22d3ee,
    transparent: true,
    opacity: 0.5,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const chestGlow = new THREE.Sprite(chestGlowMaterial);
  chestGlow.position.set(0, 0.05, 0.61);
  chestGlow.scale.set(0.8, 0.8, 1);
  bodyGroup.add(chestGlow);

  const chestLineMaterial = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.55,
    toneMapped: false,
  });
  const chestLineGeometry = new THREE.CapsuleGeometry(0.011, 0.15, 4, 8);
  for (const lineY of [-0.13, -0.17]) {
    const line = new THREE.Mesh(chestLineGeometry, chestLineMaterial);
    line.rotation.z = Math.PI / 2;
    line.position.set(0, lineY, 0.561);
    bodyGroup.add(line);
  }

  const neck = new THREE.Mesh(
    new THREE.CylinderGeometry(0.21, 0.25, 0.25, 28),
    graphiteMaterial
  );
  neck.position.y = -0.16;
  robotRoot.add(neck);

  const neckRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.235, 0.022, 8, 32),
    jointMaterial
  );
  neckRing.rotation.x = Math.PI / 2;
  neckRing.position.y = -0.26;
  robotRoot.add(neckRing);

  const arms = [];
  for (const side of [-1, 1]) {
    const arm = new THREE.Group();
    arm.position.set(side * 0.84, -0.5, 0);
    robotRoot.add(arm);

    const shoulder = new THREE.Mesh(
      new THREE.SphereGeometry(0.2, 26, 18),
      jointMaterial
    );
    shoulder.scale.set(0.92, 1, 1);
    arm.add(shoulder);

    const upper = new THREE.Mesh(
      new THREE.CapsuleGeometry(0.125, 0.34, 8, 20),
      pearlMaterial
    );
    upper.position.y = -0.36;
    arm.add(upper);

    const cuff = new THREE.Mesh(
      new THREE.TorusGeometry(0.126, 0.019, 8, 24),
      graphiteMaterial
    );
    cuff.rotation.x = Math.PI / 2;
    cuff.position.y = -0.55;
    arm.add(cuff);

    const hand = new THREE.Mesh(
      new THREE.SphereGeometry(0.155, 24, 18),
      pearlMaterial
    );
    hand.position.y = -0.68;
    hand.scale.set(0.95, 1, 1);
    arm.add(hand);

    arms.push({ group: arm, side });
  }

  const headPivot = new THREE.Group();
  headPivot.position.y = -0.08;
  robotRoot.add(headPivot);

  const headGroup = new THREE.Group();
  headGroup.position.y = 0.73;
  headPivot.add(headGroup);

  const headMesh = new THREE.Mesh(
    blobGeometry(2.06, 1.72, 1.4, 2.5),
    pearlMaterial
  );
  headGroup.add(headMesh);

  const earGlowMaterial = new THREE.MeshBasicMaterial({
    color: 0x22d3ee,
    transparent: true,
    opacity: 0.75,
    depthWrite: false,
    toneMapped: false,
  });
  const earCoreMaterial = new THREE.MeshBasicMaterial({
    color: 0x8b5cf6,
    transparent: true,
    opacity: 0.55,
    toneMapped: false,
  });
  for (const side of [-1, 1]) {
    const ear = new THREE.Mesh(
      new THREE.CylinderGeometry(0.32, 0.34, 0.2, 32),
      pearlMaterial
    );
    ear.rotation.z = Math.PI / 2;
    ear.position.set(side * 1.01, 0, 0);
    headGroup.add(ear);

    const earRing = new THREE.Mesh(
      new THREE.TorusGeometry(0.2, 0.03, 10, 36),
      earGlowMaterial
    );
    earRing.rotation.y = (side * Math.PI) / 2;
    earRing.position.set(side * 1.115, 0, 0);
    headGroup.add(earRing);

    const earCore = new THREE.Mesh(
      new THREE.CircleGeometry(0.135, 32),
      earCoreMaterial
    );
    earCore.rotation.y = (side * Math.PI) / 2;
    earCore.position.set(side * 1.117, 0, 0);
    headGroup.add(earCore);
  }

  const stem = new THREE.Mesh(
    new THREE.CylinderGeometry(0.03, 0.042, 0.42, 16),
    jointMaterial
  );
  stem.position.y = 0.93;
  headGroup.add(stem);

  const antennaCoreMaterial = new THREE.MeshStandardMaterial({
    color: 0xeaffff,
    emissive: 0x22d3ee,
    emissiveIntensity: 1.8,
    roughness: 0.2,
    metalness: 0.1,
  });
  const antennaBall = new THREE.Mesh(
    new THREE.SphereGeometry(0.11, 28, 20),
    antennaCoreMaterial
  );
  antennaBall.position.y = 1.18;
  headGroup.add(antennaBall);

  const antennaRingMaterial = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.55,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const antennaRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.175, 0.012, 6, 36),
    antennaRingMaterial
  );
  antennaRing.position.y = 1.18;
  antennaRing.rotation.x = 1.08;
  headGroup.add(antennaRing);

  const antennaGlowMaterial = new THREE.SpriteMaterial({
    map: glowTexture,
    color: 0x22d3ee,
    transparent: true,
    opacity: 0.55,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const antennaGlow = new THREE.Sprite(antennaGlowMaterial);
  antennaGlow.position.set(0, 1.18, 0.02);
  antennaGlow.scale.set(0.62, 0.62, 1);
  headGroup.add(antennaGlow);

  const screenGroup = new THREE.Group();
  screenGroup.position.set(0, -0.005, 0.7);
  headGroup.add(screenGroup);

  const bezel = new THREE.Mesh(
    blobGeometry(1.66, 1.24, 0.46, 2.6),
    screenFrameMaterial
  );
  bezel.position.z = -0.19;
  screenGroup.add(bezel);

  const screen = new THREE.Mesh(
    new THREE.CircleGeometry(0.5, 48),
    screenMaterial
  );
  screen.position.z = 0.047;
  screen.scale.set(1.32, 0.94, 1);
  screenGroup.add(screen);

  const faceGlow = new THREE.Mesh(
    new THREE.PlaneGeometry(1.44, 0.92),
    faceGlowMaterial
  );
  faceGlow.position.z = 0.077;
  faceGlow.renderOrder = 1;
  screenGroup.add(faceGlow);

  const glassShine = new THREE.Mesh(
    new THREE.PlaneGeometry(0.42, 0.035),
    glassShineMaterial
  );
  glassShine.position.set(-0.42, 0.34, 0.078);
  glassShine.rotation.z = -0.28;
  glassShine.renderOrder = 1;
  screenGroup.add(glassShine);

  for (const side of [-1, 1]) {
    const cheek = new THREE.Sprite(cheekMaterial);
    cheek.position.set(side * 0.47, -0.19, 0.09);
    cheek.scale.set(0.34, 0.2, 1);
    cheek.renderOrder = 2;
    screenGroup.add(cheek);
  }

  const eyeGeometry = new THREE.SphereGeometry(0.16, 32, 24);
  const eyeCoreGeometry = new THREE.SphereGeometry(0.118, 32, 24);
  const eyeShineGeometry = new THREE.SphereGeometry(0.058, 18, 12);
  const eyeSparkGeometry = new THREE.SphereGeometry(0.026, 14, 10);
  const eyeArcGeometry = new THREE.TorusGeometry(0.16, 0.036, 12, 48, Math.PI);
  const lashGeometry = new THREE.CylinderGeometry(0.007, 0.013, 0.085, 6);

  const eyes = [];
  for (const side of [-1, 1]) {
    const group = new THREE.Group();
    group.position.set(side * EYE_OFFSET_X, EYE_OFFSET_Y, 0.086);
    screenGroup.add(group);
    group.scale.set(1.32, 1.32, 1);

    const open = new THREE.Group();
    group.add(open);

    const orb = new THREE.Mesh(eyeGeometry, eyeMaterial);
    orb.scale.set(1.04, 1.16, 0.26);
    orb.renderOrder = 2;
    open.add(orb);

    const core = new THREE.Mesh(eyeCoreGeometry, eyeCoreMaterial);
    core.scale.set(1, 1.14, 0.16);
    core.position.z = 0.022;
    core.renderOrder = 2;
    open.add(core);

    const shine = new THREE.Mesh(eyeShineGeometry, eyeSparkMaterial);
    shine.position.set(-0.062, 0.098, 0.058);
    shine.scale.set(0.86, 1.18, 0.34);
    shine.renderOrder = 3;
    open.add(shine);

    const spark = new THREE.Mesh(eyeSparkGeometry, eyeSparkMaterial);
    spark.position.set(0.073, -0.083, 0.055);
    spark.scale.set(1, 1, 0.34);
    spark.renderOrder = 3;
    open.add(spark);

    const halo = new THREE.Sprite(eyeHaloMaterial);
    halo.position.set(0, 0, -0.01);
    halo.scale.set(0.64, 0.76, 1);
    halo.renderOrder = 3;
    group.add(halo);

    const arc = new THREE.Mesh(eyeArcGeometry, eyeArcMaterial);
    arc.position.z = 0.004;
    arc.visible = false;
    arc.renderOrder = 2;
    group.add(arc);

    const eyeLashes = [];
    for (const [deg, len] of [[12, 0.085], [32, 0.095], [52, 0.082], [72, 0.062]]) {
      const t = (deg * Math.PI) / 180;
      const x = side * Math.cos(t) * 0.158;
      const y = -Math.sin(t) * 0.122;
      const dx = side * Math.cos(t);
      const dy = -Math.sin(t);
      const curve = new THREE.QuadraticBezierCurve3(
        new THREE.Vector3(x, y, 0.012),
        new THREE.Vector3(x + dx * len * 0.8, y + dy * len * 0.8, 0.02),
        new THREE.Vector3(x + dx * len + side * 0.012, y + dy * len + 0.03, 0.022)
      );
      const lash = new THREE.Mesh(new THREE.TubeGeometry(curve, 12, 0.0085, 6), eyeArcMaterial);
      const tip = new THREE.Mesh(new THREE.SphereGeometry(0.0085, 8, 6), eyeArcMaterial);
      tip.position.copy(curve.v2);
      lash.add(tip);
      lash.visible = false;
      lash.renderOrder = 2;
      group.add(lash);
      eyeLashes.push(lash);
    }

    eyes.push({ group, open, halo, arc, lashes: eyeLashes, side });
  }

  const browGeometry = new THREE.TorusGeometry(
    BROW_RADIUS,
    0.018,
    8,
    32,
    BROW_ARC
  );
  const browBaseRotation = Math.PI / 2 - BROW_ARC / 2;
  const brows = [];
  for (const side of [-1, 1]) {
    const group = new THREE.Group();
    group.position.set(side * EYE_OFFSET_X, BROW_OFFSET_Y, 0.088);
    screenGroup.add(group);

    const arch = new THREE.Mesh(browGeometry, browMaterial);
    arch.rotation.z = browBaseRotation;
    arch.renderOrder = 2;
    group.add(arch);
    brows.push(group);
  }

  const mouthGroup = new THREE.Group();
  mouthGroup.position.set(0, -0.29, 0.092);
  mouthGroup.scale.set(1.15, 1.15, 1);
  screenGroup.add(mouthGroup);

  const mouthHalo = new THREE.Sprite(mouthHaloMaterial);
  mouthHalo.position.set(0, 0, -0.015);
  mouthHalo.scale.set(0.48, 0.36, 1);
  mouthHalo.renderOrder = 3;
  mouthGroup.add(mouthHalo);

  const mouthBar = new THREE.Mesh(
    new THREE.CapsuleGeometry(0.032, 0.17, 6, 14),
    mouthBarMaterial
  );
  mouthBar.rotation.z = Math.PI / 2;
  mouthBar.renderOrder = 2;
  mouthGroup.add(mouthBar);

  const mouthArc = new THREE.Mesh(
    new THREE.TorusGeometry(0.12, 0.032, 10, 36, Math.PI),
    mouthArcMaterial
  );
  mouthArc.visible = false;
  mouthArc.renderOrder = 2;
  mouthGroup.add(mouthArc);

  const mouthOpen = new THREE.Mesh(
    new THREE.SphereGeometry(1, 24, 16),
    mouthOpenMaterial
  );
  mouthOpen.scale.set(0.085, 0.018, 0.055);
  mouthOpen.visible = false;
  mouthOpen.renderOrder = 2;
  mouthGroup.add(mouthOpen);

  const hoverMaterial = new THREE.MeshBasicMaterial({
    color: 0x22d3ee,
    transparent: true,
    opacity: 0.42,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const hoverRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.46, 0.02, 8, 64),
    hoverMaterial
  );
  hoverRing.rotation.x = Math.PI / 2;
  hoverRing.position.y = -1.82;
  scene.add(hoverRing);

  const hoverInner = new THREE.Mesh(
    new THREE.TorusGeometry(0.28, 0.01, 6, 48),
    hoverMaterial
  );
  hoverInner.rotation.x = Math.PI / 2;
  hoverInner.position.y = -1.84;
  scene.add(hoverInner);

  const hoverGlowMaterial = new THREE.SpriteMaterial({
    map: glowTexture,
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.28,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const hoverGlow = new THREE.Sprite(hoverGlowMaterial);
  hoverGlow.position.set(0, -1.82, -0.1);
  hoverGlow.scale.set(2.15, 0.52, 1);
  scene.add(hoverGlow);

  const orbitRoot = new THREE.Group();
  orbitRoot.position.y = 0.05;
  scene.add(orbitRoot);

  const orbitDefinitions = [
    {
      radius: 2.12,
      rotation: [1.14, 0.18, 0.14],
      count: 18,
      band: 1,
      direction: 1,
      rate: 0.62,
      ringKey: 'c1',
      pointKey: 'c4',
      cometKey: 'c4',
    },
    {
      radius: 2.3,
      rotation: [1.32, -0.48, 1.0],
      count: 18,
      band: 2,
      direction: -1,
      rate: 0.46,
      ringKey: 'c3',
      pointKey: 'c2',
      cometKey: 'c3',
    },
    {
      radius: 1.91,
      rotation: [0.94, 1.16, -0.62],
      count: 18,
      band: 0,
      direction: 1,
      rate: 0.78,
      ringKey: 'c4',
      pointKey: 'c1',
      cometKey: 'c1',
    },
  ];

  const orbits = orbitDefinitions.map((definition) => {
    const group = new THREE.Group();
    group.rotation.set(...definition.rotation);
    orbitRoot.add(group);

    const ringMaterial = new THREE.MeshBasicMaterial({
      color: 0x22d3ee,
      transparent: true,
      opacity: 0.3,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      toneMapped: false,
    });
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(definition.radius, 0.006, 6, 160),
      ringMaterial
    );
    ring.renderOrder = 1;
    group.add(ring);

    const positions = new Float32Array(definition.count * 3);
    const geometry = new THREE.BufferGeometry();
    const attribute = new THREE.BufferAttribute(positions, 3);
    geometry.setAttribute('position', attribute);
    const pointMaterial = new THREE.PointsMaterial({
      map: glowTexture,
      color: 0x38bdf8,
      size: 0.12,
      transparent: true,
      opacity: 0.8,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      toneMapped: false,
      sizeAttenuation: true,
    });
    const points = new THREE.Points(geometry, pointMaterial);
    points.frustumCulled = false;
    group.add(points);

    const cometMaterial = new THREE.MeshBasicMaterial({
      color: 0xf472b6,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      toneMapped: false,
    });
    const comet = new THREE.Mesh(
      new THREE.TorusGeometry(definition.radius, 0.018, 6, 40, 0.62),
      cometMaterial
    );
    comet.visible = false;
    comet.renderOrder = 1;
    group.add(comet);

    const seeds = Array.from({ length: definition.count }, (_, index) => ({
      angle: (index / definition.count) * TAU + ((index * 1.37) % TAU),
      rate: 0.55 + (index % 5) * 0.09,
      wobble: (((index * 7) % 11) - 5) / 5,
      phase: index * 1.61,
    }));

    return {
      definition,
      group,
      ring,
      ringMaterial,
      points,
      pointMaterial,
      positions,
      attribute,
      seeds,
      comet,
      cometMaterial,
    };
  });

  const spectrumCount = 72;
  const spectrumPositions = new Float32Array(spectrumCount * 2 * 3);
  const spectrumColors = new Float32Array(spectrumCount * 2 * 3);
  const spectrumGeometry = new THREE.BufferGeometry();
  spectrumGeometry.setAttribute(
    'position',
    new THREE.BufferAttribute(spectrumPositions, 3)
  );
  spectrumGeometry.setAttribute(
    'color',
    new THREE.BufferAttribute(spectrumColors, 3)
  );
  const spectrumMaterial = new THREE.LineBasicMaterial({
    vertexColors: true,
    transparent: true,
    opacity: 0.3,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const spectrum = new THREE.LineSegments(spectrumGeometry, spectrumMaterial);
  spectrum.position.y = 0.03;
  spectrum.frustumCulled = false;
  scene.add(spectrum);

  const target = { activity: 'idle', emotion: 'neutral', intensity: 0.5 };
  const targetPalette = { ...PALETTE_COLORS.idle };
  let targetState = 'idle';
  let targetSpeed = ORB_PALETTES.idle.speed;
  let targetTurbulence = ORB_PALETTES.idle.turbulence;
  let targetSpin = ORB_PALETTES.idle.spin;

  const currentColors = {
    c1: PALETTE_COLORS.idle.c1.clone(),
    c2: PALETTE_COLORS.idle.c2.clone(),
    c3: PALETTE_COLORS.idle.c3.clone(),
    c4: PALETTE_COLORS.idle.c4.clone(),
  };
  const look = {
    speed: ORB_PALETTES.idle.speed,
    turbulence: ORB_PALETTES.idle.turbulence,
    spin: ORB_PALETTES.idle.spin,
  };

  const stateWeights = Object.fromEntries(STATE_KEYS.map((key) => [key, 0]));
  const targetWeights = Object.fromEntries(STATE_KEYS.map((key) => [key, 0]));
  stateWeights.idle = 1;
  targetWeights.idle = 1;

  const expression = {
    arc: 0,
    arcLower: 0,
    eyeSX: 1,
    eyeSY: 1,
    eyeAsym: 0,
    gazeX: 0,
    gazeY: 0,
    browLiftL: 0.006,
    browLiftR: 0.008,
    browTiltL: 0,
    browTiltR: 0,
    browOpacity: 0.46,
    mouthBar: 0,
    mouthSmile: 0.72,
    mouthFrown: 0,
    mouthOpen: 0,
    openW: 0.085,
    openH: 0.018,
    mouthGlow: 0.14,
    armPose: 0,
    headTilt: 0.022,
  };
  const expressionTarget = { ...expression };

  const pointer = { x: 0, y: 0 };
  const pointerTarget = { x: 0, y: 0 };
  const bands = [0, 0, 0, 0];
  let level = 0;
  let phase = 0;
  let spin = 0;
  let elapsed = 0;
  let specOpacity = 0.2;
  let blinkTimer = 2.2;
  let blinkAge = -1;
  let pokeAge = -1;
  let pokeW = 0;
  let fidgetTimer = 5;

  const rippleMaterial = new THREE.MeshBasicMaterial({
    color: 0x8ccfee, transparent: true, opacity: 0, depthWrite: false, toneMapped: false,
  });
  const ripple = new THREE.Mesh(new THREE.TorusGeometry(1.6, 0.025, 8, 96), rippleMaterial);
  ripple.position.z = -0.9;
  scene.add(ripple);

  function poke() {
    pokeAge = 0;
  }

  function clearStateWeights() {
    for (const key of STATE_KEYS) targetWeights[key] = 0;
  }

  function setTarget(next = {}, immediate = false) {
    Object.assign(target, next);
    const visual = resolveOrbVisual(target.activity, target.emotion);
    const palette = ORB_PALETTES[visual.palette] || ORB_PALETTES.idle;
    targetState = STATE_KEYS.includes(visual.state) ? visual.state : 'idle';
    targetPalette.c1 = (PALETTE_COLORS[visual.palette] || PALETTE_COLORS.idle).c1;
    targetPalette.c2 = (PALETTE_COLORS[visual.palette] || PALETTE_COLORS.idle).c2;
    targetPalette.c3 = (PALETTE_COLORS[visual.palette] || PALETTE_COLORS.idle).c3;
    targetPalette.c4 = (PALETTE_COLORS[visual.palette] || PALETTE_COLORS.idle).c4;
    if (targetState === 'error' || target.emotion === 'angry') {
      for (const key of ORB_COLOR_KEYS) targetPalette[key] = new THREE.Color(0xf6b98a);
    }
    targetSpeed = palette.speed;
    targetTurbulence = palette.turbulence;
    targetSpin = palette.spin;
    if (targetState === 'waiting_for_approval') {
      targetSpeed = 1.25;
      targetSpin = 0.85;
    }

    clearStateWeights();
    targetWeights[targetState] = 1;

    if (immediate) {
      for (const key of ORB_COLOR_KEYS) {
        currentColors[key].copy(targetPalette[key]);
      }
      look.speed = targetSpeed;
      look.turbulence = targetTurbulence;
      look.spin = targetSpin;
      for (const key of STATE_KEYS) stateWeights[key] = targetWeights[key];
    }
  }

  function setPointer(x, y) {
    pointerTarget.x = clamp(x, -1, 1);
    pointerTarget.y = clamp(y, -1, 1);
  }

  function computeExpressionTarget() {
    const state = targetState;
    const emotion = target.emotion;
    const next = expressionTarget;

    next.arc = 0;
    next.arcLower = 0;
    next.eyeSX = 1;
    next.eyeSY = 1;
    next.eyeAsym = 0;
    next.gazeX = 0;
    next.gazeY = 0;
    next.browLiftL = 0.006;
    next.browLiftR = 0.008;
    next.browTiltL = 0;
    next.browTiltR = 0;
    next.browOpacity = 0.46;
    next.mouthBar = 0;
    next.mouthSmile = 0.72;
    next.mouthFrown = 0;
    next.mouthOpen = 0;
    next.openW = 0.085;
    next.openH = 0.018;
    next.mouthGlow = 0.14;
    next.armPose = 0;
    next.headTilt = 0.022 + Math.sin(elapsed * 0.55) * 0.035;

    if (state === 'sleeping') {
      next.arc = 1;
      next.arcLower = 1;
      next.eyeSY = 0.94;
      next.browLiftL = -0.004;
      next.browLiftR = -0.002;
      next.browOpacity = 0.24;
      next.mouthSmile = 0.6;
      next.mouthGlow = 0.08;
      next.headTilt = 0.12;
    } else if (state === 'error') {
      next.eyeSX = 0.98;
      next.eyeSY = 0.9;
      next.browLiftL = 0.016;
      next.browLiftR = 0.02;
      next.browTiltL = 0.16;
      next.browTiltR = -0.16;
      next.browOpacity = 0.52;
      next.mouthSmile = 0;
      next.mouthFrown = 0.8;
      next.mouthGlow = 0.16;
      next.headTilt = -0.04;
    } else if (state === 'waiting_for_approval') {
      next.eyeSX = 1.04;
      next.eyeSY = 1.1;
      next.browLiftL = 0.012;
      next.browLiftR = 0.03;
      next.browTiltL = 0.03;
      next.browTiltR = 0.02;
      next.browOpacity = 0.54;
      next.gazeX = Math.sin(elapsed * 2.1) * 0.03;
      next.mouthSmile = 0.58;
      next.mouthGlow = 0.16;
      next.armPose = 0.62;
      next.headTilt = -0.06 + Math.sin(elapsed * 1.4) * 0.035;
    } else if (state === 'listening') {
      next.eyeSX = 1.05;
      next.eyeSY = 1.08;
      next.browLiftL = 0.026;
      next.browLiftR = 0.03;
      next.browOpacity = 0.52;
      next.mouthSmile = 0.66;
      next.mouthGlow = 0.15;
      next.headTilt = 0.045;
    } else if (state === 'speaking') {
      next.eyeSY = 1.05;
      next.browLiftL = 0.018;
      next.browLiftR = 0.022;
      next.browOpacity = 0.44;
      next.mouthSmile = 0;
      next.mouthOpen = 1;
      next.openW = 0.082 + bands[1] * 0.035;
      next.openH = 0.015 + level * 0.165;
      next.mouthGlow = 0.18 + level * 0.35;
    } else if (state === 'thinking') {
      next.eyeSY = 0.99;
      next.eyeAsym = 0.32;
      next.browLiftL = 0.006;
      next.browLiftR = 0.036;
      next.browTiltL = -0.02;
      next.browTiltR = 0.08;
      next.browOpacity = 0.5;
      next.gazeX = Math.sin(elapsed * 1.55) * 0.055;
      next.gazeY = 0.05;
      next.mouthSmile = 0.38;
      next.mouthGlow = 0.12;
      next.armPose = 1;
      next.headTilt = -0.045 + Math.sin(elapsed * 0.8) * 0.02;
    }

    if (state !== 'sleeping' && state !== 'error' && state !== 'speaking') {
      if (emotion === 'happy') {
        next.arc = 1;
        next.arcLower = 0;
        next.browLiftL = 0.02;
        next.browLiftR = 0.02;
        next.browOpacity = 0.44;
        next.mouthBar = 0;
        next.mouthOpen = 0;
        next.mouthSmile = 1;
        next.mouthFrown = 0;
        next.mouthGlow = 0.2;
        next.headTilt = Math.sin(elapsed * 1.6) * 0.06;
      } else if (emotion === 'excited') {
        next.eyeSX = Math.max(next.eyeSX, 1.04);
        next.eyeSY = Math.max(next.eyeSY, 1.12);
        next.eyeAsym = 0;
        next.browLiftL = 0.034;
        next.browLiftR = 0.034;
        next.browOpacity = Math.max(next.browOpacity, 0.56);
        next.mouthBar = 0;
        next.mouthSmile = 0;
        next.mouthFrown = 0;
        next.mouthOpen = 0.94;
        next.openW = 0.068;
        next.openH = 0.058;
        next.mouthGlow = Math.max(next.mouthGlow, 0.24);
        next.headTilt = Math.sin(elapsed * 3.1) * 0.05;
      } else if (emotion === 'sad') {
        next.eyeSX = Math.min(next.eyeSX, 0.98);
        next.eyeSY = Math.min(next.eyeSY, 0.92);
        next.browLiftL = 0.016;
        next.browLiftR = 0.016;
        next.browTiltL = 0.22;
        next.browTiltR = -0.22;
        next.browOpacity = Math.max(next.browOpacity, 0.52);
        next.mouthBar = 0;
        next.mouthSmile = 0;
        next.mouthOpen = 0;
        next.mouthFrown = 0.9;
        next.mouthGlow = 0.1;
        next.headTilt = 0.08;
      } else if (emotion === 'surprised') {
        next.eyeSX = Math.max(next.eyeSX, 1.05);
        next.eyeSY = Math.max(next.eyeSY, 1.16);
        next.eyeAsym = 0;
        next.browLiftL = 0.042;
        next.browLiftR = 0.042;
        next.browOpacity = Math.max(next.browOpacity, 0.6);
        next.mouthBar = 0;
        next.mouthSmile = 0;
        next.mouthFrown = 0;
        next.mouthOpen = 0.9;
        next.openW = 0.06;
        next.openH = 0.072;
        next.mouthGlow = Math.max(next.mouthGlow, 0.2);
        next.headTilt = -0.02;
      } else if (emotion === 'angry') {
        next.eyeSX = 0.99;
        next.eyeSY = Math.min(next.eyeSY, 0.93);
        next.browLiftL = 0.014;
        next.browLiftR = 0.014;
        next.browTiltL = 0.14;
        next.browTiltR = -0.14;
        next.browOpacity = Math.max(next.browOpacity, 0.52);
        next.mouthBar = 0;
        next.mouthSmile = 0;
        next.mouthOpen = 0;
        next.mouthFrown = 0.45;
        next.headTilt = 0.055;
      } else if (emotion === 'confused') {
        next.eyeAsym = Math.max(next.eyeAsym, 0.65);
        next.browLiftL = 0.006;
        next.browLiftR = 0.04;
        next.browTiltL = -0.04;
        next.browTiltR = 0.08;
        next.browOpacity = Math.max(next.browOpacity, 0.56);
        next.gazeX += 0.045;
        next.gazeY = Math.max(next.gazeY, 0.01);
        next.mouthBar = 0;
        next.mouthSmile = 0.34;
        next.mouthOpen = 0;
        next.mouthFrown = 0;
        next.mouthGlow = 0.12;
        next.headTilt = -0.1 + Math.sin(elapsed * 1.1) * 0.025;
      } else if (emotion === 'neutral') {
        next.gazeX += Math.sin(elapsed * 0.7) * 0.012;
        next.gazeY += Math.sin(elapsed * 0.9) * 0.008;
      }
    }
    if (pokeW > 0.15) {
      Object.assign(next, {
        arc: 1, arcLower: 0, mouthSmile: 1, mouthFrown: 0,
        mouthOpen: 0, browOpacity: 0, headTilt: 0.12,
      });
    }
  }

  function updateSpectrum() {
    const wIdle = stateWeights.idle;
    const wListening = stateWeights.listening;
    const wThinking = stateWeights.thinking;
    const wSpeaking = stateWeights.speaking;
    const wSleeping = stateWeights.sleeping;
    const wError = stateWeights.error;
    const wWaiting = stateWeights.waiting_for_approval;

    const targetOpacity = clamp(
      wIdle * 0.14 +
        wListening * 0.82 +
        wThinking * 0.36 +
        wSpeaking * 0.92 +
        wWaiting * 0.6 +
        wError * 0.6 +
        wSleeping * 0.04
    );
    specOpacity += (targetOpacity - specOpacity) * 0.12;
    spectrumMaterial.opacity = specOpacity;
    spectrum.visible = specOpacity > 0.015;
    if (!spectrum.visible) return;

    const baseRadius = 1.95;
    for (let i = 0; i < spectrumCount; i += 1) {
      const mirror = i < spectrumCount / 2 ? i : spectrumCount - 1 - i;
      const position = (mirror / (spectrumCount / 2 - 1)) * 3;
      const low = Math.floor(position);
      const high = Math.min(3, low + 1);
      const fraction = position - low;
      const bandEnergy = bands[low] + (bands[high] - bands[low]) * fraction;
      const ripple =
        0.65 +
        0.35 *
          Math.sin(i * 1.9 + phase * 4.6) *
          Math.sin(i * 0.7 - phase * 2.8);

      let energy = 0;
      if (wIdle > 0.01) {
        energy +=
          wIdle * (0.15 + 0.08 * Math.sin(i * 0.8 + phase * 2) ** 2);
      }
      if (wListening > 0.01) {
        energy +=
          wListening *
          (0.4 +
            0.28 *
              Math.sin(i * 1.85 + elapsed * 2.4) *
              Math.sin(i * 0.71 - elapsed * 1.7) +
            bandEnergy * 0.3);
      }
      if (wThinking > 0.01) {
        energy +=
          wThinking *
          (0.34 + 0.25 * Math.sin(i * 1.2 + phase * 4.2) * Math.sin(i * 0.5));
      }
      if (wSpeaking > 0.01) energy += wSpeaking * bandEnergy * 1.12;
      if (wWaiting > 0.01) {
        energy +=
          wWaiting *
          (0.42 +
            0.26 * Math.sin(i * 1.6 + elapsed * 2.3) * Math.sin(i * 0.63));
      }
      if (wError > 0.01) {
        energy +=
          wError *
          (0.42 +
            0.25 * Math.sin(i * 2.4 + elapsed * 14) * Math.sin(i * 0.93));
      }
      if (wSleeping > 0.01) {
        energy += wSleeping * (0.06 + 0.03 * Math.sin(i * 0.65 + elapsed));
      }

      const length = 0.008 + Math.max(0, energy) * ripple * 0.34;
      const angle = (i / spectrumCount) * TAU + Math.PI / 2;
      const cos = Math.cos(angle);
      const sin = Math.sin(angle);
      const offset = i * 6;
      spectrumPositions[offset] = cos * baseRadius;
      spectrumPositions[offset + 1] = sin * baseRadius;
      spectrumPositions[offset + 2] = 0;
      spectrumPositions[offset + 3] = cos * (baseRadius + length);
      spectrumPositions[offset + 4] = sin * (baseRadius + length);
      spectrumPositions[offset + 5] = 0;

      mixColor(tempColor, currentColors.c1, currentColors.c4, mirror / 35);
      for (let vertex = 0; vertex < 2; vertex += 1) {
        const colorOffset = offset + vertex * 3;
        spectrumColors[colorOffset] = tempColor.r;
        spectrumColors[colorOffset + 1] = tempColor.g;
        spectrumColors[colorOffset + 2] = tempColor.b;
      }
    }

    spectrumGeometry.attributes.position.needsUpdate = true;
    spectrumGeometry.attributes.color.needsUpdate = true;
  }

  let animationFrame = 0;
  let lastTime = performance.now();
  let inView = true;
  let disposed = false;

  const intersectionObserver =
    typeof IntersectionObserver !== 'undefined'
      ? new IntersectionObserver(
          (entries) => {
            inView = entries[0]?.isIntersecting ?? true;
          },
          { threshold: 0.01 }
        )
      : null;
  intersectionObserver?.observe(canvas);

  function resize(nextSize) {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(nextSize, nextSize, false);
    camera.aspect = 1;
    camera.updateProjectionMatrix();
  }

  function render(now) {
    if (disposed) return;
    animationFrame = requestAnimationFrame(render);

    const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
    lastTime = now;
    if (document.hidden || !inView) return;

    const paletteRate = 1 - Math.exp(-3.2 * dt);
    for (const key of ORB_COLOR_KEYS) {
      currentColors[key].lerp(targetPalette[key], paletteRate);
    }
    look.speed += (targetSpeed - look.speed) * paletteRate;
    look.turbulence += (targetTurbulence - look.turbulence) * paletteRate;
    look.spin += (targetSpin - look.spin) * paletteRate;

    const weightRate = 1 - Math.exp(-4.6 * dt);
    for (const key of STATE_KEYS) {
      stateWeights[key] += (targetWeights[key] - stateWeights[key]) * weightRate;
    }

    const pointerRate = 1 - Math.exp(-9 * dt);
    pointer.x += (pointerTarget.x - pointer.x) * pointerRate;
    pointer.y += (pointerTarget.y - pointer.y) * pointerRate;

    elapsed += dt;
    phase += dt * look.speed * motion;
    spin += dt * look.spin * motion;

    const rawLevel = clamp(audioLevelRefValue());
    level += (rawLevel - level) * (1 - Math.exp(-16 * dt));
    const rawBands = readBands();
    for (let i = 0; i < 4; i += 1) {
      bands[i] += (rawBands[i] - bands[i]) * (1 - Math.exp(-18 * dt));
    }

    blinkTimer -= dt;
    if (blinkAge >= 0) {
      blinkAge += dt;
      if (blinkAge > 0.24) {
        blinkAge = -1;
        blinkTimer = 2.4 + Math.random() * 3.4;
      }
    } else if (
      blinkTimer <= 0 &&
      expression.arc < 0.2 &&
      stateWeights.sleeping < 0.2
    ) {
      blinkAge = 0;
    }
    const blink =
      blinkAge >= 0
        ? 1 - Math.sin(Math.min(1, blinkAge / 0.24) * Math.PI) * 0.9
        : 1;

    if (pokeAge >= 0) {
      pokeAge += dt;
      if (pokeAge > 1.4) pokeAge = -1;
    }
    pokeW = pokeAge < 0 ? 0 : Math.sin((pokeAge / 1.4) * Math.PI);
    const rippleT = pokeAge < 0 ? 1 : Math.min(1, pokeAge / 0.8);
    ripple.scale.setScalar(0.6 + rippleT * 0.7);
    rippleMaterial.opacity = (1 - rippleT) * 0.7;

    fidgetTimer -= dt;
    if (fidgetTimer <= 0) {
      fidgetTimer = 6 + Math.random() * 5;
      if (targetState === 'idle' && !reduced) poke();
    }

    computeExpressionTarget();
    const expressionRate = 1 - Math.exp(-11 * dt);
    for (const key of Object.keys(expression)) {
      expression[key] +=
        (expressionTarget[key] - expression[key]) * expressionRate;
    }

    const wIdle = stateWeights.idle;
    const wListening = stateWeights.listening;
    const wThinking = stateWeights.thinking;
    const wSpeaking = stateWeights.speaking;
    const wSleeping = stateWeights.sleeping;
    const wError = stateWeights.error;
    const wWaiting = stateWeights.waiting_for_approval;
    const orbVisibility = clamp(
      wIdle * 0.25 +
        wListening * 0.85 +
        wThinking * 0.92 +
        wSpeaking * 0.85 +
        wWaiting * 0.85 +
        wError * 0.68 +
        wSleeping * 0.1
    );
    const expr = expression;

    const bob =
      (Math.sin(phase * 1.18) * 0.04 +
        Math.sin(phase * 0.57) * 0.018 +
        wListening * Math.sin(elapsed * 2.1) * 0.014 +
        wSpeaking * level * Math.sin(elapsed * 8) * 0.024 +
        wWaiting * Math.sin(elapsed * 1.6) * 0.012) *
      motion;
    const shake = wError * Math.sin(elapsed * 37) * 0.022 * motion;
    const hop = pokeAge < 0 ? 0 : Math.abs(Math.sin(pokeAge * 7)) * Math.exp(-pokeAge * 2.2) * motion;
    robotRoot.position.set(shake, bob + hop * 0.22, 0);
    robotRoot.scale.set(1 + hop * 0.05, 1 - hop * 0.04, 1);
    robotRoot.rotation.set(-pointer.y * 0.03, pointer.x * 0.07, 0);

    const breathing = Math.sin(phase * 1.4) * motion;
    bodyGroup.scale.set(
      1 + breathing * 0.012,
      1 - breathing * 0.01,
      1 + breathing * 0.01
    );

    headPivot.rotation.x =
      -pointer.y * 0.11 +
      wSleeping * 0.08 -
      wListening * 0.025 +
      wError * Math.sin(elapsed * 24) * 0.018 * motion;
    headPivot.rotation.y =
      pointer.x * 0.2 +
      Math.sin(elapsed * 0.55) * 0.035 * motion +
      wWaiting * Math.sin(elapsed * 1.8) * 0.065 * motion +
      wThinking * Math.sin(elapsed * 1.1) * 0.03 * motion;
    headPivot.rotation.z =
      expr.headTilt +
      (Math.sin(phase * 0.75) * 0.014 +
        wListening * 0.03 +
        (wWaiting + wThinking) * Math.sin(elapsed * 1.4) * 0.018) *
        motion;

    for (const arm of arms) {
      const side = arm.side;
      const baseZ =
        side * 0.18 +
        side * wListening * 0.05 +
        side * wSpeaking * level * 0.07 +
        side * wError * 0.05;
      let z =
        baseZ +
        Math.sin(phase * 0.9 + side) * 0.026 * motion +
        wError * Math.sin(elapsed * 31 + side) * 0.04 * motion;
      let x = Math.sin(phase * 0.8 + side) * 0.035 * motion;
      if (side === 1) {
        z = z * (1 - expr.armPose) + -2.02 * expr.armPose;
        x = x * (1 - expr.armPose) + -0.72 * expr.armPose;
      } else {
        z += expr.armPose * 0.14;
        x += expr.armPose * -0.12;
      }
      if (side === 1) z = z * (1 - pokeW) + (2.3 + Math.sin(elapsed * 14) * 0.3) * pokeW;
      arm.group.rotation.z = z;
      arm.group.rotation.x = x;
    }

    const eyeOpenOpacity = clamp(1 - expr.arc);
    eyeMaterial.color.set(0x8ccfee);
    eyeArcMaterial.color.set(0xbfe6fa);
    eyeCoreMaterial.color.set(0x14284d);
    eyeMaterial.opacity = eyeOpenOpacity * 0.96;
    eyeCoreMaterial.opacity = eyeOpenOpacity * 0.9;
    eyeSparkMaterial.opacity = eyeOpenOpacity * 0.96;
    eyeArcMaterial.opacity = clamp(expr.arc * 0.98);
    eyeHaloMaterial.color.set(0x7cc4e8);
    eyeHaloMaterial.opacity = 0.12 + expr.arc * 0.08;

    cheekMaterial.opacity = clamp(0.5 + expr.mouthSmile * 0.2 + pokeW * 0.2);

    const shut = blinkAge >= 0 && blink < 0.45;
    if (shut) {
      eyeMaterial.opacity = 0;
      eyeCoreMaterial.opacity = 0;
      eyeSparkMaterial.opacity = 0;
      eyeArcMaterial.opacity = 1;
    }
    const baseOpenY = Math.max(0.02, 1 - expr.arc) * blink;
    const showLashes = shut || (expr.arc > 0.55 && expr.arcLower > 0.45);
    for (const eye of eyes) {
      const asym = eye.side > 0 ? expr.eyeAsym : 0;
      const scaleX = expr.eyeSX * (1 - asym * 0.14);
      const scaleY = expr.eyeSY * (1 - asym * 0.28);
      eye.group.position.x = eye.side * EYE_OFFSET_X + expr.gazeX;
      eye.group.position.y =
        EYE_OFFSET_Y + expr.gazeY + (eye.side > 0 ? asym * 0.022 : 0);
      eye.open.scale.set(scaleX, baseOpenY * scaleY, 1);
      eye.arc.visible = shut || expr.arc > 0.02;
      eye.arc.rotation.z = (shut ? 1 : expr.arcLower) * Math.PI;
      eye.arc.scale.set(
        0.92 + (expr.eyeSX - 1) * 0.5,
        0.78 * (1 + (expr.eyeSY - 1) * 0.5),
        1
      );
      for (const lash of eye.lashes) {
        lash.visible = showLashes;
      }
      eye.halo.scale.set(
        0.68 * scaleX * (1 - expr.arc * 0.22),
        0.8 * scaleY * (1 - expr.arc * 0.32),
        1
      );
    }

    mixColor(browMaterial.color, currentColors.c1, currentColors.c2, 0.3);
    browMaterial.color.lerp(WHITE, 0.14 + wSleeping * 0.12);
    browMaterial.opacity = clamp(expr.browOpacity);
    brows[0].position.y = BROW_OFFSET_Y + expr.browLiftL;
    brows[1].position.y = BROW_OFFSET_Y + expr.browLiftR;
    brows[0].rotation.z = expr.browTiltL;
    brows[1].rotation.z = expr.browTiltR;

    mixColor(mouthBarMaterial.color, currentColors.c4, currentColors.c1, 0.18);
    mixColor(mouthArcMaterial.color, currentColors.c4, currentColors.c1, 0.18);
    mixColor(mouthOpenMaterial.color, currentColors.c4, WHITE, 0.06);
    mouthBarMaterial.opacity = clamp(expr.mouthBar * 0.96);
    mouthBar.visible = expr.mouthBar > 0.02 && expr.mouthOpen < 0.96;
    mouthBar.scale.set(0.88 + level * 0.08, 1, 1);

    const arcOpacity = Math.max(expr.mouthSmile, expr.mouthFrown);
    mouthArcMaterial.opacity = clamp(arcOpacity * 0.98);
    mouthArc.visible = arcOpacity > 0.02;
    if (mouthArc.visible) {
      const smiling = expr.mouthSmile >= expr.mouthFrown;
      const strength = smiling ? expr.mouthSmile : expr.mouthFrown;
      mouthArc.rotation.z = smiling ? Math.PI : 0;
      mouthArc.position.y = smiling ? 0.045 : -0.015;
      mouthArc.scale.set(
        smiling ? 0.86 + strength * 0.1 : 0.78,
        smiling ? 0.46 + strength * 0.19 : 0.52,
        1
      );
    }

    mouthOpenMaterial.opacity = clamp(expr.mouthOpen * 0.98);
    mouthOpen.visible = expr.mouthOpen > 0.02;
    mouthOpen.scale.set(
      expr.openW,
      Math.max(0.012, expr.openH),
      0.055
    );

    mouthHaloMaterial.color.copy(currentColors.c4);
    mouthHaloMaterial.opacity = clamp(
      expr.mouthGlow * (0.55 + level * 0.5) * (1 + expr.mouthOpen * 0.4)
    );
    mouthHalo.scale.set(
      0.44 + expr.openW * 1.1 + level * 0.08,
      0.34 + expr.openH * 0.85,
      1
    );

    mixColor(faceGlowMaterial.color, currentColors.c1, currentColors.c3, 0.35);
    faceGlowMaterial.opacity = clamp(
      0.1 +
        wListening * 0.05 +
        wThinking * 0.08 +
        wSpeaking * (0.05 + level * 0.12) +
        wError * 0.08 +
        wWaiting * 0.06 -
        wSleeping * 0.04
    );

    screenMaterial.emissive.copy(currentColors.c3);
    screenMaterial.emissiveIntensity =
      0.16 +
      wListening * 0.08 +
      wThinking * 0.12 +
      wSpeaking * level * 0.2;

    earGlowMaterial.color.copy(currentColors.c1);
    earGlowMaterial.opacity = clamp(0.48 + orbVisibility * 0.35);
    earCoreMaterial.color.copy(currentColors.c3);
    earCoreMaterial.opacity = clamp(0.32 + orbVisibility * 0.35);

    const pulse =
      1 +
      Math.sin(phase * 2.5) * 0.055 * motion +
      level * 0.24 +
      wSpeaking * level * 0.18;
    chestCore.scale.setScalar(pulse);
    chestCoreMaterial.emissive.copy(currentColors.c1);
    chestCoreMaterial.emissiveIntensity = 1.35 + level * 0.8 + wListening * 0.3;
    mixColor(chestCoreMaterial.color, WHITE, currentColors.c1, 0.4);
    chestRingMaterial.color.copy(currentColors.c4);
    chestRing.scale.setScalar(1 + Math.sin(phase * 2.5 + 0.8) * 0.05 * motion);
    chestGlowMaterial.color.copy(currentColors.c1);
    chestGlowMaterial.opacity = clamp(
      0.38 + level * 0.32 + wListening * 0.08 + wSpeaking * 0.08
    );
    chestGlow.scale.setScalar(0.76 + level * 0.24 + wSpeaking * 0.12);
    chestLineMaterial.color.copy(currentColors.c4);
    chestLineMaterial.opacity = clamp(0.38 + orbVisibility * 0.3);

    antennaCoreMaterial.emissive.copy(currentColors.c1);
    antennaCoreMaterial.emissiveIntensity = 1.55 + level * 0.7;
    mixColor(antennaCoreMaterial.color, WHITE, currentColors.c1, 0.3);
    antennaBall.scale.setScalar(
      1 + Math.sin(phase * 2.6) * 0.045 * motion + level * 0.12
    );
    antennaRingMaterial.color.copy(currentColors.c4);
    antennaRingMaterial.opacity = clamp(0.35 + orbVisibility * 0.35);
    antennaRing.rotation.z = spin * 0.5;
    antennaRing.rotation.y = Math.sin(elapsed * 0.8) * 0.25 * motion;
    antennaGlowMaterial.color.copy(currentColors.c1);
    antennaGlowMaterial.opacity = clamp(0.38 + level * 0.35 + orbVisibility * 0.2);
    antennaGlow.scale.setScalar(0.56 + level * 0.22 + orbVisibility * 0.1);

    hoverMaterial.color.copy(currentColors.c1);
    hoverMaterial.opacity = clamp(
      0.24 + wListening * 0.25 + wSpeaking * (0.14 + level * 0.34) + wThinking * 0.12 + wWaiting * 0.16
    );
    const hoverScale =
      1 +
      Math.sin(phase * 2.2) * 0.045 * motion +
      level * 0.07 +
      wListening * 0.04;
    hoverRing.scale.setScalar(hoverScale);
    hoverInner.scale.setScalar(
      1 + Math.sin(phase * 2.2 + Math.PI) * 0.045 * motion - level * 0.03
    );
    hoverGlowMaterial.color.copy(currentColors.c3);
    hoverGlowMaterial.opacity = clamp(0.18 + level * 0.24 + orbVisibility * 0.12);
    hoverGlow.scale.set(2.15 + level * 0.25, 0.52 + level * 0.08, 1);

    glowLightA.color.copy(currentColors.c1);
    glowLightA.intensity = 12 + wListening * 5 + level * 15 + wSpeaking * 5;
    glowLightB.color.copy(currentColors.c3);
    glowLightB.intensity = 12 + wThinking * 9 + wWaiting * 5;
    glowLightC.color.copy(currentColors.c4);
    glowLightC.intensity =
      6 + wSpeaking * 8 * (level + 0.15) + wError * 8 + wWaiting * 2;

    mixColor(auraMaterial.color, currentColors.c1, currentColors.c3, 0.35);
    auraMaterial.opacity = clamp(
      0.17 +
        wListening * 0.12 +
        wThinking * 0.13 +
        wSpeaking * (0.07 + level * 0.13) +
        wWaiting * 0.12 +
        wError * (0.1 + 0.05 * Math.sin(elapsed * 12)) -
        wSleeping * (0.02 - 0.07 * Math.sin(elapsed * 1.1))
    );
    const auraScale = 5.55 + level * 0.25 + wThinking * 0.12 * motion;
    aura.scale.set(auraScale, auraScale, 1);

    orbitRoot.rotation.y = Math.sin(phase * 0.22) * 0.15 * motion;
    orbitRoot.rotation.x = Math.sin(phase * 0.17) * 0.05 * motion;

    orbits.forEach((orbit, orbitIndex) => {
      const def = orbit.definition;
      orbit.ringMaterial.color.copy(currentColors[def.ringKey]);
      orbit.ringMaterial.opacity = clamp(
        (0.06 + orbVisibility * 0.34) * (1 - wSleeping * 0.42)
      );
      orbit.pointMaterial.color.copy(currentColors[def.pointKey]);
      orbit.pointMaterial.opacity = clamp(
        (0.2 + orbVisibility * 0.72) * (1 - wSleeping * 0.4)
      );
      orbit.pointMaterial.size =
        0.1 + orbVisibility * 0.035 + wSpeaking * level * 0.035;

      const baseAngle =
        phase * def.direction * def.rate + spin * def.direction * 0.16;
      for (let index = 0; index < orbit.seeds.length; index += 1) {
        const seed = orbit.seeds[index];
        const angle = seed.angle + baseAngle;
        const radius =
          def.radius +
          seed.wobble * 0.03 +
          bands[def.band] * (wSpeaking * 0.085 + wListening * 0.024) +
          Math.sin(angle * 2 + seed.phase) * 0.01 * motion +
          wError * Math.sin(elapsed * 33 + seed.phase) * 0.022 * motion;
        const offset = index * 3;
        orbit.positions[offset] = Math.cos(angle) * radius;
        orbit.positions[offset + 1] = Math.sin(angle) * radius;
        orbit.positions[offset + 2] =
          Math.sin(angle * 2 + seed.phase) * 0.032 * (1 + wThinking * 0.5);
      }
      orbit.attribute.needsUpdate = true;

      const cometOpacity = clamp(
        wThinking * 0.72 + wWaiting * 0.48 + wListening * 0.1
      );
      orbit.cometMaterial.color.copy(currentColors[def.cometKey]);
      orbit.cometMaterial.opacity = cometOpacity;
      orbit.comet.visible = cometOpacity > 0.02;
      if (orbit.comet.visible) {
        orbit.comet.rotation.z =
          Math.sign(def.direction) * phase * 1.22 + orbitIndex * 2.1;
      }
    });

    spectrum.rotation.z = spin * 0.055 + Math.sin(phase * 0.35) * 0.06 * motion;
    updateSpectrum();

    renderer.render(scene, camera);
  }

  let levelRef = null;
  let bandsRef = null;

  function audioLevelRefValue() {
    return levelRef?.current ?? 0;
  }

  function readBands() {
    const value = bandsRef?.current;
    if (!Array.isArray(value)) return [0, 0, 0, 0];
    return [
      clamp(value[0]),
      clamp(value[1]),
      clamp(value[2]),
      clamp(value[3]),
    ];
  }

  function setAudioRefs(nextLevelRef, nextBandsRef) {
    levelRef = nextLevelRef;
    bandsRef = nextBandsRef;
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    cancelAnimationFrame(animationFrame);
    intersectionObserver?.disconnect();

    const geometries = new Set();
    const materials = new Set();
    scene.traverse((object) => {
      if (object.geometry) geometries.add(object.geometry);
      if (object.material) {
        const list = Array.isArray(object.material)
          ? object.material
          : [object.material];
        for (const material of list) materials.add(material);
      }
    });
    for (const geometry of geometries) geometry.dispose();
    for (const material of materials) material.dispose();
    glowTexture.dispose();
    renderer.dispose();
  }

  setTarget(target, true);
  animationFrame = requestAnimationFrame(render);

  return {
    setTarget,
    setPointer,
    poke,
    setAudioRefs,
    resize,
    dispose,
  };
}