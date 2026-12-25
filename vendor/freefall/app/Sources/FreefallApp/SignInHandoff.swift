import AppKit

/// End this client before the user opens a login form. No site, app,
/// username, secret, clipboard, autofill or credential API is involved.
enum SignInHandoff {
    private static let flag = "manualSignInPending"

    static func begin(in store: UserDefaults) {
        store.set(true, forKey: flag)
    }

    /// The next normal launch asks before any capture or microphone setup.
    /// No button, URL, timer or task from the old session can resume it.
    static func mayLaunch(in store: UserDefaults, confirmed: () -> Bool) -> Bool {
        guard store.bool(forKey: flag) else { return true }
        guard confirmed() else { return false }
        store.removeObject(forKey: flag)
        return true
    }

    @MainActor static func request(_ state: AppState) {
        let prompt = NSAlert()
        prompt.messageText = "Quit Freefall for private sign-in?"
        prompt.informativeText = "This stops the current task and closes this client. Wait until it has quit and macOS shows sharing has stopped. Stop any other recorders too. Then use the app’s sign-in or AutoFill yourself. Close the form before reopening Freefall."
        prompt.addButton(withTitle: "Cancel")
        prompt.addButton(withTitle: "Stop and quit")
        guard prompt.runModal() == .alertSecondButtonReturn else { return }
        state.endForManualSignIn()
        NSApp.terminate(nil)
    }

    @MainActor static func confirmNewLaunch() -> Bool {
        let prompt = NSAlert()
        prompt.messageText = "Finished signing in?"
        prompt.informativeText = "Close the sign-in form and hide sensitive information before starting Freefall again. Starting can share your screen with the configured model."
        prompt.addButton(withTitle: "Stay closed")
        prompt.addButton(withTitle: "Start Freefall")
        return prompt.runModal() == .alertSecondButtonReturn
    }
}
