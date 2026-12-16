/** The view of a worker plugin, `vth.view.v1` (Spec 41 section 8.8): the validator of the host page.
 *
 *  A worker plugin has no document: it sends a tree with `vth.view.render(tree)` and the host draws it with its own
 *  components. The one source of truth is `vector_trading/extensions/vth-view.schema.json`; `./vth-view.schema.json` is a
 *  byte-equal copy (the web build sees only `web/`), and a test fails on any difference. This file interprets it as
 *  `vector_trading/extensions/view.py` does, and a shared corpus of trees keeps the two in agreement. Pure: no DOM, no
 *  network, no clock. */

import schemaFile from "./vth-view.schema.json";

type Schema = Record<string, unknown>;
type Json = unknown;

const SCHEMA = schemaFile as unknown as Schema & {
  $defs: Record<string, Schema>;
  "x-vth-caps": Record<ViewCap, number>;
  "x-vth-rate": { updatesPerSecond: number };
  "x-vth-timing-ms": { ping: number; watchdog: number; slowStart: number; stale: number; noAnswer: number };
  "x-vth-groups": Record<string, string[]>;
  "x-vth-controls": string[];
  "x-vth-containers": string[];
  "x-vth-url-words": { contains: string[]; words: string[] };
};

export type ViewCap = "depth" | "nodes" | "string" | "points" | "series" | "options" | "rows" | "columns" | "tabs" | "zones" | "bytes" | "nesting";

/** The name of the view contract. */
export const VIEW_SCHEMA = SCHEMA.title as string;
/** The caps of a tree: depth 12, 2000 nodes, a string of 2000, 5000 points, 16 series, 40 options, 1000 rows, 12 columns,
 *  16 tabs, 8 zones, 512 KB of compact JSON and lists or objects nested at most 64 deep. */
export const VIEW_CAPS: Readonly<Record<ViewCap, number>> = SCHEMA["x-vth-caps"];
/** At most this many `view.render` calls in one second, per plugin. */
export const VIEW_UPDATES_PER_SECOND = SCHEMA["x-vth-rate"].updatesPerSecond;
/** The times of a worker plugin's frame: the host pings every 5 s and ends a worker silent for 10 s; slow after 6 s,
 *  stale after 40 s, a control shows No answer after 3 s. */
export const VIEW_TIMING_MS = SCHEMA["x-vth-timing-ms"];
/** The closed set of components, by group: 20 names. A plugin cannot add one. */
export const VIEW_GROUPS: Readonly<Record<string, readonly string[]>> = SCHEMA["x-vth-groups"];
export const VIEW_COMPONENTS: readonly string[] = Object.values(VIEW_GROUPS).flat();
export const VIEW_CONTROLS: readonly string[] = SCHEMA["x-vth-controls"];
export const VIEW_CONTAINERS: readonly string[] = SCHEMA["x-vth-containers"];
export const VIEW_TONES: readonly string[] = SCHEMA.$defs.tone!.enum as string[];
/** At most this many issues are collected. */
export const MAX_ISSUES = 50;

export type ViewRule =
  | "type"
  | "value"
  | "component"
  | "prop"
  | "url-prop"
  | "required"
  | "children"
  | "key"
  | "length"
  | "depth"
  | "nodes"
  | "bytes"
  | "string"
  | "points"
  | "series"
  | "options"
  | "rows"
  | "columns"
  | "tabs"
  | "zones";

/** One broken rule: `path` is a JSON pointer into the tree (`/` is the root). Every issue is an `INVALID` answer. */
export interface ViewIssue {
  code: "INVALID";
  rule: ViewRule;
  path: string;
  message: string;
}

const ISO_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;
const isObject = (value: Json): value is Record<string, Json> => typeof value === "object" && value !== null && !Array.isArray(value);
const asciiLower = (text: string) => text.replace(/[A-Z]/g, (c) => c.toLowerCase());
const pointer = (path: string, key: string | number) => `${path}/${String(key).replace(/~/g, "~0").replace(/\//g, "~1")}`;

/** Whether `key` carries, or could carry, a URL, a style or a class: it contains one of the `contains` words of
 *  `x-vth-url-words`, or one of its `words` is a word of the key (`imageSrc`, `data-href`, `formAction`). */
export function isUrlKey(key: string): boolean {
  const words = SCHEMA["x-vth-url-words"];
  const lower = asciiLower(key);
  if (words.contains.some((word) => lower.includes(word))) return true;
  const split = asciiLower(key.replace(/([a-z0-9])([A-Z])/g, "$1 $2"))
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
  return split.some((word) => words.words.includes(word));
}

