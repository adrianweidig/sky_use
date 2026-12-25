import AppKit
import ApplicationServices
import FreefallCore

/// In-memory consent for the exact desktop shown in Settings. Device identifiers
/// stay here. Only the normal Quartz ID and geometry belong in session.create.
public struct DisplayShare: Equatable, Sendable {
    struct Device: Equatable, Sendable {
        let geometry: DisplayGeometry
        let uuid: String
        var rotation: Double = 0
    }

    let devices: [Device]
    public var displays: [DisplayGeometry] { devices.map(\.geometry) }
    public var count: Int { devices.count }

    init?(_ devices: [Device]) {
        guard (2...8).contains(devices.count),
              Set(devices.map(\.geometry.id)).count == devices.count,
              Set(devices.map(\.uuid)).count == devices.count else { return nil }
        var bounds: [CGRect] = []
        for device in devices {
            let d = device.geometry
            guard d.id != 0, !device.uuid.isEmpty, d.x.isFinite, d.y.isFinite, device.rotation.isFinite,
                  d.widthPt.isFinite, d.heightPt.isFinite, d.widthPt > 0, d.heightPt > 0,
                  d.scale > 0, d.scale <= 16,
                  !bounds.contains(where: { $0.intersects(d.bounds) }) else { return nil }
            bounds.append(d.bounds)
        }
        self.devices = devices
    }

    public static func current() -> DisplayShare? {
        let main = CGMainDisplayID()
        let screens = Displays.all().sorted {
            if $0.id == $1.id { return false }
            if $0.id == main { return true }
            if $1.id == main { return false }
            return $0.id < $1.id
        }
        guard (2...8).contains(screens.count), screens.first?.id == main else { return nil }
        var devices: [Device] = []
        for screen in screens {
            guard let uuid = CGDisplayCreateUUIDFromDisplayID(screen.id)?.takeRetainedValue(),
                  let identifier = CFUUIDCreateString(nil, uuid) else { return nil }
            devices.append(Device(geometry: screen, uuid: identifier as String, rotation: CGDisplayRotation(screen.id)))
        }
        return DisplayShare(devices)
    }

    func pointerDisplay(at point: CGPoint) -> UInt32? {
        devices.first { $0.geometry.contains(point.x, point.y) }?.geometry.id
    }

    func accepts(_ frame: CapturedFrame, at index: Int) -> Bool {
        guard (1...count).contains(index), !frame.cropped, frame.width > 0, frame.height > 0 else { return false }
        return devices[index - 1].geometry == frame.display
    }
}

extension SessionConfig {
    var requestedDisplays: DisplayShare? {
        captureMode == .screen && targetApp == nil && captureEnabled && !blankFrames ? displayShare : nil
    }

    var permitsAllDisplays: Bool {
        requestedDisplays != nil && mode != .background && ownerToken?.isEmpty == false
            && !capture.includeOwnWindows && capture.targetApp == nil
            && brainURL.scheme == "ws" && brainURL.user == nil && brainURL.password == nil
            && brainURL.path == "/v1/session" && brainURL.query == nil && brainURL.fragment == nil
            && BrainLaunch.localEndpoint(brainURL.absoluteString) != nil
    }
}

/// One map per display and one globally increasing sequence for the wire.
/// A privacy hold on any source suspends the entire set until it clears.
struct DisplayStreams {
    var sources: [ScreenCapturer] = []
    var dimensions: [UInt32: Mapping] = [:]
    var received: [UInt32: UInt32] = [:]
    var holds: [UInt32: (SecureFieldMask.Hold, Double)] = [:]
    var ready: Set<UInt32> = []
    var revoked = false

    mutating func makeFrame(_ frame: CapturedFrame, share: DisplayShare, index: Int,
                            pointer: CGPoint, after last: UInt32) -> CapturedFrame? {
        guard last < 0x7fff_ffff, !revoked, holds.isEmpty, share.accepts(frame, at: index),
              let pointerID = share.pointerDisplay(at: pointer) else { return nil }
        if let prior = received[frame.display.id], frame.seq <= prior { return nil }
        if let prior = dimensions[frame.display.id], prior != frame.mapping { return nil }
        received[frame.display.id] = frame.seq
        dimensions[frame.display.id] = frame.mapping
        ready.insert(frame.display.id)
        return ClientSession.multiDisplayFrame(frame, seq: last + 1, index: index,
                                               count: share.count, pointerDisplay: pointerID)
    }

