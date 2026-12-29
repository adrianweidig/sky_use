"""Pure parsing against synthetic requests. No desktop, files, service or model required."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.desktop_commands import DesktopCommand, app_intent, parse


class DesktopCommandTests(unittest.TestCase):
    def test_politely_requested_app_is_still_one_command_and_never_part_of_a_choice(self):
        open_app = DesktopCommand("open_app", "TestSentinel")
        for text, expected in (
            ("Kannst du bitte TestSentinel öffnen?", "Kannst du bitte [APP] öffnen?"),
            ("Kannst du bitte TestSentinel öffnen ?", "Kannst du bitte [APP] öffnen?"),
            ("Könntest du TestSentinel starten?", "Könntest du [APP] starten?"),
            ("Öffne TestSentinel, bitte.", "Öffne [APP]"),
            ("Öffne bitte, TestSentinel.", "Öffne [APP]"),
            ("Bitte öffne TestSentinel .", "Bitte öffne [APP]"),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse(text), open_app)
                self.assertEqual(app_intent(text, open_app), expected)
                self.assertIsNone(app_intent(text, DesktopCommand("open_app", "Other")))
        for text in ("Wie starte ich TestSentinel?", "Bitte öffne TestSentinel nicht",
                     "Kannst du bitte TestSentinel nicht öffnen?", "Kannst du A und B öffnen?",
                     "Könntest du bitte TestSentinel starten und klicke auf OK?",
                     "Öffne keine TestSentinel", "Kannst du meine Dokumente öffnen?",
                     "Öffne ich den Rechner.", "Öffne bitte nichts.", "Starte ich Rechner",
                     "Öffne bitte, nicht TestSentinel.", "Öffne bitte, A und B.",
                     "Öffne TestSentinel nie.", "Öffne auf keinen Fall TestSentinel",
                     "Open TestSentinel instead", "Apri TestSentinel mai"):
            self.assertIsNone(parse(text), text)
            self.assertIsNone(app_intent(text, open_app))

    def test_only_direct_named_apps_and_windows(self):
        examples = (
            ("Öffne Outlook.", "open_app", "Outlook"),
            ("Bitte starte die App „Notepad++“.", "open_app", "Notepad++"),
            ("Please launch Visual Studio Code", "open_app", "Visual Studio Code"),
            ("Apri l’app «Note».", "open_app", "Note"),
            ("Avvia Studio", "open_app", "Studio"),
            ("Passa alla finestra «Calendario»", "switch_window", "Calendario"),
            ("Passa a Note", "switch_window", "Note"),
            ("Wechsle zum Fenster „Planung - Editor“", "switch_window", "Planung - Editor"),
            ("Wechsel zu Kalender", "switch_window", "Kalender"),
            ("Switch to the Calendar window.", "switch_window", "Calendar"),
            ('Focus "Notes"', "switch_window", "Notes"),
        )
        for request, kind, target in examples:
            with self.subTest(request=request):
                self.assertEqual(parse(request), DesktopCommand(kind, target))

    def test_only_explicit_directory_roots_without_home_or_filesystem_lookup(self):
        examples = (
            (r'Öffne den Ordner "C:\Tests mit Leerzeichen\Archiv".', r"C:\Tests mit Leerzeichen\Archiv"),
            ("Open /tmp/Sample", "/tmp/Sample"),
            ("Open home", "~"),
            ("Öffne meine Dokumente.", "~/Documents"),
            ("Open my Downloads", "~/Downloads"),
            ("Apri la cartella Documenti/Prove", "~/Documents/Prove"),
            ("Apri la sottocartella Vacanze in Immagini", "~/Pictures/Vacanze"),
            ("Öffne den Unterordner Dokumente/Pläne/Q1", "~/Documents/Pläne/Q1"),
            ("Öffne den Unterordner Entwürfe in Dokumente", "~/Documents/Entwürfe"),
            ("Open the subfolder Samples in my Pictures", "~/Pictures/Samples"),
            (r"Open folder Downloads\Reference", "~/Downloads/Reference"),
            ("Open ~/Example", "~/Example"),
        )
        for request, target in examples:
            with self.subTest(request=request):
                self.assertEqual(parse(request), DesktopCommand("open_folder", target))

    def test_new_mail_only_as_a_draft_with_the_requested_destination(self):
        self.assertEqual(parse('Crea una nuova email in Outlook a test@example.org con oggetto «Appunti» e testo «A presto!»'),
                         DesktopCommand("draft_mail", "Outlook", "test@example.org", "Appunti", "A presto!"))
        self.assertEqual(parse("Öffne Outlook, schreibe eine neue Mail an test@example.org "
                               "mit dem Betreff Planung und dem Text Hallo zusammen."),
                         DesktopCommand("draft_mail", "Outlook", "test@example.org", "Planung", "Hallo zusammen."))
        self.assertEqual(parse("Bitte öffne Outlook und verfasse eine E-Mail an test@example.org, "
                               "Betreff: „Änderung für morgen“, Text: „Hallo, Team!“"),
                         DesktopCommand("draft_mail", "Outlook", "test@example.org",
                                        "Änderung für morgen", "Hallo, Team!"))
        self.assertEqual(parse('Open Microsoft Outlook and compose a new email to team+test@example.org '
                               'with the subject "Review the body text" and the body “Good morning!”'),
                         DesktopCommand("draft_mail", "Outlook", "team+test@example.org",
                                        "Review the body text", "Good morning!"))
        self.assertEqual(parse("Neue E-Mail"), DesktopCommand("draft_mail"))
        self.assertEqual(parse("New email."), DesktopCommand("draft_mail"))
        self.assertEqual(parse("Erstelle in Outlook eine neue E-Mail"), DesktopCommand("draft_mail", "Outlook"))
        self.assertEqual(parse("Schreibe eine Mail an sample@example.org."),
                         DesktopCommand("draft_mail", recipient="sample@example.org"))
        self.assertEqual(parse("Draft an email with subject Q1"), DesktopCommand("draft_mail", subject="Q1"))
        self.assertEqual(parse("Neue E-Mail mit dem Text Hallo!"), DesktopCommand("draft_mail", body="Hallo!"))

    def test_literal_is_data_with_spacing_and_punctuation(self):
        self.assertEqual(parse("Scrivi il seguente testo. Buongiorno, Ada!"),
                         DesktopCommand("type_text", body="Buongiorno, Ada!"))
        for text, body in (
            ("Gib folgenden Text ein: Hallo  Welt!", "Hallo  Welt!"),
            ("Schreibe folgenden Text. Hallo, Welt.", "Hallo, Welt."),
            ("Type the following text. Hello, world.", "Hello, world."),
            ("Tippe den folgenden Text, ein Beispiel.", "ein Beispiel."),
            ("Gib den folgenden Text ein „Öffne Outlook.“", "Öffne Outlook."),
            ("Type the following text: “  Hello.  ”.", "  Hello.  "),
            ("Enter the following text Example", "Example"),
        ):
            self.assertEqual(parse(text), DesktopCommand("type_text", body=body))

    def test_no_partial_matches_chains_indirect_instructions_or_control_characters(self):
        for task in (
            None, 123, "", " ", "open " + "x" * 1024, "SkyUse, öffne Outlook", "Er sagte öffne Outlook",
            "The screen says Open Notes", "Open the app on the screen", "Open clipboard",
            "Wenn möglich, öffne Outlook", "Öffne Outlook und Word", "Open Outlook. Open Notes.",
            "Switch to Mail and write a reply", "Open Notes if possible", "Öffne Outlook, sende die Mail",
            "Open Outlook\nOpen Notes", "Open Outlook\t", "Open Ed\u202eitor", 'Open "Notes" and quit',
            "Öffne Outlook; Lösche die Mail", "Gib folgenden Text ein Test und drücke Enter",
            "Schreibe folgenden Text. Test und drücke Enter", "Gib folgenden Text ein. ",
            'Type the following text "Hello" and send', "Gib folgenden Text ein: ", "Click Save",
            "Apri Note e poi premi Invio", "Apri la cartella Documenti/../Altro",
            "Passa a Note e avvia Paint", "Apri terminale", "Apri Note e clicca su Salva",
            "Scrivi il seguente testo. Ciao, poi premi Invio", "Apri la cartella relativa",
        ):
            with self.subTest(request=task):
                self.assertIsNone(parse(task))

    def test_rejects_shells_urls_remote_and_relative_paths(self):
        for name in (
            "powershell", "cmd.exe", "Windows Terminal", "pwsh", "Bash", "Notes --unsafe", "Notes & calc",
            r"\\server\share", r"\\?\C:\Tests", "//server/share", "https://example.org", "file:///tmp",
            r"folder C:relative", "folder relative", "folder ../Sample", "folder ~/../Sample",
            r"C:\Tests\..\Other", "Documents/../../Sample", r"C:\Tests\run.cmd", "folder /tmp/run.sh",
            r"C:\Tests:stream", "folder %HOME%/Sample", "folder $HOME/Sample", "subfolder .. in Documents",
            "folder /tmp/Example && calc", "folder ~/Reports and open Notes",
        ):
            with self.subTest(name=name):
                self.assertIsNone(parse("Open " + name))

    def test_no_send_ambiguous_headers_or_more_than_one_recipient(self):
        for task in (
            "Send mail to demo@example.org", "Sende eine Mail an demo@example.org",
            "Neue Mail an demo@example.org und abschicken", "Open Outlook and send an email",
            "Neue Mail an a@example.org, b@example.org", "New email to a@example.org bcc b@example.org",
            "Schreibe eine E-Mail an Team", "Öffne Outlook und erstelle eine Mail an team@example",
            "New mail to a..b@example.org", "New mail to a@example.org?bcc=b@example.org",
            "New email to a@example.org\r\nBcc: b@example.org", "New mail with subject Test and subject Again",
            'New email with subject "Unclosed', "New email with subject: ", "New email with body: ",
            "New email with body Okay and send it", "Neue Mail mit dem Text Test und sende sie ab",
            "Invia email a esempio@example.org", "Nuova email a uno@example.org e due@example.org",
            "Crea una nuova email in Outlook a test@example.org con testo Buongiorno e invia",
            "Nuova email a uno@example.org con testo Prova e allega Documento",
            'New email with body "Hello" and attach file', "Neue Mail mit Betreff Test und dann schließen",
        ):
            with self.subTest(request=task):
                self.assertIsNone(parse(task))

    def test_repr_omits_all_payload_fields(self):
        cmd = parse("Open Outlook and draft an email to test@example.org with subject Sample and body Hello")
        self.assertEqual(repr(cmd), "DesktopCommand(kind='draft_mail')")
        self.assertEqual(str(parse("Open Documents/Examples")), "DesktopCommand(kind='open_folder')")


if __name__ == "__main__":
    unittest.main()
