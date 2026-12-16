/** The first statement of a worker plugin's script (PLG-48, the spike of the worker runtime).
 *
 *  The bridge starts the plugin's dedicated worker from one blob: `PRELUDE`, then the plugin's text. Before any code of
 *  the plugin runs, the prelude:
 *  - deletes every WebRTC name (`RTCPeerConnection`, its `webkit` and `moz` names, `RTCDataChannel`,
 *    `RTCRtpScriptTransformer` and the rest) from the worker's global and its prototypes, and throws, which stops the
 *    script, when one is still there: `connect-src` does not govern WebRTC (vth#811), so a worker must have none;
 *  - answers the host's ping from the event loop: `{"vth":"ping","n":<number>}` gets `{"vth":"pong","n":<same>}`, so a
 *    worker that blocks its loop stops answering and the host can end it. The plugin never sees a ping.
 *  It keeps its own `postMessage`, `JSON.parse` and `JSON.stringify`, so a plugin that replaces them later changes
 *  nothing here. */
export const PRELUDE =
  "(function(g){" +
  "var p=/^(webkit|moz)?RTC/,o,n,i;" +
  "for(o=g;o;o=Object.getPrototypeOf(o)){n=Object.getOwnPropertyNames(o);for(i=0;i<n.length;i++)if(p.test(n[i]))delete o[n[i]];}" +
  'for(o=g;o;o=Object.getPrototypeOf(o)){n=Object.getOwnPropertyNames(o);for(i=0;i<n.length;i++)if(p.test(n[i]))throw new Error("WebRTC is not available to a plugin");}' +
  "var post=g.postMessage.bind(g),parse=JSON.parse,text=JSON.stringify;" +
  'g.addEventListener("message",function(e){var d=e.data,m;if(typeof d!=="string"||d.length>64)return;' +
  'try{m=parse(d)}catch(x){return}' +
  'if(m===null||typeof m!=="object"||m.vth!=="ping"||typeof m.n!=="number")return;' +
  'e.stopImmediatePropagation();post(text({vth:"pong",n:m.n}))});' +
  "})(self);\n";
