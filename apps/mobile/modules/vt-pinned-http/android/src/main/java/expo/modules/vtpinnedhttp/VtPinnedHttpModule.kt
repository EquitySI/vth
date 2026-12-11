package expo.modules.vtpinnedhttp

import android.util.Base64
import expo.modules.kotlin.Promise
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import expo.modules.kotlin.records.Field
import expo.modules.kotlin.records.Record
import java.net.SocketTimeoutException
import java.net.URL
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

class PinnedRequest : Record {
  @Field val id: String = ""
  @Field val url: String = ""
  @Field val method: String = "GET"
  @Field val headers: Map<String, String> = emptyMap()
  @Field val body: String? = null
  @Field val fingerprint: String = ""
  @Field val timeoutMs: Int = 15000
}

class VtPinnedHttpModule : Module() {
  private val connections = ConcurrentHashMap<String, PinnedConnection>()
  private val executor = Executors.newCachedThreadPool()

  override fun definition() = ModuleDefinition {
    Name("VtPinnedHttp")

    AsyncFunction("request") { request: PinnedRequest, promise: Promise ->
      val pin = hexToBytes(request.fingerprint.lowercase())
      val target = try {
        URL(request.url)
      } catch (_: Exception) {
        null
      }
      if (pin == null || target == null || target.protocol != "https") {
        promise.reject("ERR_INVALID_REQUEST", "a pinned request needs an https URL and a 64 hex character fingerprint", null)
        return@AsyncFunction
      }
      val connection = PinnedConnection(
        target,
        request.method,
        request.headers,
        request.body?.toByteArray(Charsets.UTF_8),
        pin,
        request.timeoutMs
      )
      connections[request.id] = connection
      executor.execute {
        try {
          val response = connection.open()
          promise.resolve(
            mapOf(
              "status" to response.status,
              "statusText" to response.statusText,
              "headers" to response.headers
            )
          )
        } catch (error: Throwable) {
          connections.remove(request.id)
          connection.close()
          rejectWith(promise, error, connection.cancelled)
        }
      }
    }

    AsyncFunction("readChunk") { id: String, promise: Promise ->
      val connection = connections[id]
      if (connection == null) {
        promise.resolve(null)
        return@AsyncFunction
      }
      executor.execute {
        try {
          val chunk = connection.read()
          if (chunk == null) connections.remove(id)
          promise.resolve(chunk?.let { Base64.encodeToString(it, Base64.NO_WRAP) })
        } catch (error: Throwable) {
          connections.remove(id)
          connection.close()
          rejectWith(promise, error, connection.cancelled)
        }
      }
    }

    AsyncFunction("cancel") { id: String ->
      connections.remove(id)?.cancel()
    }

    OnDestroy {
      connections.values.forEach { it.cancel() }
      connections.clear()
      executor.shutdownNow()
    }
  }

  private fun rejectWith(promise: Promise, error: Throwable, cancelled: Boolean) {
    when {
      causedByPinMismatch(error) ->
        promise.reject("ERR_CERTIFICATE_MISMATCH", "the server certificate does not match the pin", null)
      cancelled || error is CancelledException ->
        promise.reject("ERR_ABORTED", "the request was cancelled", null)
      error is SocketTimeoutException ->
        promise.reject("ERR_TIMEOUT", "the request timed out", null)
      else ->
        promise.reject("ERR_NETWORK", error.message ?: "the request failed", null)
    }
  }
}
