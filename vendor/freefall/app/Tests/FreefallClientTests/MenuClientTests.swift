import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// `menu "Edit > Clear Results"` on the client (issue #130). Offline: the menu
/// bar is a fake (`findMenu`), nothing is pressed in a real app and no input
/// event is posted.
@Suite struct MenuClientTests {
    final class Presses { var paths: [[String]] = [] }

    func executor(_ mode: InputMode, presses: Presses, pressOK: Bool = true) -> Executor {
        let e = Executor(mode: mode)
        e.menuApp = { 4242 }
        e.menuIdentity = { ProcessIdentity(pid: $0, startSec: 1, startUsec: 0) }
        e.typesIntoSecureField = { false }
        e.findMenu = { _, path, _ in
            switch path.map({ $0.lowercased() }) {
            case ["edit", "clear results"]:
                return .success(.init(path: ["Edit", "Clear Results"], press: {
                    presses.paths.append(path)
                    return pressOK
                }))
            case ["file", "print…"]:
                return .failure(ExecError("menu_disabled: File > Print…"))
            default:
                return .failure(ExecError("menu_not_found: \(path.joined(separator: " > ")); closest: Clear Results"))
            }
        }
        return e
    }

    @Test func menuFollowsTheMode() {
        let presses = Presses()
        // Dry-run resolves and reports the path as the app names it, presses nothing.
        var out = executor(.dryRun, presses: presses).execute(.menu(path: ["edit", "clear results"]), mapping: nil)
        #expect(out.ok && out.via == "dry-run" && out.observed["menu"] == "Edit > Clear Results" && out.planned.isEmpty)
        #expect(presses.paths.isEmpty)
        // Background and Drive press through accessibility: no events posted.
        for mode in [InputMode.background, .drive] {
            let e = executor(mode, presses: presses)
            out = e.execute(.menu(path: ["Edit", "Clear Results"]), mapping: nil)
            #expect(out.ok && out.via == "ax-menu" && out.planned.isEmpty)
            #expect(e.postedCount == 0)
        }
        #expect(presses.paths.count == 2)
    }

    @Test func guideRefusesBeforeLookingTheMenuUp() {
        let presses = Presses()
        let e = executor(.guide, presses: presses)
        var looked = false
        e.findMenu = { _, _, _ in looked = true; return .failure(ExecError("menu_not_found")) }
        let out = e.execute(.menu(path: ["Edit", "Clear Results"]), mapping: nil)
        #expect(!out.ok && out.error == Executor.guideRefusal && !looked)
    }

    @MainActor @Test func onlyAnActingOrDryRunSessionWithSharingOffersMenus() {
        var cfg = SessionConfig()
        cfg.mode = .guide
        cfg.captureMode = .screen
        #expect(!ClientSession(config: cfg).capabilities.contains("menu"))
        cfg.mode = .dryRun
        #expect(ClientSession(config: cfg).capabilities.contains("menu"))
        cfg.captureMode = .app
        #expect(!ClientSession(config: cfg).capabilities.contains("menu"))
        cfg.targetApp = "Synthetic"
        #expect(ClientSession(config: cfg).capabilities.contains("menu"))
        cfg.blankFrames = true
        #expect(!ClientSession(config: cfg).capabilities.contains("menu"))
    }

    @Test func errorsCarryTheReasonForTheBrain() {
        let presses = Presses()
        for mode in [InputMode.dryRun, .background, .drive] {
            let e = executor(mode, presses: presses)
            let miss = e.execute(.menu(path: ["Edit", "Clear"]), mapping: nil)
            #expect(!miss.ok && miss.error?.hasPrefix("menu_not_found: Edit > Clear; closest: Clear Results") == true)
            let off = e.execute(.menu(path: ["File", "Print…"]), mapping: nil)
            #expect(!off.ok && off.error == "menu_disabled: File > Print…")
        }
        #expect(presses.paths.isEmpty)
        let failed = executor(.background, presses: presses, pressOK: false).execute(.menu(path: ["Edit", "Clear Results"]), mapping: nil)
        #expect(!failed.ok && failed.error == "menu_press_failed")
    }

