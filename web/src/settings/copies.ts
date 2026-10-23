/** "every day", "every 6 hours"… for an interval in hours (0: off). */
export function every(hours: number): string {
  if (hours <= 0) return "Off";
  if (hours === 24) return "Every day";
  if (hours === 168) return "Every week";
  if (hours % 24 === 0) return `Every ${String(hours / 24)} days`;
  return `Every ${String(hours)} hours`;
}

export function size(bytes: number): string {
  if (bytes < 1024) return `${String(bytes)} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
