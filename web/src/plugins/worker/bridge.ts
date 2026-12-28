import { PRELUDE } from "./prelude";

/** The bridge frame of the worker runtime (PLG-48, the spike; the plan of PLG-47, Answer 1).
 *
 *  A worker plugin runs in a dedicated worker that the bridge frame starts. The frame is a host-owned document in a
 *  sandboxed `srcdoc` iframe (`sandbox="allow-scripts"`, no `allow-same-origin`: an opaque origin), whose policy allows no
 *  connection, no address for a script and a worker only from a `blob:` address, and whose one script is `BRIDGE_SCRIPT`,
 *  allowed by its hash. The worker is made from a blob of `PRELUDE` and the plugin's text, inside the frame, so it has
 *  the frame's opaque origin and its policy. The plugin's text is never part of a document.
 *
 *  The frame relays text only: a message from the worker goes to the host when it is a string of at most
 *  `RELAY_MAX_BYTES` UTF-8 bytes that parses as a JSON object and carries no port; a message from the host goes to the
 *  worker under the same rule. Nothing else crosses. The host side (`mountBridge`) keeps the same rule. */

/** The largest message the bridge relays, as UTF-8 bytes of JSON: the 1 MB of `MAX_MESSAGE_BYTES` (`protocol.ts`). */
export const RELAY_MAX_BYTES = 1_000_000;

/** The frame's one script. It tells its parent it is ready (`{"vth":"ready"}`, which holds nothing else); the first
 *  message of the parent, `{vthStart: <text>}`, starts the worker from a blob of the text; later messages from the
 *  parent, and every message of the worker, are relayed when they pass `ok`. An uncaught error of the worker is
 *  `{"vth":"crashed","message"}`, with the first 300 characters of what the browser says of it. The origin of the start message is the only
 *  one the frame answers to. Its hash is `BRIDGE_SCRIPT_HASH` (a test checks it). */
export const BRIDGE_SCRIPT =
  "(function(){" +
  "var M=1000000,parse=JSON.parse,enc=new TextEncoder(),w=null,to=null;" +
  "function ok(e){var d=e.data,v;if(typeof d!=='string'||d.length>M||(e.ports&&e.ports.length))return false;" +
  "if(enc.encode(d).length>M)return false;try{v=parse(d)}catch(x){return false}" +
  "return v!==null&&typeof v==='object'&&!Array.isArray(v)}" +
  "addEventListener('message',function(e){if(e.source!==parent)return;" +
  "if(w===null){var s=e.data;if(s===null||typeof s!=='object'||typeof s.vthStart!=='string')return;" +
  "to=e.origin;w=new Worker(URL.createObjectURL(new Blob([s.vthStart],{type:'text/javascript'})));" +
  "w.onmessage=function(m){if(ok(m))parent.postMessage(m.data,to)};" +
  "w.onmessageerror=function(){};" +
  "w.onerror=function(x){x.preventDefault();parent.postMessage(JSON.stringify({vth:'crashed',message:String(x.message||'').slice(0,300)}),to)};return}" +
  "if(e.origin===to&&ok(e))w.postMessage(e.data)});" +
  "parent.postMessage('{\"vth\":\"ready\"}','*')" +
  "})();";

/** `'sha256-<base64>'` of `BRIDGE_SCRIPT`. */
export const BRIDGE_SCRIPT_HASH = "sha256-Yns6dNPFgIJkQABxp+BOhPQFHubWCRtQBp7/ojMELf0=";

/** The frame's sandbox: scripts and nothing more. */
export const BRIDGE_SANDBOX = "allow-scripts";

/** The frame's policy. A dedicated worker made from a `blob:` address inherits it, so the plugin's worker may connect
 *  nowhere, load no script and start only `blob:` workers, which inherit it in turn. */
export const BRIDGE_POLICY = `default-src 'none'; script-src '${BRIDGE_SCRIPT_HASH}'; connect-src 'none'; worker-src blob:; base-uri 'none'; form-action 'none'`;

/** The frame's document: the policy, DNS prefetch off, and the one script. */
export const bridgeDocument = (): string =>
  `<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="${BRIDGE_POLICY}">` +
  `<meta http-equiv="x-dns-prefetch-control" content="off"></head><body><script>${BRIDGE_SCRIPT}</script></body></html>`;

/** Whether `data` is a message the bridge relays: a string of at most `RELAY_MAX_BYTES` that parses as a JSON object. */
export function relayable(data: unknown): data is string {
  if (typeof data !== "string" || data.length > RELAY_MAX_BYTES) return false;
  if (new TextEncoder().encode(data).length > RELAY_MAX_BYTES) return false;
  try {
    const value: unknown = JSON.parse(data);
    return value !== null && typeof value === "object" && !Array.isArray(value);
  } catch {
    return false;
  }
}

export interface Bridge {
  /** Sends a JSON object to the plugin's worker (held until the worker has started). */
  send: (message: object) => void;
  /** Stops listening; removing the frame ends the worker. */
  close: () => void;
}

/** Makes `frame` (an iframe the caller owns and puts in the page) the bridge of one worker plugin whose script is
 *  `pluginText`: the sandbox, the document, and the start of the worker once the frame's script says it is ready.
 *  `onMessage` gets every later message of the worker that passed the relay, parsed, and only those whose source is
 *  this frame. */
export function mountBridge(frame: HTMLIFrameElement, pluginText: string, onMessage: (message: object) => void): Bridge {
  let started = false;
  const waiting: string[] = [];
  // The frame's origin is opaque: only "*" reaches it.
  const post = (data: string) => frame.contentWindow?.postMessage(data, "*");
  const onWindowMessage = (event: MessageEvent) => {
    if (event.source === null || event.source !== frame.contentWindow) return;
    if (event.ports.length > 0 || !relayable(event.data)) return;
    const message = JSON.parse(event.data) as { vth?: unknown };
    if (!started) {
      if (message.vth !== "ready") return;
      started = true;
      frame.contentWindow?.postMessage({ vthStart: `${PRELUDE}${pluginText}` }, "*");
      for (const data of waiting.splice(0)) post(data);
      return;
    }
    onMessage(message);
  };
  frame.setAttribute("sandbox", BRIDGE_SANDBOX);
  frame.setAttribute("referrerpolicy", "no-referrer");
  window.addEventListener("message", onWindowMessage);
  frame.srcdoc = bridgeDocument();
  return {
    send: (message) => {
      const data = JSON.stringify(message);
      if (started) post(data);
      else waiting.push(data);
    },
    close: () => window.removeEventListener("message", onWindowMessage),
  };
}