    mutating func setHold(_ why: SecureFieldMask.Hold?, since: Double, id: UInt32) {
        holds[id] = why.map { ($0, since) }
        if why != nil { ready.removeAll() }
    }

    func complete(_ share: DisplayShare) -> Bool {
        !revoked && holds.isEmpty && ready == Set(share.displays.map(\.id))
    }
}

extension ClientSession {
    static func multiDisplayFrame(_ frame: CapturedFrame, seq: UInt32, index: Int, count: Int,
                                  pointerDisplay: CGDirectDisplayID?) -> CapturedFrame {
        var f = frame
        f.seq = seq
        f.displayIndex = index
        f.displayCount = count
        f.pointer = pointerDisplay == f.display.id
        return f
    }

    public static let newDisplayConsent = "Screen sharing stopped. Review the current displays in Settings → Privacy."
    static let unsupportedDisplays = "This connection cannot share multiple displays. Use the local brain in Guide, Drive or Dry Run."

    func acceptsDisplayEcho(_ echo: Bool?) -> Bool {
        guard let share = config.requestedDisplays else { return true }
        return !displayStreams.revoked && config.permitsAllDisplays && expectedBrainProof != nil
            && echo == true && share == currentDisplayShare()
    }

    func revokeDisplays(_ message: String = ClientSession.newDisplayConsent) {
        guard !closed, !displayStreams.revoked else { return }
        displayStreams.revoked = true
        events.log(message)
        userStop()
        close()
        events.disconnected(message)
    }

    func startDisplays(_ share: DisplayShare) {
        guard brainVerified, config.permitsAllDisplays, share == currentDisplayShare(),
              displayStreams.sources.isEmpty, !displayStreams.revoked else { return revokeDisplays() }
        var sources: [ScreenCapturer] = []
        for (offset, display) in share.displays.enumerated() {
            var options = config.capture
            options.mode = .screen
            options.displayID = display.id
            options.neverTouchBundleIDs = config.neverTouchBundleIDs
            // The old pointer display must also report a fresh negative flag.
            options.heartbeat = min(0.25, max(0.1, options.heartbeat))
            let c = ScreenCapturer(options: options, clock: clock) { [weak self] frame in
                DispatchQueue.main.async {
                    self?.receiveDisplay(frame, share: share, index: offset + 1)
                }
            }
            c.holdReportAfter = 0
            c.onStop = { [weak self] _ in DispatchQueue.main.async { self?.revokeDisplays() } }
            c.onError = { [weak self] error in
                DispatchQueue.main.async {
                    if error == ScreenCapturer.needsAccessibility {
                        self?.revokeDisplays("Screen sharing stopped. Check Accessibility for Freefall and review the displays again.")
                    } else { self?.revokeDisplays() }
                }
            }
            c.onHold = { [weak self] why, since in
                DispatchQueue.main.async {
                    guard let self, !self.closed, !self.displayStreams.revoked else { return }
                    self.displayStreams.setHold(why, since: since, id: display.id)
                    if let first = self.displayStreams.holds.values.min(by: { $0.1 < $1.1 }) {
                        if self.framesHeld == nil { self.invalidateCapture() }
                        self.heldFrames(first.0, since: first.1)
                    } else {
                        self.heldFrames(nil, since: 0)
                    }
                }
            }
            sources.append(c)
        }
        capturer = sources.first
        displayStreams.sources = sources
        capturing = true
        watchScreens()
        for source in sources {
            Task { @MainActor [weak self, startStream] in
                guard let self, !self.closed, !source.stopped else { return }
                guard share == self.currentDisplayShare() else { return self.revokeDisplays() }
                do { try await startStream(source) }
                catch { self.revokeDisplays() }
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 12) { [weak self] in
            guard let self, !self.closed, self.displayStreams.holds.isEmpty,
                  !self.displayStreams.complete(share) else { return }
            self.revokeDisplays()
        }
    }

    func receiveDisplay(_ raw: CapturedFrame, share: DisplayShare, index: Int) {
        guard !closed, connection.isOpen, brainVerified, !displayStreams.revoked else { return }
        guard config.requestedDisplays == share, share == currentDisplayShare(),
              displayStreams.sources.count == share.count, displayStreams.sources.allSatisfy(\.canSendFrames) else {
            return revokeDisplays()
        }
        guard displayStreams.holds.isEmpty else { return }
        guard let frame = displayStreams.makeFrame(raw, share: share, index: index, pointer: Displays.pointer,
                                                    after: lastFrameSeq) else { return revokeDisplays() }
        noteScreenFrame(frame)
        sendFrame(frame)
    }
}
