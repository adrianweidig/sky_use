import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

struct DisplayConsentTests {
    private func share(secondID: String = "B", scale: Double = 1, offset: Double = -100, rotation: Double = 0) -> DisplayShare? {
        let a = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 50, scale: 2)
        let b = DisplayGeometry(id: 2, x: offset, y: 0, widthPt: 100, heightPt: 50, scale: scale)
        return DisplayShare([.init(geometry: a, uuid: "A"), .init(geometry: b, uuid: secondID, rotation: rotation)])
    }

    private func config(_ d: DisplayShare) -> SessionConfig {
        var config = SessionConfig()
        config.captureMode = .screen
        config.mode = .guide
        config.ownerToken = "synthetic"
        config.displayShare = d
        return config
    }

    @Test func aSameSizeReplacementOrRotationDoesNotInheritConsent() throws {
        let current = try #require(share())
        #expect(current == share())
        #expect(current != share(secondID: "different"))
        #expect(current != share(offset: -200))
        #expect(current != share(rotation: 180))
        #expect(current != share(scale: 1.5))
        #expect(share(offset: -30) == nil)
        #expect(share(secondID: "A") == nil)
        #expect(share(secondID: "") == nil)
        #expect(share(scale: .nan) == nil)
        #expect(DisplayShare([current.devices[0]]) == nil)
        #expect(DisplayShare(Array(repeating: current.devices[0], count: 9)) == nil)
    }

    @Test func theOwnerEchoIsRequiredInAdditionToTheLocalSelection() throws {
        let approved = try #require(share())
        var request = config(approved)
        let s = ClientSession(config: request)
        s.currentDisplayShare = { approved }
        #expect(s.capabilities.contains("display.all"))
        #expect(!s.capabilities.contains("live"))
        #expect(!s.acceptsDisplayEcho(true))
        s.expectedBrainProof = "fixture"
        #expect(!s.acceptsDisplayEcho(nil))
        #expect(!s.acceptsDisplayEcho(false))
        #expect(s.acceptsDisplayEcho(true))
        s.currentDisplayShare = { self.share(secondID: "different") }
        #expect(!s.acceptsDisplayEcho(true))
        request.captureMode = .app
        request.targetApp = "Fixture"
        let single = ClientSession(config: request)
        #expect(!single.capabilities.contains("display.all"))
        #expect(single.config.requestedDisplays == nil)
        request = config(approved)
        request.mode = .background
        #expect(!request.permitsAllDisplays)
        request.mode = .dryRun
        request.ownerToken = nil
        #expect(!request.permitsAllDisplays)
        request = config(approved)
        request.brainURL = URL(string: "ws://example.invalid/v1/session")!
        #expect(!request.permitsAllDisplays)
        request = config(approved)
        request.capture.includeOwnWindows = true
        #expect(!request.permitsAllDisplays)
    }

    @Test func mixedScaleFramesKeepTheOriginalDisplayIncludingNegativeOrigins() throws {
        let d = try #require(share())
        let s = ClientSession(config: config(d))
        let a = CapturedFrame(jpeg: Data([1]), seq: 1, ts: 1, width: 200, height: 100, display: d.displays[0])
        let b = CapturedFrame(jpeg: Data([2]), seq: 1, ts: 1, width: 100, height: 50, display: d.displays[1])
        let left = CGPoint(x: -70, y: 10)
        let right = CGPoint(x: 80, y: 10)
        let oneFrame = s.displayStreams.makeFrame(a, share: d, index: 1, pointer: left, after: 10)
        let one = try #require(oneFrame)
        s.frames[one.seq] = one.mapping
        #expect(s.mapping(for: 11) == nil)
        let twoFrame = s.displayStreams.makeFrame(b, share: d, index: 2, pointer: left, after: 11)
        let two = try #require(twoFrame)
        s.frames[two.seq] = two.mapping
        s.latest = two.mapping
        #expect(one.meta.pointer == false && two.meta.pointer == true)
        #expect(s.mapping(for: 11)?.toGlobal(100, 50).x == 50.3)
        #expect(s.mapping(for: 12)?.toGlobal(50, 25).x == -49.5)
        #expect(s.mapping(for: nil) == nil && s.mapping(for: 99) == nil)
        #expect(s.displayStreams.makeFrame(a, share: d, index: 1, pointer: left, after: 12) == nil)
        var next = b
        next.seq += 1
        let changedFrame = s.displayStreams.makeFrame(next, share: d, index: 2, pointer: right, after: 12)
        let changed = try #require(changedFrame)
        #expect(changed.meta.pointer == false)
        next.seq += 1
        next.width = 120
        #expect(s.displayStreams.makeFrame(next, share: d, index: 2, pointer: right, after: 13) == nil)
        #expect(s.displayStreams.makeFrame(next, share: d, index: 1, pointer: right, after: 13) == nil)
        #expect(s.displayStreams.makeFrame(next, share: d, index: 2, pointer: right, after: 0x7fff_ffff) == nil)
    }

    @Test func independentMaskHoldsInvalidateTheWholeSet() throws {
        let d = try #require(share())
        var streams = DisplayStreams()
        streams.ready = [1, 2]
        #expect(streams.complete(d))
        streams.setHold(.focusedUnknown, since: 0.1, id: 1)
        streams.setHold(.noBounds, since: 0.2, id: 2)
        streams.setHold(nil, since: 0, id: 1)
        #expect(!streams.holds.isEmpty && !streams.complete(d))
        streams.setHold(nil, since: 0, id: 2)
        #expect(streams.holds.isEmpty && !streams.complete(d))
        streams.ready = [1, 2]
        streams.revoked = true
        #expect(!streams.complete(d))
    }
}
