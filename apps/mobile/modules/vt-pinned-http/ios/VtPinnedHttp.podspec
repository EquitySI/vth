Pod::Spec.new do |s|
  s.name           = 'VtPinnedHttp'
  s.version        = '1.0.0'
  s.summary        = 'HTTPS requests that accept one pinned certificate'
  s.description    = 'Sends the app\'s HTTPS requests to the paired PC and accepts the server only when the SHA-256 of its leaf certificate equals the saved fingerprint.'
  s.license        = 'UNLICENSED'
  s.author         = 'Vector Trading Harness'
  s.homepage       = 'https://example.invalid/vt-pinned-http'
  s.platforms      = { :ios => '16.4' }
  s.swift_version  = '5.9'
  s.source         = { git: '' }
  s.static_framework = true

  s.dependency 'ExpoModulesCore'

  s.source_files = '**/*.{h,m,swift}'
  s.pod_target_xcconfig = {
    'DEFINES_MODULE' => 'YES',
    'SWIFT_COMPILATION_MODE' => 'wholemodule'
  }
end
