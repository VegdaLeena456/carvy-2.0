export const ORB_PALETTES = {
  idle: {
    c1: [34, 211, 238],
    c2: [59, 130, 246],
    c3: [139, 92, 246],
    c4: [56, 189, 248],
    speed: 0.7,
    turbulence: 0.045,
    spin: 0.25,
  },
  listening: {
    c1: [34, 211, 238],
    c2: [16, 185, 129],
    c3: [59, 130, 246],
    c4: [168, 85, 247],
    speed: 1.7,
    turbulence: 0.09,
    spin: 0.7,
  },
  thinking: {
    c1: [139, 92, 246],
    c2: [99, 102, 241],
    c3: [34, 211, 238],
    c4: [236, 72, 153],
    speed: 2.2,
    turbulence: 0.07,
    spin: 1.5,
  },
  speaking: {
    c1: [236, 72, 153],
    c2: [139, 92, 246],
    c3: [34, 211, 238],
    c4: [244, 114, 182],
    speed: 1.9,
    turbulence: 0.1,
    spin: 0.9,
  },
  sleeping: {
    c1: [71, 85, 105],
    c2: [59, 130, 246],
    c3: [99, 102, 241],
    c4: [100, 116, 139],
    speed: 0.18,
    turbulence: 0.018,
    spin: 0.04,
  },
  error: {
    c1: [251, 113, 133],
    c2: [239, 68, 68],
    c3: [245, 158, 11],
    c4: [190, 18, 60],
    speed: 0.5,
    turbulence: 0.03,
    spin: 0.12,
  },
};

export const ORB_COLOR_KEYS = ['c1', 'c2', 'c3', 'c4'];

export function orbCssRgb(rgb, alpha = 1) {
  return `rgba(${rgb[0] | 0}, ${rgb[1] | 0}, ${rgb[2] | 0}, ${alpha})`;
}

export function mixOrbRgb(a, b, t) {
  return [
    a[0] + (b[0] - a[0]) * t,
    a[1] + (b[1] - a[1]) * t,
    a[2] + (b[2] - a[2]) * t,
  ];
}

// Waiting for approval has no separate orb palette: reuse the violet
// "thinking" palette but keep its own state weight and display rhythm.
export function resolveOrbVisual(activity = 'idle', emotion = 'neutral') {
  if (activity === 'error' || emotion === 'error') {
    return { state: 'error', palette: 'error' };
  }
  if (activity === 'waiting_for_approval' || emotion === 'waiting_for_approval') {
    return { state: 'waiting_for_approval', palette: 'thinking' };
  }
  if (activity === 'sleeping' || emotion === 'sleeping') {
    return { state: 'sleeping', palette: 'sleeping' };
  }
  if (activity === 'listening' || emotion === 'listening') {
    return { state: 'listening', palette: 'listening' };
  }
  if (activity === 'speaking') {
    return { state: 'speaking', palette: 'speaking' };
  }
  if (activity === 'thinking' || activity === 'executing' || emotion === 'thinking') {
    return { state: 'thinking', palette: 'thinking' };
  }
  return { state: 'idle', palette: 'idle' };
}
