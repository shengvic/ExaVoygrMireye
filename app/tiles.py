"""Map tiles drawn from the places themselves, so the site needs no third-party map."""
import functools
import io

import numpy as np
from PIL import Image

SIZE = 512
INK = (12, 62, 140)


class Tiles:
    def __init__(self, path):
        self.x, self.y = np.load(path, mmap_mode="r")

    @functools.lru_cache(4000)
    def png(self, z, x, y):
        n = 2 ** z
        lo, hi = np.searchsorted(self.x, [x / n, (x + 1) / n])
        ys = np.asarray(self.y[lo:hi]) * n - y
        keep = (ys >= 0) & (ys < 1)
        px = ((np.asarray(self.x[lo:hi])[keep] * n - x) * SIZE).astype(int).clip(0, SIZE - 1)
        py = (ys[keep] * SIZE).astype(int)
        grid = np.bincount(py * SIZE + px, minlength=SIZE * SIZE).reshape(SIZE, SIZE).astype(np.float32)
        r = 0 if z < 13 else 1 if z < 16 else 2     # dots grow as you zoom in
        if r:
            g = grid.copy()
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if (dx or dy) and dx * dx + dy * dy <= r * r + 0.5:
                        s = np.zeros_like(grid)
                        s[max(0, dy):SIZE + min(0, dy), max(0, dx):SIZE + min(0, dx)] = \
                            grid[max(0, -dy):SIZE + min(0, -dy), max(0, -dx):SIZE + min(0, -dx)]
                        g += s
            grid = g
        base = 70 if z < 10 else 95 if z < 13 else 120
        a = np.where(grid > 0, np.clip(base + 38 * np.log2(np.maximum(grid, 1)), 0, 235), 0).astype(np.uint8)
        im = Image.new("RGBA", (SIZE, SIZE), INK + (0,))
        im.putalpha(Image.fromarray(a))
        out = io.BytesIO()
        im.save(out, "PNG", compress_level=6)
        return out.getvalue()
