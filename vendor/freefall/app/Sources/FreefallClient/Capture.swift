import AppKit
import CoreImage
import CoreMedia
import Foundation
import FreefallCore
import ImageIO
import os
@preconcurrency import ScreenCaptureKit
import UniformTypeIdentifiers

/// One encoded screen frame, ready for the wire.
public struct CapturedFrame: Sendable {
    public var jpeg: Data
    public var seq: UInt32
    public var ts: Double
    public var width: Int
    public var height: Int
    /// The screen area this frame shows: the whole display, or (when cropped
    /// to the target app) the app's windows, as a display-like geometry so
    /// `Mapping` works unchanged.
    public var display: DisplayGeometry
    public var changedRect: [Int]?
    public var cropped = false
    /// Target-app capture: how many of the app's windows the frame shows.
    public var windows: Int?
    /// When ScreenCaptureKit captured the pixels (session clock, at most `ts`);
    /// nil when unknown, e.g. the gray placeholder frame.
    public var captured: Double?
    public var displayIndex: Int?
    public var displayCount: Int?
    public var pointer: Bool?

    public var mapping: Mapping { Mapping(shotW: width, shotH: height, display: display) }
    public var meta: FrameMeta {
        FrameMeta(seq: seq, width: width, height: height, display: display.id, scale: display.scale, changedRect: changedRect,
                  region: cropped ? [display.x, display.y, display.widthPt, display.heightPt] : nil, windows: windows,
                  captured: captured.map { min($0, ts) }, displayIndex: displayIndex,
                  displayCount: displayCount, pointer: pointer)
    }
}

public struct CaptureOptions: Sendable {
    public var maxFPS: Double = 4
    public var maxEdge: Int = 1280
    public var jpegQuality: Double = 0.7
    /// Send at least one frame this often even when nothing changed (s).
    public var heartbeat: Double = 1.0
    /// Let the model see Freefall's own windows (overlay, popover).
    public var includeOwnWindows = false
    /// Black out password manager windows (PasswordManagers) in every frame,
    /// on the whole screen and in Private mode. On unless Settings turns it off.
    public var hidePasswordManagers = true
    /// `screen`: the whole display, every window. `app` (Private mode): only
    /// `targetApp`'s windows, masked; nothing at all without a target app.
    public var mode: CaptureMode = .defaultMode
    /// The app input is aimed at (name, bundle id or pid). In `app` mode
    /// only its windows are captured, at their screen positions.
    public var targetApp: String?
    /// Bundle ids of apps the user chose to never touch: excluded from the
    /// ScreenCaptureKit filter when possible and blacked out per frame.
    public var neverTouchBundleIDs: Set<String> = []
    /// Private mode with a target app: mask, crop and bind to its process.
    public var guardsFrames: Bool { mode.guardsFrames(targetApp: targetApp) }
    /// How long a just-launched target app gets to appear on screen.
    public var targetWait: Double = 5
    /// With a target app, crop frames to the bounding box of its windows
    /// instead of sending the whole display with everything else black.
    /// Fewer pixels to encode and upload, fewer image tokens, and larger
    /// targets for the model to point at. The window mask still applies.
    public var cropToTarget = true
    public var displayID: CGDirectDisplayID = CGMainDisplayID() {
        didSet { displayPinned = true }
    }
    private(set) var displayPinned = false
    public init() {}
}

/// Whole-display ScreenCaptureKit filter composition. Pure, so exclusions are
/// testable without real windows: Freefall's own app is excluded by
/// application (not by a snapshot of its current windows), and running Never
/// touch apps are excluded by application as well.
public enum CaptureFilterComposition: Equatable, Sendable {
    case excludeApplications(pids: Set<pid_t>, exceptingWindowIDs: Set<UInt32>)
    case excludeWindows(Set<UInt32>)

    public var excludedApplicationPIDs: Set<pid_t> {
        switch self {
        case .excludeApplications(let pids, _): return pids
        case .excludeWindows: return []
        }
    }
}

/// Tracks which running never-touch apps the live SCStream filter was last
/// rebuilt for. Both the refresh check and the recorded set come from the
/// same NSWorkspace running-app source; ScreenCaptureKit's app list can omit
/// windowless helpers. A launch or a new pid (an app relaunched or a helper
/// opening) triggers a fresh SCContentFilter.
public struct NeverTouchFilterTracker: Equatable, Sendable {
    private let neverTouch: Set<String>
    private(set) var appliedPIDs: Set<pid_t>

    public init(neverTouch: Set<String>, apps: [(pid: pid_t, bundleID: String?)]) {
        self.neverTouch = NeverTouchApps.normalized(neverTouch)
        self.appliedPIDs = Self.matchingPIDs(apps: apps, ids: self.neverTouch)
    }

    public static func matchingPIDs(apps: [(pid: pid_t, bundleID: String?)], ids: Set<String>) -> Set<pid_t> {
        let active = NeverTouchApps.normalized(ids)
        guard !active.isEmpty else { return [] }
        return Set(apps.filter { NeverTouchApps.matches(bundleID: $0.bundleID, ids: active) }.map(\.pid))
    }

    public func needsRefresh(apps: [(pid: pid_t, bundleID: String?)]) -> Bool {
        Self.matchingPIDs(apps: apps, ids: neverTouch) != appliedPIDs
    }

    public mutating func markApplied(apps: [(pid: pid_t, bundleID: String?)]) {
        appliedPIDs = Self.matchingPIDs(apps: apps, ids: neverTouch)
    }
}

/// The sample queue requests a filter refresh and a ScreenCaptureKit task
/// finishes it. Only this small state crosses the queue boundary. A failed
/// refresh remains eligible for retry, and no lock spans an await.
final class ProtectedFilterUpdates: Sendable {
    typealias Apps = [(pid: pid_t, bundleID: String?)]
    private struct State: Sendable {
        var tracker: NeverTouchFilterTracker
        var inFlight = false
    }
    private let state: OSAllocatedUnfairLock<State>

    init(_ tracker: NeverTouchFilterTracker) {
        state = OSAllocatedUnfairLock(initialState: State(tracker: tracker))
    }

    func begin(_ apps: Apps) -> Bool {
        state.withLock {
            guard !$0.inFlight, $0.tracker.needsRefresh(apps: apps) else { return false }
            $0.inFlight = true
            return true
        }
    }

    func finish(applied: Apps?) {
        state.withLock {
            if let applied { $0.tracker.markApplied(apps: applied) }
            $0.inFlight = false
        }
    }
}

/// Continuous ScreenCaptureKit capture of one display, change-gated by
/// SCFrameStatus plus a cheap luma diff, downscaled, JPEG, session-clock
/// timestamped, with strictly increasing sequence numbers.
public final class ScreenCapturer: NSObject, SCStreamOutput, SCStreamDelegate {
    public let options: CaptureOptions
    let clock: SessionClock
    let onFrame: (CapturedFrame) -> Void
    public var onError: ((String) -> Void)?
    /// The stream stopped: the system stopped it (its display slept, was
    /// unplugged or replaced) or the user did (`stoppedByUser`). Not called
    /// for `stop()`.
    public var onStop: ((Error) -> Void)?
    /// Diagnostics (target window changes, region switches), logged only,
    /// never sent to the brain.
    public var onLog: ((String) -> Void)?
    var stream: SCStream?
    var requiredProcess: ProcessIdentity?

    func acceptsProcess(_ candidate: ProcessIdentity) -> Bool {
        requiredProcess == nil || requiredProcess == candidate
    }
    let queue = DispatchQueue(label: "freefall.capture")
    var gate = FrameGate()
    var seq: UInt32 = 0
    var lastSent: Double = -1
    let ci = CIContext(options: [.cacheIntermediates: false])
    var display: DisplayGeometry
    public private(set) var framesSeen = 0
    public private(set) var framesSent = 0

