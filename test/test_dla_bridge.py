"""Offline contract tests for the D3D11/CUDA/cuDLA transport benchmark.

Uses no driver, model, input session, device or hardware-specific timings.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_dla_bridge import verify


def fixture(dual=False):
    if dual:
        paths = [f'{route}_{fp}' for fp in ('fp16', 'fp32')
                 for route in ('host', 'shared', 'cuda_readback')]
    else:
        paths = ['edges_native', 'edges_d3d11', 'via_host_fp16', 'via_host_fp32',
                 'direct_fp16', 'direct_fp32']
    rows = []
    for shape in ([320, 192], [640, 384], [1024, 640]):
        routes = {route: dict(median_ms=1.0, p95_ms=1.2, exact=True) for route in paths}
        if dual:
            for route, data in routes.items():
                if not route.startswith('host_'):
                    data.update(faster_than_host=51, paired_saving_ms=0.0)
        rows.append(dict(size=shape, samples_per_route=102, earlier_checks_per_route=12,
                         routes=routes))
    return dict(method='skyuse-d3d11-cuda-cudla-' + ('dual-' if dual else '') + 'v2',
                synthetic=True, capture=False, selected=False, inference_executed=False,
                formats=dict(fp16='kCHW16', fp32='kLINEAR'), zero_padding_channels=13,
                registered_buffers=6, released=True, same_adapter=True, results=rows)


class BridgeContractTests(unittest.TestCase):
    def test_only_documented_input_layouts(self):
        for dual in (False, True):
            ok = fixture(dual)
            verify(ok, dual)
            for fp, fmt in [('fp16', 'kLINEAR'), ('fp16', 'kCHW4'), ('fp32', 'kDLA_LINEAR')]:
                bad = fixture(dual)
                bad['formats'][fp] = fmt
                with self.subTest(dual=dual, fp=fp, fmt=fmt), self.assertRaises(ValueError):
                    verify(bad, dual)
            for fields in (dict(method=ok['method'].replace('v2', 'v1')),
                           dict(zero_padding_channels=0), dict(zero_padding_channels=12),
                           dict(formats={}), dict(registered_buffers=5), dict(released=False),
                           dict(same_adapter=False), dict(inference_executed=True),
                           dict(capture=True), dict(synthetic=False), dict(selected=True)):
                with self.subTest(dual=dual, fields=fields), self.assertRaises(ValueError):
                    verify({**ok, **fields}, dual)

    def test_incomplete_or_wrong_results(self):
        for dual in (False, True):
            for fields in (dict(size=[640, 385]), dict(samples_per_route=101),
                           dict(earlier_checks_per_route=0), dict(routes={})):
                bad = fixture(dual)
                bad['results'][1].update(fields)
                with self.subTest(dual=dual, fields=fields), self.assertRaises(ValueError):
                    verify(bad, dual)
            for fields in (dict(exact=False), dict(median_ms=True), dict(median_ms=0),
                           dict(p95_ms=0.99), dict(p95_ms=float('inf')), dict(median_ms=float('nan'))):
                bad = fixture(dual)
                bad['results'][2]['routes']['shared_fp16' if dual else 'direct_fp16'].update(fields)
                with self.subTest(dual=dual, fields=fields), self.assertRaises(ValueError):
                    verify(bad, dual)

    def test_pair_count_and_sign(self):
        record = fixture(True)
        entry = record['results'][0]['routes']['shared_fp32']
        for wins, saving in [(51, -0.5), (51, 0.5), (50, -0.1), (102, 0.2), (0, 0)]:
            entry.update(faster_than_host=wins, paired_saving_ms=saving)
            verify(record, True)
        for wins, saving in [(-1, -0.1), (103, 1), (84, -0.1), (45, 0.1),
                             (True, 0), (51, float('nan')), (51, None)]:
            entry.update(faster_than_host=wins, paired_saving_ms=saving)
            with self.subTest(wins=wins, saving=saving), self.assertRaises(ValueError):
                verify(record, True)


if __name__ == '__main__':
    unittest.main()
