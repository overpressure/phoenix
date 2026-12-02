# SPDX-License-Identifier: Unlicense
"""The PICO 4's downloads on this computer before the install writes the headset: overpressure's, with its pins."""

from __future__ import annotations

import unittest

from devices.phoenix.tooling import prefetch


class ConfigurationTests(unittest.TestCase):
    """overpressure's prefetch with the PICO 4's pins; overpressure's tests/test_prefetch.py tests the downloading."""

    def test_the_pico_4s_prefetch(self):
        fetcher = prefetch.prefetcher()
        self.assertEqual((fetcher.codename, fetcher.cache), ("phoenix", prefetch.CACHE))
        self.assertEqual(fetcher.pin["repository"], "overpressure/packages")
        # The fan program build-on-headset.sh takes from the pinned commit (its downloads/pico4-fan-COMMIT).
        self.assertEqual(fetcher.extra, (("downloads/pico4-fan-{commit}", "phoenix/pico4-power/pico4-fan"),))
        script = (prefetch.HERE / "userspace" / "build-on-headset-hook.sh").read_text(encoding="utf-8")
        self.assertIn("downloads/pico4-fan-$commit", script)
        # What it fetches itself it keeps there too: the system's write runs before_build again, and the headset
        # may have downloaded everything itself (no PC downloads).
        self.assertIn(
            'fetch "https://raw.githubusercontent.com/$repository/$commit/phoenix/pico4-power/pico4-fan" \\\n'
            '\t\t\t\t"$base/downloads/pico4-fan-$commit"',
            script,
        )

    def test_the_extra_files_are_the_tree_s_data(self):
        # The headset's own updater prefetches from an update's tree, which carries no tooling: the fan program
        # comes from userspace/prefetch.json, as this computer's prefetch takes it.
        self.assertEqual(prefetch.EXTRA, (("downloads/pico4-fan-{commit}", "phoenix/pico4-power/pico4-fan"),))
        self.assertEqual(prefetch.prefetcher().extra, prefetch.EXTRA)


if __name__ == "__main__":
    unittest.main()
