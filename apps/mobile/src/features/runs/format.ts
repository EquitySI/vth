// Format utilities (Spec 30 Section 6.9)

export function formatPercent(value: number | null | undefined, withSign = false): string {
  if (value === null || value === undefined || isNaN(value)) return "-";
  const pct = value * 100;
  const formatted = pct.toFixed(2) + "%";
  if (withSign && pct > 0) return "+" + formatted;
  return formatted;
}

export function formatRatio(value: number | null | undefined): string {
  if (value === null || value === undefined || isNaN(value)) return "-";
  return value.toFixed(2);
}

export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || isNaN(value)) return "-";
  return Math.round(value).toLocaleString("en-US");
}

export function formatMoney(value: number | null | undefined): string {
  if (value === null || value === undefined || isNaN(value)) return "-";
  return value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function formatTime(isoString: string | null | undefined): string {
  if (!isoString) return "-";
  try {
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return "-";
    const pad = (n: number) => String(n).padStart(2, "0");
    const year = d.getFullYear();
    const month = pad(d.getMonth() + 1);
    const day = pad(d.getDate());
    const hours = pad(d.getHours());
    const minutes = pad(d.getMinutes());
    return `${year}-${month}-${day} ${hours}:${minutes}`;
  } catch {
    return "-";
  }
}
