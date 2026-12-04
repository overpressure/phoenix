# SPDX-License-Identifier: Unlicense
"""The PICO 4's downloads on this computer before the install writes the headset: overpressure's, with its pins."""

from __future__ import annotations

import unittest

from devices.phoenix.tooling import prefetch


class ConfigurationTests(unittest.TestCase):
    """overpressure's prefetch with the PICO 4's pins; overpressure's tests/test_prefetch.py tests the downloading."""

    def test_the_pico_4s_prefetch_takes_what_the_build_on_the_headset_takes(self):
        fetcher = prefetch.prefetcher()
        self.assertEqual((fetcher.codename, fetcher.cache), ("phoenix", prefetch.CACHE))
        self.assertEqual(fetcher.pin["repository"], "overpressure/packages")
        # The extra files are the tree's data (userspace/prefetch.json), so the headset's own updater takes the same;
        # build-on-headset-hook.sh takes each from the pinned commit where the prefetch leaves it.
        self.assertEqual(fetcher.extra, prefetch.EXTRA)
        self.assertTrue(prefetch.EXTRA)
        script = (prefetch.HERE / "userspace" / "build-on-headset-hook.sh").read_text(encoding="utf-8")
        for local, remote in prefetch.EXTRA:
            self.assertIn(local.replace("{commit}", "$commit"), script)
            self.assertIn(remote, script)


if __name__ == "__main__":
    unittest.main()
