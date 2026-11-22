// Node shim for `expo/fetch` used only by the E2E runner.
// In the app the Expo fetch implementation provides a streaming Response body; Node's global
// fetch provides the same ReadableStream interface, so the app's transport code runs unchanged.
export const fetch = globalThis.fetch;
