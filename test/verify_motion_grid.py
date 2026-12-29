"""Read the synthetic grid rows produced by the Windows test binary."""
from pathlib import Path
import sys
from PIL import Image, ImageChops, ImageFilter


def sample(x, y, n):
    if n in (1, 4):
        return 0, 0, 0
    if n == 2:
        return 255, 255, 255
    if n == 3:
        return 0, 255 if 32 <= x < 40 and 32 <= y < 40 else 0, 0
    if n == 5:
        return 0, 0, 255 if (x == 319 and y == 191) or (x % 13 == 7 and y % 9 == 8) else 0
    if n == 6:
        return (240,)*3 if (x+y) & 1 else (52, 72, 18)
    return (x*13+y+53*n) % 256, (y*15+x*x+27*n) % 256, (x*y+n*3) % 256


def verify(lines):
    results = {}
    for line in lines:
        words = line.split()
        if words and words[0] == "GRID":
            driver, n, *cells = map(int, words[1:])
            if (driver, n) in results or len(cells) != 60:
                raise ValueError("invalid test row")
            results[driver, n] = cells
    if len(results) != 24:
        raise ValueError("missing grid results")
    previous = None
    for n in range(1, 13):
        image = Image.new("RGB", (320, 192))
        image.putdata([sample(x, y, n) for y in range(192) for x in range(320)])
        if n in (1, 7, 9):
            expected = [0]*60
        else:
            r, g, b = ImageChops.difference(image, previous).split()
            delta = ImageChops.lighter(ImageChops.lighter(r, g), b)
            peaks = delta.resize((40, 24), Image.Resampling.BOX).filter(ImageFilter.MaxFilter(5))
            expected = list(peaks.resize((10, 6), Image.Resampling.NEAREST).tobytes())
        for driver in (1, 5):
            for i, (actual, value) in enumerate(zip(results[driver, n], expected, strict=True)):
                if actual != value:
                    raise RuntimeError(f"driver {driver}, frame {n}, cell {i}: got {actual}, expected {value}")
        previous = image
    print("Both D3D11 and WARP match Pillow. All 1440 cells agree.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).read_text(encoding="utf-8-sig").splitlines())
