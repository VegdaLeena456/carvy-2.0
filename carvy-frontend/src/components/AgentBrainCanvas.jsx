import { useEffect, useRef } from 'react';
import { REGIONS, REGION_MAP } from '../lib/mission';

const ANCHOR_VECTORS = {
  reasoning: [-0.72, -0.2, 0.86],
  planning: [0.82, -0.38, 0.48],
  memory: [-0.18, 0.94, 0.12],
  personality: [-0.9, 0.16, -0.5],
  execution: [0.48, 0.25, -0.92],
};

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function normalize(vector) {
  const length = Math.hypot(vector[0], vector[1], vector[2]) || 1;
  return [vector[0] / length, vector[1] / length, vector[2] / length];
}

function cross(a, b) {
  return [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
}

function dot(a, b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

function mulberry32(seed) {
  let state = seed >>> 0;
  return () => {
    state += 0x6d2b79f5;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

function hexToRgba(hex, alpha) {
  const clean = hex.replace('#', '');
  const value = parseInt(clean, 16);
  const r = (value >> 16) & 255;
  const g = (value >> 8) & 255;
  const b = value & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function buildGraph() {
  const rng = mulberry32(20260317);
  const anchors = {};
  const nodes = [];
  const edges = [];
  const edgeKeys = new Set();

  REGIONS.forEach((region) => {
    anchors[region.key] = normalize(ANCHOR_VECTORS[region.key]);
  });

  REGIONS.forEach((region) => {
    const anchor = anchors[region.key];
    const helper = Math.abs(anchor[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0];
    const u = normalize(cross(anchor, helper));
    const v = normalize(cross(anchor, u));
    const count = 26;
    for (let i = 0; i < count; i += 1) {
      const theta = rng() * Math.PI * 2;
      const offset = Math.pow(rng(), 0.62) * 0.66;
      const direction = normalize([
        anchor[0] + u[0] * Math.cos(theta) * offset + v[0] * Math.sin(theta) * offset,
        anchor[1] + u[1] * Math.cos(theta) * offset + v[1] * Math.sin(theta) * offset,
        anchor[2] + u[2] * Math.cos(theta) * offset + v[2] * Math.sin(theta) * offset,
      ]);
      const radius = 0.86 + rng() * 0.8;
      nodes.push({
        region: region.key,
        x: direction[0] * radius,
        y: direction[1] * radius,
        z: direction[2] * radius,
        size: 1.5 + rng() * 2.1,
        phase: rng() * Math.PI * 2,
        twinkle: 0.7 + rng() * 1.8,
        core: false,
      });
    }
  });

  const coreCount = 36;
  for (let i = 0; i < coreCount; i += 1) {
    const theta = rng() * Math.PI * 2;
    const phi = Math.acos(2 * rng() - 1);
    const direction = [
      Math.sin(phi) * Math.cos(theta),
      Math.cos(phi),
      Math.sin(phi) * Math.sin(theta),
    ];
    let bestRegion = REGIONS[0].key;
    let bestDot = -Infinity;
    REGIONS.forEach((region) => {
      const value = dot(direction, anchors[region.key]);
      if (value > bestDot) {
        bestDot = value;
        bestRegion = region.key;
      }
    });
    const radius = 0.22 + rng() * 0.55;
    nodes.push({
      region: bestRegion,
      x: direction[0] * radius,
      y: direction[1] * radius,
      z: direction[2] * radius,
      size: 1.0 + rng() * 1.5,
      phase: rng() * Math.PI * 2,
      twinkle: 0.8 + rng() * 1.6,
      core: true,
    });
  }

  const addEdge = (a, b) => {
    const low = Math.min(a, b);
    const high = Math.max(a, b);
    const key = `${low}-${high}`;
    if (edgeKeys.has(key)) return;
    edgeKeys.add(key);
    const sameRegion = nodes[a].region === nodes[b].region;
    edges.push({
      a,
      b,
      region: sameRegion ? nodes[a].region : 'cross',
      strength: sameRegion ? 0.8 + rng() * 0.4 : 0.55 + rng() * 0.3,
    });
  };

  REGIONS.forEach((region) => {
    const indices = [];
    nodes.forEach((node, index) => {
      if (node.region === region.key && !node.core) indices.push(index);
    });
    indices.forEach((index) => {
      const nearest = indices
        .filter((other) => other !== index)
        .map((other) => ({
          other,
          distance:
            (nodes[index].x - nodes[other].x) ** 2 +
            (nodes[index].y - nodes[other].y) ** 2 +
            (nodes[index].z - nodes[other].z) ** 2,
        }))
        .sort((a, b) => a.distance - b.distance)
        .slice(0, 2);
      nearest.forEach((entry) => addEdge(index, entry.other));
    });
  });

  nodes.forEach((node, index) => {
    if (!node.core) return;
    const nearest = nodes
      .map((other, otherIndex) => ({
        other: otherIndex,
        distance:
          (node.x - other.x) ** 2 +
          (node.y - other.y) ** 2 +
          (node.z - other.z) ** 2,
      }))
      .filter((entry) => entry.other !== index)
      .sort((a, b) => a.distance - b.distance)
      .slice(0, 2);
    nearest.forEach((entry) => addEdge(index, entry.other));
  });

  for (let r = 0; r < REGIONS.length; r += 1) {
    const regionA = REGIONS[r].key;
    const regionB = REGIONS[(r + 1) % REGIONS.length].key;
    const nodesA = nodes
      .map((node, index) => ({ node, index }))
      .filter((entry) => entry.node.region === regionA && !entry.node.core);
    const nodesB = nodes
      .map((node, index) => ({ node, index }))
      .filter((entry) => entry.node.region === regionB && !entry.node.core);
    for (let k = 0; k < 3; k += 1) {
      const a = nodesA[Math.floor(rng() * nodesA.length)];
      let best = null;
      nodesB.forEach((b) => {
        const distance =
          (a.node.x - b.node.x) ** 2 +
          (a.node.y - b.node.y) ** 2 +
          (a.node.z - b.node.z) ** 2;
        if (!best || distance < best.distance) best = { b, distance };
      });
      if (best) addEdge(a.index, best.b.index);
    }
  }

  const edgesByRegion = {};
  REGIONS.forEach((region) => {
    edgesByRegion[region.key] = [];
  });
  edges.forEach((edge, index) => {
    const regionA = nodes[edge.a].region;
    const regionB = nodes[edge.b].region;
    edgesByRegion[regionA].push(index);
    if (regionB !== regionA) edgesByRegion[regionB].push(index);
  });

  const dust = [];
  for (let i = 0; i < 110; i += 1) {
    const theta = rng() * Math.PI * 2;
    const phi = Math.acos(2 * rng() - 1);
    const radius = 2.0 + rng() * 0.8;
    dust.push({
      x: Math.sin(phi) * Math.cos(theta) * radius,
      y: Math.cos(phi) * radius,
      z: Math.sin(phi) * Math.sin(theta) * radius,
      size: 0.5 + rng() * 1.1,
      phase: rng() * Math.PI * 2,
    });
  }

  return { nodes, edges, edgesByRegion, anchors, dust };
}

export default function AgentBrainCanvas({
  events,
  selectedRegion,
  onSelectRegion,
}) {
  const canvasRef = useRef(null);
  const graphRef = useRef(null);
  const energiesRef = useRef(
    Object.fromEntries(REGIONS.map((region) => [region.key, 0]))
  );
  const pulsesRef = useRef([]);
  const processedRef = useRef(new Set());
  const selectedRef = useRef(selectedRegion);
  const selectCallbackRef = useRef(onSelectRegion);

  useEffect(() => {
    selectedRef.current = selectedRegion;
  }, [selectedRegion]);

  useEffect(() => {
    selectCallbackRef.current = onSelectRegion;
  }, [onSelectRegion]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    processedRef.current.clear();
    const ctx = canvas.getContext('2d');
    const graph = buildGraph();
    graphRef.current = graph;
    const nodeCount = graph.nodes.length;

    const projectedNodes = new Array(nodeCount);
    const projectedAnchors = {};
    REGIONS.forEach((region) => {
      projectedAnchors[region.key] = { x: 0, y: 0, z: 0, visible: false };
    });

    let width = 800;
    let height = 600;
    let dpr = 1;
    let rafId = 0;
    let lastTime = performance.now();

    const view = {
      yaw: 0.58,
      pitch: -0.24,
      zoom: 1,
      panX: 0,
      panY: 0,
      dragging: false,
      moved: false,
      mode: 'rotate',
      pointerId: null,
      lastX: 0,
      lastY: 0,
      startX: 0,
      startY: 0,
      vYaw: 0,
      vPitch: 0,
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = Math.max(320, rect.width || 800);
      height = Math.max(320, rect.height || 600);
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    resize();

    const projectPoint = (point, out, cosY, sinY, cosP, sinP, cx, cy, scale) => {
      const x1 = point.x * cosY + point.z * sinY;
      const z1 = -point.x * sinY + point.z * cosY;
      const y2 = point.y * cosP - z1 * sinP;
      const z2 = point.y * sinP + z1 * cosP;
      const persp = 5.5 / (5.5 + z2);
      out.x = cx + x1 * persp * scale;
      out.y = cy - y2 * persp * scale;
      out.z = z2;
      out.scale = persp;
    };

    const spawnPulses = (regionKey, count) => {
      const candidates = graph.edgesByRegion[regionKey] || [];
      if (!candidates.length) return;
      for (let i = 0; i < count; i += 1) {
        const edgeIndex = candidates[Math.floor(Math.random() * candidates.length)];
        pulsesRef.current.push({
          edgeIndex,
          progress: -Math.random() * 0.35,
          speed: 0.55 + Math.random() * 0.65,
          region: regionKey,
          width: 1.4 + Math.random() * 1.6,
        });
      }
      if (pulsesRef.current.length > 160) {
        pulsesRef.current.splice(0, pulsesRef.current.length - 160);
      }
    };

    const handleClick = (clientX, clientY) => {
      const rect = canvas.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      let bestRegion = null;
      let bestDistance = 105;
      REGIONS.forEach((region) => {
        const projected = projectedAnchors[region.key];
        if (!projected?.visible) return;
        const distance = Math.hypot(projected.x - x, projected.y - y);
        if (distance < bestDistance) {
          bestDistance = distance;
          bestRegion = region.key;
        }
      });
      if (!bestRegion) {
        let nearestNode = null;
        let nearestDistance = 34;
        graph.nodes.forEach((node, index) => {
          const projected = projectedNodes[index];
          if (!projected) return;
          const distance = Math.hypot(projected.x - x, projected.y - y);
          if (distance < nearestDistance) {
            nearestDistance = distance;
            nearestNode = node;
          }
        });
        if (nearestNode) {
          bestRegion = nearestNode.region;
          energiesRef.current[bestRegion] = Math.min(
            1.6,
            (energiesRef.current[bestRegion] || 0) + 0.45
          );
          spawnPulses(bestRegion, 2);
        }
      }
      if (bestRegion && selectCallbackRef.current) {
        selectCallbackRef.current(bestRegion);
      }
    };

    const onPointerDown = (event) => {
      if (event.button !== 0 && event.button !== 2) return;
      canvas.setPointerCapture?.(event.pointerId);
      view.pointerId = event.pointerId;
      view.dragging = true;
      view.moved = false;
      view.mode = event.button === 2 || event.shiftKey ? 'pan' : 'rotate';
      view.lastX = event.clientX;
      view.lastY = event.clientY;
      view.startX = event.clientX;
      view.startY = event.clientY;
      view.vYaw = 0;
      view.vPitch = 0;
      canvas.style.cursor = 'grabbing';
    };

    const onPointerMove = (event) => {
      if (!view.dragging || event.pointerId !== view.pointerId) return;
      const dx = event.clientX - view.lastX;
      const dy = event.clientY - view.lastY;
      if (
        Math.hypot(event.clientX - view.startX, event.clientY - view.startY) > 4
      ) {
        view.moved = true;
      }
      if (view.mode === 'pan') {
        view.panX += dx;
        view.panY += dy;
      } else {
        const dyaw = dx * 0.006;
        const dpitch = dy * 0.006;
        view.yaw += dyaw;
        view.pitch = clamp(view.pitch + dpitch, -1.3, 1.3);
        view.vYaw = dyaw * 0.55;
        view.vPitch = dpitch * 0.55;
      }
      view.lastX = event.clientX;
      view.lastY = event.clientY;
    };

    const onPointerUp = (event) => {
      if (!view.dragging || event.pointerId !== view.pointerId) return;
      view.dragging = false;
      view.pointerId = null;
      canvas.style.cursor = 'grab';
      if (!view.moved) handleClick(event.clientX, event.clientY);
    };

    const onWheel = (event) => {
      event.preventDefault();
      const factor = event.deltaY > 0 ? 0.92 : 1.08;
      view.zoom = clamp(view.zoom * factor, 0.55, 2.2);
    };

    const onDoubleClick = () => {
      view.yaw = 0.58;
      view.pitch = -0.24;
      view.zoom = 1;
      view.panX = 0;
      view.panY = 0;
      view.vYaw = 0;
      view.vPitch = 0;
    };

    const onContextMenu = (event) => event.preventDefault();

    canvas.addEventListener('pointerdown', onPointerDown);
    canvas.addEventListener('pointermove', onPointerMove);
    canvas.addEventListener('pointerup', onPointerUp);
    canvas.addEventListener('pointercancel', onPointerUp);
    canvas.addEventListener('wheel', onWheel, { passive: false });
    canvas.addEventListener('dblclick', onDoubleClick);
    canvas.addEventListener('contextmenu', onContextMenu);

    const draw = (time) => {
      const dt = Math.min(0.05, (time - lastTime) / 1000 || 0.016);
      lastTime = time;

      if (!view.dragging) {
        view.yaw += view.vYaw + dt * 0.035;
        view.pitch = clamp(view.pitch + view.vPitch, -1.3, 1.3);
        view.vYaw *= 0.94;
        view.vPitch *= 0.94;
      }

      REGIONS.forEach((region) => {
        const current = energiesRef.current[region.key] || 0;
        energiesRef.current[region.key] = Math.max(0, current * Math.exp(-dt * 0.55));
      });

      const cosY = Math.cos(view.yaw);
      const sinY = Math.sin(view.yaw);
      const cosP = Math.cos(view.pitch);
      const sinP = Math.sin(view.pitch);
      const scale = Math.min(width, height) * 0.265 * view.zoom;
      const cx = width / 2 + view.panX;
      const cy = height / 2 + view.panY;

      ctx.clearRect(0, 0, width, height);

      const bgGlow = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.max(width, height) * 0.55);
      bgGlow.addColorStop(0, 'rgba(34, 211, 238, 0.075)');
      bgGlow.addColorStop(0.45, 'rgba(30, 64, 175, 0.035)');
      bgGlow.addColorStop(1, 'rgba(2, 6, 23, 0)');
      ctx.fillStyle = bgGlow;
      ctx.fillRect(0, 0, width, height);

      ctx.globalCompositeOperation = 'lighter';

      graph.dust.forEach((particle) => {
        const p = projectedNodes[0] || { x: 0, y: 0, z: 0, scale: 1 };
        projectPoint(particle, p, cosY, sinY, cosP, sinP, cx, cy, scale);
        const alpha = 0.1 + 0.12 * (0.5 + 0.5 * Math.sin(time * 0.001 + particle.phase));
        ctx.fillStyle = `rgba(125, 211, 252, ${alpha})`;
        ctx.beginPath();
        ctx.arc(p.x, p.y, particle.size, 0, Math.PI * 2);
        ctx.fill();
      });

      REGIONS.forEach((region) => {
        const anchor = graph.anchors[region.key];
        const target = projectedAnchors[region.key];
        projectPoint(
          { x: anchor[0] * 1.86, y: anchor[1] * 1.86, z: anchor[2] * 1.86 },
          target,
          cosY,
          sinY,
          cosP,
          sinP,
          cx,
          cy,
          scale
        );
        target.visible = true;
      });

      graph.nodes.forEach((node, index) => {
        if (!projectedNodes[index]) projectedNodes[index] = { x: 0, y: 0, z: 0, scale: 1 };
        projectPoint(node, projectedNodes[index], cosY, sinY, cosP, sinP, cx, cy, scale);
      });

      graph.edges.forEach((edge) => {
        const p1 = projectedNodes[edge.a];
        const p2 = projectedNodes[edge.b];
        const regionA = graph.nodes[edge.a].region;
        const regionB = graph.nodes[edge.b].region;
        const energy = Math.max(
          energiesRef.current[regionA] || 0,
          energiesRef.current[regionB] || 0
        );
        const selected =
          selectedRef.current === regionA || selectedRef.current === regionB;
        const depth = clamp(1 - ((p1.z + p2.z) / 2 + 2.6) / 5.2, 0.25, 1);
        const color = REGION_MAP[regionA]?.color || '#38bdf8';
        const alpha = clamp(
          (0.055 + energy * 0.26 + (selected ? 0.1 : 0)) * depth,
          0,
          0.62
        );
        ctx.strokeStyle = hexToRgba(color, alpha);
        ctx.lineWidth = (0.55 + energy * 1.1 + (selected ? 0.45 : 0)) * edge.strength;
        ctx.beginPath();
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
        ctx.stroke();
      });

      Object.entries(projectedAnchors).forEach(([regionKey, projected]) => {
        if (!projected.visible) return;
        const region = REGION_MAP[regionKey];
        const energy = energiesRef.current[regionKey] || 0;
        const selected = selectedRef.current === regionKey;
        const radius = (selected ? 34 : 23) + energy * 12;
        const x = projected.x;
        const y = projected.y;
        const halo = ctx.createRadialGradient(x, y, 0, x, y, radius * 2.1);
        halo.addColorStop(0, hexToRgba(region.color, 0.12 + energy * 0.18));
        halo.addColorStop(1, hexToRgba(region.color, 0));
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(x, y, radius * 2.1, 0, Math.PI * 2);
        ctx.fill();

        if (selected) {
          ctx.strokeStyle = hexToRgba(region.color, 0.75);
          ctx.lineWidth = 1.2;
          ctx.setLineDash([3, 5]);
          ctx.beginPath();
          ctx.arc(x, y, 25, 0, Math.PI * 2);
          ctx.stroke();
          ctx.setLineDash([]);
        }

        ctx.fillStyle = hexToRgba(region.color, 0.95);
        ctx.beginPath();
        ctx.arc(x, y, selected ? 3.4 : 2.4, 0, Math.PI * 2);
        ctx.fill();

        const labelAlpha = clamp(0.45 + energy * 0.55 + (selected ? 0.2 : 0), 0, 1);
        ctx.strokeStyle = hexToRgba(region.color, labelAlpha * 0.45);
        ctx.lineWidth = 0.8;
        ctx.beginPath();
        ctx.moveTo(x + 5, y - 5);
        ctx.lineTo(x + 18, y - 16);
        ctx.stroke();

        ctx.font = '600 10px "JetBrains Mono", ui-monospace, monospace';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillStyle = hexToRgba(region.color, labelAlpha);
        ctx.fillText(region.label.toUpperCase(), x + 22, y - 19);
        if (energy > 0.35) {
          ctx.fillStyle = hexToRgba(region.color, 0.75);
          ctx.font = '500 8px "JetBrains Mono", ui-monospace, monospace';
          ctx.fillText('SIGNAL', x + 22, y - 7);
        }
      });

      const sortedNodes = graph.nodes
        .map((node, index) => ({ node, projected: projectedNodes[index] }))
        .sort((a, b) => (b.projected.z || 0) - (a.projected.z || 0));

      sortedNodes.forEach(({ node, projected }) => {
        const region = REGION_MAP[node.region];
        const energy = energiesRef.current[node.region] || 0;
        const selected = selectedRef.current === node.region;
        const twinkle = 0.65 + 0.35 * Math.sin(time * 0.001 * node.twinkle + node.phase);
        const depth = clamp(1 - ((projected.z || 0) + 2.6) / 5.2, 0.3, 1);
        const radius = node.size * (projected.scale || 1) * (0.85 + energy * 0.35 + (selected ? 0.2 : 0));
        const alpha = clamp((0.38 + energy * 0.45 + (selected ? 0.12 : 0)) * depth * twinkle, 0, 1);

        if (radius > 1.1 && (energy > 0.15 || selected)) {
          const glow = ctx.createRadialGradient(
            projected.x,
            projected.y,
            0,
            projected.x,
            projected.y,
            radius * 5.5
          );
          glow.addColorStop(0, hexToRgba(region.color, 0.28 + energy * 0.25));
          glow.addColorStop(1, hexToRgba(region.color, 0));
          ctx.fillStyle = glow;
          ctx.beginPath();
          ctx.arc(projected.x, projected.y, radius * 5.5, 0, Math.PI * 2);
          ctx.fill();
        }

        ctx.fillStyle = hexToRgba(region.color, alpha);
        ctx.beginPath();
        ctx.arc(projected.x, projected.y, Math.max(0.65, radius), 0, Math.PI * 2);
        ctx.fill();

        if (!node.core && radius > 1.8) {
          ctx.fillStyle = `rgba(255, 255, 255, ${alpha * 0.55})`;
          ctx.beginPath();
          ctx.arc(projected.x - radius * 0.22, projected.y - radius * 0.22, Math.max(0.4, radius * 0.26), 0, Math.PI * 2);
          ctx.fill();
        }
      });

      pulsesRef.current = pulsesRef.current.filter((pulse) => {
        pulse.progress += dt * pulse.speed;
        if (pulse.progress > 1.06) return false;
        if (pulse.progress < 0) return true;
        const edge = graph.edges[pulse.edgeIndex];
        if (!edge) return false;
        const p1 = projectedNodes[edge.a];
        const p2 = projectedNodes[edge.b];
        const t = clamp(pulse.progress, 0, 1);
        const x = p1.x + (p2.x - p1.x) * t;
        const y = p1.y + (p2.y - p1.y) * t;
        const color = REGION_MAP[pulse.region]?.color || '#38bdf8';
        const fade = Math.sin(Math.PI * t);
        const trailT = clamp(t - 0.09, 0, 1);
        const tx = p1.x + (p2.x - p1.x) * trailT;
        const ty = p1.y + (p2.y - p1.y) * trailT;

        ctx.strokeStyle = hexToRgba(color, 0.55 * fade);
        ctx.lineWidth = pulse.width;
        ctx.beginPath();
        ctx.moveTo(tx, ty);
        ctx.lineTo(x, y);
        ctx.stroke();

        ctx.shadowBlur = 16;
        ctx.shadowColor = color;
        ctx.fillStyle = hexToRgba(color, 0.95 * (0.45 + 0.55 * fade));
        ctx.beginPath();
        ctx.arc(x, y, 2.4 + fade * 1.4, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;
        return true;
      });

      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = 1;

      rafId = requestAnimationFrame(draw);
    };

    graphRef.current.spawnPulses = spawnPulses;
    rafId = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(rafId);
      observer.disconnect();
      canvas.removeEventListener('pointerdown', onPointerDown);
      canvas.removeEventListener('pointermove', onPointerMove);
      canvas.removeEventListener('pointerup', onPointerUp);
      canvas.removeEventListener('pointercancel', onPointerUp);
      canvas.removeEventListener('wheel', onWheel);
      canvas.removeEventListener('dblclick', onDoubleClick);
      canvas.removeEventListener('contextmenu', onContextMenu);
    };
  }, []);

  useEffect(() => {
    const graph = graphRef.current;
    if (!graph) return;
    const nowSeconds = Date.now() / 1000;
    const fresh = [];
    (events || []).forEach((event) => {
      if (!event || event.id === undefined || event.id === null) return;
      if (processedRef.current.has(event.id)) return;
      processedRef.current.add(event.id);
      fresh.push(event);
    });
    fresh.forEach((event) => {
      const age = nowSeconds - (event.createdAt || 0);
      if (age > 25) return;
      const region = REGION_MAP[event.region] ? event.region : 'reasoning';
      energiesRef.current[region] = Math.min(
        1.8,
        (energiesRef.current[region] || 0) + 0.9
      );
      const spawn = graphRef.current?.spawnPulses;
      if (spawn) spawn(region, 3);
    });
  }, [events]);

  return (
    <canvas
      ref={canvasRef}
      className="brain-canvas"
      role="img"
      aria-label="Interactive abstract neural network showing five Carvy intelligence regions driven by live backend events"
    />
  );
}
