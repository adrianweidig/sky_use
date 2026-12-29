"""Neutral markup and fake UIA rows. Never load a UI framework."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from skydive_pipeline.targets import IncompleteScan
    from skydive_pipeline.xaml_controls import catalog, observed_names
finally:
    sys.path.pop(0)


def surface(extra=""):
    return catalog(f"""<Grid xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">
        <!-- Only literals -->
        <Button x:Name="Open" AutomationProperties.Name="Demo"/>
        <TextBox x:Name="Search" AutomationProperties.Name="Demo" Visibility="Collapsed"/>
        <ComboBox x:Name="Level" AutomationProperties.Name="Choose level"/>
        <Button x:Name="Unknown" AutomationProperties.Name="{{Binding Caption}}"/>
        <Button x:Name="Blank"/>
        {extra}
        </Grid>""".encode())


def hit(role, label="Demo", left=10):
    return dict(label=label, role=role, box=[left, 12, 30, 18], value="not-for-output")


class CatalogTests(unittest.TestCase):
    def test_literal_names_and_conflicting_aliases(self):
        controls = surface('<Button Name="Plain" AutomationProperties.Name="Back"/>')
        self.assertEqual(observed_names(controls, dict(targets=[hit("button", "Back")])), ("Plain",))
        with self.assertRaisesRegex(ValueError, "ambiguous_xaml_name"):
            surface('<Button Name="A" x:Name="B" AutomationProperties.Name="Back"/>')

    def test_role_separates_same_label_and_honors_skyuse_aliases(self):
        static = surface()
        self.assertEqual(len(static), 3)
        self.assertEqual(observed_names(static, dict(targets=[hit("button")])), ("Open",))
        self.assertEqual(observed_names(static, dict(targets=[hit("input", "  demo "),
                                                              hit("combo", "Choose  Level")])),
                         ("Search", "Level"))
        self.assertEqual(observed_names(static, dict(targets=[hit("text"), hit("button", "Demo 2")])), ())

    def test_distinct_hits_and_duplicate_templates_remain_ambiguous(self):
        scan = dict(targets=[hit("button"), hit("button", left=90)])
        self.assertEqual(observed_names(surface(), scan), ())
        scan["targets"][1]["box"][0] = 11  # same provider wrapper within rounding tolerance
        self.assertEqual(observed_names(surface(), scan), ("Open",))
        for duplicate in ('<Button x:Name="Other" AutomationProperties.Name="Demo"/>',
                          '<Button x:Name="Open" AutomationProperties.Name="Another"/>'):
            self.assertEqual(observed_names(surface(duplicate), scan), ())

    def test_incomplete_and_untrusted_inputs(self):
        with self.assertRaises(IncompleteScan):
            observed_names(surface(), dict(incomplete=True, targets=[hit("button")]))
        for source in (b"<!DOCTYPE x><x/>", b"\0", b"xx", b"\xff", b" " * (1024*1024+1)):
            with self.assertRaises(ValueError):
                catalog(source)
        self.assertEqual(catalog(b"<Button xmlns='other'/>"), ())


if __name__ == "__main__":
    unittest.main()
