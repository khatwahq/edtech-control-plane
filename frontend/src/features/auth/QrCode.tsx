/** Draws the server's QR matrix ("0"/"1" rows) as one SVG path: no image request, no inline HTML, CSP-friendly. */
export function QrCode({ rows, label }: { rows: string[]; label: string }) {
  const size = rows.length;
  let path = "";
  rows.forEach((row, y) => {
    for (let x = 0; x < row.length; x += 1) if (row[x] === "1") path += `M${x} ${y}h1v1h-1z`;
  });
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${size} ${size}`}
      className="mx-auto h-48 w-48"
      shapeRendering="crispEdges"
    >
      {/* Drawn white, not bg-white: dark mode repaints that class, and black modules on dark cannot be scanned. */}
      <rect width={size} height={size} fill="white" />
      <path d={path} fill="black" />
    </svg>
  );
}
