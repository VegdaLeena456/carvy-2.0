import RobotEyes from './RobotEyes';
import RobotMouth from './RobotMouth';

export default function RobotFace({ refs }) {
  return (
    <g ref={refs.headRef} className="robot-head">
      <line className="robot-antenna-stem" x1="120" y1="41" x2="120" y2="24" />
      <circle
        ref={refs.antennaRef}
        className="robot-antenna-bulb"
        cx="120"
        cy="21"
        r="6"
        filter="url(#carvyGlow)"
      />
      <circle className="robot-antenna-core" cx="120" cy="21" r="3" />

      <rect className="robot-ear" x="27" y="88" width="20" height="36" rx="10" />
      <rect className="robot-ear" x="193" y="88" width="20" height="36" rx="10" />
      <rect className="robot-ear-glow" x="31" y="98" width="4" height="16" rx="2" />
      <rect className="robot-ear-glow" x="205" y="98" width="4" height="16" rx="2" />

      <rect className="robot-head-shadow" x="42" y="44" width="156" height="124" rx="52" />
      <rect className="robot-head-shell" x="42" y="40" width="156" height="124" rx="52" />
      <path
        className="robot-head-highlight"
        d="M 67 53 Q 120 42 173 53"
      />
      <path
        className="robot-head-rim"
        d="M 56 150 Q 120 169 184 150"
      />

      <rect className="robot-face-screen" x="58" y="62" width="124" height="88" rx="36" />
      <rect className="robot-face-rim" x="58" y="62" width="124" height="88" rx="36" />
      <ellipse
        ref={refs.faceGlowRef}
        className="robot-face-glow"
        cx="120"
        cy="103"
        rx="54"
        ry="38"
      />
      <path className="robot-face-glare" d="M 77 72 Q 94 64 112 65" />

      <RobotEyes refs={refs} />
      <RobotMouth refs={refs} />
    </g>
  );
}
