"""Safety contracts for request-owned appearance inputs."""
from pathlib import Path
import unittest


class RemotePreviewContractTests(unittest.TestCase):
    def test_species_seed_is_copied_before_native_cleanup(self):
        source = (Path(__file__).resolve().parents[1] /
                  "native_runtime/source/game_runtime/bridge.cpp").read_text(encoding="utf-8")
        capture = source.split("void capture_creature_roles(", 1)[1].split(
            "void capture_planet_semantic(", 1)[0]
        self.assertIn("role + 0x5B0", capture)
        self.assertIn("role[0x5B8] != 0", capture)
        self.assertIn("semantic.creature_roles.push_back(captured)", capture)
        self.assertIn('appearance_seed_valid\\\":', source)

    def test_diagnostic_capture_owns_role_bytes(self):
        source = (Path(__file__).resolve().parents[1] /
                  "native_runtime/source/game_runtime/bridge.cpp").read_text(encoding="utf-8")
        self.assertIn("role_count <= 256", source)
        self.assertIn("value.diagnostic_creature_roles.assign(", source)
        self.assertIn("readable_range(roles,", source)

    def test_remote_appearance_is_opt_in_and_uses_only_synchronous_host(self):
        source = (Path(__file__).resolve().parents[1] /
                  "native_runtime/source/game_runtime/bridge.cpp").read_text(encoding="utf-8")
        helper = source.split("void capture_remote_creature_appearances(", 2)[2].split(
            "bool same_descriptor_call(", 1)[0]
        self.assertIn("g_descriptor_context_host_original(", helper)
        self.assertNotIn("g_load_model_original(", helper)
        self.assertIn("release_array(descriptor,", helper)
        self.assertIn("bool appearance_preview_diagnostic = false", source)
        self.assertIn("if (output->appearance_preview_diagnostic)", source)

    def test_object_diagnostic_uses_native_groups_and_owned_scratch(self):
        source = (Path(__file__).resolve().parents[1] /
                  "native_runtime/source/game_runtime/bridge.cpp").read_text(encoding="utf-8")
        helper = source.split("void capture_remote_object_appearances(", 2)[2].split(
            "bool same_descriptor_call(", 1)[0]
        self.assertIn("generator[0xC00] = {}", helper)
        self.assertIn("reinterpret_cast<Prepare>(prepare.address)", helper)
        self.assertIn("reinterpret_cast<Group>(group.address)", helper)
        self.assertIn("reinterpret_cast<Destroy>(destroy.address)", helper)
        self.assertIn("g_remote_object_slot = -1", helper)
        self.assertIn("output.semantics[slot].biome != 0", helper)
        self.assertIn("bool object_preview_diagnostic = false", source)
        self.assertIn("self == g_remote_object_generator", source)
        self.assertIn("planet_data == g_remote_object_owner", source)
        self.assertNotIn("5a76f899", helper.lower())


if __name__ == "__main__":
    unittest.main()
