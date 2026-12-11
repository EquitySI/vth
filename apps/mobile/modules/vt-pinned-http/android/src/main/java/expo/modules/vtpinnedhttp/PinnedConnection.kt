package expo.modules.vtpinnedhttp

import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager

/** The server presented a certificate whose SHA-256 is not the saved fingerprint. */
class PinMismatchException : CertificateException("certificate does not match the pin")

/**
 * Accepts a server only when the SHA-256 of its DER leaf certificate equals the pin. The platform
 * trust store and the chain are never consulted, so a user-installed authority adds nothing and
 * the generated self-signed certificate is accepted. The handshake fails here, before the first
 * byte of the request is written.
 */
class PinTrustManager(private val pin: ByteArray) : X509TrustManager {
  override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
    val leaf = chain?.firstOrNull() ?: throw PinMismatchException()
    val digest = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
    if (!MessageDigest.isEqual(digest, pin)) throw PinMismatchException()
  }

  override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
    throw CertificateException("this app does not accept client certificates")
  }

  override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

fun hexToBytes(hex: String): ByteArray? {
  if (hex.length != 64) return null
  val out = ByteArray(32)
  for (i in 0 until 32) {
    val hi = Character.digit(hex[i * 2], 16)
    val lo = Character.digit(hex[i * 2 + 1], 16)
    if (hi < 0 || lo < 0) return null
    out[i] = ((hi shl 4) or lo).toByte()
  }
  return out
}

fun causedByPinMismatch(error: Throwable?): Boolean {
  var current = error
  var depth = 0
  while (current != null && depth < 10) {
    if (current is PinMismatchException) return true
    if (current.message?.contains("does not match the pin") == true) return true
    current = current.cause
    depth += 1
  }
  return false
}

class PinnedResponse(
  val status: Int,
  val statusText: String,
  val headers: Map<String, String>
)

/** One request: connect, handshake against the pin, send, then read the body in chunks. */
class PinnedConnection(
  private val url: URL,
  private val method: String,
  private val requestHeaders: Map<String, String>,
  private val body: ByteArray?,
  pin: ByteArray,
  private val timeoutMs: Int
) {
  private val socketFactory: SSLSocketFactory = SSLContext.getInstance("TLS").let {
    it.init(null, arrayOf(PinTrustManager(pin)), null)
    it.socketFactory
  }

  @Volatile private var connection: HttpsURLConnection? = null
  @Volatile private var stream: InputStream? = null
  @Volatile var cancelled = false
    private set

  fun open(): PinnedResponse {
    val conn = url.openConnection() as HttpsURLConnection
    connection = conn
    conn.sslSocketFactory = socketFactory
    // The pin is the whole identity check: the hash of the leaf already names this server.
    conn.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
    conn.instanceFollowRedirects = false
    conn.requestMethod = method
    conn.connectTimeout = timeoutMs
    conn.readTimeout = 0
    conn.useCaches = false
    for ((name, value) in requestHeaders) conn.setRequestProperty(name, value)

    if (body != null) {
      conn.doOutput = true
      conn.setFixedLengthStreamingMode(body.size)
    }

    // Connect now: a pin mismatch fails in the handshake, before a header or the body is written.
    conn.connect()
    if (body != null) {
      conn.outputStream.use { it.write(body) }
    }

    val status = conn.responseCode
    stream = if (status >= HttpURLConnection.HTTP_BAD_REQUEST) conn.errorStream else conn.inputStream
    val headers = LinkedHashMap<String, String>()
    for ((name, values) in conn.headerFields) {
      if (name != null) headers[name.lowercase()] = values.joinToString(", ")
    }
    return PinnedResponse(status, conn.responseMessage ?: "", headers)
  }

  /** Up to 16 KiB of the body, or null at its end. Blocks until some bytes arrive. */
  fun read(): ByteArray? {
    val input = stream ?: return null
    val buffer = ByteArray(16 * 1024)
    val count = try {
      input.read(buffer)
    } catch (error: IOException) {
      if (cancelled) throw CancelledException()
      throw error
    }
    if (count < 0) {
      close()
      return null
    }
    return buffer.copyOf(count)
  }

  fun cancel() {
    cancelled = true
    close()
  }

  fun close() {
    try {
      stream?.close()
    } catch (_: IOException) {
    }
    connection?.disconnect()
  }
}

class CancelledException : IOException("request cancelled")
