import { useEffect } from 'react';

const clamp = (v, min = 0, max = 1) => Math.min(max, Math.max(min, Number.isFinite(v) ? v : min));
const ease = (from, to, rate, dt) => from + (to - from) * (1 - Math.exp(-rate * dt));

const MOUTH_LINES = {
  neutral: 'M 111 130 Q 120 135 129 130',
  happy: 'M 108 128 Q 120 139 132 128',
  excited: 'M 108 127 Q 120 140 132 127',
  sad: 'M 110 133 Q 120 127 130 133',
  thinking: 'M 113 130 L 127 130',
  listening: 'M 112 130 Q 120 133 128 130',
  confused: 'M 111 130 Q 120 126 130 129',
  surprised: 'M 112 129 L 128 129',
  angry: 'M 111 131 Q 120 128 129 131',
  error: 'M 110 132 Q 115 128 120 131 Q 125 134 130 130',
  sleeping: 'M 112 130 Q 120 136 128 130',
  waiting_for_approval: 'M 112 130 Q 120 132 128 130',
};

const EYE_EXPRESSION_Y = {
  neutral: 1,
  happy: 1,
  excited: 1.12,
  sad: 0.84,
  thinking: 1,
  listening: 1.04,
  confused: 1,
  surprised: 1.16,
  angry: 0.56,
  error: 1,
  sleeping: 1,
  waiting_for_approval: 1.04,
};

const EYE_EXPRESSION_X = {
  neutral: 1,
  happy: 1,
  excited: 1.08,
  sad: 0.95,
  thinking: 1,
  listening: 1.04,
  confused: 1,
  surprised: 1.12,
  angry: 1.06,
  error: 1,
  sleeping: 1,
  waiting_for_approval: 1.02,
};

const BROW_TRANSFORM = {
  neutral: ['', '', 0.35],
  happy: ['translate(0 -1)', 'translate(0 -1)', 0.45],
  excited: ['translate(0 -3)', 'translate(0 -3)', 0.7],
  sad: ['rotate(-14 94 83)', 'rotate(14 146 83)', 0.75],
  thinking: ['translate(0 -3)', 'translate(0 -1)', 0.65],
  listening: ['translate(0 -1)', 'translate(0 -1)', 0.45],
  confused: ['translate(0 -1)', 'translate(0 -6)', 0.85],
  surprised: ['translate(0 -4)', 'translate(0 -4)', 0.8],
  angry: ['rotate(14 94 83)', 'rotate(-14 146 83)', 0.9],
  error: ['rotate(8 94 83)', 'rotate(-8 146 83)', 0.7],
  sleeping: ['translate(0 1)', 'translate(0 1)', 0.25],
  waiting_for_approval: ['translate(0 -3)', 'translate(0 -3)', 0.7],
};

function eyeTransform(cx, cy, sx, sy, dx, dy) {
  return `translate(${dx.toFixed(2)} ${dy.toFixed(2)}) translate(${cx} ${cy}) scale(${sx.toFixed(3)} ${sy.toFixed(3)}) translate(${-cx} ${-cy})`;
}

