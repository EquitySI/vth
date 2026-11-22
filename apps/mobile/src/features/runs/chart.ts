// Chart math and path utilities (Spec 30 Section 6.10.4)

export function reducePoints<T>(
  points: T[],
  maxPoints: number,
  getValue: (p: T) => number | null = (p: any) =>
    typeof p === "number" ? p : p?.y ?? p?.equity ?? null
): T[] {
  if (points.length <= maxPoints || maxPoints < 4) {
    return points;
  }
  const bucketCount = Math.floor(maxPoints / 4);
  if (bucketCount < 1) return points;

  const bucketSize = points.length / bucketCount;
  const selectedIndices = new Set<number>();

  for (let b = 0; b < bucketCount; b++) {
    const startIdx = Math.floor(b * bucketSize);
    const endIdx = Math.min(points.length, Math.floor((b + 1) * bucketSize));
    if (startIdx >= endIdx) continue;

    // First and last in bucket
    selectedIndices.add(startIdx);
    selectedIndices.add(endIdx - 1);

    // Min and Max in bucket
    let minIdx = startIdx;
    let maxIdx = startIdx;
    let minVal = getValue(points[startIdx]);
    let maxVal = minVal;

    for (let i = startIdx + 1; i < endIdx; i++) {
      const val = getValue(points[i]);
      if (val !== null && !isNaN(val)) {
        if (minVal === null || isNaN(minVal) || val < minVal) {
          minVal = val;
          minIdx = i;
        }
        if (maxVal === null || isNaN(maxVal) || val > maxVal) {
          maxVal = val;
          maxIdx = i;
        }
      }
    }
    selectedIndices.add(minIdx);
    selectedIndices.add(maxIdx);
  }

  return Array.from(selectedIndices)
    .sort((a, b) => a - b)
    .map((idx) => points[idx]);
}

export interface YScaleResult {
  min: number;
  max: number;
  scale: (val: number | null | undefined) => number;
}

export function computeYScale(
  values: (number | null | undefined)[],
  height: number,
  paddingPct = 0.05
): YScaleResult {
  const valid = values.filter(
    (v): v is number => v !== null && v !== undefined && !isNaN(Number(v))
  );

  if (valid.length === 0) {
    return {
      min: 0,
      max: 1,
      scale: () => height / 2,
    };
  }

  const rawMin = Math.min(...valid);
  const rawMax = Math.max(...valid);

  let min: number;
  let max: number;

  if (rawMin === rawMax) {
    if (rawMin === 0) {
      min = -1;
      max = 1;
    } else {
      const pad = Math.abs(rawMin) * 0.01;
      min = rawMin - pad;
      max = rawMax + pad;
    }
  } else {
    const range = rawMax - rawMin;
    const pad = range * paddingPct;
    min = rawMin - pad;
    max = rawMax + pad;
  }

  const range = max - min;
  const scale = (val: number | null | undefined) => {
    if (val === null || val === undefined || isNaN(Number(val))) return height;
    if (range === 0) return height / 2;
    // In SVG, higher values have lower y coordinates (top of screen)
    return height - ((Number(val) - min) / range) * height;
  };

  return { min, max, scale };
}

export interface XScaleResult {
  minTime: number;
  maxTime: number;
  scale: (isoOrMs: string | number) => number;
}

export function computeXScale(
  timestamps: (string | number)[],
  width: number
): XScaleResult {
  const times = timestamps.map((t) =>
    typeof t === "number" ? t : new Date(t).getTime()
  );
  const validTimes = times.filter((t) => !isNaN(t));

  if (validTimes.length === 0) {
    return {
      minTime: 0,
      maxTime: 1,
      scale: () => width / 2,
    };
  }

  const minTime = Math.min(...validTimes);
  const maxTime = Math.max(...validTimes);
  const range = maxTime - minTime;

  const scale = (isoOrMs: string | number) => {
    const ms = typeof isoOrMs === "number" ? isoOrMs : new Date(isoOrMs).getTime();
    if (isNaN(ms) || range === 0) return width / 2;
    return ((ms - minTime) / range) * width;
  };

  return { minTime, maxTime, scale };
}

export function findNearestIndex(
  x: number,
  timestamps: (string | number)[],
  width: number
): number {
  if (timestamps.length === 0) return -1;
  if (timestamps.length === 1) return 0;

  const { scale } = computeXScale(timestamps, width);
  let bestIdx = 0;
  let bestDist = Infinity;

  for (let i = 0; i < timestamps.length; i++) {
    const posX = scale(timestamps[i]);
    const dist = Math.abs(posX - x);
    if (dist < bestDist) {
      bestDist = dist;
      bestIdx = i;
    }
  }

  return bestIdx;
}

export function buildLinePath(
  points: { x: number; y: number | null }[]
): string {
  let path = "";
  let inSegment = false;

  for (let i = 0; i < points.length; i++) {
    const p = points[i];
    if (p.y === null || isNaN(p.y)) {
      inSegment = false;
    } else {
      const xStr = p.x.toFixed(2);
      const yStr = p.y.toFixed(2);
      if (!inSegment) {
        path += `M ${xStr} ${yStr}`;
        inSegment = true;
      } else {
        path += ` L ${xStr} ${yStr}`;
      }
    }
  }

  return path;
}

export function buildAreaPath(
  points: { x: number; y: number | null }[],
  zeroY: number
): string {
  let path = "";
  let segmentStart: { x: number; y: number } | null = null;
  let lastPoint: { x: number; y: number } | null = null;

  for (let i = 0; i < points.length; i++) {
    const p = points[i];
    if (p.y === null || isNaN(p.y)) {
      if (segmentStart && lastPoint) {
        path += ` L ${lastPoint.x.toFixed(2)} ${zeroY.toFixed(2)} L ${segmentStart.x.toFixed(2)} ${zeroY.toFixed(2)} Z `;
        segmentStart = null;
        lastPoint = null;
      }
    } else {
      if (!segmentStart) {
        segmentStart = { x: p.x, y: p.y };
        path += `M ${p.x.toFixed(2)} ${zeroY.toFixed(2)} L ${p.x.toFixed(2)} ${p.y.toFixed(2)}`;
      } else {
        path += ` L ${p.x.toFixed(2)} ${p.y.toFixed(2)}`;
      }
      lastPoint = { x: p.x, y: p.y };
    }
  }

  if (segmentStart && lastPoint) {
    path += ` L ${lastPoint.x.toFixed(2)} ${zeroY.toFixed(2)} L ${segmentStart.x.toFixed(2)} ${zeroY.toFixed(2)} Z`;
  }

  return path;
}
