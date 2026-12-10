import ExpoModulesCore

struct PinnedRequest: Record {
  @Field var id: String = ""
  @Field var url: String = ""
  @Field var method: String = "GET"
  @Field var headers: [String: String] = [:]
  @Field var body: String?
  @Field var fingerprint: String = ""
  @Field var timeoutMs: Int = 15000
}

public final class VtPinnedHttpModule: Module {
  private let lock = NSLock()
  private var tasks: [String: PinnedTask] = [:]

  public func definition() -> ModuleDefinition {
    Name("VtPinnedHttp")

    AsyncFunction("request") { (request: PinnedRequest, promise: Promise) in
      guard let pin = VtPinnedHttpModule.pin(from: request.fingerprint),
        let url = URL(string: request.url),
        url.scheme == "https"
      else {
        promise.reject("ERR_INVALID_REQUEST", "a pinned request needs an https URL and a 64 hex character fingerprint")
        return
      }
      var urlRequest = URLRequest(url: url)
      urlRequest.httpMethod = request.method
      for (name, value) in request.headers {
        urlRequest.setValue(value, forHTTPHeaderField: name)
      }
      if let body = request.body {
        urlRequest.httpBody = body.data(using: .utf8)
      }
      let task = PinnedTask(pin: pin)
      self.lock.lock()
      self.tasks[request.id] = task
      self.lock.unlock()
      task.start(request: urlRequest, timeoutMs: request.timeoutMs) { [weak self] result in
        switch result {
        case .success(let head):
          promise.resolve([
            "status": head.status,
            "statusText": head.statusText,
            "headers": head.headers,
          ])
        case .failure(let failure):
          self?.forget(request.id)
          promise.reject(failure.code, failure.message)
        }
      }
    }

    AsyncFunction("readChunk") { (id: String, promise: Promise) in
      self.lock.lock()
      let task = self.tasks[id]
      self.lock.unlock()
      guard let task = task else {
        promise.resolve(nil)
        return
      }
      task.read { [weak self] result in
        switch result {
        case .success(let data):
          if let data = data {
            promise.resolve(data.base64EncodedString())
          } else {
            self?.forget(id)
            promise.resolve(nil)
          }
        case .failure(let failure):
          self?.forget(id)
          promise.reject(failure.code, failure.message)
        }
      }
    }

    AsyncFunction("cancel") { (id: String) in
      self.lock.lock()
      let task = self.tasks.removeValue(forKey: id)
      self.lock.unlock()
      task?.cancel()
    }

    OnDestroy {
      self.lock.lock()
      let all = Array(self.tasks.values)
      self.tasks.removeAll()
      self.lock.unlock()
      all.forEach { $0.cancel() }
    }
  }

  private func forget(_ id: String) {
    lock.lock()
    tasks.removeValue(forKey: id)
    lock.unlock()
  }

  private static func pin(from hex: String) -> Data? {
    let lower = hex.lowercased()
    guard lower.count == 64 else { return nil }
    var bytes = Data(capacity: 32)
    var index = lower.startIndex
    while index < lower.endIndex {
      let next = lower.index(index, offsetBy: 2)
      guard let byte = UInt8(lower[index..<next], radix: 16) else { return nil }
      bytes.append(byte)
      index = next
    }
    return bytes
  }
}
