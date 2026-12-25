import Foundation
import FreefallCore

/// Fixed values only. These lines can be shared without the app name,
/// process ID, server address, model, task text or a screen capture.
public struct SessionHealth: Equatable, Sendable {
    public enum Link: String, Sendable {
        case closed, connecting
        case handshake = "waiting for session"
        case proof = "waiting for local verification"
        case local = "verified local session"
        case configured = "configured connection"
    }
    public enum Feed: String, Sendable {
        case off, stopped
        case pending = "waiting for first frame"
        case recovering = "restarting capture"
        case failed = "capture failed"
        case suspended = "waiting for displays"
        case accessibility = "held for Accessibility"
        case protected = "held for password protection"
        case web = "held for web field verification"
        case partial = "waiting for all displays"
        case stale = "no recent frame"
        case recent = "frame received"
        case changed = "display sharing ended"
    }
    public let link: Link
    public let feed: Feed
    public var text: String { "Socket \(link.rawValue) · Screen \(feed.rawValue)" }

    static func classify(_ hold: SecureFieldMask.Hold) -> Feed {
        switch hold {
        case .noAccess: return .accessibility
        case .noBounds, .focusedUnknown: return .protected
        case .webFieldUnknown, .webPageTooLarge, .webPageHidden: return .web
        }
    }
}

extension ClientSession {
    public func sessionHealth(now: Date = Date()) -> SessionHealth {
        var link: SessionHealth.Link = .connecting
        if connection.isOpen {
            if brainVerified {
                link = expectedBrainProof == nil ? .configured : .local
            } else {
                link = expectedBrainProof == nil ? .handshake : .proof
            }
        }
        if closed { link = .closed }

        let feed: SessionHealth.Feed
        if displayStreams.revoked { feed = .changed }
        else if closed || sharingStoppedByUser || stopped { feed = .stopped }
        else if !config.captureEnabled || config.blankFrames { feed = .off }
        else if recovery.phase == .failed { feed = .failed }
        else if screensAsleep || recovery.phase == .waitingForWake { feed = .suspended }
        else if captureRestart != nil || recovery.waitingSince != nil { feed = .recovering }
        else if let held = framesHeld { feed = SessionHealth.classify(held.why) }
        else if let share = config.requestedDisplays, !displayStreams.complete(share) { feed = .partial }
        else if brainVerified && !capturing { feed = .failed }
        else if let seen = lastScreenFrameAt {
            feed = connection.isOpen && brainVerified && capturing &&
                InputReadiness.framesSeen(lastFrame: seen, now: now) ? .recent : .stale
        } else { feed = .pending }
        return SessionHealth(link: link, feed: feed)
    }
}
