import { useEffect, useRef } from 'react';
import { EMOTION_THEMES, normalizeEmotion } from '../../lib/carvyEmotion';

const TAU = Math.PI * 2;
const WAVE_SCALE = 1.4;
const BAR_COUNT = 72;

const clamp = (value, min = 0, max = 1) => {
  const number = Number(value);
  if (!Number.isFinite(number)) return min;
  return Math.min(max, Math.max(min, number));
};
const ease = (from, to, rate, dt) => from + (to - from) * (1 - Math.exp(-rate * dt));

function hexToRgb(hex) {
  const value = String(hex || '').trim().replace('#', '');
  const full = value.length === 3 ? value.split('').map((c) => c + c).join('') : value;
  if (!/^[0-9a-f]{6}$/i.test(full)) return [34, 211, 238];
  return [
    parseInt(full.slice(0, 2), 16),
    parseInt(full.slice(2, 4), 16),
    parseInt(full.slice(4, 6), 16),
  ];
}

const rgba = (color, alpha) =>
  `rgba(${color[0] | 0}, ${color[1] | 0}, ${color[2] | 0}, ${clamp(alpha)})`;

const mix = (a, b, t) => [
  a[0] + (b[0] - a[0]) * t,
  a[1] + (b[1] - a[1]) * t,
  a[2] + (b[2] - a[2]) * t,
];

function paletteFor(emotion) {
  const theme = EMOTION_THEMES[normalizeEmotion(emotion)] || EMOTION_THEMES.neutral;
  return {
    first: hexToRgb(theme.eye),
    middle: hexToRgb(theme.accent),
    last: hexToRgb(theme.mouth),
  };
}

export default function CarvySoundWave({
  size = 175,
  stateRef,
  audioLevelRef,
  bandsRef,
}) {
  const canvasRef = useRef(null);
  const canvasSize = size * WAVE_SCALE;

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return undefined;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(canvasSize * dpr);
    canvas.height = Math.round(canvasSize * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const reducedQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let reduced = reducedQuery?.matches ?? false;
    const onReducedChange = (event) => {
      reduced = event.matches;
    };
    reducedQuery?.addEventListener?.('change', onReducedChange);
    reducedQuery?.addListener?.(onReducedChange);

    const cx = canvasSize / 2;
    const cy = canvasSize / 2;
    const inner = size * 0.47;
    const bands = [0, 0, 0, 0];

    let colors = paletteFor(stateRef?.current?.emotion);
    let targetColors = colors;
    let currentEmotion = normalizeEmotion(stateRef?.current?.emotion);
    let active = 0;
    let level = 0;
    let phase = 0;
    let running = true;
    let raf = 0;
    let last = performance.now();

    const draw = (now, dt) => {
      const state = stateRef?.current || {};
      const activity = state.activity || 'idle';
      const liveActivity = activity === 'listening' || activity === 'speaking';
      const motion = reduced ? 0.2 : 1;

      const nextEmotion = normalizeEmotion(state.emotion);
      if (nextEmotion !== currentEmotion) {
        currentEmotion = nextEmotion;
        targetColors = paletteFor(nextEmotion);
      }
      ['first', 'middle', 'last'].forEach((key) => {
        for (let channel = 0; channel < 3; channel += 1) {
          colors[key][channel] = ease(
            colors[key][channel],
            targetColors[key][channel],
            5,
            dt
          );
        }
      });

      active = ease(active, liveActivity ? 1 : 0, 6, dt);

      const rawLevel = clamp(audioLevelRef?.current ?? 0);
      const rawBands = bandsRef?.current;
      let synth = 0;
      if (liveActivity && rawLevel < 0.03) {
        synth =
          activity === 'speaking'
            ? 0.28 + 0.18 * Math.sin(phase * 5) * Math.sin(phase * 2.3)
            : 0.16 + 0.08 * Math.sin(phase * 2);
      }
      const goal = Math.max(rawLevel, synth);
      level = ease(level, goal, goal > level ? 28 : 7, dt);

      for (let index = 0; index < 4; index += 1) {
        const want = clamp(
          Math.max(
            rawBands?.[index] ?? 0,
            synth * (0.8 + 0.2 * Math.sin(phase * (index + 2)))
          )
        );
        bands[index] = ease(bands[index], want, want > bands[index] ? 30 : 8, dt);
      }

      phase += dt * (0.9 + active * 1.3) * motion;

      ctx.clearRect(0, 0, canvasSize, canvasSize);
      ctx.lineCap = 'round';
      ctx.lineWidth = Math.max(1.4, Math.min(2.4, size * 0.011));

      for (let index = 0; index < BAR_COUNT; index += 1) {
        const mirrored = index < BAR_COUNT / 2 ? index : BAR_COUNT - 1 - index;
        const position = (mirrored / (BAR_COUNT / 2 - 1)) * 3;
        const low = Math.floor(position);
        const high = Math.min(3, low + 1);
        const band = bands[low] + (bands[high] - bands[low]) * (position - low);
        const energy = band * 0.8 + level * 0.2;
        const ripple =
          0.6 +
          0.4 *
            Math.sin(index * 1.9 + phase * 5) *
            Math.sin(index * 0.7 - phase * 3);
        const length = 0.5 + active * energy * ripple * size * 0.085;
        const angle = (index / BAR_COUNT) * TAU + Math.PI / 2;
        const color = mix(colors.first, colors.last, mirrored / (BAR_COUNT / 2 - 1));

        ctx.strokeStyle = rgba(
          color,
          0.16 + active * (0.35 + energy * 0.5)
        );
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(angle) * inner, cy + Math.sin(angle) * inner);
        ctx.lineTo(
          cx + Math.cos(angle) * (inner + length),
          cy + Math.sin(angle) * (inner + length)
        );
        ctx.stroke();
      }
    };

    const tick = (now) => {
      if (!running) return;
      const dt = clamp((now - last) / 1000, 0, 0.05);
      last = now;
      if (!document.hidden) draw(now, dt);
      raf = requestAnimationFrame(tick);
    };

    const start = () => {
      if (running) return;
      running = true;
      last = performance.now();
      raf = requestAnimationFrame(tick);
    };
    const stop = () => {
      running = false;
      cancelAnimationFrame(raf);
    };
    const onVisibility = () => {
      if (document.hidden) stop();
      else start();
    };

    document.addEventListener('visibilitychange', onVisibility);
    if (!document.hidden) raf = requestAnimationFrame(tick);
    else stop();

    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVisibility);
      reducedQuery?.removeEventListener?.('change', onReducedChange);
      reducedQuery?.removeListener?.(onReducedChange);
    };
  }, [canvasSize, size, stateRef, audioLevelRef, bandsRef]);

  return (
    <canvas
      ref={canvasRef}
      className="carvy-soundwave"
      aria-hidden="true"
      style={{ width: `${canvasSize}px`, height: `${canvasSize}px` }}
    />
  );
}
