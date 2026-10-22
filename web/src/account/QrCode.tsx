import qrcode from "qrcode-generator";
import { useMemo } from "react";

/** A QR code drawn as SVG squares: no HTML from a library is inserted. */
export function QrCode({ text, label, size = 176 }: { text: string; label: string; size?: number }) {
  const cells = useMemo(() => {
    const qr = qrcode(0, "M");
    qr.addData(text);
    qr.make();
    const count = qr.getModuleCount();
    const dark: [number, number][] = [];
    for (let row = 0; row < count; row += 1) {
      for (let col = 0; col < count; col += 1) if (qr.isDark(row, col)) dark.push([col, row]);
    }
    return { count, dark };
  }, [text]);
  const quiet = 4;
  const total = cells.count + quiet * 2;
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${String(total)} ${String(total)}`}
      width={size}
      height={size}
      shapeRendering="crispEdges"
      className="rounded-md"
    >
      <rect width={total} height={total} fill="#fff" />
      <path
        fill="#000"
        d={cells.dark.map(([x, y]) => `M${String(x + quiet)} ${String(y + quiet)}h1v1h-1z`).join("")}
      />
    </svg>
  );
}
