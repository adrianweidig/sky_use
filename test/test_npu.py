"""Synthetic device receipts. Never open an adapter or import a model."""
import ctypes as C
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import npu


class ProbeTests(unittest.TestCase):
    def read(self,code,rows=()):
        def report(dst,size):
            self.assertEqual(size,16*208)
            for i,row in enumerate(rows):
                dst[i]=row
            self.rows=dst
            return code
        with patch.object(sys,"platform","win32"):
            dll=Mock()
            dll.sky_npu_probe.side_effect=report
            result=npu.inspect_hardware(dll)
            dll.sky_npu_probe.assert_called_once()
            self.assertFalse(any(bytes(self.rows)))
            return result

    def test_device_names_and_support_never_prove_inference(self):
        rows=[npu._Row(3,0,-2005270524,-2147467263,b"Example NPU"),
              npu._Row(31,0x1000,0,0,b"Second\nDevice")]
        result=self.read(2,rows)
        a,b=result["adapters"]
        self.assertEqual((a["name"],a["d3d12_status"]),("Example NPU","0x887A0004"))
        self.assertFalse(a["d3d12_bound"])
        self.assertIsNone(a["directml_status"])
        self.assertTrue(b["directml_bound"])
        self.assertNotIn("\n",b["name"])
        for key in ("inference_executed","selected","changes_to_runtime"):
            self.assertIs(result[key],False)
        self.assertNotIn("luid",json.dumps(result).lower())

    def test_old_cores_and_other_platforms_do_not_load_providers(self):
        with patch.object(sys,"platform","win32"):
            self.assertEqual(npu.inspect_hardware(None)["reason"],"probe_unavailable")
        with patch.object(sys,"platform","linux"):
            library=Mock()
            self.assertEqual(npu.inspect_hardware(library)["reason"],"probe_unsupported_platform")
            library.sky_npu_probe.assert_not_called()

    def test_absence_failure_and_invalid_binding_are_distinct(self):
        self.assertEqual(self.read(0)["status"],"none_detected")
        self.assertEqual(self.read(-2)["reason"],"dxcore_unavailable")
        for code in (-3,-1,True,17):
            self.assertEqual(self.read(code)["reason"],"probe_failed")
        for row in (npu._Row(0,0,0,0),npu._Row(17,0,0,0),npu._Row(9,0x100,-1,0),
                    npu._Row(25,0x100,0,-1),npu._Row(65,0,0,0)):
            self.assertEqual(self.read(1,[row])["reason"],"probe_failed")


if __name__=="__main__":
    unittest.main()