    public init(options: CaptureOptions, clock: SessionClock, onFrame: @escaping (CapturedFrame) -> Void) {
        self.options = options
        self.clock = clock
        self.onFrame = onFrame
        self.display = Displays.geometry(for: options.displayID)
        self.fullDisplay = display
    }

    public static var hasPermission: Bool { CGPreflightScreenCaptureAccess() }

    /// Error code for a Private-mode target on the Never touch list; the
    /// session maps it to an explicit user-facing message.
    public static let neverTouchErrorCode = 4

    static func neverTouchError(_ target: String) -> NSError {
        NSError(domain: "Freefall", code: neverTouchErrorCode, userInfo: [NSLocalizedDescriptionKey:
            "never_touch_app: target app '\(target)' is on the Never touch list; not capturing anything"])
    }

    /// The running process for `targetApp`: a pid, or the same lookup the
    /// executor uses (bundle id, then name), so capture and input agree on
    /// one process even when a second instance of the app is running.
    static func targetProcess(_ target: String) -> NSRunningApplication? {
        if let pid = Int32(target) { return NSRunningApplication(processIdentifier: pid) }
        return Apps.find(target)
    }

    /// The target's SCRunningApplication, matched by pid, when that process
    /// has a normal window on screen (all of its windows are searched).
    static func capturableApp(pid: pid_t, in content: SCShareableContent) -> SCRunningApplication? {
        let wins = content.windows.compactMap { w in
            w.owningApplication.map { CaptureSource.Window(pid: $0.processID, onScreen: w.isOnScreen, layer: w.windowLayer) }
        }
        guard CaptureSource.capturable(pid: pid, windows: wins) else { return nil }
        return content.applications.first { $0.processID == pid }
    }

    public func start() async throws {
        wireMaskLog()
        var content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        // A just-launched app can take a moment to appear in the shareable
        // content. Wait for it; never fall back to the whole display, or the
        // model would see everything else on screen.
        var targetApp: SCRunningApplication?
        var running: NSRunningApplication?
        if options.mode == .app, let target = options.targetApp {
            let deadline = Date().addingTimeInterval(options.targetWait)
            while true {
                running = Self.targetProcess(target)
                if NeverTouchApps.blocksTarget(targetApp: target, bundleID: running?.bundleIdentifier, ids: options.neverTouchBundleIDs)
                    || (running != nil && NeverTouchApps.blocksApp(bundleID: running?.bundleIdentifier, ids: options.neverTouchBundleIDs)) {
                    throw Self.neverTouchError(target)
                }
                if let pid = Apps.pid(of: running) { targetApp = Self.capturableApp(pid: pid, in: content) }
                if targetApp != nil || !(Date() < deadline) { break }  // `<` only: see #1167
                try await Task.sleep(nanoseconds: 250_000_000)
                content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            }
        }
        if stopped { throw Self.stoppedError }  // stop() during the startup wait
        let plan = CaptureSource.choose(mode: options.mode, targetApp: options.targetApp, appCapturable: targetApp != nil,
                                        targetBundleID: running?.bundleIdentifier, neverTouch: options.neverTouchBundleIDs)
        if plan == .refuse {
            if NeverTouchApps.blocksTarget(targetApp: options.targetApp, bundleID: running?.bundleIdentifier,
                                           ids: options.neverTouchBundleIDs) {
                throw Self.neverTouchError(options.targetApp ?? "")
            }
            let why = options.targetApp.map { "target app '\($0)' has no capturable window; not capturing anything else" }
                ?? "Private mode needs an app to share; not capturing anything"
            throw NSError(domain: "Freefall", code: 2, userInfo: [NSLocalizedDescriptionKey: why])
        }
        // With a target app, capture the display that holds its first
        // on-screen window (it may live on a secondary display).
        var displayID = options.displayID
        if !options.displayPinned, let app = targetApp, let w = content.windows.first(where: {
            $0.owningApplication?.processID == app.processID && $0.isOnScreen && $0.windowLayer == 0
        }), let d = content.displays.first(where: { $0.frame.contains(CGPoint(x: w.frame.midX, y: w.frame.midY)) }) {
            displayID = d.displayID
        }
        // The display may have disappeared since it was selected. Never
        // substitute an arbitrary display for the one chosen by the session.
        guard let scDisplay = content.displays.first(where: { $0.displayID == displayID }) else {
            throw NSError(domain: "Freefall", code: 1, userInfo: [NSLocalizedDescriptionKey: "no display to capture"])
        }
        fullDisplay = Displays.geometry(for: scDisplay.displayID)
        display = fullDisplay
        let me = ProcessInfo.processInfo.processIdentifier
        let filter: SCContentFilter
        switch plan {
        case .targetApp:
            // Bind to this process instance (pid + start time) for the whole
            // capture; a later owner of the same pid is never captured.
            guard let app = targetApp, let id = ProcessIdentity.of(app.processID) else { throw Self.stoppedError }
            guard acceptsProcess(id) else { throw Self.stoppedError }
            filter = Self.appFilter(scDisplay, app: app)
            bound = id
            // Crop only here, to the process matched and bound above.
            if options.cropToTarget {
                targetPID = id.pid
                if let r = Self.appRegion(pid: id.pid, in: fullDisplay) { display = r }
                onLog?("capture region \(Self.describe(display)); windows: \(Self.regionWindows(pid: id.pid))")
            }
        case .display:
            // Whole display: only in screen mode, never in Private mode.
            guard options.mode == .screen else { throw Self.stoppedError }
            filter = Self.displayFilter(scDisplay, content: content, includeOwn: options.includeOwnWindows, me: me,
                                        neverTouch: options.neverTouchBundleIDs)
            if !options.neverTouchBundleIDs.isEmpty {
                protectedDisplay = scDisplay
                protectedApps = ProtectedFilterUpdates(
                    NeverTouchFilterTracker(neverTouch: options.neverTouchBundleIDs, apps: Self.neverTouchRunningApps()))
            }
            followDrawLayer(scDisplay)
        case .refuse:
            throw Self.stoppedError  // handled above; never capture on refuse
        }
        let s = SCStream(filter: filter, configuration: configuration(for: display), delegate: self)
        try s.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        if stopped { throw Self.stoppedError }
        try await s.startCapture()
        stream = s
        lastRegionCheck = clock.now()
        beginWatchdog(filter: filter)
        if stopped { stop() }  // stop() raced the asynchronous start
    }

    static let stoppedError = NSError(domain: "Freefall", code: 3, userInfo: [NSLocalizedDescriptionKey: "capture stopped"])

    /// Set once by stop() (or when the bound process goes away); no frame is
    /// emitted afterwards.
    private let stopLock = NSLock()
    private var _stopped = false
    // A system stop ends this stream, but the session still needs to see
    // stopped == false to schedule a new capturer.
    private var streamEnded = false
    var canSendFrames: Bool {
        stopLock.lock(); defer { stopLock.unlock() }
        return !_stopped && !streamEnded
    }

    var stopped: Bool {
        stopLock.lock(); defer { stopLock.unlock() }
        return _stopped
    }

    var fullDisplay: DisplayGeometry
    var targetPID: pid_t?
    var lastRegionCheck: Double = 0

