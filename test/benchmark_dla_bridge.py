"""Verify the D3D11 to CUDA to cuDLA handoff on neutral images, optionally under load.

The native executable must be built from benchmark_dla_bridge.cpp. Supply
only a trusted local NVIDIA cuDLA runtime. --load takes the separate fixture
DLL built from layout_load.cpp. All three are explicit absolute paths.
"""
import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def local(path, expected):
    if (not path.is_absolute() or path.name.casefold() != expected or str(path).startswith(('\\\\','//'))
            or path.resolve(strict=True) != path or not path.is_file()):
        raise ValueError(f'Local {expected} required')
    return path


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify(row, dual):
    """Only accept the measured boundary layouts, never a planar FP16 preview."""
    name = 'skyuse-d3d11-cuda-cudla-' + ('dual-' if dual else '') + 'v2'
    if (row.get('method') != name or row.get('synthetic') is not True
            or row.get('formats') != {'fp16':'kCHW16','fp32':'kLINEAR'}
            or row.get('zero_padding_channels') != 13
            or row.get('capture') is not False or row.get('selected') is not False
            or row.get('inference_executed') is not False or row.get('released') is not True
            or row.get('registered_buffers') != 6 or row.get('same_adapter') is not True):
        raise ValueError('Unverified handoff')
    if [r['size'] for r in row['results']] != [[320,192],[640,384],[1024,640]]:
        raise ValueError('Unexpected dimensions')
    paths = ({prefix + '_' + precision for prefix in ('host','shared','cuda_readback')
              for precision in ('fp16','fp32')} if dual else
             {'edges_native','edges_d3d11','via_host_fp16','direct_fp16','via_host_fp32','direct_fp32'})
    for item in row['results']:
        if (item['samples_per_route'] != 102 or item['earlier_checks_per_route'] != 12
                or set(item['routes']) != paths):
            raise ValueError('Missing trials')
        for route, result in item['routes'].items():
            median, p95 = result.get('median_ms'), result.get('p95_ms')
            if (result.get('exact') is not True or type(median) not in (int, float)
                    or type(p95) not in (int, float) or not 0 < median <= p95 < 60000):
                raise ValueError('Invalid timing or incorrect bytes')
            if dual and not route.startswith('host_'):
                wins, saving = result.get('faster_than_host'), result.get('paired_saving_ms')
                trials = item['samples_per_route']
                # With exactly half the pairs faster, the two middle differences
                # may straddle zero. Otherwise the median cannot reverse the vote.
                if (type(wins) is not int or not 0 <= wins <= trials
                        or type(saving) not in (int, float) or not -60000 < saving < 60000
                        or (2 * wins - trials) * saving < 0):
                    raise ValueError('Invalid paired comparison')


def execute(exe, library, load, dual):
    exe = local(exe, 'benchmark_dla_bridge.exe')
    library = local(library, 'cudla.dll')
    env = dict(os.environ, CUDA_CACHE_DISABLE='1')
    extra = {}
    if load is None:
        context = nullcontext({})
    else:
        load = local(load, 'layout_load.dll')
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from benchmark_parallel import graphics, native_library, background
        devices, candidates, _ = graphics.discover(native_library(),'cuda')
        entries = [c for idx,c in candidates if idx==0 and c.api=='cuda']
        if len(devices)!=1 or len(entries)!=1:
            raise ValueError('A single matching CUDA adapter is required')
        context = background(load, entries[0])
        extra['load_sha256'] = digest(load)
    with context as count:
        start = time.perf_counter()
        before = count.copy()
        trial = subprocess.run([exe, library, *(['--dual'] if dual else [])], cwd=exe.parent,
                               text=True, capture_output=True, timeout=90, env=env,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        duration = time.perf_counter()-start
        finished = {k:v-before[k] for k,v in count.items()}
    if trial.returncode:
        raise RuntimeError(f'Child status {trial.returncode}: {trial.stdout[:256]}')
    report = json.loads(trial.stdout)
    verify(report, dual)
    if load:
        if set(finished) != {'d3d11','cuda'} or min(finished.values()) < 1:
            raise ValueError('Incomplete background work')
        extra.update(background_target_per_s=120, background_completed=finished,
                     background_per_s={k:round(v/duration,1) for k,v in finished.items()},
                     child_seconds=round(duration,4))
    src = Path(__file__).resolve()
    return dict(report, measured_utc=datetime.now(timezone.utc).isoformat(),
                cpp_sha256=digest(src.with_suffix('.cpp')), exe_sha256=digest(exe),
                shader_sha256=digest(src.parents[1]/'scripts/downscale.hlsl'), **extra)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('--binary',type=Path,required=True)
    p.add_argument('--cudla',type=Path,required=True)
    p.add_argument('--load',type=Path)
    p.add_argument('--dual',action='store_true',help='Require host RGB and edges alongside the input tensor.')
    a = p.parse_args()
    if sys.platform != 'win32':
        p.error('Windows is required')
    print(json.dumps(execute(a.binary,a.cudla,a.load,a.dual),indent=2,allow_nan=False))