const calendar = (text: string) => {
  const year = Number(text.slice(0, 4));
  const month = Number(text.slice(5, 7));
  const day = Number(text.slice(8, 10));
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  return day <= (month !== 2 || leap ? (ISO_DAYS[month - 1] ?? 0) : 28);
};

type Kind = "null" | "boolean" | "string" | "array" | "object" | "number" | "other";
const kindOf = (value: Json): Kind => {
  if (value === null) return "null";
  if (typeof value === "boolean") return "boolean";
  if (typeof value === "string") return "string";
  if (Array.isArray(value)) return "array";
  if (isObject(value)) return "object";
  if (typeof value === "number" && Number.isFinite(value)) return "number";
  return "other";
};
const same = (a: Json, b: Json) => kindOf(a) === kindOf(b) && a === b;
const hasType = (value: Json, wanted: string) => (wanted === "integer" ? kindOf(value) === "number" && Number.isInteger(value) : kindOf(value) === wanted);

const utf8 = new TextEncoder();
/** Whether no list or object in `tree` is nested deeper than `limit`; checked without recursion, before anything else
 *  walks the tree. */
function nestingWithin(tree: Json, limit: number): boolean {
  const stack: [Json, number][] = [[tree, 1]];
  while (stack.length > 0) {
    const [value, level] = stack.pop()!;
    if (Array.isArray(value) || isObject(value)) {
      if (level > limit) return false;
      for (const item of Array.isArray(value) ? value : Object.values(value)) stack.push([item, level + 1]);
    }
  }
  return true;
}

class Run {
  issues: ViewIssue[] = [];
  nodes = 0;
  controlKeys = new Set<string>();

  add(rule: string, path: string, message: string) {
    if (this.issues.length < MAX_ISSUES) this.issues.push({ code: "INVALID", rule: rule as ViewRule, path: path || "/", message });
  }

  resolve(schema: Schema): Schema {
    let found = schema;
    while (typeof found.$ref === "string" && found.$ref.startsWith("#/$defs/")) found = SCHEMA.$defs[found.$ref.slice("#/$defs/".length)]!;
    return found;
  }

  keys(value: Json, path: string) {
    if (isObject(value)) {
      for (const [key, inner] of Object.entries(value)) {
        const where = pointer(path, key);
        if (isUrlKey(key)) this.add("url-prop", where, `\`${key}\`: no key carries a URL, a style or a class`);
        this.keys(inner, where);
      }
    } else if (Array.isArray(value)) {
      value.forEach((inner, index) => this.keys(inner, pointer(path, index)));
    }
  }

  strings(value: Json, path: string) {
    if (typeof value === "string") {
      if (LONE_SURROGATE.test(value)) this.add("type", path || "/", "the text is not well-formed Unicode");
    } else if (isObject(value)) {
      for (const [key, inner] of Object.entries(value)) {
        if (LONE_SURROGATE.test(key)) this.add("type", pointer(path, key), "the key is not well-formed Unicode");
        this.strings(inner, pointer(path, key));
      }
    } else if (Array.isArray(value)) {
      value.forEach((inner, index) => this.strings(inner, pointer(path, index)));
    }
  }

  check(value: Json, given: Schema, path: string, depth: number) {
    if (this.issues.length >= MAX_ISSUES) return;
    const schema = this.resolve(given);
    let level = depth;
    if (schema["x-vth-node"] === true) {
      this.nodes += 1;
      level += 1;
      if (this.nodes === VIEW_CAPS.nodes + 1) this.add("nodes", path, `more than ${VIEW_CAPS.nodes} nodes`);
      if (this.nodes > VIEW_CAPS.nodes) return;
      if (level > VIEW_CAPS.depth) {
        this.add("depth", path, `deeper than ${VIEW_CAPS.depth} nodes`);
        return;
      }
    }
    if (!this.scalar(value, schema, path)) return;
    if (Array.isArray(value)) this.array(value, schema, path, level);
    if (isObject(value)) this.object(value, schema, path, level);
    for (const part of (schema.allOf as Schema[] | undefined) ?? []) this.conditional(value, part, path, level);
  }

  scalar(value: Json, schema: Schema, path: string): boolean {
    const rule = (schema["x-vth-rule"] as string | undefined) ?? "value";
    const wanted = schema.type as string | string[] | undefined;
    if (wanted !== undefined) {
      const kinds = Array.isArray(wanted) ? wanted : [wanted];
      if (!kinds.some((kind) => hasType(value, kind))) {
        this.add("type", path, `must be ${kinds.join(" or ")}`);
        return false;
      }
    }
    if ("const" in schema && !same(value, schema.const)) {
      this.add(rule, path, `must be ${JSON.stringify(schema.const)}`);
      return false;
    }
    const choices = schema.enum as Json[] | undefined;
    if (choices !== undefined && !choices.some((item) => same(value, item))) {
      this.add(rule, path, `must be one of ${choices.slice(0, 8).join(", ")}`);
      return false;
    }
    if (typeof value === "string") return this.text(value, schema, path);
    if (kindOf(value) === "number") return this.number(value as number, schema, path);
    return true;
  }

