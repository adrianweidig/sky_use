import AppKit
import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

@MainActor @Suite(.serialized) struct RegionSelectionClientTests {
    @Test func aReplacedPrivateCaptureDropsItsLateFrameAndStopsItsWatch() async {
        var config = SessionConfig()
        config.inputTap = false
        config.captureMode = .app
        config.targetApp = "Fixture"
        config.watchUI = true
        let session = ClientSession(config: config)
        let source = session.newCapturer()
        session.capturer = source
        session.activeWatchID = "watch"
        var dismissals = 0
        session.events.dismissAttachments = { dismissals += 1 }
        let display = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 100, scale: 1)
        let frame = CapturedFrame(jpeg: Data(), seq: 1, ts: 1, width: 100, height: 100, display: display)
        source.onFrame(frame)  // delivery is queued on main
        session.captureContextEnded()
        session.capturer = session.newCapturer()
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            DispatchQueue.main.async { done.resume() }
        }
        #expect(session.stopped && dismissals == 1)
        #expect(session.lastScreenFrameAt == nil && session.lastFrameSeq == 0)
    }

    @Test func privateModeWithoutATargetNeverAdvertisesWatch() {
        var config = SessionConfig()
        config.inputTap = false
        config.captureMode = .app
        config.watchUI = true
        let client = ClientSession(config: config)
        #expect(!client.capabilities.contains("watch"))
        #expect(!client.capabilities.contains("tutorial"))
        #expect(!client.controlWatch(WatchControl(id: "watch", action: "start", question: "Ready?")))
        #expect(client.regionScope == nil)
    }

    @Test func frozenMappingSurvivesFreshFramesButNeverFallsBackAfterEviction() throws {
        var config = SessionConfig()
        config.inputTap = false
        config.captureEnabled = false
        let session = ClientSession(config: config)
        #expect(session.regionScope == nil)
        let screen = DisplayGeometry(id: 5, x: -1800, y: 0, widthPt: 1800, heightPt: 1200, scale: 2)
        let map = try #require(Mapping.forRegion(CGRect(x: -520, y: 120, width: 180, height: 110), on: screen))
        let first = session.rememberRegion(map)
        let live = Mapping(shotW: 900, shotH: 600, display: screen)
        for i: UInt32 in 1...80 {
            session.frames[i] = live
            session.latest = live
        }
        #expect(session.mapping(for: first) == map)
        #expect(session.mapping(for: nil) == live)
        #expect(session.mapping(for: 80) == live)
        for _ in 1...16 { _ = session.rememberRegion(map) }
        #expect(session.regionMappings.count == 16)
        #expect(session.mapping(for: first) == nil)
        var dismissed = false
        session.events.dismissAttachments = { dismissed = true }
        session.userStop()
        #expect(dismissed && session.regionMappings.isEmpty)
    }

    @Test func limitedPasswordScanCannotAuthorizeAFrozenImage() async {
        let result = await ScreenCapturer.frozenSecureFieldsAsync(
            scope: .app(-100), verdict: { _ in .mask([]) },
            scan: { _ in SecureFieldMask.Scan(rects: [], capped: true) })
        #expect(result == .failure(.secureHold(SecureFieldMask.Hold.webPageTooLarge.overlayText)))
    }

    func makeImage(width: Int, height: Int, pixel: (Int, Int) -> (UInt8, UInt8, UInt8) = { _, _ in (240, 240, 240) }) throws -> CGImage {
        var bytes = [UInt8](repeating: 255, count: width * height * 4)
        for y in 0..<height {
            let row = y * width * 4
            for x in 0..<width {
                let (r, g, b) = pixel(x, y)
                let o = row + x * 4
                bytes[o] = r; bytes[o + 1] = g; bytes[o + 2] = b; bytes[o + 3] = 255
            }
        }
        let space = try #require(CGColorSpace(name: CGColorSpace.sRGB))
        let cg: CGImage? = bytes.withUnsafeMutableBytes { buf in
            guard let base = buf.baseAddress,
                  let ctx = CGContext(data: base, width: width, height: height, bitsPerComponent: 8,
                                      bytesPerRow: width * 4, space: space,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
            return ctx.makeImage()
        }
        return try #require(cg)
    }

    @Test func cancelLeavesEditorWithNothingSent() throws {
        let display = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 800, heightPt: 600, scale: 1)
        let capture = FrozenDisplayCapture(image: try makeImage(width: 800, height: 600), display: display, windows: [])
        let model = RegionSelectionModel(capture: capture)
        var asked = false
        var cancelled = false
        model.onAsk = { _, _ in asked = true }
        model.onCancel = { cancelled = true }

        // Select an area, draw a pen stroke, then cancel (Esc).
        model.pointerDown(at: CGPoint(x: 100, y: 100))
        model.pointerDragged(to: CGPoint(x: 300, y: 250))
        model.pointerUp(at: CGPoint(x: 300, y: 250))
        #expect(model.phase == .editing)
        model.pointerDown(at: CGPoint(x: 140, y: 140))
        model.pointerDragged(to: CGPoint(x: 200, y: 160))
        model.pointerUp(at: CGPoint(x: 200, y: 160))
        #expect(model.penStrokes.count == 1)

        model.cancel()
        #expect(cancelled && !asked)
    }

    @Test func modelSupportsDragClickWindowPenBlurUndoAndPrivateRefusal() throws {
        let display = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 700, scale: 1)
        let targetFrame = CGRect(x: 500, y: 300, width: 420, height: 340)
        let otherFrame = CGRect(x: 40, y: 40, width: 300, height: 240)
        let capture = FrozenDisplayCapture(
            image: try makeImage(width: 1000, height: 700),
            display: display,
            windows: [
                RegionWindow(id: 1, pid: 10, owner: "FixtureApp", frame: targetFrame, isTarget: true),
                RegionWindow(id: 2, pid: 20, owner: "Mail", frame: otherFrame, isTarget: false),
            ],
            privateTargetApp: "FixtureApp",
            targetWindows: [targetFrame]
        )
        let model = RegionSelectionModel(capture: capture)
        var sent: (String, RegionCrop.Rendered)?
        model.onAsk = { sent = ($0, $1) }

        // Clicking Mail (outside target app) is refused with a plain message.
        model.hover(at: CGPoint(x: 100, y: 100))
        #expect(model.hoveredWindow?.owner == "Mail")
        model.pointerDown(at: CGPoint(x: 100, y: 100))
        model.pointerUp(at: CGPoint(x: 100, y: 100))
        #expect(model.phase == .selecting)
        #expect(model.notice?.contains("FixtureApp") == true)
        #expect(sent == nil)

        // Clicking FixtureApp selects it whole.
        model.pointerDown(at: CGPoint(x: 600, y: 400))
        model.pointerUp(at: CGPoint(x: 600, y: 400))
        #expect(model.phase == .editing && model.selection?.bounds == targetFrame)
        #expect(model.notice == nil)

        // Dragging outside the selection with pen selected must not draw a border stroke.
        model.tool = .pen
        model.pointerDown(at: CGPoint(x: 100, y: 100))
        model.pointerDragged(to: CGPoint(x: 150, y: 120))
        model.pointerUp(at: CGPoint(x: 150, y: 120))
        #expect(model.penStrokes.isEmpty)

        // Draw a pen stroke, switch to blur, draw a blur box, undo removes blur then pen.
        model.pointerDown(at: CGPoint(x: 540, y: 340))
        model.pointerDragged(to: CGPoint(x: 620, y: 360))
        model.pointerUp(at: CGPoint(x: 620, y: 360))
        model.tool = .blur
        model.pointerDown(at: CGPoint(x: 700, y: 400))
        model.pointerDragged(to: CGPoint(x: 800, y: 460))
        model.pointerUp(at: CGPoint(x: 800, y: 460))
        #expect(model.penStrokes.count == 1 && model.blurRects.count == 1 && model.canUndo)
        model.undo()
        #expect(model.penStrokes.count == 1 && model.blurRects.isEmpty)

        // Add blur back and Ask.
        model.pointerDown(at: CGPoint(x: 700, y: 400))
        model.pointerDragged(to: CGPoint(x: 800, y: 460))
        model.pointerUp(at: CGPoint(x: 800, y: 460))
        model.question = "why is Search disabled?"
        let result = model.ask()
        if case .success(let out) = result {
            #expect(out.text == "why is Search disabled?")
            #expect(out.crop.width == 420 && out.crop.height == 340)
        } else {
            Issue.record("expected ask() to succeed")
        }
        #expect(sent?.0 == "why is Search disabled?")
    }

    @Test func regionWindowsFiltersOwnAndOffscreenRowsAndMarksTarget() {
        let display = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1440, heightPt: 900, scale: 2)
        func row(_ pid: Int32, layer: Int, _ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat,
                 alpha: Double = 1, id: UInt32 = 1, owner: String = "App") -> [String: Any] {
            [
                kCGWindowOwnerPID as String: NSNumber(value: pid),
                kCGWindowLayer as String: NSNumber(value: layer),
                kCGWindowAlpha as String: NSNumber(value: alpha),
                kCGWindowNumber as String: NSNumber(value: id),
                kCGWindowOwnerName as String: owner,
                kCGWindowBounds as String: ["X": x, "Y": y, "Width": w, "Height": h] as [String: CGFloat],
            ]
        }
        let rows = [
            row(999, layer: 0, 0, 0, 500, 400, id: 1, owner: "Freefall"),       // own pid excluded
            row(500, layer: 3, 100, 100, 300, 200, id: 2, owner: "Panel"),      // non-layer-0 excluded
            row(500, layer: 0, 100, 100, 300, 200, alpha: 0, id: 3, owner: "Hidden"),
            row(500, layer: 0, 900, 500, 420, 340, id: 4, owner: "FixtureApp"),
            row(600, layer: 0, 50, 50, 400, 300, id: 5, owner: "Mail"),
        ]
        let list = ScreenCapturer.regionWindows(from: rows, on: display, ownPID: 999, targetPID: 500)
        #expect(list.map(\.owner) == ["FixtureApp", "Mail"])
        #expect(list[0].isTarget && !list[1].isTarget)
    }

    @Test func frozenCaptureFailsClosedOnSecureHoldAndRedactsPasswordFields() throws {
        // Fails closed when Accessibility is off or a focused password field has no bounds.
        let noAccess = ScreenCapturer.frozenSecureFields(
            scope: .screen(front: 42),
            verdict: { _ in .hold(.noAccess) },
            scan: { _ in SecureFieldMask.Scan(rects: []) }
        )
        if case .failure(.secureHold(let msg)) = noAccess {
            #expect(msg == SecureFieldMask.Hold.noAccess.overlayText)
        } else {
            Issue.record("expected secureHold when Accessibility is off")
        }

        let noBounds = ScreenCapturer.frozenSecureFields(
            scope: .app(42),
            verdict: { _ in .hold(.noBounds) },
            scan: { _ in SecureFieldMask.Scan(rects: []) }
        )
        if case .failure(.secureHold(let msg)) = noBounds {
            #expect(msg == SecureFieldMask.Hold.noBounds.overlayText)
        } else {
            Issue.record("expected secureHold when password field has no bounds")
        }

        // Combines focused + scanned secure fields and blacks them out on the frozen CGImage.
        let focusedRect = CGRect(x: 40, y: 50, width: 80, height: 24)
        let scannedRect = CGRect(x: 200, y: 120, width: 100, height: 24)
        let fieldsResult = ScreenCapturer.frozenSecureFields(
            scope: .app(42),
            verdict: { _ in .mask([focusedRect]) },
            scan: { _ in SecureFieldMask.Scan(rects: [scannedRect]) }
        )
        guard case .success(let fields) = fieldsResult else {
            Issue.record("expected mask rects")
            return
        }
        #expect(fields.contains(focusedRect) && fields.contains(scannedRect))

        let display = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 400, heightPt: 300, scale: 1)
        let bright = try makeImage(width: 400, height: 300) { _, _ in (240, 230, 220) }
        // Fail closed when redaction rendering fails with non-empty secure fields.
        let renderFailed = ScreenCapturer.redactFrozenImage(
            bright, fields: fields, display: display, render: { _, _ in nil }
        )
        #expect(renderFailed == nil)

        let redacted = try #require(ScreenCapturer.redactFrozenImage(bright, fields: fields, display: display))

        // Render pixels to RGBA and verify both password rects are blacked out while outside stays bright.
        var rgba = [UInt8](repeating: 0, count: 400 * 300 * 4)
        let cs = CGColorSpaceCreateDeviceRGB()
        guard let ctx = CGContext(data: &rgba, width: 400, height: 300, bitsPerComponent: 8, bytesPerRow: 400 * 4,
                                  space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
            Issue.record("CGContext failed")
            return
        }
        ctx.draw(redacted, in: CGRect(x: 0, y: 0, width: 400, height: 300))
        func pixel(_ x: Int, _ y: Int) -> (UInt8, UInt8, UInt8) {
            let o = (y * 400 + x) * 4
            return (rgba[o], rgba[o + 1], rgba[o + 2])
        }
        let pFocused = pixel(80, 62)
        let pScanned = pixel(250, 132)
        let pOutside = pixel(15, 15)
        #expect(pFocused.0 == 0 && pFocused.1 == 0 && pFocused.2 == 0)
        #expect(pScanned.0 == 0 && pScanned.1 == 0 && pScanned.2 == 0)
        #expect(pOutside.0 > 200 && pOutside.1 > 200 && pOutside.2 > 200)
    }

    @Test func frozenSecureFieldsAsyncRetriesTransientWebHoldsAndFailsClosedOtherwise() async {
        // 1. Transient browser AXWebArea holds (.webFieldUnknown / .webPageHidden) retry and succeed once check finishes.
        let webRect = CGRect(x: 50, y: 60, width: 120, height: 24)
        var calls = 0
        let recovered = await ScreenCapturer.frozenSecureFieldsAsync(
            scope: .screen(front: 4242),
            verdict: { _ in
                calls += 1
                if calls == 1 { return .hold(.webFieldUnknown) }
                if calls == 2 { return .hold(.webPageHidden) }
                return .mask([webRect])
            },
            scan: { _ in SecureFieldMask.Scan(rects: [], capped: false) },
            maxAttempts: 5,
            retryDelayNs: 1_000_000
        )
        #expect(calls == 3)
        #expect(recovered == .success([webRect]))

        // 2. Permanent holds (.noAccess) fail closed immediately without retrying.
        var permanentCalls = 0
        let permanent = await ScreenCapturer.frozenSecureFieldsAsync(
            scope: .screen(front: 4242),
            verdict: { _ in
                permanentCalls += 1
                return .hold(.noAccess)
            },
            scan: { _ in SecureFieldMask.Scan(rects: [], capped: false) },
            maxAttempts: 5,
            retryDelayNs: 1_000_000
        )
        #expect(permanentCalls == 1)
        #expect(permanent == .failure(.secureHold(SecureFieldMask.Hold.noAccess.overlayText)))

        // 3. Persistent .webFieldUnknown still fails closed once retries are exhausted.
        var persistentCalls = 0
        let persistent = await ScreenCapturer.frozenSecureFieldsAsync(
            scope: .screen(front: 4242),
            verdict: { _ in
                persistentCalls += 1
                return .hold(.webFieldUnknown)
            },
            scan: { _ in SecureFieldMask.Scan(rects: [], capped: false) },
            maxAttempts: 3,
            retryDelayNs: 1_000_000
        )
        #expect(persistentCalls == 3)
        #expect(persistent == .failure(.secureHold(SecureFieldMask.Hold.webFieldUnknown.overlayText)))
    }

}