export default function useRobotAnimation({ refs, stateRef, audioLevelRef, bandsRef, pointerRef }) {
  useEffect(() => {
    const reducedQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let reduced = reducedQuery?.matches ?? false;
    const onReducedChange = (event) => {
      reduced = event.matches;
    };
    reducedQuery?.addEventListener?.('change', onReducedChange);
    reducedQuery?.addListener?.(onReducedChange);

    let raf = 0;
    let running = true;
    let last = performance.now();

    let eyeOpen = 1;
    let exprY = 1;
    let exprX = 1;
    let happyMix = 0;
    let mouthOpen = 0;
    let smoothLevel = 0;
    let pointerX = 0;
    let pointerY = 0;
    let wasSleeping = false;
    let wakeUntil = 0;
    let wakeBlinkAt = 0;
    let pendingWakeBlinks = 0;
    let blinkStart = -1;
    let blinkDuration = 0.22;
    let nextBlink = last + 2600;
    let lastEmotion = 'neutral';

    const initial = stateRef.current || {};
    if (initial.activity === 'sleeping' || initial.emotion === 'sleeping') {
      wasSleeping = true;
      eyeOpen = 0.05;
    }

    const setTransform = (el, value) => {
      if (el) el.setAttribute('transform', value);
    };
    const setOpacity = (el, value) => {
      if (el) el.style.opacity = String(clamp(value, 0, 1));
    };

    const draw = (now, dt) => {
      const state = stateRef.current || {};
      const emotion = state.emotion || 'neutral';
      const activity = state.activity || 'idle';
      const intensity = clamp(state.intensity ?? 0.5);
      const sleeping = activity === 'sleeping' || emotion === 'sleeping';
      const speaking = activity === 'speaking';
      const listening = activity === 'listening';
      const thinking = activity === 'thinking' || activity === 'executing';
      const motion = reduced ? 0.22 : 1;
      const t = now / 1000;
      const r = refs;

      if (emotion !== lastEmotion) {
        lastEmotion = emotion;
        const line = r.mouthLineRef?.current;
        if (line) line.setAttribute('d', MOUTH_LINES[emotion] || MOUTH_LINES.neutral);
      }

      if (!sleeping && wasSleeping) {
        wakeUntil = now + 1200;
        wakeBlinkAt = now + 720;
        pendingWakeBlinks = 2;
      }
      if (sleeping) {
        wasSleeping = true;
      } else if (!wasSleeping && wakeUntil && now > wakeUntil) {
        wakeUntil = 0;
      }
      if (!sleeping) wasSleeping = false;

      const pointerTarget = pointerRef?.current || { x: 0, y: 0 };
      pointerX = ease(pointerX, clamp(pointerTarget.x, -1, 1), 6, dt);
      pointerY = ease(pointerY, clamp(pointerTarget.y, -1, 1), 6, dt);

      const liveLevel = clamp(audioLevelRef?.current ?? 0);
      smoothLevel = ease(smoothLevel, liveLevel, liveLevel > smoothLevel ? 20 : 7, dt);
      const bandEnergy = clamp(bandsRef?.current?.[1] ?? 0);

      // Eyelids / blinking
      const eyeTarget = sleeping ? 0 : 1;
      const wakeRate = now < wakeUntil ? 2.6 : 1.55;
      eyeOpen = ease(eyeOpen, eyeTarget, sleeping ? 1.55 : wakeRate, dt);

      if (!sleeping) {
        if (wakeBlinkAt && now >= wakeBlinkAt && blinkStart < 0) {
          blinkStart = now;
          blinkDuration = 0.3;
          wakeBlinkAt = 0;
        }
        if (blinkStart < 0 && now >= nextBlink && eyeOpen > 0.72) {
          blinkStart = now;
          blinkDuration = emotion === 'excited' ? 0.16 : 0.22;
        }
        if (blinkStart >= 0) {
          const p = (now - blinkStart) / 1000 / blinkDuration;
          if (p >= 1) {
            blinkStart = -1;
            if (pendingWakeBlinks > 0) {
              pendingWakeBlinks -= 1;
              if (pendingWakeBlinks > 0) {
                wakeBlinkAt = now + 300;
              }
            }
            const interval =
              emotion === 'excited'
                ? 1100 + Math.random() * 1400
                : thinking
                  ? 2600 + Math.random() * 3200
                  : 2400 + Math.random() * 3800;
            nextBlink = now + interval;
          }
        }
      } else {
        blinkStart = -1;
      }

      let blinkDip = 0;
      if (blinkStart >= 0) {
        const p = clamp((now - blinkStart) / 1000 / blinkDuration);
        blinkDip = Math.sin(Math.PI * p);
      }
      const effectiveOpen = clamp(eyeOpen * (1 - blinkDip * 0.96));
      const happyTarget = emotion === 'happy' && !sleeping && effectiveOpen > 0.35 ? 1 : 0;
      happyMix = ease(happyMix, happyTarget, 9, dt);

      const targetExprY = EYE_EXPRESSION_Y[emotion] ?? 1;
      const targetExprX = EYE_EXPRESSION_X[emotion] ?? 1;
      exprY = ease(exprY, targetExprY, 8, dt);
      exprX = ease(exprX, targetExprX, 8, dt);

      // Look direction
      let lookX = pointerX * 2.4;
      let lookY = pointerY * 1.8 + (emotion === 'sad' ? 3 : 0);
      if (thinking) {
        lookX = Math.sin(t * 1.55) * 3.2 * motion;
        lookY = -2 + Math.sin(t * 1.05) * 1.2 * motion;
      } else if (listening) {
        lookX = Math.sin(t * 0.8) * 0.8 * motion;
        lookY = -0.5;
      } else if (speaking) {
        lookX = Math.sin(t * 0.9) * 1.4 * motion;
        lookY = 0;
      } else if (emotion === 'waiting_for_approval') {
        lookX = Math.sin(t * 1.1) * 1 * motion;
        lookY = -0.5;
      } else if (emotion === 'confused') {
        lookX = 1.4;
        lookY = -0.5;
      } else if (emotion === 'surprised') {
        lookX = 0;
        lookY = -1;
      } else if (emotion === 'angry') {
        lookX = 0;
        lookY = 1;
      } else if (sleeping) {
        lookX = 0;
        lookY = 1.5;
      }

      // Eyes
      const micPulse = listening ? smoothLevel * 0.09 : 0;
      const approvalPulse = emotion === 'waiting_for_approval' || activity === 'waiting_for_approval'
        ? Math.sin(t * 3.1) * 0.025 * motion
        : 0;
      let baseSy = exprY * effectiveOpen * (1 + micPulse + approvalPulse);
      let baseSx = exprX * (1 + micPulse * 0.5);
      let leftSy = baseSy;
      let rightSy = baseSy;
      let leftDy = lookY;
      let rightDy = lookY;
      if (emotion === 'confused') {
        rightSy *= 0.72;
        rightDy -= 2.2;
      }
      if (emotion === 'sad') {
        leftDy += 1.2;
        rightDy += 1.2;
      }
      if (sleeping) {
        leftDy += 0.6;
        rightDy += 0.6;
      }

      const openEyeOpacity = (1 - happyMix) * (sleeping || effectiveOpen < 0.04 ? 0.15 : 1);
      if (r.eyeLeftRef?.current) {
        r.eyeLeftRef.current.setAttribute(
          'transform',
          eyeTransform(94, 101, baseSx, Math.max(0.001, leftSy), lookX, leftDy)
        );
        r.eyeLeftRef.current.style.opacity = String(clamp(openEyeOpacity, 0, 1));
      }
      if (r.eyeRightRef?.current) {
        r.eyeRightRef.current.setAttribute(
          'transform',
          eyeTransform(146, 101, baseSx, Math.max(0.001, rightSy), lookX, rightDy)
        );
        r.eyeRightRef.current.style.opacity = String(clamp(openEyeOpacity, 0, 1));
      }

      const happyScale = 1 + (emotion === 'happy' ? Math.sin(t * 2.2) * 0.02 * motion : 0);
      const happyTransform = `translate(${(lookX * 0.45).toFixed(2)} ${(lookY * 0.45).toFixed(2)}) translate(120 102) scale(${happyScale.toFixed(3)}) translate(-120 -102)`;
      setTransform(r.happyLeftRef?.current, happyTransform);
      setTransform(r.happyRightRef?.current, happyTransform);
      setOpacity(r.happyLeftRef?.current, happyMix);
      setOpacity(r.happyRightRef?.current, happyMix);

      const closedMix = clamp((0.3 - effectiveOpen) / 0.26);
      const closedTransform = `translate(${(lookX * 0.35).toFixed(2)} ${(lookY * 0.35 + (sleeping ? 1 : 0)).toFixed(2)})`;
      setTransform(r.closedLeftRef?.current, closedTransform);
      setTransform(r.closedRightRef?.current, closedTransform);
      setOpacity(r.closedLeftRef?.current, closedMix);
      setOpacity(r.closedRightRef?.current, closedMix);

      // Brows
      const [leftBrow, rightBrow, browOpacity] = BROW_TRANSFORM[emotion] || BROW_TRANSFORM.neutral;
      const browOffset = sleeping ? 0 : 1;
      setTransform(
        r.browLeftRef?.current,
        `${leftBrow} translate(${(lookX * 0.25).toFixed(2)} ${(lookY * 0.25 * browOffset).toFixed(2)})`.trim()
      );
      setTransform(
        r.browRightRef?.current,
        `${rightBrow} translate(${(lookX * 0.25).toFixed(2)} ${(lookY * 0.25 * browOffset).toFixed(2)})`.trim()
      );
      setOpacity(r.browLeftRef?.current, browOpacity);
      setOpacity(r.browRightRef?.current, browOpacity);

      // Mouth: audio-amplitude driven while speaking, emotional otherwise.
      const lineEl = r.mouthLineRef?.current;
      const openEl = r.mouthOpenRef?.current;
      let openShape = false;
      let width = 6;
      let height = 2;
      if (speaking) {
        const targetOpen = clamp(smoothLevel * (0.75 + intensity * 0.35) + bandEnergy * 0.12);
        mouthOpen = ease(mouthOpen, targetOpen, targetOpen > mouthOpen ? 28 : 12, dt);
        if (mouthOpen > 0.035) {
          openShape = true;
          width = 5 + mouthOpen * 7 + bandEnergy * 1.4;
          height = 1.4 + mouthOpen * 15;
        }
      } else {
        mouthOpen = ease(mouthOpen, 0, 16, dt);
        if (emotion === 'surprised') {
          openShape = true;
          width = 4.8;
          height = 8.5;
        } else if (emotion === 'excited') {
          openShape = true;
          width = 8.5;
          height = 6;
        } else if (emotion === 'error') {
          openShape = false;
        }
      }

      if (openEl) {
        if (openShape) {
          const cy = 129;
          const d = `M ${(120 - width).toFixed(2)} ${cy} Q 120 ${(cy - height * 0.25).toFixed(2)} ${(120 + width).toFixed(2)} ${cy} Q 120 ${(cy + height).toFixed(2)} ${(120 - width).toFixed(2)} ${cy} Z`;
          openEl.setAttribute('d', d);
          openEl.style.opacity = '1';
        } else {
          openEl.style.opacity = '0';
        }
      }
      if (lineEl) {
        const line = MOUTH_LINES[emotion] || MOUTH_LINES.neutral;
        if (lineEl.getAttribute('d') !== line) lineEl.setAttribute('d', line);
        lineEl.style.opacity = openShape ? '0' : '1';
      }

      // Head / body motion
      let headTilt = Math.sin(t * 0.6) * 1.6 * motion + pointerX * 1.8 * motion;
      let headY = 0;
      let headX = 0;
      let bodyY = Math.sin(t * 1.2) * 0.9 * motion;
      let breathSpeed = 1.65;

      if (sleeping) {
        headTilt = 9 + Math.sin(t * 0.35) * 0.8 * motion;
        headY = 3;
        bodyY = Math.sin(t * 0.7) * 1.1 * motion;
        breathSpeed = 0.72;
      } else if (emotion === 'happy') {
        headTilt = -2 + Math.sin(t * 1.6) * 2.2 * motion;
        bodyY = -Math.abs(Math.sin(t * 2.4)) * 2.4 * motion;
      } else if (emotion === 'excited') {
        headTilt = Math.sin(t * 3.1) * 4 * motion;
        bodyY = -Math.abs(Math.sin(t * 5.2)) * 5.2 * motion;
        breathSpeed = 2.4;
      } else if (emotion === 'sad') {
        headTilt = 4.5;
        headY = 4;
        bodyY = Math.sin(t * 0.9) * 1.1 * motion;
        breathSpeed = 0.95;
      } else if (thinking) {
        headTilt = -4 + Math.sin(t * 0.8) * 1.3 * motion;
        headY = -1;
        bodyY = Math.sin(t * 1.3) * 0.9 * motion;
      } else if (listening) {
        headTilt = 2.6 + Math.sin(t * 0.9) * 1.0 * motion;
        bodyY = Math.sin(t * 1.5) * 0.9 * motion;
      } else if (emotion === 'confused') {
        headTilt = -7 + Math.sin(t * 1.1) * 1.2 * motion;
        headY = 1;
      } else if (emotion === 'surprised') {
        headY = -5 + Math.sin(t * 2.2) * 0.8 * motion;
        bodyY = -3 + Math.sin(t * 2.2) * 0.8 * motion;
        headTilt = 0;
      } else if (emotion === 'angry') {
        headTilt = Math.sin(t * 2.4) * 0.7 * motion;
        headX = Math.sin(t * 19) * 0.5 * motion;
        bodyY = Math.sin(t * 2.1) * 0.5 * motion;
      } else if (emotion === 'error') {
        headTilt = Math.sin(t * 7.5) * 1.3 * motion;
        headX = Math.sin(t * 11) * 1.1 * motion;
        bodyY = Math.sin(t * 5) * 0.5 * motion;
      } else if (emotion === 'waiting_for_approval' || activity === 'waiting_for_approval') {
        headTilt = -5 + Math.sin(t * 1.4) * 1.4 * motion;
        headY = 1;
        bodyY = Math.sin(t * 1.7) * 0.8 * motion;
      } else if (speaking) {
        headTilt = Math.sin(t * 1.2) * 1.8 * motion + pointerX * 1.2;
        bodyY = Math.sin(t * 1.8) * 1 * motion;
      }

      const breath = Math.sin(t * breathSpeed) * (sleeping ? 0.015 : 0.011) * motion;
      if (r.bodyRef?.current) {
        r.bodyRef.current.setAttribute(
          'transform',
          `translate(0 ${bodyY.toFixed(2)}) translate(120 248) scale(${(1 - breath * 0.3).toFixed(4)} ${(1 + breath).toFixed(4)}) translate(-120 -248)`
        );
      }
      if (r.headRef?.current) {
        setTransform(
          r.headRef.current,
          `translate(${headX.toFixed(2)} ${headY.toFixed(2)}) rotate(${headTilt.toFixed(2)} 120 160)`
        );
      }

      // Glow response
      const glowBoost = clamp(0.45 + intensity * 0.35 + smoothLevel * 0.35);
      if (r.faceGlowRef?.current) {
        r.faceGlowRef.current.style.opacity = (glowBoost * (sleeping ? 0.55 : 1)).toFixed(3);
      }
      if (r.antennaRef?.current) {
        r.antennaRef.current.style.opacity = (
          0.55 + 0.35 * Math.sin(t * (sleeping ? 1.1 : 2.4)) * motion + smoothLevel * 0.25
        ).toFixed(3);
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
  }, [refs, stateRef, audioLevelRef, bandsRef, pointerRef]);
}
