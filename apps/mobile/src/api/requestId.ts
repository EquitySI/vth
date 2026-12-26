let made = 0;

/** The id of one tap: 8 to 128 characters the computer takes, never the same twice. The computer runs a command of one id
 * once, so a request that the network sends again by itself changes nothing a second time. */
export function requestId(): string {
  made += 1;
  return `tap-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12).padEnd(10, "0")}-${made}`;
}
