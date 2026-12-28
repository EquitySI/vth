import { useT } from "../i18n";
import { Icon } from "../../../design/primitives/icons";
import { pick } from "../tones";
import css from "../../../design/primitives/viewmetric.module.css";
import { formatSigned, formatValue, NO_VALUE, wayOf, type ViewFormatSpec, type ViewToneName } from "../../../design/primitives/viewformat";

// Metric, Progress and Gauge of a plugin's view (PLG-49): single numbers, written by the host. A tone is never only a colour:
// up and down carry a sign and an arrow, a warning carries its icon, a gauge says the name of its zone, and a figure that is out of
// range says so in words.

const TONE_WORD: Record<ViewToneName, string> = { default: "Normal", muted: "Muted", accent: "Accent", up: "Good", down: "Bad", warn: "Warning", info: "Info" };

function ToneMark({ tone }: { tone: ViewToneName | undefined }) {
  const t = useT();
  if (tone === "up" || tone === "down") {
    return (
      <>
        <Icon name={tone === "up" ? "arrowUp" : "arrowDown"} size={14} />
        <span className={css.hidden}>{`${tone === "up" ? t("Up") : t("Down")}. `}</span>
      </>
    );
  }
  if (tone === "warn") {
    return (
      <>
        <Icon name="alert" size={14} />
        <span className={css.hidden}>{`${t("Warning")}. `}</span>
      </>
    );
  }
  return null;
}

export interface ViewMetricProps {
  label: string;
  /** `null`: there is no value, and "-" is drawn. */
  value: number | null;
  format?: ViewFormatSpec | undefined;
  /** A change against before: written with its sign and an arrow, up or down by its sign. */
  delta?: number | undefined;
  deltaFormat?: ViewFormatSpec | undefined;
  tone?: ViewToneName | undefined;
  note?: string | undefined;
}

export function ViewMetric({ label, value, format, delta, deltaFormat, tone, note }: ViewMetricProps) {
  const t = useT();
  const way = wayOf(delta);
  const text = formatValue(value, format);
  return (
    <dl className={css.metric}>
      <dt className={css.label} title={label} translate="no">
        {label}
      </dt>
      <dd className={css.value} data-tone={tone} data-none={value === null || undefined} title={text} aria-label={value === null ? `${label}: ${t("no value")}` : undefined}>
        <ToneMark tone={tone} />
        <span className={css.figure}>{text}</span>
      </dd>
      {delta === undefined ? null : (
        <dd className={css.delta} data-way={way}>
          {way === "flat" ? null : <Icon name={way === "up" ? "arrowUp" : "arrowDown"} size={14} />}
          <span className={css.hidden}>{`${way === "up" ? t("Up") : way === "down" ? t("Down") : t("Unchanged")} `}</span>
          {formatSigned(delta, deltaFormat ?? format)}
        </dd>
      )}
      {note ? (
        <dd className={css.note} translate="no">
          {note}
        </dd>
      ) : null}
    </dl>
  );
}

export interface ViewProgressProps {
  label: string;
  value: number;
  max?: number | undefined;
  format?: ViewFormatSpec | undefined;
  tone?: ViewToneName | undefined;
  note?: string | undefined;
}

export function ViewProgress({ label, value, max = 100, format, tone, note }: ViewProgressProps) {
  const t = useT();
  const over = value > max;
  const share = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  const text =
    format?.as === "percent" && max === 100 ? formatValue(value, format) : t("{} of {}", formatValue(value, format), formatValue(max, format));
  const spoken = over ? t("{}, over the maximum", text) : text;
  return (
    <div className={css.progress}>
      <div className={css.progressHead}>
        <span className={css.label} title={label} translate="no">
          {label}
        </span>
        <span className={css.progressText}>
          <ToneMark tone={tone} />
          {over ? <span className={css.over}>{t("Over")}</span> : null}
          {text}
        </span>
      </div>
      <div className={css.track} role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={Math.min(value, max)} aria-valuetext={spoken} data-tone={tone}>
        <span className={css.fill} data-over={over || undefined} style={{ width: `${share * 100}%` }} />
      </div>
      {note ? (
        <span className={css.note} translate="no">
          {note}
        </span>
      ) : null}
    </div>
  );
}

export interface ViewGaugeZone {
  /** The zone ends here (and starts where the one before ends, or at `min`). */
  to: number;
  tone: ViewToneName;
}

