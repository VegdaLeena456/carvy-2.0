import { useEffect, useMemo, useRef, useState } from 'react';
import {
  clampIntensity,
  normalizeActivity,
  normalizeEmotion,
} from '../../lib/carvyEmotion';
import {
  ORB_PALETTES,
  orbCssRgb,
  resolveOrbVisual,
} from '../../lib/orbPalettes';
import { createRobotScene } from './robotScene';
import './carvy.css';
import './robot3d.css';

export default function CarvyRobot({
  emotion = 'neutral',
  activity = 'idle',
  intensity = 0.5,
  listeningEnabled = true,
  audioLevelRef,
  bandsRef,
  onClick,
  size = 175,
}) {
  const safeEmotion = normalizeEmotion(emotion);
  const safeActivity = normalizeActivity(activity);
  const safeIntensity = clampIntensity(intensity);
  const visual = resolveOrbVisual(safeActivity, safeEmotion);
  const base = ORB_PALETTES[visual.palette] || ORB_PALETTES.idle;
  const soft = [246, 185, 138];
  const palette = visual.state === 'error' || safeEmotion === 'angry'
    ? { ...base, c1: soft, c2: soft, c3: soft, c4: soft }
    : base;
  const sleeping = visual.state === 'sleeping';
  const thinking = visual.state === 'thinking';
  const waiting = visual.state === 'waiting_for_approval';
  const errorState = visual.state === 'error';

  const containerRef = useRef(null);
  const apiRef = useRef(null);
  const targetRef = useRef(null);
  const [webglFailed, setWebglFailed] = useState(false);

  targetRef.current = {
    activity: safeActivity,
    emotion: safeEmotion,
    intensity: safeIntensity,
  };

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;

    let canvas;
    let api;
    try {
      canvas = document.createElement('canvas');
      canvas.className = 'carvy-robot-canvas';
      canvas.setAttribute('aria-hidden', 'true');
      container.appendChild(canvas);
      api = createRobotScene(canvas, { size });
      api.setAudioRefs(audioLevelRef, bandsRef);
      api.setTarget(targetRef.current, true);
      apiRef.current = api;
      setWebglFailed(false);
    } catch (error) {
      canvas?.remove();
      api?.dispose?.();
      apiRef.current = null;
      setWebglFailed(true);
      console.warn('Carvy 3D renderer unavailable; using fallback.', error);
      return undefined;
    }

    return () => {
      apiRef.current = null;
      api.dispose();
      canvas.remove();
    };
  }, [size]);

  useEffect(() => {
    apiRef.current?.setAudioRefs(audioLevelRef, bandsRef);
  }, [audioLevelRef, bandsRef]);

  useEffect(() => {
    apiRef.current?.setTarget(targetRef.current);
  }, [safeActivity, safeEmotion, safeIntensity]);

  const style = useMemo(
    () => ({
      width: `${size}px`,
      height: `${size}px`,
      '--robot-scale': size / 175,
      '--orb-c1': orbCssRgb(palette.c1),
      '--orb-c4': orbCssRgb(palette.c4),
      '--orb-glow': orbCssRgb(palette.c1, 0.62),
      '--orb-aura': orbCssRgb(palette.c1, 0.28),
      '--orb-aura-strong': orbCssRgb(palette.c1, 0.42),
      '--orb-ring': orbCssRgb(palette.c4, 0.55),
      '--eye': orbCssRgb(palette.c1),
      '--eye-core': orbCssRgb([245, 253, 255]),
      '--eye-glow': orbCssRgb(palette.c1, 0.6),
      '--accent': orbCssRgb(palette.c4),
      '--mouth': orbCssRgb(palette.c4),
      '--aura': orbCssRgb(palette.c1, 0.25),
      '--rim': orbCssRgb(palette.c3, 0.55),
      '--lid': orbCssRgb(palette.c1),
    }),
    [palette, size]
  );

  const label = sleeping
    ? 'Carvy is sleeping — click to wake'
    : safeActivity === 'listening'
      ? 'Click to stop listening'
      : thinking || safeActivity === 'speaking' || safeActivity === 'executing'
        ? 'Click to interrupt'
        : listeningEnabled
          ? 'Listening — click to pause listening'
          : 'Listening paused — click to resume listening';

  const activate = () => {
    apiRef.current?.poke();
    onClick?.();
  };

  const handlePointerMove = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const x = ((event.clientX - box.left) / box.width) * 2 - 1;
    const y = ((event.clientY - box.top) / box.height) * 2 - 1;
    apiRef.current?.setPointer(x, y);
  };

  const resetPointer = () => {
    apiRef.current?.setPointer(0, 0);
  };

  return (
    <div
      className={`carvy-robot no-drag orb-state-${visual.state} emotion-${safeEmotion} activity-${safeActivity} ${
        sleeping ? 'is-sleeping' : ''
      } ${sleeping || listeningEnabled ? '' : 'listening-paused'}`}
      style={{ ...style, WebkitAppRegion: 'no-drag' }}
      role="button"
      tabIndex={0}
      title={label}
      aria-label={label}
      data-state={visual.state}
      onClick={activate}
      onPointerMove={handlePointerMove}
      onPointerLeave={resetPointer}
      onKeyDown={(event) => {
        if (
          !event.ctrlKey &&
          !event.metaKey &&
          !event.altKey &&
          (event.key === 'Enter' || event.key === ' ')
        ) {
          event.preventDefault();
          event.stopPropagation();
          activate();
        }
      }}
    >
      <div className="carvy-aura" aria-hidden="true" />
      <div ref={containerRef} className="carvy-robot-stage" aria-hidden="true">
        {webglFailed && (
          <div className="carvy-robot-fallback">
            <span className="fallback-antenna" />
            <div className="fallback-head">
              <div className="fallback-screen">
                <span />
                <span />
                <i />
              </div>
            </div>
            <div className="fallback-body" />
          </div>
        )}
      </div>

      {sleeping && (
        <div className="carvy-zzz" aria-hidden="true">
          <span className="carvy-z carvy-z-1">z</span>
          <span className="carvy-z carvy-z-2">z</span>
          <span className="carvy-z carvy-z-3">Z</span>
          <span className="carvy-z carvy-z-4">z</span>
        </div>
      )}

      {waiting && <div className="carvy-approval-ring" aria-hidden="true" />}
      {errorState && (
        <div className="carvy-error-mark" aria-hidden="true">
          !
        </div>
      )}
    </div>
  );
}