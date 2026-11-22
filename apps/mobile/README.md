# VectorTrading Mobile Companion App

A lightweight mobile remote for the VectorTrading desktop workspace (iOS and Android).
The PC runs the trading and backtesting engine; the mobile app connects to watch runs, monitor paper trading, view alphas and datasets, and communicate with agent CLIs.

## Architecture

- Built with Expo SDK, TypeScript (strict), and `expo-router`.
- Connects to the VectorTrading gateway via authenticated HTTP and NDJSON streaming.
- Secure credential storage in platform keychain/Keystore via `expo-secure-store`.
- Transport encryption awareness (Loopback, Tailscale/VPN, LAN, Host name, Public address, or TLS pinned).

## Getting Started

### Prerequisites

- Node.js 20+ and npm
- Expo Go app on iOS or Android, or an Expo development client

### Installation

From the repository root:

```bash
cd apps/mobile
npm install
```

### Running the App

Start the Expo development server:

```bash
npm run start
```

- Press `a` to open in an Android emulator, or scan the QR code with the Expo Go app on Android.
- Press `i` to open in the iOS simulator, or scan the QR code with the Camera app on iOS.

## Pairing with the PC Server

1. On your PC, start VectorTrading in remote mode:
   ```bash
   pbt serve --remote
   ```
2. Generate a one-time pairing code on the PC:
   ```bash
   pbt remote pair
   ```
   This displays a one-time 8-character Crockford base32 code (e.g. `ABCD-EFGH`).
3. In the mobile app, navigate to the **Pair** screen.
4. Enter the PC IP address (e.g. your VPN address like `100.64.x.y` or LAN address), the port (default `8765`), and the pairing code.
5. Review the **Encryption Badge**:
   - `VPN` (Encrypted by your VPN): Private mesh network (`100.64.0.0/10` or `fd7a:115c:a1e0::/48`).
   - `Loopback`: Local machine (`127.0.0.0/8` or `::1`).
   - `LAN, not encrypted`: Local network without transport encryption.
   - `Host name, not encrypted`: Host name without transport encryption.
   - `Public address, not encrypted`: Public IP requiring explicit confirmation checkbox.
   - `Encrypted, pinned`: HTTPS with pinned certificate fingerprint.
6. Tap **Pair Device**. Once confirmed, a revocable device session token is stored securely on the device.

## Commands and Verification

```bash
npm run typecheck       # TypeScript type checking (tsc --noEmit)
npm run lint            # ESLint static code analysis (eslint . --max-warnings 0)
npm run test            # Jest test suite
npm run check           # Full validation (typecheck + lint + test)
npm run export:android  # Bundle check for Android platform
npm run export:ios      # Bundle check for iOS platform
```

## Security

- Device tokens and connection details are stored strictly in `expo-secure-store` with `AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY`.
- Tokens and sensitive payload values are never written to standard logs or diagnostics.
- If a token is revoked or invalidated (HTTP 401), the connection store is automatically cleared and the app returns to the pairing screen.
