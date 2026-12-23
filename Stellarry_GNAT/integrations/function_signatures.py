# Production entry points shared with the native runtime resolver.
SIGNATURES = {
    # Hook entry signatures include the full copied prefix (not only the
    # identifying prologue), so unexpected relative instructions or changed
    # instruction boundaries fail calibration before a trampoline is installed.
    "kApplicationUpdate": "40 53 48 83 EC 20 E8 ? ? ? ? 48 89 05 ? ? ? ?",
    "kStateChange": "48 89 6C 24 ? 48 89 74 24 ? 57 48 83 EC ? 4C 8B 51 ? 49 8B E8 "
        "4C 8B 1D ? ? ? ? 48 8B F9 48 8B 35 ? ? ? ? 48 89 5C 24 ?",
    "kAppearanceCatalogueTable": "48 89 5C 24 08 48 8B 81 ? ? ? ? 4C 8B CA 48 85 C0 74 39 48 63 48 08 45 33 C0 85 C9 7E 2E",
    "kSystemNameGenerator": "48 89 5C 24 ? 4C 89 4C 24 ? 55 56 57 41 54 41 55 41 56 41 57 48 8D AC 24 ? ? ? ? 48 81 EC A0 02 00 00 44 8B D2 C7 44 24 ? ? ? ? ? 48 8B C2 41 C1 CA 10 48 C1 E8 20 4C 8D 25 ? ? ? ? 4C 33 D0 4C 8B E9 8B C2 45 33 FF 4C 33 D0 49 8B F1 85 D2 41 8B C7 4D 8B F0 4D 8B C8 0F 94 C0 4C 8D 44 24 ? 03 C2 48 69 D0 99 F8 76 5A 49 03 D2",
    "kProceduralNameCallSite": "48 8B 0D ? ? ? ? 4C 8D 45 80 48 81 C1 ? ? ? ? 44 0F 29 84 24 80 3D 00 00 48 8B 56 20 45 33 C9 C6 45 80 00 E8 ? ? ? ?",
    "kGalaxyNameGenerator": "40 53 55 56 48 81 EC 40 01 00 00 49 8B F0 44 0F B6 C2 49 8B E9 85 C9 0F 85 ? ? ? ? E8 ? ? ? ? 45 33 C0 48 8D 15 ? ? ? ? 48 8B C8 E8 ? ? ? ? 33 DB 48 3B C6 74 ? 44 8B C3 8B CB 41 FF C0 38 1C 01 74 ? 48 FF C1 48 83 F9 7F 7C ? 4D 63 C0 48 8B D0 48 8B CE E8 ? ? ? ? 88 5E",
    "kAppearanceCatalogueRoot": "48 8B 0D ? ? ? ? 4C 8B F2 48 81 C1 ? ? ? ? 0F 29 7C 24 50 48 81 C2 A0 05 00 00",
    "kAppearanceArrayReleaseCall": "8B 45 BB 85 C0 48 8B 55 BF 0F 45 C3 89 45 BB 48 85 D2 74 ? 41 B8 FF FF FF FF 48 8D 4D B7 E8 ? ? ? ? 48 8B B4 24 E8 00 00 00",
    "kAppearanceObjectPrepare": "48 8B C4 55 48 8D 68 B1 48 81 EC C0 00 00 00 48 89 58 F0 48 89 70 E8 48 8B F1 48 89 78 E0 4C 89 68 D0 45 33 ED",
    "kAppearanceObjectGroup": "48 89 54 24 10 55 56 57 41 54 41 55 41 57 48 81 EC F8 00 00 00 4D 8B F8 48 8B F2 41 B8 08 00 00 00 48 8B E9 E8 ? ? ? ?",
    "kAppearanceStageSeed": "40 53 45 33 C9 41 8B D8 4C 8B D9 44 38 8A 28 32 00 00",
    "kAppearanceRecordDestroy": "48 3B CA 73 ? 48 89 5C 24 10 48 89 6C 24 18 56 48 83 EC 20 49 8B F0 48 89 7C 24 30 48 8B EA 48 8B D9 48 3B DE 73 ? 48 8D 4B 50 E8 ? ? ? ? 48 8D 4B 08 E8 ? ? ? ? 48 83 C3 70",
    "kGrassPaletteWriterCallSite": "48 8D 46 50 48 89 44 24 30 45 33 C9 48 89 74 24 28 C7 44 24 20 05 00 00 00 89 5D 4C 45 8B C4 41 8B D5 49 8B CF E8 ? ? ? ? 48 8D 8E 50 16 00 00",
    "kGrassAltPaletteWriterCallSite": "48 8D 8E 50 16 00 00 89 7D 48 48 8D 55 48 89 5D 4C 48 89 54 24 38 48 8D 41 50 48 89 44 24 30 41 B9 33 00 00 00 48 89 4C 24 28 45 8B C4 49 8B CF C7 44 24 20 05 00 00 00 41 8B D5 E8 ? ? ? ?",
    "kWaterSelectionCallSite": "33 D1 85 C9 0F 94 C0 03 C1 EB ? 41 8B D5 B8 01 00 00 00 41 89 87 ? ? ? ? 49 8B CF 41 89 97 ? ? ? ? 48 8D 95 ? ? ? ? E8 ? ? ? ? 48 8D 95 ? ? ? ? 49 8B CF E8 ? ? ? ? 8B 9D",
    "kDiscoveryRequestInitialise": "C7 42 38 01 00 00 00 4C 8D 42 08 48 89 0A 49 B9 69 2D 38 EB 08 EA DF 9D",
    "discovery_status": "48 89 5C 24 ? 48 89 74 24 ? 57 48 83 EC 20 48 8B F1 4C 8D 44 24",
    "discovery_lookup": "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 57 41 54 41 55 41 56 41 57 48 83 EC 20 4C 8B E9 4D 8B E0",
    "discovery_planet": "33 C0 41 83 F9 02"
}

# Static calibration reports distinguish a callable entry from a byte pattern
# inside a routine and from a relative-call hook site. Runtime resolution still
# validates entry ownership using the current executable's unwind metadata.
SIGNATURE_KINDS = {
    "kApplicationUpdate": "function_entry",
    "kStateChange": "function_entry",
    "kAppearanceCatalogueTable": "instruction_anchor",
    "kSystemNameGenerator": "function_entry",
    "kProceduralNameCallSite": "call_site",
    "kGalaxyNameGenerator": "function_entry",
    "kAppearanceCatalogueRoot": "instruction_anchor",
    "kAppearanceArrayReleaseCall": "call_site",
    "kAppearanceObjectPrepare": "function_entry",
    "kAppearanceObjectGroup": "function_entry",
    "kAppearanceStageSeed": "function_entry",
    "kAppearanceRecordDestroy": "function_entry",
    "kGrassPaletteWriterCallSite": "call_site",
    "kGrassAltPaletteWriterCallSite": "call_site",
    "kWaterSelectionCallSite": "call_site",
    "kDiscoveryRequestInitialise": "callable_signature",
    "discovery_status": "function_entry",
    "discovery_lookup": "function_entry",
    "discovery_planet": "callable_signature",
}
