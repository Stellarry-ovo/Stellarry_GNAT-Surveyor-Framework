from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tools.parse_runtime_descriptor_trace import parse_trace


class DescriptorTraceParserTests(unittest.TestCase):
    def _parse(self, line: str) -> dict[str, object]:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "bridge.log"
            source.write_text(line + "\n", encoding="utf-8")
            return parse_trace(source)

    def test_owner_context_seed_is_the_resolved_planet_seed(self) -> None:
        result = self._parse(
            "2026-09-18 22:00:00.000 full-detail descriptor "
            "resource=MODELS/PLANETS/CREATURES/FISH/FISH.SCENE.MBIN "
            "primary=0x0000000000000001 secondary=0x0000000000000002 "
            "context_ptr=0x0000012345678000 "
            "context_seed_data=0x0000000441800000 "
            "context_seed_owner=0x4F1B5B29F0AAC4B3 "
            "callsite=2 caller_rva=0x168E783 thread=100 "
            'filter_a="" filter_b="" tokens=_FISH_A'
        )
        event = result["events"][0]
        self.assertEqual(event["context_planet_seed"], "0x4F1B5B29F0AAC4B3")
        self.assertEqual(event["caller_rva"], "0x168E783")
        self.assertEqual(result["owned_event_count"], 1)
        self.assertEqual(result["unowned_event_count"], 0)

    def test_legacy_trace_remains_compatible(self) -> None:
        result = self._parse(
            "2026-09-18 22:00:00.000 full-detail descriptor "
            "resource=MODELS/PLANETS/BIOMES/COMMON/GRASS/GRASS.SCENE.MBIN "
            "primary=0x0000000000000001 secondary=0x0000000000000002 "
            "context_seed=0x6CE6E4B7C6120A23 callsite=2 thread=100 "
            'filter_a="" filter_b="" tokens=_GRASS_A'
        )
        event = result["events"][0]
        self.assertEqual(event["context_planet_seed"], "0x6CE6E4B7C6120A23")
        self.assertIsNone(event["caller_rva"])
        self.assertEqual(result["owned_event_count"], 1)


if __name__ == "__main__":
    unittest.main()