export interface ViewGaugeProps {
  label: string;
  value: number | null;
  min?: number | undefined;
  max: number;
  zones?: readonly ViewGaugeZone[] | undefined;
  format?: ViewFormatSpec | undefined;
}

const CX = 60;
const CY = 58;
const RADIUS = 46;

function point(share: number, radius = RADIUS): { x: number; y: number } {
  const angle = Math.PI * (1 - share);
  return { x: CX + radius * Math.cos(angle), y: CY - radius * Math.sin(angle) };
}

function arc(from: number, to: number): string {
  const a = point(from);
  const b = point(to);
  return `M${a.x.toFixed(2)} ${a.y.toFixed(2)} A${RADIUS} ${RADIUS} 0 0 1 ${b.x.toFixed(2)} ${b.y.toFixed(2)}`;
}

const TONE_STROKE: Record<ViewToneName, string> = {
  default: "var(--color-border-strong)",
  muted: "var(--color-border-default)",
  accent: "var(--color-status-info-fill)",
  up: "var(--color-status-success-fill)",
  down: "var(--color-status-danger-fill)",
  warn: "var(--color-status-warning-fill)",
  info: "var(--color-status-info-fill)",
};

export function ViewGauge({ label, value, min = 0, max, zones, format }: ViewGaugeProps) {
  const t = useT();
  const span = max - min || 1;
  const share = (v: number) => Math.max(0, Math.min(1, (v - min) / span));
  const bands = (zones ?? []).map((zone, at, all) => ({ tone: zone.tone, from: share(all[at - 1]?.to ?? min), to: share(zone.to) })).filter((band) => band.to > band.from);
  const out = value === null ? null : value < min ? "below" : value > max ? "above" : null;
  const at = value === null ? null : share(value);
  const zone = value === null ? undefined : (zones ?? []).find((z) => value <= z.to) ?? zones?.[zones.length - 1];
  const words =
    value === null
      ? t("No value")
      : out === "below"
        ? t("Below the minimum ({})", formatValue(min, format))
        : out === "above"
          ? t("Above the maximum ({})", formatValue(max, format))
          : zone
            ? t("{} zone", t(pick(TONE_WORD, zone.tone, TONE_WORD.default)))
            : "";
  const text = formatValue(value, format);
  const needle = at === null ? null : point(at, RADIUS - 6);
  return (
    <div className={css.gauge}>
      <span className={css.label} title={label} translate="no">
        {label}
      </span>
      {/* A meter needs a value (aria-valuenow is required): with none, the dial is a picture with a name that says so. */}
      <div
        className={css.dial}
        {...(value === null
          ? { role: "img", "aria-label": `${label}: ${t("No value")}` }
          : { role: "meter", "aria-label": label, "aria-valuemin": min, "aria-valuemax": max, "aria-valuenow": Math.max(min, Math.min(max, value)), "aria-valuetext": `${text}. ${words}` })}
      >
        <svg viewBox="0 0 120 70" className={css.dialSvg} aria-hidden="true" focusable="false">
          <path d={arc(0, 1)} className={css.arc} style={{ stroke: "var(--color-border-default)" }} />
          {bands.map((band) => (
            <path key={`${band.from}:${band.to}`} d={arc(band.from, band.to)} className={css.arc} style={{ stroke: pick(TONE_STROKE, band.tone, TONE_STROKE.default) }} data-tone={band.tone} />
          ))}
          {bands.slice(1).map((band) => {
            const a = point(band.from, RADIUS - 7);
            const b = point(band.from, RADIUS + 7);
            return <line key={`t${band.from}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={css.edge} />;
          })}
          {needle ? <line x1={CX} y1={CY} x2={needle.x} y2={needle.y} className={css.needle} /> : null}
          <circle cx={CX} cy={CY} r="3.5" className={css.hub} />
          <text x={CX - RADIUS} y={CY + 10} className={css.end} textAnchor="middle">
            {formatValue(min, format)}
          </text>
          <text x={CX + RADIUS} y={CY + 10} className={css.end} textAnchor="middle">
            {formatValue(max, format)}
          </text>
        </svg>
        <span className={css.reading} data-none={value === null || undefined}>
          {text}
        </span>
      </div>
      <span className={css.zone} data-out={out ?? undefined}>
        {zone && out === null ? <ToneMark tone={zone.tone === "default" ? undefined : zone.tone} /> : null}
        {words}
      </span>
    </div>
  );
}

export { NO_VALUE };
