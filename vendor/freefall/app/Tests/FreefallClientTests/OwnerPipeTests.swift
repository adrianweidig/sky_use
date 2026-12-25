import Foundation
import Testing
@testable import FreefallClient

struct OwnerPipeTests {
    @Test func oneBoundedLineLeavesThePipeOpenUntilTheAppClosesIt() throws {
        let fixture = String(repeating: "a1", count: 32)
        let pipe = try BrainProcess.ownerPipe(fixture)
        defer { try? pipe.fileHandleForReading.close() }
        let line = try pipe.fileHandleForReading.read(upToCount: 65)
        #expect(line == Data((fixture + "\n").utf8))
        #expect(pipe.fileHandleForWriting.fileDescriptor >= 0)
        try pipe.fileHandleForWriting.close()
        let eof = try pipe.fileHandleForReading.read(upToCount: 1)
        #expect(eof?.isEmpty ?? true)
    }

    @Test func malformedOrMultilineTokensNeverReachTheLauncher() {
        for fixture in ["", String(repeating: "0", count: 63), String(repeating: "A", count: 64),
                        String(repeating: "1", count: 63) + "\n", String(repeating: "a", count: 65)] {
            #expect(throws: CocoaError.self) { try BrainProcess.ownerPipe(fixture) }
        }
    }
}
