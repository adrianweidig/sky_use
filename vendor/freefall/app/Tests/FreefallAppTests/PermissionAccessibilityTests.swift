import Testing
@testable import FreefallApp

@MainActor @Test func settingsPermissionButtonsNameTheRequestedService() {
    #expect(SettingsView.permissionLabel("Screen Recording", request: false) == "Open System Settings for Screen Recording")
    #expect(SettingsView.permissionLabel("Microphone", request: true) == "Allow Microphone")
    #expect(SettingsView.permissionLabel("Microphone", request: false) == "Open System Settings for Microphone")
    #expect(SettingsView.permissionLabel("App Control", request: false) == "Open System Settings for App Control")
}
