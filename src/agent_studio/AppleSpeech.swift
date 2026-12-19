import AVFoundation
import Speech

// Launch Services gives this app its own permission prompt. Exchange one segment in memory.
alarm(60)  // Backstop beyond the parent’s 10-second startup and 45-second response limits.
let args = CommandLine.arguments
guard args.count == 5, let count = Int(args[4]), (0...(96000 * 2 * 60)).contains(count) else { exit(1) }
var address = sockaddr_un()
address.sun_family = sa_family_t(AF_UNIX)
address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
guard args[1].utf8.count < MemoryLayout.size(ofValue: address.sun_path) else { exit(1) }
withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: args[1].utf8) }
let fd = socket(AF_UNIX, SOCK_STREAM, 0)
let connected = withUnsafePointer(to: &address) {
    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
        connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
    }
}
guard connected == 0 else { exit(1) }
let channel = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
func finish(_ status: UInt8, _ text: String = "") -> Never {
    channel.write(Data([status]) + Data(text.utf8))
    exit(0)
}

var pcm = Data()
while pcm.count < count {
    let chunk = channel.readData(ofLength: count - pcm.count)
    guard !chunk.isEmpty else { exit(1) }
    pcm.append(chunk)
}
// The parent closes the connection on cancellation.
channel.readabilityHandler = { _ in exit(1) }

// The recognizer initializer can silently substitute a different language.
guard let locale = SFSpeechRecognizer.supportedLocales().first(where: { $0.identifier == args[2] }),
      let recognizer = SFSpeechRecognizer(locale: locale),
      recognizer.supportsOnDeviceRecognition, recognizer.isAvailable else { finish(2) }

let checking = count == 0
var task: SFSpeechRecognitionTask?
func recognize() {
    // A device can advertise a locale even when Dictation is disabled. Probe with silence.
    let rate = checking ? 16000 : Int(args[3]) ?? 0
    if checking { pcm = Data(count: 8000) }
    guard (8000...96000).contains(rate), pcm.count.isMultiple(of: 2), pcm.count <= rate * 2 * 60,
          let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: Double(rate),
                                     channels: 1, interleaved: false),
          let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(pcm.count / 2)),
          let samples = buffer.int16ChannelData else { finish(4) }
    buffer.frameLength = buffer.frameCapacity
    pcm.copyBytes(to: UnsafeMutableRawBufferPointer(start: samples[0], count: pcm.count))

    let request = SFSpeechAudioBufferRecognitionRequest()
    request.requiresOnDeviceRecognition = true
    request.shouldReportPartialResults = false
    task = recognizer.recognitionTask(with: request) { result, error in
        if let error = error as NSError? {
            if checking && error.domain == "kAFAssistantErrorDomain" && error.code == 1110 {
                finish(0)  // No speech in the silent probe.
            }
            if error.domain == "kLSRErrorDomain" && error.code == 201 { finish(6) }
            finish(5)
        }
        if let result, result.isFinal {
            finish(0, checking ? "" : result.bestTranscription.formattedString)
        }
    }
    request.append(buffer)
    request.endAudio()
}

if checking {
    SFSpeechRecognizer.requestAuthorization { status in
        guard status == .authorized else { finish(3) }
        DispatchQueue.main.async { recognize() }
    }
} else {
    guard SFSpeechRecognizer.authorizationStatus() == .authorized else { finish(3) }
    recognize()
}
dispatchMain()
