import Foundation
import Testing
@testable import FreefallCore

@Suite struct AppLanguageTests {
    @Test func resolvesRegionalNamesAndExplicitChoices() {
        #expect(AppLanguage.normalize("zh_Hant_HK") == "zh-Hant")
        #expect(AppLanguage.normalize("zh-tw") == "zh-Hant")
        #expect(AppLanguage.normalize("zh-Hans-HK") == "zh-Hans")
        #expect(AppLanguage.normalize("zh-CN") == "zh-Hans")
        #expect(AppLanguage.normalize("pt_BR.UTF-8") == "pt")
        #expect(AppLanguage.normalize("de-AT") == "de")
        #expect(AppLanguage.normalize("zhunknown") == nil)
        #expect(AppLanguage.resolved(stored: "", preferred: ["xx", "es-MX", "de"]) == "es")
        #expect(AppLanguage.resolved(stored: "hi", preferred: ["de"]) == "hi")
        #expect(AppLanguage.resolved(stored: "invalid", preferred: []) == "en")
    }

    @Test func independentSettingsLeaveSystemOverridesAndSpeechUntouched() throws {
        let suite = "app-language-tests." + UUID().uuidString
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(["en"], forKey: "AppleLanguages")
        defaults.set("fr", forKey: "voiceLanguage")
        AppLanguage.store("de", in: defaults)
        #expect(AppLanguage.storedCode(in: defaults) == "de")
        AppLanguage.store("", in: defaults)
        #expect(AppLanguage.storedCode(in: defaults).isEmpty)
        AppLanguage.store("unknown", in: defaults)
        #expect(defaults.object(forKey: AppLanguage.defaultsKey) == nil)
        #expect(defaults.stringArray(forKey: "AppleLanguages") == ["en"])
        #expect(defaults.string(forKey: "voiceLanguage") == "fr")
    }

    @Test func allCatalogRowsArePlainTextWithAnEnglishFallback() {
        #expect(AppLanguage.all.count == 13)
        #expect(Set(AppLanguage.all.map(\.code)).count == AppLanguage.all.count)
        #expect(AppLanguage.labels.count >= 160)
        for (key, translations) in AppLanguage.labels {
            #expect(translations.count == AppLanguage.all.count - 1)
            #expect(AppLanguage.text(key, language: "en") == key)
            for value in translations {
                #expect(!value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                #expect(!value.contains("%") && !value.contains("://"))
                #expect(!value.unicodeScalars.contains { $0.properties.generalCategory == .control })
            }
        }
        let stops = ["Stop", "停止", "停止", "停止", "중지", "Detener", "Arrêter", "Stopp", "Parar",
                     "Ferma", "Стоп", "إيقاف", "रोकें"]
        #expect(AppLanguage.all.map { AppLanguage.text("Stop", language: $0.code) } == stops)
        #expect(AppLanguage.text("Settings", language: "de") == "Einstellungen")
        #expect(AppLanguage.text("Settings", language: "zh-Hant") == "設定")
        #expect(AppLanguage.text("Settings", language: "unknown") == "Settings")
        #expect(AppLanguage.text("run Example", language: "es") == "run Example")
    }
}
