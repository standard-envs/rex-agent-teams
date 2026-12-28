"""Exercise the offline history handoff without the repository or Docker."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from task.rehearse import restore_history


class PackParts(TestCase):
    def test_reconstructs_ordered_bytes_and_preserves_an_existing_pack(self):
        with TemporaryDirectory() as directory:
            seed = Path(directory)
            target = seed / 'history.pack'
            (seed / 'history.pack.001').write_bytes(b'payload')
            (seed / 'history.pack.000').write_bytes(b'PACK')
            before = sorted(seed.iterdir())
            with TemporaryDirectory() as run:
                joined = restore_history(target, sha256(b'PACKpayload').hexdigest(), Path(run))
                self.assertEqual(joined.read_bytes(), b'PACKpayload')
                self.assertEqual(sorted(seed.iterdir()), before)
                target.write_bytes(b'local')
                kept = restore_history(target, sha256(b'PACKpayload').hexdigest(), Path(run))
                self.assertEqual((kept, kept.read_bytes()), (target, b'local'))

    def test_damaged_or_missing_part_never_publishes_a_partial_pack(self):
        with TemporaryDirectory() as directory:
            seed = Path(directory)
            target = seed / 'history.pack'
            (seed / 'history.pack.000').write_bytes(b'PACK')
            with TemporaryDirectory() as run, self.assertRaisesRegex(ValueError, 'history.pack'):
                restore_history(target, sha256(b'PACKpayload').hexdigest(), Path(run))
            self.assertEqual(list(seed.iterdir()), [seed / 'history.pack.000'])