    /// `full`: the display the stream captures (default: the current one).
    func configuration(for area: DisplayGeometry, full: DisplayGeometry? = nil) -> SCStreamConfiguration {
        let full = full ?? fullDisplay
        let cfg = SCStreamConfiguration()
        let (w, h) = Mapping.frameSize(widthPt: area.widthPt, heightPt: area.heightPt, scale: area.scale, maxEdge: options.maxEdge)
        cfg.width = w
        cfg.height = h
        if area != full {
            cfg.sourceRect = CGRect(x: area.x - full.x, y: area.y - full.y, width: area.widthPt, height: area.heightPt)
        }
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(max(1, options.maxFPS.rounded())))
        cfg.pixelFormat = kCVPixelFormatType_32BGRA
        cfg.showsCursor = true
        cfg.queueDepth = 3
        return cfg
    }

    /// The crop for `pid`: the bounding box of exactly the windows the mask
    /// keeps (on-screen, layer 0; `windowBounds`), padded and clipped to the
    /// display. Nil when the app shows no such window there.
    ///
    /// It used to take every window of the process in any state and most
    /// layers, so a popup opened by typing, the capture indicator or a window
    /// on another Space could stretch the crop (872x776, 1280x439 seen live)
    /// while the mask still blacked those windows out.
    public static func appRegion(pid: pid_t, in display: DisplayGeometry, pad: Double = 8) -> DisplayGeometry? {
        CaptureSource.cropRegion(windows: windowBounds(pid: pid), display: display, pad: pad)
    }

    /// Private mode's filter: only the bound app's windows on `d`.
    static func appFilter(_ d: SCDisplay, app: SCRunningApplication) -> SCContentFilter {
        SCContentFilter(display: d, including: [app], exceptingWindows: [])
    }

    /// The display the shared app moved to, or nil. A move only when every
    /// normal window has left the original display and all of them fit on
    /// one other display: a hidden, straddling or split app is not a move.
    /// (From public #852 by jiangjiangshishi123.)
    static func movedDisplay(from original: UInt32, displays: [DisplayGeometry],
                             windows: [(x: Double, y: Double, w: Double, h: Double)]) -> UInt32? {
        let rects = windows.filter { $0.w >= 8 && $0.h >= 8 }.map { CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h) }
        guard !rects.isEmpty else { return nil }
        var destination: UInt32?
        for display in displays {
            let area = CGRect(x: display.x, y: display.y, width: display.widthPt, height: display.heightPt)
            if display.id == original && rects.contains(where: { area.intersects($0) }) { return nil }
            if rects.allSatisfy({ area.contains($0) }) {
                guard destination == nil else { return nil }
                destination = display.id
            }
        }
        return destination
    }

    // MARK: Display moves (public #844)

    /// A finished move: the new display, the area frames show, and the filter now on the stream.
    struct DisplayMove {
        var full: DisplayGeometry
        var area: DisplayGeometry
        var filter: SCContentFilter?
    }

    /// The bound app's on-screen normal windows (Quartz points). Replaceable in tests.
    var appWindows: (pid_t) -> [(x: Double, y: Double, w: Double, h: Double)] = { ScreenCapturer.windowBounds(pid: $0) }
    /// Every connected display. Replaceable in tests.
    var displays: () -> [DisplayGeometry] = { Displays.all() }
    /// The display a move is waiting for; every frame is dropped meanwhile.
    var movingTo: UInt32?
    var moveFailReported: UInt32?
    /// Bumped whenever the filter changes: a snapshot asked for before is dropped.
    var filterGeneration = 0

    /// Point the running stream at display `dest` with the same Private-mode
    /// filter (only the bound process instance) and crop rule, then answer
    /// with the new geometry, or nil when it could not. Replaceable in tests.
    lazy var retarget: (UInt32, ProcessIdentity, @escaping (DisplayMove?) -> Void) -> Void = { [weak self] dest, id, done in
        guard let self, let s = self.stream else { return done(nil) }
        let crop = self.options.cropToTarget
        Task {
            guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false),
                  let d = content.displays.first(where: { $0.displayID == dest }),
                  ProcessIdentity.stillBound(id, current: ProcessIdentity.of(id.pid)),
                  let app = ScreenCapturer.capturableApp(pid: id.pid, in: content) else { return done(nil) }
            let full = Displays.geometry(for: dest)
            let area = crop ? (ScreenCapturer.appRegion(pid: id.pid, in: full) ?? full) : full
            let filter = ScreenCapturer.appFilter(d, app: app)
            do {
                try await s.updateContentFilter(filter)
                try await s.updateConfiguration(self.configuration(for: area, full: full))
            } catch {
                return done(nil)
            }
            done(DisplayMove(full: full, area: area, filter: filter))
        }
    }

    /// The shared app's windows all moved to another display: the stream's
    /// filter stays on the display capture started on, so frames there show
    /// no window and the view stalls. Move the filter to the new display.
    /// From the moment the move is seen until the new filter and
    /// configuration are live, every frame is dropped, so nothing of the old
    /// display (or mapped with its geometry) goes out after the move. A failed
    /// move keeps dropping and is tried again a second later.
    /// Returns true while a move is in progress. Runs on the capture queue.
    func followDisplay(_ id: ProcessIdentity) -> Bool {
        guard let dest = Self.movedDisplay(from: fullDisplay.id, displays: displays(), windows: appWindows(id.pid)) else {
            movingTo = nil  // back on (or partly on) the capture display, or hidden: no move
            return false
        }
        if movingTo != dest { onLog?("capture display \(fullDisplay.id) -> \(dest): the shared app moved") }
        movingTo = dest
        regionPending = true
        filterGeneration &+= 1
        retarget(dest, id) { [weak self] move in
            guard let self else { return }
            let applied = mach_absolute_time()
            self.queue.async {
                self.regionPending = false
                guard let move, !self.stopped, self.movingTo == dest else {
                    if move == nil, self.moveFailReported != dest {
                        self.moveFailReported = dest
                        self.onError?("capture could not follow the shared app to another display; retrying, reconnect if it stays blank")
                    }
                    return
                }
                self.fullDisplay = move.full
                self.display = move.area
                if let filter = move.filter { self.snapshotFilter = filter }
                self.filterGeneration &+= 1
                self.regionSince = applied
                self.gate.reset()
                self.movingTo = nil
                self.moveFailReported = nil
                self.onLog?("capture region \(Self.describe(move.area)) on display \(move.full.id)")
            }
        }
        return true
    }

    /// Follow the target app's windows (moved to another display, moved,
    /// resized, a dialog opened). Runs on the capture queue at most once a second.
    func refreshRegionIfDue() {
        guard let id = bound, !regionPending, clock.now() - lastRegionCheck >= 1 else { return }
        lastRegionCheck = clock.now()
        if !options.displayPinned && followDisplay(id) { return }
        guard let pid = targetPID, let s = stream else { return }
        if let onLog {
            // Diagnostics: every change in the process's windows (any layer,
            // on screen or not), even when the crop does not move.
            let wins = Self.regionWindows(pid: pid)
            if wins != lastWindowsLogged {
                lastWindowsLogged = wins
                onLog("capture windows: \(wins)")
            }
        }
        // No window to crop to (closed, minimised, screen locked): keep the
        // current crop instead of widening to the whole display. The mask
        // drops frames that show no window anyway.
        guard let next = Self.appRegion(pid: pid, in: fullDisplay), next != display else { return }
        onLog?("capture region \(Self.describe(display)) -> \(Self.describe(next))")
        // Until the new configuration is live, frames are dropped; afterwards
        // only frames captured after the switch (and of the new size) are
        // used, so no frame is masked or mapped with the other geometry.
        regionPending = true
        s.updateConfiguration(configuration(for: next)) { [weak self] error in
            guard let self else { return }
            let applied = mach_absolute_time()
            self.queue.async {
                if error == nil {
                    self.display = next
                    self.regionSince = applied
                    self.gate.reset()
                }
                self.regionPending = false
            }
        }
    }

    static func describe(_ g: DisplayGeometry) -> String {
        "\(Int(g.x)),\(Int(g.y)) \(Int(g.widthPt))x\(Int(g.heightPt))pt"
    }

    var lastWindowsLogged = ""

    /// Diagnostics: every window of `pid` (any layer, on screen or not), with
    /// the fields that decide whether the mask and crop (windowBounds) count it.
    static func regionWindows(pid: pid_t) -> String {
        guard let list = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        else { return "?" }
        return list.compactMap { w -> String? in
            guard (w[kCGWindowOwnerPID as String] as? Int).map(pid_t.init) == pid,
                  let b = w[kCGWindowBounds as String] as? NSDictionary,
                  let r = CGRect(dictionaryRepresentation: b as CFDictionary), r.width >= 8, r.height >= 8 else { return nil }
            let layer = w[kCGWindowLayer as String] as? Int ?? -1
            let on = w[kCGWindowIsOnscreen as String] as? Bool ?? false
            let alpha = w[kCGWindowAlpha as String] as? Double ?? 1
            return "[layer \(layer) onscreen \(on) alpha \(alpha) \(Int(r.minX)),\(Int(r.minY)) \(Int(r.width))x\(Int(r.height))]"
        }.joined(separator: " ")
    }

    /// Capture-queue state for region switches (see refreshRegionIfDue).
    var regionBegan: Double = 0
    var regionPending = false {
        didSet { if regionPending && !oldValue { regionBegan = clock.now() } }
    }
    var regionSince: UInt64 = 0

    /// The geometry `pb` was captured with, or nil when the frame may belong
    /// to a configuration other than the current one.
    func geometry(of pb: CVPixelBuffer, displayTime: UInt64?) -> DisplayGeometry? {
        if regionPending || movingTo != nil { return nil }
        if let t = displayTime, t < regionSince { return nil }
        let (w, h) = Mapping.frameSize(widthPt: display.widthPt, heightPt: display.heightPt, scale: display.scale, maxEdge: options.maxEdge)
        guard CVPixelBufferGetWidth(pb) == w, CVPixelBufferGetHeight(pb) == h else { return nil }
        return display
    }

    public static func filterComposition(includeOwn: Bool, drawVisible: Bool, drawWindows: [UInt32], me: pid_t,
                                         apps: [(pid: pid_t, bundleID: String?)],
                                         windows: [(id: UInt32, pid: pid_t)] = [],
                                         neverTouch: Set<String>) -> CaptureFilterComposition
    {
        let neverTouchPIDs = NeverTouchFilterTracker.matchingPIDs(apps: apps, ids: neverTouch)
        let draw = Set(drawWindows)
        if !includeOwn {
            // Exclude Freefall's whole application so pills/popovers created
            // after capture starts are still hidden; only visible drawings
            // (if any) are excepted.
            return .excludeApplications(pids: neverTouchPIDs.union([me]),
                                        exceptingWindowIDs: drawVisible ? draw : [])
        }
        if !drawVisible, !draw.isEmpty {
            if neverTouchPIDs.isEmpty { return .excludeWindows(draw) }
            let ownVisible = Set(windows.filter { $0.pid == me && !draw.contains($0.id) }.map(\.id))
            return .excludeApplications(pids: neverTouchPIDs.union([me]), exceptingWindowIDs: ownVisible)
        }
        if neverTouchPIDs.isEmpty { return .excludeWindows([]) }
        return .excludeApplications(pids: neverTouchPIDs, exceptingWindowIDs: [])
    }

    static func appSnapshots(_ apps: [SCRunningApplication]) -> [(pid: pid_t, bundleID: String?)] {
        apps.map { (pid: $0.processID, bundleID: $0.bundleIdentifier) }
    }

    /// Running apps as NSWorkspace reports them: the single source for both
    /// the Never touch refresh check and the set recorded as applied.
    /// ScreenCaptureKit's applications can omit windowless helpers, so mixing
    /// the two lists would keep needsRefresh true forever.
    static func neverTouchRunningApps() -> [(pid: pid_t, bundleID: String?)] {
        NSWorkspace.shared.runningApplications.map { (pid: $0.processIdentifier, bundleID: $0.bundleIdentifier) }
    }

    static func windowSnapshots(_ windows: [SCWindow]) -> [(id: UInt32, pid: pid_t)] {
        windows.compactMap { w in
            guard let pid = w.owningApplication?.processID else { return nil }
            return (id: w.windowID, pid: pid)
        }
    }
    /// The whole display, with Freefall's own windows left out except the
    /// drawing layer while the model may see its drawings (OwnWindowFilter).
    static func displayFilter(_ d: SCDisplay, content: SCShareableContent, includeOwn: Bool, me: pid_t,
                              neverTouch: Set<String> = []) -> SCContentFilter {
        let layer = OwnWindows.drawLayer()
        if !neverTouch.isEmpty {
            let plan = filterComposition(includeOwn: includeOwn, drawVisible: layer.visible, drawWindows: layer.ids, me: me,
                                         apps: appSnapshots(content.applications), windows: windowSnapshots(content.windows),
                                         neverTouch: neverTouch)
            switch plan {
            case .excludeApplications(let pids, let keep):
                let apps = content.applications.filter { pids.contains($0.processID) }
                let exceptions = content.windows.filter { keep.contains($0.windowID) && $0.owningApplication?.processID == me }
                return SCContentFilter(display: d, excludingApplications: apps, exceptingWindows: exceptions)
            case .excludeWindows(let ids):
                return SCContentFilter(display: d, excludingWindows: content.windows.filter { ids.contains($0.windowID) })
            }
        }
        let choice = OwnWindowFilter.choose(includeOwn: includeOwn, drawVisible: layer.visible, drawWindows: layer.ids)
        switch choice {
        case .excludeApp(let except):
            let own = content.applications.filter { $0.processID == me }
            let keep = content.windows.filter { except.contains($0.windowID) }
            return SCContentFilter(display: d, excludingApplications: own, exceptingWindows: keep)
        case .excludeWindows(let ids):
            return SCContentFilter(display: d, excludingWindows: content.windows.filter { ids.contains($0.windowID) })
        }
    }

    var drawObserver: NSObjectProtocol?
    private var protectedDisplay: SCDisplay?
    private var protectedApps: ProtectedFilterUpdates?
    private var lastAppCheck: Double = -1

    /// Refresh the native exclusion when a protected app or helper launches.
    /// Per-frame masking remains in effect while the new filter is pending.
    func refreshProtectedAppsIfDue() {
        guard let d = protectedDisplay, let updates = protectedApps, let s = stream,
              !stopped, clock.now() - lastAppCheck >= 0.5 else { return }
        lastAppCheck = clock.now()
        let apps = Self.neverTouchRunningApps()
        guard updates.begin(apps) else { return }
        Task { [weak self] in
            var applied = false
            defer { updates.finish(applied: applied ? apps : nil) }
            guard let self else { return }
            guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false),
                  !self.stopped, self.stream === s else { return }
            let filter = Self.displayFilter(d, content: content, includeOwn: self.options.includeOwnWindows,
                                            me: getpid(), neverTouch: self.options.neverTouchBundleIDs)
            do { try await s.updateContentFilter(filter) } catch { return }
            guard !self.stopped, self.stream === s else { return }
            self.setSnapshotFilter(filter)
            applied = true
        }
    }

    /// The drawing panels were rebuilt or the user hid or showed them to the
    /// model: rebuild the filter of a running full-display capture.
    func followDrawLayer(_ d: SCDisplay) {
        guard drawObserver == nil else { return }
        let includeOwn = options.includeOwnWindows
        drawObserver = NotificationCenter.default.addObserver(forName: DrawOverlayController.windowsChanged, object: nil,
                                                              queue: .main) { [weak self] _ in
            guard let self, let s = self.stream else { return }
            Task {
                guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
                else { return }
                let me = ProcessInfo.processInfo.processIdentifier
                let filter = Self.displayFilter(d, content: content, includeOwn: includeOwn, me: me,
                                                neverTouch: self.options.neverTouchBundleIDs)
                do { try await s.updateContentFilter(filter) } catch { return }
                self.setSnapshotFilter(filter)  // quiet-stream snapshots see the same windows
            }
        }
    }

    public func stop() {
        if let o = drawObserver { NotificationCenter.default.removeObserver(o); drawObserver = nil }
        stopLock.lock()
        _stopped = true
        stopLock.unlock()
        stopWatchdog()
        retire { _ in }
    }

    /// The watchdog also uses this after ending delivery. Leave stopped
    /// false in that case so the session can schedule its replacement.
    func retire(_ done: @escaping (Bool) -> Void) {
        let s = stream
        stream = nil
        guard let s else { return done(true) }
        Task {
            let stopped = (try? await s.stopCapture()) != nil
            DispatchQueue.main.async { done(stopped) }
        }
    }

    /// The target process instance this capture is bound to (nil without a target app).
    var bound: ProcessIdentity?

    /// Password fields to black out of every frame (SecureFieldMask): the
    /// shared app's in Private mode, the whole screen's otherwise. A held
    /// verdict sends nothing. Replaceable in tests.
    var secureFields: (SecureFieldMask.Scope) -> SecureFieldMask.Verdict = { SecureFieldMask.shared.verdict($0) }
    /// The last reason frames were held, so the log says it once per change.
    var lastHold: SecureFieldMask.Hold?
    /// When the current hold began (session clock), and whether it was
    /// reported: after `holdReportAfter` s of holding, `onHold` tells the
    /// session (reason, since), and again with nil once frames flow.
    var holdSince: Double?
    var holdReported: SecureFieldMask.Hold?
    var holdReportAfter = 2.0
    public var onHold: ((SecureFieldMask.Hold?, Double) -> Void)?
    /// The mask's own log lines go to this capturer's log.
    func wireMaskLog() {
        SecureFieldMask.shared.onLog = { [weak self] in self?.onLog?($0) }
    }
    public static let needsAccessibility = accessibilityMessage(page: ControlPermission.page())

    /// Names the page that holds the switch on this macOS: Device Control and
    /// Data Access on 27.0 to 27.2, not Accessibility (public #1582, #1595).
    static func accessibilityMessage(page: String) -> String {
        "Freefall needs Accessibility access to hide password fields, so no screen is sent until it is allowed in System Settings > Privacy & Security > \(page)."
    }

    /// Derive masks from all layers, including floating app windows. If the
    /// native list is unavailable or malformed, mask the entire display.
    static func protectedRects(_ list: [[String: Any]]?, ids: Set<String>, display: DisplayGeometry,
                               windowServer: pid_t?, bundle: (pid_t) -> String?) -> [CGRect] {
        guard !ids.isEmpty else { return [] }
        guard let list, !list.isEmpty else { return [display.bounds] }
        var windows: [CaptureSource.Window] = []
        var known: [pid_t: String] = [:]
        for w in list {
            if let a = (w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue, a <= 0 { continue }
            guard let b = w[kCGWindowBounds as String] as? NSDictionary,
                  let rect = CGRect(dictionaryRepresentation: b as CFDictionary), !rect.isInfinite, !rect.isNull,
                  rect.minX.isFinite, rect.minY.isFinite, rect.width.isFinite, rect.height.isFinite else {
                return [display.bounds]
            }
            let pid = (w[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value ?? -1
            if known[pid] == nil { known[pid] = pid > 0 ? (bundle(pid) ?? "") : "" }
            windows.append(.init(pid: pid, onScreen: true, layer: w[kCGWindowLayer as String] as? Int ?? 0,
                                 x: rect.minX, y: rect.minY, w: rect.width, h: rect.height, bundleID: known[pid]))
        }
        return CaptureSource.protectedWindows(windows, neverTouch: ids, windowServer: windowServer)
            .map { CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h) }
    }

    /// Password manager windows on screen now (Quartz points), blacked out
    /// with the password fields. Replaceable in tests.
    lazy var passwordManagerWindows: () -> [CGRect] = { [weak self] in
        guard let self else { return [] }
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        let target = self.options.guardsFrames ? self.bound?.pid : nil
        let bundle: (pid_t) -> String? = { NSRunningApplication(processIdentifier: $0)?.bundleIdentifier }
        var masks = self.options.hidePasswordManagers ? PasswordManagers.rects(list ?? [], capturedPID: target, bundleOf: bundle) : []
        if !self.options.neverTouchBundleIDs.isEmpty && target == nil {
            masks += Self.protectedRects(list, ids: self.options.neverTouchBundleIDs, display: self.display,
                                         windowServer: WindowServerProcess.pid, bundle: bundle)
        }
        return masks
    }

    /// The list read for the previous frame: it was current before this
    /// frame's pixels were captured.
    var lastPasswordManagerWindows: [CGRect] = []

    /// The windows read before this frame was captured (the last read) and
    /// now, after it arrived: a vault that opened or closed in between is
    /// blacked out either way.
    func hiddenWindows() -> [CGRect] {
        guard options.hidePasswordManagers || !options.neverTouchBundleIDs.isEmpty else { return [] }
        let now = passwordManagerWindows()
        defer { lastPasswordManagerWindows = now }
        return lastPasswordManagerWindows + now
    }

    /// The fields to mask, or nil when this frame is held.
    func maskFields(_ scope: SecureFieldMask.Scope) -> [CGRect]? {
        switch secureFields(scope) {
        case .mask(let fields):
            if lastHold != nil { onLog?("frames resumed: password fields can be hidden again") }
            lastHold = nil
            if holdReported != nil { onHold?(nil, holdSince ?? 0) }
            holdSince = nil
            holdReported = nil
            return fields
        case .hold(let why):
            let now = clock.now()
            let since = holdSince ?? now
            holdSince = since
            if now - since >= holdReportAfter, holdReported != why {
                holdReported = why
                onHold?(why, since)
            }
            if lastHold != why {
                lastHold = why
                onLog?(why.rawValue)
                if why == .noAccess { onError?(Self.needsAccessibility) }
            }
            return nil
        }
    }

    public func stream(_ stream: SCStream, didStopWithError error: Error) { streamStopped(error) }

    /// The system stopped the stream. The session starts a new capture; until
    /// then the watchdog must not take the dead stream's silence for a quiet
    /// screen and send pictures of its old display.
    func streamStopped(_ error: Error) {
        stopLock.lock()
        streamEnded = true
        stopLock.unlock()
        stopWatchdog()
        onError?("capture stopped: \(error.localizedDescription)")
        onStop?(error)
    }

    public func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen else { return }
        guard canSendFrames, sb.isValid, let pb = sb.imageBuffer else { return }
        let info = (CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first
        let displayTime = (info?[.displayTime] as? NSNumber)?.uint64Value
        // When these pixels were on screen (an idle frame: nothing changed
        // since), so the brain can place the frame after an input it saw
        // posted even when the frame beats that input's acknowledgement.
        let captured = displayTime.flatMap { clock.at(hostTicks: $0) }
        let raw = info?[.status] as? Int
        let status = raw.flatMap { SCFrameStatus(rawValue: $0) }
        if raw != nil && status == nil { return }
        process(pb, status: status, displayTime: displayTime, captured: captured)
    }

    // MARK: Quiet streams (public #1307)

    var lastDisplayCheck: Double = -.infinity
    var snapshotTried = false
    /// Last usable sample or snapshot, including idle and privacy-held frames.
    var lastCallback: Double = -1
    var snapshotPending = false
    var watchdog: DispatchSourceTimer?
    /// The stream's current content filter, for `snapshot`.
    var snapshotFilter: SCContentFilter?
    /// One fresh picture with the stream's own filter and `cfg`, or nil.
    /// Replaceable in tests.
    lazy var snapshot: (SCStreamConfiguration, @escaping (CVPixelBuffer?) -> Void) -> Void = { [weak self] cfg, done in
        guard let filter = self?.snapshotFilter else { return done(nil) }
        SCScreenshotManager.captureSampleBuffer(contentFilter: filter, configuration: cfg) { sb, _ in done(sb?.imageBuffer) }
    }

    /// ScreenCaptureKit can stop calling back on a quiet display (a still
    /// window on a 1x external display sent no idle frames for 8.9 s), and
    /// the heartbeat only runs inside a callback. When neither a callback nor
    /// a frame came for a whole heartbeat, ask once for a fresh screenshot
    /// with the same filter and configuration and handle it like a stream
    /// frame: same geometry check, Private-mode binding and password mask.
    /// New pixels, never an old frame with a new time. Runs on the capture queue.
    func quietTick() {
        guard canSendFrames else { return }
        let asked = clock.now()
        // The display can disappear without a stop callback. Compare the
        // actual source even if the old stream keeps delivering idle frames.
        if asked - lastDisplayCheck >= 1 {
            lastDisplayCheck = asked
            guard displays().contains(fullDisplay) else {
                streamStopped(CaptureInterruption.display)
                return
            }
        }
        // Give the quiet-screen fallback a chance first. One good sample
        // while a snapshot is outstanding buys time but cannot disarm this.
        let timeout = max(5, 4 * options.heartbeat)
        if ((snapshotTried || snapshotPending) && asked - lastCallback >= timeout) ||
            (regionPending && asked - regionBegan >= timeout) {
            streamStopped(CaptureInterruption.silent)
            return
        }
        guard !snapshotPending, !regionPending else { return }
        guard asked - lastCallback >= options.heartbeat, asked - lastSent >= options.heartbeat else { return }
        snapshotTried = true
        snapshotPending = true
        let generation = filterGeneration
        snapshot(configuration(for: display)) { [weak self] pb in
            guard let self else { return }
            self.queue.async {
                self.snapshotPending = false
                // A stream callback since speaks for the screen itself; a
                // filter change since (display move) makes the picture stale.
                guard let pb, self.canSendFrames, self.lastCallback < asked, self.filterGeneration == generation else { return }
                // The pixels were taken after `asked`: that is the earliest they can date from.
                self.process(pb, status: nil, displayTime: nil, captured: asked)
            }
        }
    }

    private func beginWatchdog(filter: SCContentFilter) {
        queue.async { [self] in
            snapshotFilter = filter
            lastCallback = clock.now()
            if canSendFrames { startWatchdog() }
        }
    }

    private func setSnapshotFilter(_ filter: SCContentFilter) {
        queue.async { self.snapshotFilter = filter }
    }

    func startWatchdog() {
        let t = DispatchSource.makeTimerSource(queue: queue)
        t.schedule(deadline: .now() + options.heartbeat, repeating: max(0.1, options.heartbeat / 2))
        t.setEventHandler { [weak self] in self?.quietTick() }
        t.resume()
        watchdog = t
    }

    /// The user stopped sharing (the menu bar's screen sharing menu), not the
    /// system. ScreenCaptureKit's own code: never the localized text.
    static func stoppedByUser(_ error: Error) -> Bool {
        let e = error as NSError
        return e.domain == SCStreamError.errorDomain && e.code == SCStreamError.Code.userStopped.rawValue
    }

    func stopWatchdog() {
        queue.async { [self] in
            watchdog?.cancel()
            watchdog = nil
        }
    }

    /// One picture from the stream or a quiet-stream snapshot. `status` nil:
    /// a complete frame.
    func process(_ pb: CVPixelBuffer, status: SCFrameStatus?, displayTime: UInt64?, captured: Double?) {
        guard canSendFrames else { return }
        refreshRegionIfDue()
        // This frame's own geometry: masking and mapping never use another config's.
        guard let area = geometry(of: pb, displayTime: displayTime) else { return }
        // Only complete frames carry new pixels; idle/blank/suspended do not.
        if let status, status != .complete {
            if status != .idle { return }
            lastCallback = clock.now()
            snapshotTried = false
            heartbeatIfDue(pb, area: area, captured: captured)
            return
        }
        framesSeen += 1
        let w = CVPixelBufferGetWidth(pb), h = CVPixelBufferGetHeight(pb)
        CVPixelBufferLockBaseAddress(pb, .readOnly)
        let grid = CVPixelBufferGetBaseAddress(pb).map {
            FrameGate.grid(bytes: $0, width: w, height: h, bytesPerRow: CVPixelBufferGetBytesPerRow(pb))
        }
        CVPixelBufferUnlockBaseAddress(pb, .readOnly)
        guard let grid else { return }
        lastCallback = clock.now()
        snapshotTried = false
        let changed = gate.feed(grid, width: w, height: h)
        if changed != nil || clock.now() - lastSent >= options.heartbeat {
            // An empty rect marks a heartbeat: same picture, nothing to re-check.
            emit(pb, width: w, height: h, changed: changed ?? [], area: area, captured: captured)
        }
    }

    func heartbeatIfDue(_ pb: CVPixelBuffer, area: DisplayGeometry, captured: Double? = nil) {
        guard clock.now() - lastSent >= options.heartbeat else { return }
        emit(pb, width: CVPixelBufferGetWidth(pb), height: CVPixelBufferGetHeight(pb), changed: [], area: area, captured: captured)
    }

    func emit(_ pb: CVPixelBuffer, width: Int, height: Int, changed: [Int]?, area: DisplayGeometry, captured: Double? = nil) {
        guard !stopped else { return }
        refreshProtectedAppsIfDue()
        let jpeg: Data?
        var windows: Int?
        if options.guardsFrames {
            // Private mode: only while the bound process instance is
            // alive, and only the pixels inside its own window rectangles,
            // whatever the capture filter returned. No window here: send nothing.
            guard let id = bound, boundAlive(id), let fields = maskFields(.app(id.pid)) else { return }
            let image = Self.redacted(CIImage(cvPixelBuffer: pb), fields: fields + hiddenWindows(), width: width, height: height,
                                      area: area)
            guard let out = Self.maskedJPEG(image, windows: appWindows(id.pid),
                                            width: width, height: height, area: area, quality: options.jpegQuality, context: ci)
            else { return }
            windows = out.windows
            jpeg = out.jpeg
            // The process may have exited while encoding: drop the frame.
            guard boundAlive(id) else { return }
        } else {
            guard let fields = maskFields(.screen(front: Apps.pid(of: Apps.frontmost))) else { return }
            let image = Self.redacted(CIImage(cvPixelBuffer: pb), fields: fields + hiddenWindows(), width: width, height: height,
                                      area: area)
            jpeg = Self.jpeg(image, quality: options.jpegQuality, context: ci)
        }
        guard let jpeg, !stopped else { return }
        send(jpeg, width: width, height: height, changed: changed, area: area, windows: windows, captured: captured)
    }

    /// True while the bound process still runs under its pid. Once it exits
    /// (or the pid now belongs to another process) capture stops for good:
    /// a relaunch needs an explicit new session.
    func boundAlive(_ id: ProcessIdentity) -> Bool {
        if ProcessIdentity.stillBound(id, current: ProcessIdentity.of(id.pid)) { return true }
        stop()
        onError?("capture stopped: the target app exited")
        return false
    }

    /// On-screen normal windows of one process, Quartz global points.
    static func windowBounds(pid: pid_t) -> [(x: Double, y: Double, w: Double, h: Double)] {
        guard let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return []
        }
        return info.compactMap { w in
            guard (w[kCGWindowOwnerPID as String] as? pid_t) == pid, (w[kCGWindowLayer as String] as? Int) == 0,
                  let b = w[kCGWindowBounds as String] as? [String: CGFloat] else { return nil }
            return (Double(b["X"] ?? 0), Double(b["Y"] ?? 0), Double(b["Width"] ?? 0), Double(b["Height"] ?? 0))
        }
    }

    /// The pure part of emit() for target-app capture: black out everything
    /// outside the app's window rectangles (Quartz points) in a frame showing
    /// `area`, then encode. Nil when no window is in the frame (send nothing).
    static func maskedJPEG(_ img: CIImage, windows: [(x: Double, y: Double, w: Double, h: Double)], width: Int, height: Int,
                           area: DisplayGeometry, quality: Double, context: CIContext) -> (jpeg: Data, windows: Int)? {
        let rects = CaptureSource.maskRects(windows: windows, mapping: Mapping(shotW: width, shotH: height, display: area))
        guard !rects.isEmpty, let data = jpeg(masked(img, rects: rects, height: height), quality: quality, context: context) else {
            return nil
        }
        return (data, rects.count)
    }

    /// Black out `fields` (Quartz global points) in a frame showing `area`,
    /// rounded outward with a 2 px margin; fields off this frame are ignored.
    static func redacted(_ img: CIImage, fields: [CGRect], width: Int, height: Int, area: DisplayGeometry) -> CIImage {
        guard !fields.isEmpty, area.widthPt > 0, area.heightPt > 0 else { return img }
        let sx = Double(width) / area.widthPt, sy = Double(height) / area.heightPt
        var out = img
        for f in fields where [f.origin.x, f.origin.y, f.size.width, f.size.height].allSatisfy(\.isFinite) && f.size.width > 0 && f.size.height > 0 {
            let top = (Double(f.minY) - area.y) * sy
            let px = CGRect(x: (Double(f.minX) - area.x) * sx, y: Double(height) - top - Double(f.height) * sy,
                            width: Double(f.width) * sx, height: Double(f.height) * sy)  // CI is bottom-left
            let r = px.insetBy(dx: -2, dy: -2).integral.intersection(img.extent)
            if !r.isNull && !r.isEmpty { out = CIImage(color: .black).cropped(to: r).composited(over: out) }
        }
        return out
    }

    /// Black frame with only `rects` (frame pixels, top-left origin) copied in.
    static func masked(_ img: CIImage, rects: [[Int]], height: Int) -> CIImage {
        var out = CIImage(color: .black).cropped(to: img.extent)
        for r in rects {
            let ci = CGRect(x: r[0], y: height - r[1] - r[3], width: r[2], height: r[3])  // CI is bottom-left
            out = img.cropped(to: ci).composited(over: out)
        }
        return out
    }

    func send(_ jpeg: Data, width: Int, height: Int, changed: [Int]?, area: DisplayGeometry, windows: Int?, captured: Double? = nil) {
        seq &+= 1
        let ts = clock.now()
        lastSent = ts
        framesSent += 1
        onFrame(CapturedFrame(jpeg: jpeg, seq: seq, ts: ts, width: width, height: height, display: area, changedRect: changed,
                              cropped: area != fullDisplay, windows: windows, captured: captured))
    }

    static func jpeg(_ pb: CVPixelBuffer, quality: Double, context: CIContext) -> Data? {
        jpeg(CIImage(cvPixelBuffer: pb), quality: quality, context: context)
    }

    static func jpeg(_ img: CIImage, quality: Double, context: CIContext) -> Data? {
        guard let cg = context.createCGImage(img, from: img.extent) else { return nil }
        return jpeg(cg, quality: quality)
    }

    static func jpeg(_ cg: CGImage, quality: Double) -> Data? {
        let data = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dest, cg, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
        return CGImageDestinationFinalize(dest) ? data as Data : nil
    }
}

