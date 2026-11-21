/** The desktop app: commands run as child processes of the app, through the Rust side. */
import { Channel, invoke } from "@tauri-apps/api/core";
import type { CliEvent, Envelope, StreamHandle, Transport } from "./transport";

export const tauriTransport: Transport = {
  run(argv, stdin) {
    return invoke<Envelope>("pbt_run", { argv, stdin: stdin ?? null });
  },

  stream(argv, onEvent, stdin) {
    const channel = new Channel<CliEvent>();
    let callId = "";
    channel.onmessage = (event) => {
      if (event.event === "start" && typeof event.call_id === "string") callId = event.call_id;
      onEvent(event);
    };
    const done = invoke<Envelope>("pbt_stream", { argv, stdin: stdin ?? null, onEvent: channel });
    const handle: StreamHandle = {
      done,
      cancel() {
        if (callId) void invoke("pbt_cancel", { callId });
      },
    };
    return handle;
  },
};
