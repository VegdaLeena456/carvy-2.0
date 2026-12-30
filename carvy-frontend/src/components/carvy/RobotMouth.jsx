export default function RobotMouth({ refs }) {
  return (
    <g className="robot-mouth">
      <path
        ref={refs.mouthLineRef}
        className="robot-mouth-line"
        d="M 111 130 Q 120 135 129 130"
      />
      <path
        ref={refs.mouthOpenRef}
        className="robot-mouth-open"
        d="M 114 128 Q 120 129 126 128 Q 120 130 114 128 Z"
      />
    </g>
  );
}