  text(value: string, schema: Schema, path: string): boolean {
    const max = schema.maxLength as number | undefined;
    if (max !== undefined && value.length > max) {
      this.add("string", path, `at most ${max} characters`);
      return false;
    }
    if (typeof schema.pattern === "string" && !new RegExp(schema.pattern, "u").test(value)) {
      this.add("value", path, "does not have the form this field takes");
      return false;
    }
    if (schema.format === "date-time" && !calendar(value)) {
      this.add("value", path, "is not a calendar date");
      return false;
    }
    if (schema["x-vth-key"] === true && isUrlKey(value)) {
      this.add("url-prop", path, `\`${value}\`: no identifier names a URL, a style or a class`);
      return false;
    }
    return true;
  }

  number(value: number, schema: Schema, path: string): boolean {
    const low = schema.minimum as number | undefined;
    const high = schema.maximum as number | undefined;
    const floor = schema.exclusiveMinimum as number | undefined;
    if ((low !== undefined && value < low) || (high !== undefined && value > high) || (floor !== undefined && value <= floor)) {
      this.add("value", path, "is out of range");
      return false;
    }
    return true;
  }

  array(value: Json[], schema: Schema, path: string, depth: number) {
    const rule = (schema["x-vth-rule"] as string | undefined) ?? "value";
    const max = schema.maxItems as number | undefined;
    const min = schema.minItems as number | undefined;
    if (max !== undefined && value.length > max) {
      this.add(rule, path, `at most ${max} items`);
      return;
    }
    if (min !== undefined && value.length < min) this.add(rule, path, `at least ${min} items`);
    const items = schema.items as Schema | undefined;
    if (items !== undefined) value.forEach((item, index) => this.check(item, items, pointer(path, index), depth));
    const field = schema["x-vth-unique"] as string | undefined;
    if (field !== undefined) this.unique(value, field, path);
  }

  unique(items: Json[], field: string, path: string) {
    const seen: string[] = [];
    items.forEach((item, index) => {
      if (!isObject(item) || typeof item[field] !== "string") return;
      if (seen.includes(item[field])) this.add("key", pointer(pointer(path, index), field), `\`${field}\` repeats`);
      seen.push(item[field]);
    });
  }

  object(value: Record<string, Json>, schema: Schema, path: string, depth: number) {
    const properties = (schema.properties as Record<string, Schema> | undefined) ?? {};
    for (const name of (schema.required as string[] | undefined) ?? []) {
      if (!(name in value)) {
        const rule = (this.resolve(properties[name] ?? {})["x-vth-rule"] as string | undefined) ?? "required";
        this.add(rule, pointer(path, name), `\`${name}\` is required`);
      }
    }
    const extra = schema.additionalProperties as boolean | Schema | undefined;
    const names = schema.propertyNames as Schema | undefined;
    for (const [name, inner] of Object.entries(value)) {
      const where = pointer(path, name);
      if (names !== undefined) this.check(name, names, where, depth);
      if (Object.hasOwn(properties, name)) this.check(inner, properties[name]!, where, depth);
      else if (extra === false) {
        if (!isUrlKey(name)) this.add("prop", where, `\`${name}\` is not a field here`);
      } else if (isObject(extra as Json)) this.check(inner, extra as Schema, where, depth);
    }
    if (schema["x-vth-node"] === true) this.control(value, path);
    for (const rule of (schema["x-vth-lengths"] as LengthRule[] | undefined) ?? []) this.lengths(value, rule, path);
    for (const rule of (schema["x-vth-within"] as WithinRule[] | undefined) ?? []) this.within(value, rule, path);
  }

  control(node: Record<string, Json>, path: string) {
    const key = node.key;
    if (typeof node.t === "string" && VIEW_CONTROLS.includes(node.t) && typeof key === "string") {
      if (this.controlKeys.has(key)) this.add("key", pointer(path, "key"), `two controls have the key \`${key}\``);
      this.controlKeys.add(key);
    }
  }

  conditional(value: Json, part: Schema, path: string, depth: number) {
    if (!("if" in part)) {
      this.check(value, part, path, depth);
      return;
    }
    const probe = new Run();
    probe.scalarOnly(value, part.if as Schema);
    if (probe.issues.length === 0 && part.then !== undefined) this.check(value, part.then as Schema, path, depth);
    if (probe.issues.length > 0 && part.else !== undefined) this.check(value, part.else as Schema, path, depth);
  }

