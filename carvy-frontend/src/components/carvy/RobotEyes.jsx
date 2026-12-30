export default function RobotEyes({ refs }) {
  return (
    <g className="robot-eyes">
      <path
        ref={refs.browLeftRef}
        className="robot-brow"
        d="M 82 83 Q 94 79 106 83"
      />
      <path
        ref={refs.browRightRef}
        className="robot-brow"
        d="M 134 83 Q 146 79 158 83"
      />

      <g ref={refs.eyeLeftRef} className="robot-eye-open">
        <ellipse className="robot-eye-halo" cx="94" cy="101" rx="19" ry="21" filter="url(#carvyGlow)" />
        <ellipse className="robot-eye-core" cx="94" cy="101" rx="13" ry="16" />
        <ellipse className="robot-eye-shine" cx="89" cy="94" rx="4.2" ry="5.6" />
        <circle className="robot-eye-spark" cx="99" cy="108" r="2" />
      </g>
      <g ref={refs.eyeRightRef} className="robot-eye-open">
        <ellipse className="robot-eye-halo" cx="146" cy="101" rx="19" ry="21" filter="url(#carvyGlow)" />
        <ellipse className="robot-eye-core" cx="146" cy="101" rx="13" ry="16" />
        <ellipse className="robot-eye-shine" cx="141" cy="94" rx="4.2" ry="5.6" />
        <circle className="robot-eye-spark" cx="151" cy="108" r="2" />
      </g>

      <path
        ref={refs.happyLeftRef}
        className="robot-eye-happy"
        d="M 81 104 Q 94 89 107 104"
      />
      <path
        ref={refs.happyRightRef}
        className="robot-eye-happy"
        d="M 133 104 Q 146 89 159 104"
      />

      <g ref={refs.closedLeftRef} className="robot-eye-closed">
        <path className="robot-eyelid" d="M 80 100 Q 94 111 108 100" />
        <path className="robot-eyelash" d="M 84 104 L 80 108" />
        <path className="robot-eyelash" d="M 104 104 L 108 108" />
      </g>
      <g ref={refs.closedRightRef} className="robot-eye-closed">
        <path className="robot-eyelid" d="M 132 100 Q 146 111 160 100" />
        <path className="robot-eyelash" d="M 136 104 L 132 108" />
        <path className="robot-eyelash" d="M 156 104 L 160 108" />
      </g>
    </g>
  );
}
