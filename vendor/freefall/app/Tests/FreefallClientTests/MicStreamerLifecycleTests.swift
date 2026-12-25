import AVFoundation
import Foundation
import Testing
@testable import FreefallClient

/// Synthetic input only. These tests never install a system audio tap.
@Suite struct MicStreamerLifecycleTests {
    final class Input: AudioInputBackend {
        enum Problem: Error { case unavailable }

        var calls: [String] = []
        var taps: [(AVAudioPCMBuffer) -> Void] = []
        var failStart = false
        var sampleOnStart: AVAudioPCMBuffer?
        var sampleOnStop: AVAudioPCMBuffer?

        func selectDevice(_ deviceID: UInt32?) {}
        func beginDucking() throws { calls.append("duck") }
        func endDucking() { calls.append("release") }
        func tapFormat() -> AVAudioFormat { AVAudioFormat(standardFormatWithSampleRate: 24_000, channels: 1)! }
        func installTap(format: AVAudioFormat, handler: @escaping (AVAudioPCMBuffer) -> Void) {
            calls.append("install")
            taps.append(handler)
        }

        func start() throws {
            calls.append("start")
            if let sampleOnStart { taps.last?(sampleOnStart) }
            if failStart { throw Problem.unavailable }
        }
        func stop() {
            calls.append("stop")
            if let sampleOnStop { taps.last?(sampleOnStop) }
        }
        func removeTap() { calls.append("remove") }

        func sample() -> AVAudioPCMBuffer {
            let buffer = AVAudioPCMBuffer(pcmFormat: tapFormat(), frameCapacity: 480)!
            buffer.frameLength = 480
            for i in 0..<480 { buffer.floatChannelData![0][i] = 0.25 }
            return buffer
        }
    }

    @Test func stopPrecedesRemovalAndCannotLeakSamplesAcrossPresses() throws {
        let input = Input()
        let stream = MicStreamer(backend: input)
        var bytes = 0
        stream.onChunk = { bytes += $0.count }
        input.sampleOnStart = input.sample()
        input.sampleOnStop = input.sample()
        try stream.start()
        stream.stop()
        stream.stop()
        #expect(input.calls == ["install", "start", "stop", "remove"])
        #expect(bytes == 2 * 480 * 2)
        input.sampleOnStart = nil
        input.sampleOnStop = nil
        try stream.start()
        input.taps[0](input.sample())
        input.taps[1](input.sample())
        stream.stop()
        #expect(bytes == 3 * 480 * 2)
        #expect(!stream.running)
    }

    @Test func processingBelongsOnlyToTheOptedInDefaultInputRun() throws {
        let input = Input()
        let stream = MicStreamer(backend: input)
        try stream.start(duckOthers: true)
        stream.stop()
        #expect(input.calls == ["duck", "install", "start", "stop", "remove", "release"])
        input.calls = []
        stream.deviceID = 12
        try stream.start(duckOthers: true)
        stream.stop()
        #expect(input.calls == ["install", "start", "stop", "remove"])
        input.calls = []
        stream.deviceID = nil
        input.failStart = true
        #expect(throws: Input.Problem.unavailable) { try stream.start(duckOthers: true) }
        #expect(input.calls == ["duck", "install", "start", "stop", "remove", "release"])
        #expect(!stream.running)
    }

    @Test func failedStartAndLateTapDiscardTheirOwnBuffers() throws {
        let input = Input()
        let stream = MicStreamer(backend: input)
        var levels = 0
        stream.onLevel = { _ in levels += 1 }
        input.failStart = true
        input.sampleOnStart = input.sample()
        #expect(throws: Input.Problem.unavailable) { try stream.start() }
        #expect(input.calls == ["install", "start", "remove"] && !stream.running)
        input.taps[0](input.sample())
        stream.drainOutputForTesting()
        #expect(levels == 0)
        input.failStart = false
        try stream.start()
        stream.stop()
        input.taps[1](input.sample())
        stream.drainOutputForTesting()
        #expect(levels == 1)
    }
}
