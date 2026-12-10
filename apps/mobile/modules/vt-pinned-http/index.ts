import { requireOptionalNativeModule } from "expo";
import type { PinnedHttpNative } from "../../src/api/tls";

/**
 * The native pinning module, or null when this build does not contain it (Expo Go, jest, a build
 * made before the module existed). Nothing else imports the native name.
 */
const nativeModule = requireOptionalNativeModule<PinnedHttpNative>("VtPinnedHttp");

export default nativeModule;
