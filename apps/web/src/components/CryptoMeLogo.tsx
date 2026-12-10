import { useId } from "react";

interface CryptoMeLogoProps {
  size?: number;
  showWordmark?: boolean;
  compact?: boolean;
  onClick?: () => void;
  title?: string;
}

export function CryptoMeLogo({
  size = 28,
  showWordmark = true,
  compact = false,
  onClick,
  title,
}: CryptoMeLogoProps) {
  const uid = useId();
  const bgId = `${uid}-bg`;
  const glowId = `${uid}-glow`;
  const cId = `${uid}-c`;
  const arcId = `${uid}-arc`;
  const irisId = `${uid}-iris`;
  const starId = `${uid}-star`;

  const content = (
    <>
      <svg
        width={size}
        height={size}
        viewBox="0 0 64 64"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        style={{ flexShrink: 0, display: "block" }}
        aria-label="CryptoMe Orbit Eye Logo"
      >
        <defs>
          <linearGradient id={bgId} x1="8" y1="4" x2="56" y2="60" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#181c22" />
            <stop offset="100%" stopColor="#0a0c0f" />
          </linearGradient>
          <radialGradient
            id={glowId}
            cx="0"
            cy="0"
            r="1"
            gradientUnits="userSpaceOnUse"
            gradientTransform="translate(43 32) rotate(90) scale(24)"
          >
            <stop offset="0%" stopColor="#10b981" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#10b981" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={cId} x1="12" y1="12" x2="46" y2="52" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="100%" stopColor="#cbd5e1" />
          </linearGradient>
          <linearGradient id={arcId} x1="22" y1="22" x2="46" y2="42" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#059669" stopOpacity="0.45" />
            <stop offset="100%" stopColor="#34d399" stopOpacity="0.95" />
          </linearGradient>
          <radialGradient
            id={irisId}
            cx="0"
            cy="0"
            r="1"
            gradientUnits="userSpaceOnUse"
            gradientTransform="translate(43.5 32) rotate(90) scale(6.8)"
          >
            <stop offset="0%" stopColor="#34d399" />
            <stop offset="100%" stopColor="#059669" />
          </radialGradient>
          <linearGradient id={starId} x1="38" y1="27" x2="49" y2="37" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="100%" stopColor="#d1fae5" />
          </linearGradient>
        </defs>
        <rect width="64" height="64" rx="15.5" fill={`url(#${bgId})`} />
        <rect width="64" height="64" rx="15.5" fill={`url(#${glowId})`} />
        <rect x="2" y="2" width="60" height="60" rx="13.5" stroke="#ffffff" strokeOpacity="0.09" strokeWidth="1" />
        {/* Sculpted outer orbital crescent */}
        <path
          d="M47.5 18.2A21 21 0 1 0 47.5 45.8A15.6 15.6 0 1 1 47.5 18.2Z"
          fill={`url(#${cId})`}
        />
        {/* Converging emerald optical arc */}
        <path
          d="M45.8 23.6A11.8 11.8 0 1 0 45.8 40.4A8.8 8.8 0 1 1 45.8 23.6Z"
          fill={`url(#${arcId})`}
        />
        {/* Emerald iris & personal alpha star pupil */}
        <circle cx="43.5" cy="32" r="6.4" fill={`url(#${irisId})`} />
        <path
          d="M43.5 26.8C44 30.2 45.3 31.5 48.7 32C45.3 32.5 44 33.8 43.5 37.2C43 33.8 41.7 32.5 38.3 32C41.7 31.5 43 30.2 43.5 26.8Z"
          fill={`url(#${starId})`}
        />
      </svg>

      {showWordmark && (
        <div
          style={{
            minWidth: 0,
            lineHeight: 1.1,
            fontSize: compact ? 15 : 17,
            fontWeight: 700,
            letterSpacing: "-0.025em",
            color: "var(--ink)",
            whiteSpace: "nowrap",
          }}
        >
          Cryp<span style={{ color: "#10b981" }}>to</span>
          <span style={{ color: "#137a4b" }}>Me</span>
        </div>
      )}
    </>
  );

  const sharedStyle = {
    display: "inline-flex",
    alignItems: "center",
    gap: compact ? 8 : 10,
    minWidth: 0,
  } as const;

  if (onClick) {
    return (
      <button
        type="button"
        onClick={onClick}
        title={title}
        aria-label={title || "CryptoMe"}
        style={{
          ...sharedStyle,
          border: "none",
          background: "transparent",
          padding: 0,
          margin: 0,
          textAlign: "left",
          cursor: "pointer",
        }}
      >
        {content}
      </button>
    );
  }

  return (
    <div title={title} style={sharedStyle}>
      {content}
    </div>
  );
}