    @Test func inspectMenuReadsTheMenusInEveryModeButGuide() {
        for mode in [InputMode.dryRun, .background, .drive] {
            let e = executor(mode, presses: Presses())
            e.listMenus = { pid, _ in pid == 4242 ? "Edit: Clear Results" : "" }
            let out = e.execute(.inspectMenu, mapping: nil)
            #expect(out.ok && out.via == "ax-read" && out.observed["menus"] == "Edit: Clear Results" && e.postedCount == 0)
        }
        let guide = executor(.guide, presses: Presses())
        #expect(guide.execute(.inspectMenu, mapping: nil).error == Executor.guideRefusal)
    }

    @Test func freefallNeverPressesItsOwnMenus() {
        let presses = Presses()
        let e = executor(.background, presses: presses)
        e.menuApp = { ProcessInfo.processInfo.processIdentifier }
        let out = e.execute(.menu(path: ["Edit", "Clear Results"]), mapping: nil)
        #expect(!out.ok && out.error == "no_target_app" && presses.paths.isEmpty)
    }

    @Test func noReadOrPressOfNeverTouchAppsAndUnknownOwners() {
        let presses = Presses()
        let e = executor(.background, presses: presses)
        e.neverTouchBundleIDs = ["synthetic.blocked"]
        var looked = false
        e.listMenus = { _, _ in looked = true; return "" }
        e.findMenu = { _, _, _ in looked = true; return .failure(ExecError("missing")) }
        for owner in ["synthetic.blocked.helper", nil] {
            e.bundleIDForPID = { _ in owner }
            #expect(e.execute(.inspectMenu, mapping: nil).error == "never_touch_app")
            #expect(e.execute(.menu(path: ["File", "Print"]), mapping: nil).error == "never_touch_app")
        }
        #expect(!looked && presses.paths.isEmpty)
    }

    @Test func stopFocusChangeAndPidReuseSuppressTheResult() {
        let presses = Presses()
        let e = executor(.drive, presses: presses)
        let command = Command.menu(path: ["Edit", "Clear Results"])
        var current = true
        let lookup = e.findMenu
        e.findMenu = { pid, path, valid in current = false; return lookup(pid, path, valid) }
        #expect(e.execute(command, mapping: nil, stillCurrent: { current }).error == "target_changed")
        e.findMenu = lookup
        e.typesIntoSecureField = { true }
        #expect(e.execute(command, mapping: nil).error == "secure_field")
        e.typesIntoSecureField = { false }
        var changed = false
        e.menuApp = { changed ? 4444 : 4242 }
        e.listMenus = { _, _ in changed = true; return "private text" }
        let out = e.execute(.inspectMenu, mapping: nil)
        #expect(out.error == "target_changed" && out.observed.isEmpty)
        var launch = 2
        e.menuIdentity = { ProcessIdentity(pid: $0, startSec: launch, startUsec: 0) }
        e.findMenu = { pid, path, valid in launch += 1; return lookup(pid, path, valid) }
        #expect(e.execute(command, mapping: nil).error == "target_changed")
        #expect(presses.paths.isEmpty && e.postedCount == 0)
    }

    @Test func staleItemsAndStalledLookupsCannotActInAPrivateSession() {
        let presses = Presses()
        let e = executor(.background, presses: presses)
        e.menuRequiresCapture = true
        let command = Command.menu(path: ["Edit", "Clear Results"])
        #expect(e.execute(command, mapping: nil).error == "no_target_app")
        e.boundTarget = { ProcessIdentity(pid: 4242, startSec: 7, startUsec: 0) }
        #expect(e.execute(command, mapping: nil).error == "target_changed")
        e.boundTarget = { ProcessIdentity(pid: 4242, startSec: 1, startUsec: 0) }
        var time: TimeInterval = 1
        e.menuClock = { time }
        let lookup = e.findMenu
        e.findMenu = { pid, path, valid in time += 4; return lookup(pid, path, valid) }
        #expect(e.execute(command, mapping: nil).error == "target_changed")
        e.findMenu = { _, path, _ in
            .success(.init(path: path, ready: { false }, press: { presses.paths.append(path); return true }))
        }
        #expect(e.execute(command, mapping: nil).error == "target_changed")
        #expect(presses.paths.isEmpty && e.postedCount == 0)
    }
}