  /** An `if`: `required` and `properties` of `const` or `enum` only. */
  scalarOnly(value: Json, schema: Schema) {
    if (!isObject(value)) return;
    for (const name of (schema.required as string[] | undefined) ?? []) if (!(name in value)) this.add("required", name, "");
    for (const [name, inner] of Object.entries((schema.properties as Record<string, Schema> | undefined) ?? {})) {
      if (name in value) this.scalar(value[name], inner, name);
    }
  }

  lengths(value: Record<string, Json>, rule: LengthRule, path: string) {
    const [first, ...rest] = rule.paths;
    const found = walk(value, first!, path).filter(([inner]) => Array.isArray(inner));
    if (found.length === 0) return;
    const expected = (found[0]![0] as Json[]).length;
    for (const steps of rest) {
      for (const [inner, where] of walk(value, steps, path)) {
        if (Array.isArray(inner) && inner.length !== expected) this.add(rule.rule, where, `has ${inner.length} items and must have ${expected}`);
      }
    }
  }

  within(value: Record<string, Json>, rule: WithinRule, path: string) {
    const allowed = walk(value, rule.in, path)
      .map(([inner]) => inner)
      .filter((inner): inner is string => typeof inner === "string");
    if (allowed.length === 0) return;
    for (const [inner, where] of walk(value, rule.of, path)) {
      if (typeof inner === "string" && !allowed.includes(inner)) this.add("value", where, `\`${inner}\` is none of the names it must be`);
    }
  }
}

interface LengthRule {
  rule: string;
  paths: string[][];
}
interface WithinRule {
  of: string[];
  in: string[];
}

/** The values at `steps` under `value`: `*` is every item of a list, `#keys` every key of an object, any other step a
 *  field. */
function walk(value: Json, steps: string[], path: string): [Json, string][] {
  let found: [Json, string][] = [[value, path]];
  for (const step of steps) {
    const after: [Json, string][] = [];
    for (const [inner, where] of found) {
      if (step === "*" && Array.isArray(inner)) inner.forEach((item, index) => after.push([item, pointer(where, index)]));
      else if (step === "#keys" && isObject(inner)) for (const key of Object.keys(inner)) after.push([key, pointer(where, key)]);
      else if (isObject(inner) && Object.hasOwn(inner, step)) after.push([inner[step], pointer(where, step)]);
    }
    found = after;
  }
  return found;
}

/** The issues of a tree; an empty list means the host may draw it. Never throws: whatever a plugin sends is checked.
 *  The nesting comes first, then the size (UTF-8 bytes of compact JSON), then the text and the keys, then the schema. */
export function validateView(tree: unknown): ViewIssue[] {
  const run = new Run();
  if (!nestingWithin(tree, VIEW_CAPS.nesting)) {
    run.add("depth", "/", `lists and objects nest deeper than ${VIEW_CAPS.nesting}`);
    return run.issues;
  }
  let size: number;
  try {
    const text = JSON.stringify(tree);
    if (typeof text !== "string") throw new TypeError("not JSON");
    size = utf8.encode(text).length;
  } catch {
    run.add("type", "/", "the tree is not plain JSON");
    return run.issues;
  }
  if (size > VIEW_CAPS.bytes) {
    run.add("bytes", "/", `${size} bytes; a view is at most ${VIEW_CAPS.bytes}`);
    return run.issues;
  }
  run.strings(tree, "");
  run.keys(tree, "");
  run.check(tree, SCHEMA, "", 0);
  return run.issues;
}

/** What a control of an accepted tree lets a `view.event` carry: `true` for a Button, a boolean for a Toggle, one of
 *  the option values for a Select. A disabled control sends nothing. */
export type ViewControl = { t: "Button" } | { t: "Toggle" } | { t: "Select"; values: readonly string[] };

/** The controls of a tree `validateView` accepted, by key (a control's key is unique in the whole tree). */
export function controlsOf(tree: unknown): Map<string, ViewControl> {
  const found = new Map<string, ViewControl>();
  const visit = (node: Json) => {
    if (!isObject(node)) return;
    const props = isObject(node.props) ? node.props : {};
    if (typeof node.key === "string" && props.disabled !== true) {
      if (node.t === "Button") found.set(node.key, { t: "Button" });
      if (node.t === "Toggle") found.set(node.key, { t: "Toggle" });
      if (node.t === "Select" && Array.isArray(props.options)) {
        const values = props.options.map((option) => (isObject(option) ? option.value : undefined)).filter((value): value is string => typeof value === "string");
        found.set(node.key, { t: "Select", values });
      }
    }
    if (Array.isArray(node.children)) node.children.forEach(visit);
  };
  visit(tree);
  return found;
}
