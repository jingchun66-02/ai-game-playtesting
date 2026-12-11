"""Resize a captured PNG exactly as in the final playtest run."""

from pathlib import Path
from struct import unpack
import subprocess
from tempfile import TemporaryDirectory


def square_png(screenshot: bytes) -> bytes:
    with TemporaryDirectory(prefix='bonus-pilot-screen-') as directory:
        source = Path(directory) / 'source.png'
        output = Path(directory) / 'square.png'
        source.write_bytes(screenshot)
        subprocess.run(
            ['/usr/bin/sips', '-z', '1000', '1000', str(source), '--out', str(output)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        normalized = output.read_bytes()
    if unpack('>II', normalized[16:24]) != (1000, 1000):
        raise RuntimeError('Screenshot did not match the normalized click grid.')
    return normalized