/// One frozen snapshot of the display under the pointer for the region-selection overlay.
public struct FrozenDisplayCapture: @unchecked Sendable {
    public var image: CGImage
    public var display: DisplayGeometry
    /// Front-to-back selectable normal windows on `display` (Quartz global points).
    public var windows: [RegionWindow]
    /// Non-nil in Private mode: selections outside `targetWindows` are refused.
    public var privateTargetApp: String?
    public var targetWindows: [CGRect]

    public init(image: CGImage, display: DisplayGeometry, windows: [RegionWindow],
                privateTargetApp: String? = nil, targetWindows: [CGRect] = []) {
        self.image = image
        self.display = display
        self.windows = windows
        self.privateTargetApp = privateTargetApp
        self.targetWindows = targetWindows
    }
}

extension ScreenCapturer {
    /// Extract front-to-back selectable layer-0 windows on `display` from
    /// `CGWindowListCopyWindowInfo` rows. Pure, so window hit-testing and
    /// Private mode filtering are unit-tested without reading the live screen.
    public static func regionWindows(from info: [[String: Any]], on display: DisplayGeometry, ownPID: pid_t,
                                     targetPID: pid_t? = nil, includeOwn: Bool = false) -> [RegionWindow] {
        var out: [RegionWindow] = []
        for w in info {
            guard (w[kCGWindowLayer as String] as? Int) == 0,
                  let ownerPID = (w[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value,
                  (includeOwn || ownerPID != ownPID),
                  ((w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 1) > 0,
                  let b = w[kCGWindowBounds as String] as? NSDictionary,
                  let r = CGRect(dictionaryRepresentation: b as CFDictionary) else { continue }
            let clipped = display.bounds.intersection(r)
            guard !clipped.isNull, clipped.width >= RegionSelectionLogic.minSelectionPt,
                  clipped.height >= RegionSelectionLogic.minSelectionPt else { continue }
            let id = (w[kCGWindowNumber as String] as? NSNumber)?.uint32Value ?? 0
            let owner = w[kCGWindowOwnerName as String] as? String
            let title = w[kCGWindowName as String] as? String
            let isTarget = targetPID.map { ownerPID == $0 } ?? true
            out.append(RegionWindow(id: id, pid: ownerPID, owner: owner, title: title, frame: clipped, isTarget: isTarget))
        }
        return out
    }

    /// Evaluate `SecureFieldMask` for a one-shot frozen display capture.
    /// Fails closed on any hold (no Accessibility, uncheckable field, or a
    /// focused password field without bounds) and runs a synchronous scan for
    /// the target/frontmost app so first-shot captures also redact unfocused
    /// password fields.
    public static func frozenSecureFields(
        scope: SecureFieldMask.Scope,
        verdict: (SecureFieldMask.Scope) -> SecureFieldMask.Verdict = { SecureFieldMask.shared.verdict($0) },
        scan: ((pid_t) -> SecureFieldMask.Scan)? = nil
    ) -> Result<[CGRect], RegionSelectionError> {
        switch verdict(scope) {
        case .hold(let why):
            return .failure(.secureHold(why.overlayText))
        case .mask(var fields):
            let pid: pid_t?
            switch scope {
            case .app(let p): pid = p
            case .screen(let front): pid = front
            }
            if let pid, pid != getpid() {
                let scanner = scan ?? { SecureFieldMask.scanSecure(pid: $0) }
                let result = scanner(pid)
                guard !result.capped else { return .failure(.secureHold(SecureFieldMask.Hold.webPageTooLarge.overlayText)) }
                fields += result.rects
            }
            return .success(fields)
        }
    }

    /// Async wrapper for `frozenSecureFields` used by one-shot frozen display
    /// capture: web pages (`AXWebArea`) start an asynchronous page check on
    /// first touch and transiently return `.webFieldUnknown` / `.webPageHidden`
    /// until that check finishes. Retries briefly for those transient holds,
    /// then fails closed on any remaining hold.
    public static func frozenSecureFieldsAsync(
        scope: SecureFieldMask.Scope,
        verdict: @escaping (SecureFieldMask.Scope) -> SecureFieldMask.Verdict = { SecureFieldMask.shared.verdict($0) },
        scan: ((pid_t) -> SecureFieldMask.Scan)? = nil,
        maxAttempts: Int = 10,
        retryDelayNs: UInt64 = 50_000_000
    ) async -> Result<[CGRect], RegionSelectionError> {
        let attempts = max(1, maxAttempts)
        for attempt in 0..<attempts {
            switch verdict(scope) {
            case .hold(let why) where (why == .webFieldUnknown || why == .webPageHidden) && attempt < attempts - 1:
                if retryDelayNs > 0 { try? await Task.sleep(nanoseconds: retryDelayNs) }
                if Task.isCancelled { return .failure(.secureHold(why.overlayText)) }
            case .hold(let why):
                return .failure(.secureHold(why.overlayText))
            case .mask(let fields):
                return frozenSecureFields(scope: scope, verdict: { _ in .mask(fields) }, scan: scan)
            }
        }
        return .failure(.secureHold(SecureFieldMask.Hold.webFieldUnknown.overlayText))
    }

    /// Black out any secure-field rects (Quartz global points) on a frozen
    /// display capture before it enters the selection overlay or crop encoder.
    /// Fails closed (returns `nil`) if `fields` is non-empty and rendering fails.
    public static func redactFrozenImage(
        _ shot: CGImage,
        fields: [CGRect],
        display: DisplayGeometry,
        context: CIContext = CIContext(options: [.cacheIntermediates: false]),
        render: ((CIImage, CGRect) -> CGImage?)? = nil
    ) -> CGImage? {
        guard !fields.isEmpty else { return shot }
        let out = Self.redacted(CIImage(cgImage: shot), fields: fields, width: shot.width, height: shot.height, area: display)
        let bounds = CGRect(x: 0, y: 0, width: shot.width, height: shot.height)
        let makeImage = render ?? { context.createCGImage($0, from: $1) }
        return makeImage(out, bounds)
    }

    /// Capture one frozen frame of the display under `pointer` for the region
    /// selection overlay. Enforces `SecureFieldMask` (failing closed when
    /// Accessibility is off or a focused field cannot be checked, and blacking
    /// out password fields before the overlay or crop sees them) and respects
    /// Private mode: in `.app` mode, binds to the target app process instance,
    /// captures only its windows, masks everything else black, and fails closed
    /// if the target app has no window on screen.
    public static func captureFrozenDisplay(at pointer: CGPoint, mode: CaptureMode, targetApp: String?,
                                            boundTo expected: ProcessIdentity?, hidePasswordManagers: Bool = true,
                                            neverTouch: Set<String> = []) async throws -> FrozenDisplayCapture {
        let frontPID = Apps.frontmost?.processIdentifier
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        guard let pointerDisplay = Displays.containing(pointer),
              let scDisplay = content.displays.first(where: { $0.displayID == pointerDisplay.id }) else {
            throw NSError(domain: "Freefall", code: 1, userInfo: [NSLocalizedDescriptionKey: "No display available to capture."])
        }
        let display = Displays.geometry(for: scDisplay.displayID)
        let me = ProcessInfo.processInfo.processIdentifier

        let cfg = SCStreamConfiguration()
        cfg.width = max(1, Int((display.widthPt * display.scale).rounded()))
        cfg.height = max(1, Int((display.heightPt * display.scale).rounded()))
        cfg.pixelFormat = kCVPixelFormatType_32BGRA
        cfg.showsCursor = false
        cfg.scalesToFit = true

        let ci = CIContext(options: [.cacheIntermediates: false])

        func windowList() throws -> [[String: Any]] {
            try Task.checkCancellation()
            guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                                        kCGNullWindowID) as? [[String: Any]] else {
                throw RegionSelectionError.encodingFailed
            }
            return list
        }
        func vaults(_ windows: [[String: Any]]) -> [CGRect] {
            let bundle: (pid_t) -> String? = { NSRunningApplication(processIdentifier: $0)?.bundleIdentifier }
            var masks = hidePasswordManagers ? PasswordManagers.rects(windows, capturedPID: expected?.pid, bundleOf: bundle) : []
            if mode == .screen && !neverTouch.isEmpty {
                masks += Self.protectedRects(windows, ids: neverTouch, display: display,
                                             windowServer: WindowServerProcess.pid, bundle: bundle)
            }
            return masks
        }

        if mode == .app {
            guard let targetName = targetApp, !targetName.isEmpty else {
                throw RegionSelectionError.noTargetWindow("your chosen app")
            }
            guard let bound = expected, ProcessIdentity.stillBound(bound, current: ProcessIdentity.of(bound.pid)),
                  let scApp = Self.capturableApp(pid: bound.pid, in: content),
                  !NeverTouchApps.blocksApp(bundleID: scApp.bundleIdentifier, ids: neverTouch) else {
                throw RegionSelectionError.noTargetWindow(targetName)
            }
            let scope = SecureFieldMask.Scope.app(bound.pid)
            var secureFields = try await Self.frozenSecureFieldsAsync(scope: scope).get()
            let preRawList = try windowList()
            secureFields += vaults(preRawList)
            let preWindows = Self.regionWindows(from: preRawList, on: display, ownPID: me, targetPID: bound.pid, includeOwn: false)
                .filter(\.isTarget)
            guard !preWindows.isEmpty else {
                throw RegionSelectionError.noTargetWindow(targetName)
            }
            let filter = SCContentFilter(display: scDisplay, including: [scApp], exceptingWindows: [])
            let shot = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg)
            guard ProcessIdentity.stillBound(bound, current: ProcessIdentity.of(bound.pid)) else {
                throw RegionSelectionError.noTargetWindow(targetName)
            }
            let rawList = try windowList()
            secureFields += vaults(rawList)
            secureFields += try await Self.frozenSecureFieldsAsync(scope: scope).get()
            let windows = Self.regionWindows(from: rawList, on: display, ownPID: me, targetPID: bound.pid, includeOwn: false)
                .filter(\.isTarget)
            let targetRects = windows.map(\.frame)
            let rawBounds = targetRects.map { (x: Double($0.minX), y: Double($0.minY), w: Double($0.width), h: Double($0.height)) }
            let maskRects = CaptureSource.maskRects(windows: rawBounds, mapping: Mapping(shotW: shot.width, shotH: shot.height, display: display))
            let redactedImg = Self.redacted(CIImage(cgImage: shot), fields: secureFields, width: shot.width, height: shot.height, area: display)
            guard !targetRects.isEmpty, !maskRects.isEmpty,
                  let maskedCG = ci.createCGImage(Self.masked(redactedImg, rects: maskRects, height: shot.height),
                                                  from: CGRect(x: 0, y: 0, width: shot.width, height: shot.height)) else {
                throw RegionSelectionError.noTargetWindow(targetName)
            }
            return FrozenDisplayCapture(image: maskedCG, display: display, windows: windows,
                                        privateTargetApp: targetName, targetWindows: targetRects)
        }

        guard expected == nil, targetApp == nil else { throw RegionSelectionError.encodingFailed }
        let before = try windowList()
        let externalPID = Self.regionWindows(from: before, on: display, ownPID: me).first?.pid
        let scope = SecureFieldMask.Scope.screen(front: frontPID == me ? externalPID : (frontPID ?? externalPID))
        var secureFields = try await Self.frozenSecureFieldsAsync(scope: scope).get()
        secureFields += vaults(before)
        try Task.checkCancellation()
        let filter = Self.displayFilter(scDisplay, content: content, includeOwn: false, me: me, neverTouch: neverTouch)
        let shot = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg)
        guard Apps.frontmost?.processIdentifier == frontPID else {
            throw RegionSelectionError.secureHold("The active app changed. Select the area again.")
        }
        let rawList = try windowList()
        secureFields += vaults(rawList)
        secureFields += try await Self.frozenSecureFieldsAsync(scope: scope).get()
        guard let redactedShot = Self.redactFrozenImage(shot, fields: secureFields, display: display, context: ci) else {
            throw RegionSelectionError.encodingFailed
        }
        let windows = Self.regionWindows(from: rawList, on: display, ownPID: me).filter {
            neverTouch.isEmpty || !NeverTouchApps.blocksApp(bundleID: NSRunningApplication(processIdentifier: $0.pid)?.bundleIdentifier, ids: neverTouch)
        }
        return FrozenDisplayCapture(image: redactedShot, display: display, windows: windows)
    }
}
