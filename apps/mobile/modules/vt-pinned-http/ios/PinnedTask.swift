import CryptoKit
import Foundation
import Security

/// A failure with the code the JavaScript side maps to a `RemoteError`.
struct PinnedFailure: Error {
  let code: String
  let message: String
}

struct PinnedHead {
  let status: Int
  let statusText: String
  let headers: [String: String]
}

/// One request. The session's delegate answers the server-trust challenge by comparing the SHA-256 of the
/// DER leaf certificate with the pin and nothing else: the system trust evaluation is not consulted, so the
/// generated self-signed certificate is accepted and any other certificate is refused in the handshake,
/// before the request line, a header or the body is sent.
final class PinnedTask: NSObject, URLSessionDataDelegate {
  private let pin: Data
  private let lock = NSLock()
  private var session: URLSession?
  private var task: URLSessionDataTask?
  private var head: PinnedHead?
  private var chunks: [Data] = []
  private var finished = false
  private var failure: PinnedFailure?
  private var pinMismatch = false
  private var cancelled = false
  private var headWaiter: ((Result<PinnedHead, PinnedFailure>) -> Void)?
  private var readWaiter: ((Result<Data?, PinnedFailure>) -> Void)?

  init(pin: Data) {
    self.pin = pin
  }

  func start(request: URLRequest, timeoutMs: Int, completion: @escaping (Result<PinnedHead, PinnedFailure>) -> Void) {
    let configuration = URLSessionConfiguration.ephemeral
    configuration.timeoutIntervalForRequest = timeoutMs > 0 ? Double(timeoutMs) / 1000.0 : 60
    configuration.timeoutIntervalForResource = 24 * 60 * 60
    configuration.urlCache = nil
    configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
    configuration.httpShouldSetCookies = false
    configuration.httpCookieAcceptPolicy = .never

    let session = URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    let task = session.dataTask(with: request)
    lock.lock()
    self.session = session
    self.task = task
    self.headWaiter = completion
    lock.unlock()
    task.resume()
  }

  /// The next piece of the body, or nil at its end.
  func read(completion: @escaping (Result<Data?, PinnedFailure>) -> Void) {
    lock.lock()
    defer { lock.unlock() }
    if !chunks.isEmpty {
      completion(.success(chunks.removeFirst()))
    } else if let failure = failure {
      completion(.failure(failure))
    } else if finished {
      completion(.success(nil))
    } else {
      readWaiter = completion
    }
  }

  func cancel() {
    lock.lock()
    cancelled = true
    let task = self.task
    lock.unlock()
    task?.cancel()
  }

  // MARK: URLSessionDelegate

  func urlSession(
    _ session: URLSession,
    didReceive challenge: URLAuthenticationChallenge,
    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
  ) {
    guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
      let trust = challenge.protectionSpace.serverTrust,
      let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
      let leaf = chain.first
    else {
      markMismatch()
      completionHandler(.cancelAuthenticationChallenge, nil)
      return
    }
    let der = SecCertificateCopyData(leaf) as Data
    let digest = Data(SHA256.hash(data: der))
    if constantTimeEqual(digest, pin) {
      completionHandler(.useCredential, URLCredential(trust: trust))
    } else {
      markMismatch()
      completionHandler(.cancelAuthenticationChallenge, nil)
    }
  }

  func urlSession(
    _ session: URLSession,
    task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse,
    newRequest request: URLRequest,
    completionHandler: @escaping (URLRequest?) -> Void
  ) {
    // Never follow a redirect: the 3xx is the answer.
    completionHandler(nil)
  }

  // MARK: URLSessionDataDelegate

  func urlSession(
    _ session: URLSession,
    dataTask: URLSessionDataTask,
    didReceive response: URLResponse,
    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void
  ) {
    guard let http = response as? HTTPURLResponse else {
      completionHandler(.cancel)
      return
    }
    var headers: [String: String] = [:]
    for (key, value) in http.allHeaderFields {
      guard let name = key as? String else { continue }
      headers[name.lowercased()] = "\(value)"
    }
    let result = PinnedHead(
      status: http.statusCode,
      statusText: HTTPURLResponse.localizedString(forStatusCode: http.statusCode),
      headers: headers
    )
    lock.lock()
    head = result
    let waiter = headWaiter
    headWaiter = nil
    lock.unlock()
    waiter?(.success(result))
    completionHandler(.allow)
  }

  func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
    lock.lock()
    if let waiter = readWaiter {
      readWaiter = nil
      lock.unlock()
      waiter(.success(data))
    } else {
      chunks.append(data)
      lock.unlock()
    }
  }

  func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
    lock.lock()
    finished = true
    var headCallback: ((Result<PinnedHead, PinnedFailure>) -> Void)?
    var readCallback: ((Result<Data?, PinnedFailure>) -> Void)?
    var headResult: PinnedFailure?
    if let error = error {
      let failed = classify(error)
      failure = failed
      headResult = failed
    }
    if head == nil {
      headCallback = headWaiter
      headWaiter = nil
      if headResult == nil {
        headResult = PinnedFailure(code: "ERR_NETWORK", message: "the connection closed before a response")
      }
    }
    readCallback = readWaiter
    readWaiter = nil
    let failed = failure
    lock.unlock()

    if let headCallback = headCallback, let headResult = headResult {
      headCallback(.failure(headResult))
    }
    if let readCallback = readCallback {
      if let failed = failed {
        readCallback(.failure(failed))
      } else {
        readCallback(.success(nil))
      }
    }
    session.finishTasksAndInvalidate()
  }

  // MARK: Helpers

  private func markMismatch() {
    lock.lock()
    pinMismatch = true
    lock.unlock()
  }

  /// Called with the lock held.
  private func classify(_ error: Error) -> PinnedFailure {
    if pinMismatch {
      return PinnedFailure(code: "ERR_CERTIFICATE_MISMATCH", message: "the server certificate does not match the pin")
    }
    let code = (error as NSError).code
    if cancelled || code == NSURLErrorCancelled {
      return PinnedFailure(code: "ERR_ABORTED", message: "the request was cancelled")
    }
    if code == NSURLErrorTimedOut {
      return PinnedFailure(code: "ERR_TIMEOUT", message: "the request timed out")
    }
    return PinnedFailure(code: "ERR_NETWORK", message: error.localizedDescription)
  }
}

private func constantTimeEqual(_ left: Data, _ right: Data) -> Bool {
  guard left.count == right.count else { return false }
  var difference: UInt8 = 0
  for (a, b) in zip(left, right) {
    difference |= a ^ b
  }
  return difference == 0
}
