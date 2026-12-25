/**
 * The mark: a P made of a rack and a card. The white upright is the rack, the yellow bowl is a card sliding into its
 * slot. Same drawing as public/icon.svg; without `tile` it stands directly on the green frame.
 */
export function Mark({size = 32, tile = true, className}: {size?: number; tile?: boolean; className?: string}) {
  return (
    <svg
      className={className}
      width={tile ? size : (size * 17) / 20}
      height={size}
      viewBox={tile ? "0 0 32 32" : "8 6 17 20"}
      aria-hidden
      focusable="false"
    >
      {tile && <rect width="32" height="32" rx="7" fill="#12251e" />}
      <path className="mark-rack" d="M8 6h5.4v20H8z" fill={tile ? "#f4f8f4" : "currentColor"} />
      <path
        className="mark-card"
        fillRule="evenodd"
        d="M14.8 6H19a6.2 6.2 0 0 1 0 12.4h-4.2zM14.8 10.6v3.2H19a1.6 1.6 0 0 0 0-3.2z"
        fill="#f2b92b"
      />
    </svg>
  );
}
