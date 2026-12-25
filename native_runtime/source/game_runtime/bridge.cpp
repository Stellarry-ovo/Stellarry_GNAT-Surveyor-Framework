#include "bridge.hpp"

#include "signature_scan.hpp"

#include <algorithm>
#include <cstdint>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <fstream>
#include <iomanip>
#include <iterator>
#include <mutex>
#include <sstream>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>
#include <TlHelp32.h>
#include <intrin.h>

#pragma comment(lib, "Version.lib")

namespace {

#ifndef NMS170671_ENABLE_RUNTIME_MUTATION
#define NMS170671_ENABLE_RUNTIME_MUTATION 0
#endif
#ifndef STELLARRY_GNAT_NMS700
#define STELLARRY_GNAT_NMS700 0
#endif
#ifndef STELLARRY_GNAT_NMS701
#define STELLARRY_GNAT_NMS701 0
#endif
#ifndef STELLARRY_GNAT_NMS_CURRENT
#define STELLARRY_GNAT_NMS_CURRENT 0
#endif
#ifndef STELLARRY_GNAT_ADAPTIVE
#define STELLARRY_GNAT_ADAPTIVE 0
#endif
#ifndef STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
#define STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC 0
#endif

constexpr bool kRuntimeMutationEnabled = NMS170671_ENABLE_RUNTIME_MUTATION != 0;
#if STELLARRY_GNAT_NMS_CURRENT
constexpr char kRuntimeVersion[] = "179292";
#else
constexpr char kRuntimeVersion[] = "6.45-170671";
#endif

#if STELLARRY_GNAT_NMS700
constexpr char kGameStateUpdate[] =
    "48 8B C4 48 89 58 10 48 89 70 18 48 89 78 20 55 41 54 41 55 "
    "41 56 41 57 48 8D A8 ? ? ? ? 48 81 EC ? ? ? ? F3 0F 10 91";
#else
constexpr char kGameStateUpdate[] =
    "48 8B C4 48 89 58 ? 48 89 70 ? 55 57 41 54 41 56 41 57 "
    "48 8D A8 ? ? ? ? 48 81 EC ? ? ? ? F3 0F 10 91";
#endif
#if STELLARRY_GNAT_NMS_CURRENT
// Builds the native exact-query key from a packed galactic address.  The
// array at +0x08 contains hashed address keys, not discovery-type enums, and
// +0x38 is the discovery type (1 = system, 2 = planet). Use the native constructor
// instead of fabricating this ABI.
constexpr char kDiscoveryRequestInitialise[] =
    "C7 42 38 01 00 00 00 4C 8D 42 08 48 89 0A 49 B9 "
    "69 2D 38 EB 08 EA DF 9D";
#endif
// Keep the complete 18-byte copied prefix in the signature. Relative CALL
// and RIP displacement bytes remain wildcarded and are explicitly relocated.
constexpr char kApplicationUpdate[] =
    "40 53 48 83 EC 20 E8 ? ? ? ? 48 89 05 ? ? ? ?";
constexpr char kRespawnReason[] =
    "48 89 5C 24 ? 57 48 83 EC ? 80 B9 ? ? ? ? ? 48 8B F9 BB";
constexpr char kStateChange[] =
    "48 89 6C 24 ? 48 89 74 24 ? 57 48 83 EC ? "
    "4C 8B 51 ? 49 8B E8 4C 8B 1D ? ? ? ? 48 8B F9 "
    "48 8B 35 ? ? ? ? 48 89 5C 24 ?";
constexpr char kPlayerStateLoadFromData[] =
    "44 88 4C 24 ? 4C 89 44 24 ? 48 89 54 24 ? "
    "48 89 4C 24 ? 55 41 55";
// Loads GcDefaultSaveData::Spawn into cGcGameState::mSavedSpawnState before
// the native respawn resolver consumes it.  This is a diagnostic-only hook.
constexpr char kSpawnStateConsumer[] =
    "44 89 4C 24 20 4C 89 44 24 18 89 54 24 10 55 53 56 57 "
    "41 54 41 55 41 56 41 57 48 8D AC 24 98 FC FF FF";
constexpr char kSpawnStateBuilder[] =
    "48 8B C4 55 53 56 41 54 41 56 48 8D A8 18 FF FF FF "
    "48 81 EC C0 01 00 00";
// No-argument action invoked by the ESC options page after the user confirms
// GAME_SAVE_02 (restore point). Its root-member displacement is extracted and
// cross-checked against the options-preparation path in the current executable.
constexpr char kManualRestoreUiAction[] =
    "48 83 EC ? 48 8B 0D ? ? ? ? 33 D2 48 81 C1 ? ? ? ? "
    "C6 05 ? ? ? ? 00 E8 ? ? ? ? 45 33 C9 48 8D 15 ? ? ? ? "
    "41 B8 E8 03 00 00";
// The options dispatcher prepares the restore slot/pending members. The two
// member offsets and its root-slot relationship are decoded from live code.
constexpr char kRestoreOptionsPrepare[] =
    "89 88 ? ? ? ? C6 80 ? ? ? ? 01 48 8D 05 ? ? ? ? "
    "48 8B 0D ? ? ? ? 48 89 45 ? 48 81 C1 ? ? ? ?";
constexpr char kRestoreOptionsPrepareCurrent[] =
    "89 88 ? ? ? ? 48 8D 8D ? ? ? ? C6 80 ? ? ? ? 01 "
    "48 8B 1D ? ? ? ? E8 ? ? ? ?";
constexpr std::size_t kRespawnCopiedBytes = 17;
constexpr std::size_t kApplicationCopiedBytes = 18;
constexpr std::size_t kGameStateCopiedBytes = STELLARRY_GNAT_NMS700 ? 20 : 19;
constexpr std::size_t kStateChangeCopiedBytes = 44;
constexpr std::size_t kPlayerStateLoadCopiedBytes = 63;
constexpr std::size_t kSpawnStateConsumerCopiedBytes = 26;
constexpr std::size_t kSpawnStateBuilderCopiedBytes = 24;
constexpr wchar_t kRespawnProbeMarker[] = L"nms170671_respawn_probe.enable";
constexpr wchar_t kTeleportMarker[] = L"nms170671_teleport.enable";
constexpr wchar_t kSavedSpawnProbeMarker[] = L"nms170671_saved_spawn_probe.enable";
constexpr wchar_t kPlayerStateLoadProbeMarker[] = L"nms170671_player_state_load_probe.enable";
constexpr wchar_t kSpawnStateConsumerProbeMarker[] =
    L"nms170671_spawn_state_consumer_probe.enable";
constexpr wchar_t kSpawnStateBuilderProbeMarker[] =
    L"nms170671_spawn_state_builder_probe.enable";
constexpr wchar_t kRequestFile[] = L"teleport_request.json";
constexpr wchar_t kRestoreReloadMarker[] = L"nms170671_restore_reload.enable";
constexpr wchar_t kRestoreReloadRequestFile[] = L"reload_restore_request.json";
constexpr wchar_t kRestoreReloadResponseFile[] = L"reload_restore_response.json";
constexpr wchar_t kPlanetPositionsMarker[] = L"nms170671_planet_positions.enable";
constexpr wchar_t kPlanetPositionsRequestFile[] = L"generate_planet_positions_request.json";
constexpr wchar_t kPlanetPositionsResponseFile[] = L"generate_planet_positions_response.json";
constexpr wchar_t kPlanetPositionsBatchRequestFile[] =
    L"generate_planet_positions_batch_request.json";
constexpr wchar_t kPlanetPositionsBatchResponseFile[] =
    L"generate_planet_positions_batch_response.json";
constexpr wchar_t kSurveyReleaseRequestFile[] = L"survey_release_request.json";
constexpr wchar_t kSurveyReleaseResponseFile[] = L"survey_release_response.json";
constexpr wchar_t kSurfaceResolveMarker[] = L"nms170671_surface_resolve.enable";
constexpr wchar_t kSurfaceResolveRequestFile[] = L"resolve_surface_position_request.json";
constexpr wchar_t kSurfaceResolveResponseFile[] = L"resolve_surface_position_response.json";
constexpr wchar_t kDiscoveryMarker[] = L"nms170671_discovery.enable";
constexpr wchar_t kDiscoveryRequestDirectory[] = L"discovery_requests";
constexpr wchar_t kDiscoveryResponseDirectory[] = L"discovery_responses";
// cGcPlayerRespawn::DoPlayerPositioningRaycast(cTkBigPosMat34&, bool).
// Both signatures are anchored at the function entry. The 7.x form was
// cross-checked against the embedded function/source strings and is unique in
// both 7.01 and the current executable; RVAs are evidence only.
#if STELLARRY_GNAT_NMS_CURRENT
constexpr char kPlayerPositioningRaycast[] =
    "48 8B C4 44 88 40 ? 55 56 41 54 41 55 41 57 48 8D A8 ? ? ? ? "
    "48 81 EC ? ? ? ? 0F 10 42 30 4C 8B E2 0F 58 42 40";
#else
constexpr char kPlayerPositioningRaycast[] =
    "48 8B C4 48 89 78 ? 44 88 40";
#endif
#if STELLARRY_GNAT_NMS_CURRENT
constexpr char kSolarSystemObjectConstructor[] =
    "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 48 89 7C 24 ? "
    "41 56 48 83 EC 30 45 33 F6 48 C7 41 08 FF FF FF FF "
    "4C 89 71 10 48 8B F9 44 88 71 18 48 83 C1 20";
#else
constexpr char kSolarSystemObjectConstructor[] =
    "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 48 89 7C 24 ? "
    "41 56 48 83 EC 30 45 33 F6";
#endif
constexpr char kGenerateSolarSystemFromAddress[] =
    "44 88 4C 24 ? 53 56 57 41 54 41 55 41 56 41 57 48 83 EC 50 "
    "4C 8B F2 44 89 01 49 C1 EE 20 4C 8B CA 44 8B D2 45 0F B6 E6";
#if STELLARRY_GNAT_NMS_CURRENT
// Native GcSolarSystemData star-count selector. It consumes the generated
// system context directly and returns the final clamped count (1..3).
constexpr char kSystemSunCount[] =
    "F3 0F 10 0D ? ? ? ? 33 C0 F3 0F 10 91 80 20 00 00 8B D0 "
    "0F 28 C1 4C 8B C1 F3 0F 5C 05 ? ? ? ? F3 0F 5C 0D ? ? ? ? "
    "0F 2F D0 0F 97 C2";
// Native %SYSTEM% name wrapper. The adjacent per-planet call-site anchor is
// retained only to resolve the shared live root-global slot. The name seed is
// the packed galactic address (X/Z/Y + galaxy + system), matching the value
// returned by the game's current-address packer, not GcSolarSystemData::Seed.
constexpr char kSystemNameGenerator[] =
    "48 89 5C 24 ? 4C 89 4C 24 ? 55 56 57 41 54 41 55 41 56 41 57 "
    "48 8D AC 24 ? ? ? ? 48 81 EC A0 02 00 00 44 8B D2 C7 44 24 ? ? ? ? ? "
    "48 8B C2 41 C1 CA 10 48 C1 E8 20 4C 8D 25 ? ? ? ? 4C 33 D0 4C 8B E9 "
    "8B C2 45 33 FF 4C 33 D0 49 8B F1 85 D2 41 8B C7 4D 8B F0 4D 8B C8 "
    "0F 94 C0 4C 8D 44 24 ? 03 C2 48 69 D0 99 F8 76 5A 49 03 D2";
constexpr char kProceduralNameCallSite[] =
    "48 8B 0D ? ? ? ? 4C 8D 45 80 48 81 C1 ? ? ? ? "
    "44 0F 29 84 24 80 3D 00 00 48 8B 56 20 45 33 C9 C6 45 80 00 E8 ? ? ? ?";
// Resolves the current localized/procedural galaxy name from a galaxy index.
// Indices 0..4 use the game's localisation entries; later indices follow the
// game's own native galaxy-name path.
constexpr char kGalaxyNameGenerator[] =
    "40 53 55 56 48 81 EC 40 01 00 00 49 8B F0 44 0F B6 C2 49 8B E9 "
    "85 C9 0F 85 ? ? ? ? E8 ? ? ? ? 45 33 C0 48 8D 15 ? ? ? ? 48 8B C8 "
    "E8 ? ? ? ? 33 DB 48 3B C6 74 ? 44 8B C3 8B CB 41 FF C0 38 1C 01 74 ? "
    "48 FF C1 48 83 F9 7F 7C ? 4D 63 C0 48 8B D0 48 8B CE E8 ? ? ? ? 88 5E";
constexpr char kLoadModel[] =
    "48 89 5C 24 ? 44 88 4C 24 ? 44 88 44 24 ? 55 56 57 41 54 "
    "41 55 41 56 41 57 48 8D AC 24 ? ? ? ? B8 90 1E 00 00";
constexpr char kDescriptorContextHost[] =
    "48 89 5C 24 20 48 89 4C 24 08 55 57 41 56 48 8D 6C 24 C9 "
    "48 81 EC C0 00 00 00 48 8B 5D 77";
constexpr char kAppearanceCatalogueRoot[] =
    "48 8B 0D ? ? ? ? 4C 8B F2 48 81 C1 ? ? ? ? "
    "0F 29 7C 24 50 48 81 C2 A0 05 00 00";
constexpr char kAppearanceCatalogueTable[] =
    "48 89 5C 24 08 48 8B 81 ? ? ? ? 4C 8B CA 48 85 C0 74 39 "
    "48 63 48 08 45 33 C0 85 C9 7E 2E";
constexpr char kAppearanceArrayReleaseCall[] =
    "8B 45 BB 85 C0 48 8B 55 BF 0F 45 C3 89 45 BB 48 85 D2 74 ? "
    "41 B8 FF FF FF FF 48 8D 4D B7 E8 ? ? ? ? 48 8B B4 24 E8 00 00 00";
constexpr char kAppearanceObjectPrepare[] =
    "48 8B C4 55 48 8D 68 B1 48 81 EC C0 00 00 00 48 89 58 F0 "
    "48 89 70 E8 48 8B F1 48 89 78 E0 4C 89 68 D0 45 33 ED";
constexpr char kAppearanceObjectGroup[] =
    "48 89 54 24 10 55 56 57 41 54 41 55 41 57 48 81 EC F8 00 00 00 "
    "4D 8B F8 48 8B F2 41 B8 08 00 00 00 48 8B E9 E8 ? ? ? ?";
constexpr char kAppearanceStageSeed[] =
    "40 53 45 33 C9 41 8B D8 4C 8B D9 44 38 8A 28 32 00 00";
constexpr char kAppearanceRecordDestroy[] =
    "48 3B CA 73 ? 48 89 5C 24 10 48 89 6C 24 18 56 48 83 EC 20 "
    "49 8B F0 48 89 7C 24 30 48 8B EA 48 8B D9 48 3B DE 73 ? "
    "48 8D 4B 50 E8 ? ? ? ? 48 8D 4B 08 E8 ? ? ? ? 48 83 C3 70";
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
// Current-game Descriptor batch entry. This probe is compiled only for the
// one-shot runtime contract capture and is absent from production builds.
constexpr char kDescriptorBatch[] =
    "48 8B C4 4C 89 40 18 48 89 50 10 48 89 48 08 55 53 "
    "48 8D A8 08 FD FF FF 48 81 EC E8 03 00 00";
// Natural creature-instance request update. RCX is the request object and R8
// is the selected 0x4D0-byte entity record. This diagnostic links the request
// to a naturally generated packed address before Descriptor resolution.
constexpr char kDescriptorRequestUpdate[] =
    "40 53 56 57 48 81 EC 00 01 00 00 48 8B F9 0F 29 B4 24 F0 00 00 00 "
    "8B 89 90 00 00 00 49 8B D8";
constexpr char kDescriptorSelectorWrapper[] =
    "48 89 5C 24 10 57 48 81 EC 80 00 00 00 33 FF 4D 8B D8 "
    "48 8B DA 44 8B D7 39 79 30";
// Current 179292 creature-instance chain. These signatures are intentionally
// exact and are enabled only in one-shot diagnostic builds.
constexpr char kRoleToSpawnData[] =
    "48 89 5C 24 08 48 89 6C 24 10 48 89 74 24 18 48 89 7C 24 20 "
    "41 54 41 56 41 57 48 83 EC 70 4C 8B F9 0F 29 74 24 60 "
    "48 8B 0D ? ? ? ? 4C 8B F2 48 81 C1 C0 0B 58 00 "
    "0F 29 7C 24 50 48 81 C2 A0 05 00 00";
constexpr char kCreatureFilenameLookup[] =
    "48 89 5C 24 08 48 8B 81 30 43 04 00 4C 8B CA 48 85 C0 74 39 "
    "48 63 48 08 45 33 C0 85 C9 7E 2E";
constexpr char kSpawnAsyncFilenameLookupHost[] =
    "40 55 41 54 41 55 48 8D AC 24 60 FF FF FF 48 81 EC D0 01 00 00 "
    "4C 8B AD 10 01 00 00 4C 8B E1 49 8B D5 E8 ? ? ? ? "
    "48 85 C0 0F 84 10 04 00 00";
constexpr char kSpawnIndividual[] =
    "4C 89 44 24 18 48 89 4C 24 08 55 53 56 57 41 54 41 56 "
    "48 8D AC 24 18 FE FF FF 48 81 EC E8 02 00 00";
#endif
// Final GcPlanetData lifetime boundary in the normal per-planet generator.
// RCX is the owning temporary at the call; GcPlanetData begins at RCX+0xE0.
constexpr char kPlanetDataCleanupCallSite[] =
    "48 8D 8D A0 01 00 00 41 C6 86 33 01 00 00 01 0F 94 C0 "
    "41 88 86 31 01 00 00 E8 ? ? ? ? 4C 8D 9C 24 B8 3D 00 00";
// The first current-build per-planet stage commits Biome and BiomeSubType at
// owner+0x32B8/+0x32BC.  The signature includes the surrounding RNG state
// writes and is unique in 179292.  Rejected public requests return to the
// natural cleanup preamble above instead of returning from the generator.
constexpr char kPlanetCategoryStageCallSite[] =
    "41 89 87 ? ? ? ? 4C 8D 8D ? ? ? ? 41 89 97 ? ? ? ? "
    "49 8B CF 44 8B 46 ? 48 8D 95 ? ? ? ? 44 88 6C 24 ? "
    "E8 ? ? ? ? 44 38 6D ? 74";
// The current palette dispatcher writes Grass through this one call site.
// Later planet-generation stages overwrite palette slot zero, so Grass must
// be captured immediately after this writer returns.
constexpr char kGrassPaletteWriterCallSite[] =
    "48 8D 46 50 48 89 44 24 30 45 33 C9 48 89 74 24 28 "
    "C7 44 24 20 05 00 00 00 89 5D 4C 45 8B C4 41 8B D5 "
    "49 8B CF E8 ? ? ? ? 48 8D 8E 50 16 00 00";
constexpr char kGrassAltPaletteWriterCallSite[] =
    "48 8D 8E 50 16 00 00 89 7D 48 48 8D 55 48 89 5D 4C "
    "48 89 54 24 38 48 8D 41 50 48 89 44 24 30 41 B9 33 "
    "00 00 00 48 89 4C 24 28 45 8B C4 49 8B CF C7 44 24 "
    "20 05 00 00 00 41 8B D5 E8 ? ? ? ?";
// PerPlanetFullGeneration calls the native weighted WATERCOLOURS selector here.
// RCX owns the candidate array at +0x530; RDX is the planet-data owner.  The
// selector has four callers in the current executable; this is the only caller
// used by GenerateSolarSystemFromPackedAddress's full-detail path.
constexpr char kWaterSelectionCallSite[] =
    "33 D1 85 C9 0F 94 C0 03 C1 EB ? 41 8B D5 B8 01 00 00 00 "
    "41 89 87 ? ? ? ? 49 8B CF 41 89 97 ? ? ? ? 48 8D 95 ? ? ? ? "
    "E8 ? ? ? ? 48 8D 95 ? ? ? ? 49 8B CF E8 ? ? ? ? 8B 9D";
// RecurseDualSeed and its three full-planet call-site shapes. A second set of
// call-site shapes exists for a different recursive selector, so installation
// also verifies that the resolved call target is this unique entry point.
constexpr char kDescriptorRecursive[] =
    "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 57 41 56 41 57 "
    "48 83 EC 70 48 8B F1";
constexpr char kDescriptorCallSites[][256] = {
    "48 8D 45 ? 48 89 44 24 ? 48 8D 45 ? 48 89 44 24 ? "
    "48 8D 45 ? 48 89 44 24 ? E8 ? ? ? ? 8B 45 ? 85 C0 48 8B 55 ?",
    "48 85 C0 4C 8B CE 48 0F 45 D0 48 8D 44 24 ? 48 89 44 24 ? "
    "48 8B 85 ? ? ? ? 48 89 44 24 ? 48 8B 85 ? ? ? ? "
    "48 89 44 24 ? E8 ? ? ? ? 8B 44 24 ? BF 00 00 00 00",
    "49 8B D7 48 89 45 ? 49 8B 46 10 48 85 C0 48 0F 45 D0 "
    "48 8D 44 24 ? 48 89 44 24 ? 48 8B 85 ? ? ? ? 48 89 44 24 ? "
    "48 8B 85 ? ? ? ? 48 89 44 24 ? E8 ? ? ? ? 8B 44 24 ? "
    "BB 00 00 00 00",
};
#endif
#if STELLARRY_GNAT_NMS_CURRENT
constexpr char kSolarSystemObjectDestructor[] =
    "48 89 5C 24 ? 48 89 74 24 ? 57 48 83 EC 20 48 8B D9 "
    "48 81 C1 A0 36 00 00 E8 ? ? ? ? 48 8D 8B 70 36 00 00 "
    "E8 ? ? ? ? 48 8D 8B 50 10 00 00";
#else
constexpr char kSolarSystemObjectDestructor[] =
    "48 89 5C 24 ? 48 89 74 24 ? 57 48 83 EC 20 48 8B D9 "
    "48 81 C1 B0 2E 00 00 E8 ? ? ? ? 48 8D 8B 80 2E 00 00 "
    "E8 ? ? ? ? 48 8D 8B 40 0B 00 00";
#endif
constexpr std::size_t kSolarSystemObjectSize = STELLARRY_GNAT_NMS_CURRENT ? 0x36C0 : 11992;
constexpr std::size_t kSolarSystemDataPointerOffset = STELLARRY_GNAT_NMS_CURRENT ? 0x1038 : 2856;
constexpr std::size_t kPlanetPositionsOffset = STELLARRY_GNAT_NMS_CURRENT ? 0x20C0 : 0x1DE0;
constexpr std::size_t kPlanetGenerationInputsOffset = STELLARRY_GNAT_NMS_CURRENT ? 0x2180 : 0x1EA0;
constexpr std::size_t kPlanetGenerationInputStride = 0x58;
constexpr std::size_t kPlanetSizeInGenerationInputOffset = 0x40;
constexpr std::size_t kHasRingsInGenerationInputOffset = 0x4D;
constexpr std::size_t kPirateSystemInGenerationInputOffset = 0x51;
constexpr std::size_t kPrimeInGenerationInputOffset = 0x52;
constexpr std::size_t kSolarSystemConflictOffset =
    STELLARRY_GNAT_NMS_CURRENT ? 0x2530 : 0x2250;
constexpr std::size_t kGeneratedPlanetRecordOffset = STELLARRY_GNAT_NMS_CURRENT ? 0x790 : 0x280;
constexpr std::size_t kGeneratedPlanetRecordStride = 0x170;
constexpr std::size_t kGeneratedArray20HeaderOffset = 0x100;
constexpr std::size_t kGeneratedArray10HeaderOffset = 0x110;
constexpr std::size_t kGeneratedArrayHeaderSize = 0x10;
constexpr std::size_t kGeneratedArray20ElementSize = 0x20;
constexpr std::size_t kGeneratedArray10ElementSize = 0x10;
constexpr std::uint32_t kGeneratedArrayMaximumCount = 4096;
constexpr std::size_t kPlanetCountOffset = STELLARRY_GNAT_NMS_CURRENT ? 0x760 : 0x260;
constexpr std::size_t kPrimePlanetCountOffset = STELLARRY_GNAT_NMS_CURRENT ? 0x764 : 0x264;
constexpr std::size_t kPlanetPositionCapacity = 8;
constexpr std::size_t kPlanetDataSnapshotSize = 0x39F2;
constexpr std::size_t kSolarSystemDataSnapshotSize =
    kSolarSystemConflictOffset + sizeof(std::int32_t);
constexpr std::uintptr_t kPlayerStateOffset = 0xAAD0;
// 6.45 SaveToData directly confirms these runtime fields.
constexpr std::uintptr_t kLocationOffset = 0x460;
constexpr std::uintptr_t kPreviousLocationOffset = 0x478;
// 170671 NMS.py maps cGcGameState::mSavedSpawnState here.
constexpr std::uintptr_t kSavedSpawnStateOffset = 0xCEAD0;
// DoGameSwitcher writes these before the confirmation callback.
// Verified current/6.45 convention: 0=automatic save, 1=restore point
// (GAME_SAVE_02 / UI_RELOAD_MANUAL).  The pending field immediately precedes it.
#if STELLARRY_GNAT_NMS700 || STELLARRY_GNAT_NMS701 || STELLARRY_GNAT_NMS_CURRENT
// Modern layouts are resolved from the live executable in
// resolve_manual_restore_ui_action; zero means not yet calibrated.
std::uintptr_t kReloadSaveKindOffset = 0;
std::uintptr_t kReloadPendingOffset = 0;
#else
constexpr std::uintptr_t kReloadSaveKindOffset = 0x2FEB94;
constexpr std::uintptr_t kReloadPendingOffset = 0x2FEB90;
#endif
constexpr std::size_t kBigPosMat34Size = 0x50;
constexpr std::int64_t kRespawnPortal = 0xB;
constexpr std::uintptr_t kMaxRel32Distance = 0x7FFFFFFF;
constexpr std::intptr_t kMinRel32 = static_cast<std::intptr_t>(-2147483648LL);
constexpr std::intptr_t kMaxRel32 = static_cast<std::intptr_t>(2147483647LL);

using RespawnReasonFunction = std::int64_t(__fastcall*)(void*);
using ApplicationUpdateFunction = std::int64_t(__fastcall*)(void*);
using GameStateUpdateFunction = void(__fastcall*)(void*, float);
using StateChangeFunction = void(__fastcall*)(void*, std::uintptr_t, std::uintptr_t, bool);
using PlayerStateLoadFunction = void(__fastcall*)(
    void*, void*, std::uintptr_t, bool, bool, std::uint32_t);
using SpawnStateConsumerFunction = std::int64_t(__fastcall*)(
    void*, std::int32_t, std::uintptr_t, std::uintptr_t, std::uintptr_t, void*);
using SpawnStateBuilderFunction = void(__fastcall*)(void*, void*, bool);
using ManualRestoreUiActionFunction = std::int64_t(__fastcall*)();
using SolarSystemObjectConstructor = void*(__fastcall*)(void*);
using GenerateSolarSystemFromAddress = std::int64_t(__fastcall*)(void*, std::uint64_t, int);
using GenerateSolarSystemFromAddressObserved =
    std::int64_t(__fastcall*)(void*, std::uint64_t, int, std::uint8_t);
using SolarSystemObjectDestructor = std::int64_t(__fastcall*)(void*);
using SystemSunCountFunction = std::int64_t(__fastcall*)(void*);
using SystemNameGeneratorFunction = std::int64_t(__fastcall*)(
    void*, std::uint64_t, char*, void*);
using GalaxyNameGeneratorFunction = char*(__fastcall*)(
    std::int32_t, bool, char*, char*);
using PlanetDataCleanupFunction = std::int64_t(__fastcall*)(void*);
using PlanetCategoryStageFunction = std::int64_t(__fastcall*)(
    void*, void*, std::uint32_t, void*);
using PaletteWriterFunction = std::int64_t(__fastcall*)(
    std::int64_t, std::int32_t, std::int32_t, std::int32_t, std::int32_t,
    const float (*)[4], std::int64_t, const std::uint32_t*);
using WaterSelectionFunction = void(__fastcall*)(void*, void*);
using DescriptorRecursiveFunction = char(__fastcall*)(
    void*, void*, const void*, const void*, const void*, const void*, std::uintptr_t);
using LoadModelFunction = std::int64_t(__fastcall*)(
    void*, const void*, char, char, std::uint8_t, std::uint8_t, int, int,
    const void*, void*, const void*, char, const void*, const void*);
using DescriptorContextHostFunction = std::int64_t(__fastcall*)(
    void*, void*, int, int, void*, void*);
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
using DescriptorBatchFunction = void(__fastcall*)(void*, void*, void*);
using DescriptorRequestUpdateFunction = void(__fastcall*)(void*, float, void*);
using DescriptorSelectorWrapperFunction = std::int64_t(__fastcall*)(
    void*, char*, void*, char*, char*, char);
using RoleToSpawnDataFunction = std::int64_t(__fastcall*)(
    std::uint8_t*, std::uint8_t*, std::uint8_t*, std::uint8_t*);
using CreatureFilenameLookupFunction = void*(__fastcall*)(
    std::uint8_t*, const std::uint64_t*);
using SpawnIndividualFunction = std::uint32_t*(__fastcall*)(
    std::uint8_t*, std::uint32_t*, std::uint64_t*, std::int32_t,
    std::uint32_t, std::uint32_t, std::uint8_t, const std::uint64_t*, void*,
    std::int32_t, void*, std::uint32_t, std::uint32_t, float, std::int32_t,
    std::uint8_t, float, float, std::uint8_t, std::uint8_t,
    std::int32_t, std::uint8_t, void*);
#endif
using PlayerPositioningRaycastFunction = std::uintptr_t(__fastcall*)(void*, void*, bool);
#if STELLARRY_GNAT_NMS_CURRENT
using DiscoveryRequestInitialiseFunction = std::int64_t(__fastcall*)(
    std::uint64_t, void*);

struct DiscoveryExactRequest {
    std::uint64_t packed_address = 0;
    std::uint64_t address_hashes[5] = {};
    std::uint32_t address_hash_count = 0;
    std::uint32_t reserved_34 = 0;
    std::uint32_t discovery_type = 0;
    std::uint32_t reserved_3c = 0;
};

struct PendingDiscoveryQuery {
    std::string portal;
    std::int32_t galaxy = 0;
    ULONGLONG requested_tick = 0;
    std::string request_id;
    std::uint64_t planet_seed = 0;
    std::int32_t planet_variant = -1;
    std::int32_t planet_class = -1;
};
struct CompletedDiscoveryQuery {
    PendingDiscoveryQuery query;
    std::string status;
    std::string query_state;
};
#endif

struct Destination {
    std::int32_t planet = 0;
    std::int32_t system = 0;
    std::int32_t voxel_x = 0;
    std::int32_t voxel_y = 0;
    std::int32_t voxel_z = 0;
    std::int32_t reality = -1;
    float player_position[4] = {};
    bool has_player_position = false;
};

HMODULE g_bridge_module = nullptr;
RespawnReasonFunction g_respawn_original = nullptr;
ApplicationUpdateFunction g_application_original = nullptr;
GameStateUpdateFunction g_game_state_original = nullptr;
std::uint8_t* g_game_state_target = nullptr;
std::uint8_t g_game_state_saved_bytes[kGameStateCopiedBytes] = {};
StateChangeFunction g_state_change_original = nullptr;
PlayerStateLoadFunction g_player_state_load_original = nullptr;
SpawnStateConsumerFunction g_spawn_state_consumer_original = nullptr;
SpawnStateBuilderFunction g_spawn_state_builder_original = nullptr;
volatile std::uintptr_t g_game_state = 0;
volatile LONG g_respawn_install_state = 0;
volatile LONG g_respawn_call_logged = 0;
volatile LONG g_application_install_state = 0;
volatile LONG g_game_state_install_state = 0;
volatile LONG g_state_change_install_state = 0;
volatile LONG g_player_state_load_install_state = 0;
volatile LONG g_spawn_state_consumer_install_state = 0;
volatile LONG g_spawn_state_consumer_call_count = 0;
volatile LONG g_spawn_state_builder_install_state = 0;
volatile LONG g_spawn_state_builder_call_count = 0;
volatile LONG g_application_callback_logged = 0;
volatile LONG g_game_state_callback_logged = 0;
volatile LONG g_saved_spawn_probe_frames = 0;
volatile LONG g_teleport_request_state = 0;
volatile LONG g_warp_pending = 0;
volatile LONG g_restore_reload_request_state = 0;
volatile LONG g_restore_load_confirmation_pending = 0;
volatile LONG g_player_state_destination_applied = 0;
volatile LONG g_spawn_position_applied = 0;
alignas(8) volatile LONG64 g_restore_confirmation_not_before_tick = 0;
volatile LONG g_planet_positions_request_state = 0;
volatile LONG g_surface_resolve_request_state = 0;
volatile std::uintptr_t g_application = 0;
volatile std::uintptr_t g_application_global_slot = 0;
Destination g_pending_destination = {};
volatile LONG g_pending_destination_valid = 0;
ManualRestoreUiActionFunction g_manual_restore_ui_action = nullptr;
volatile std::uintptr_t g_root_global_slot = 0;
SolarSystemObjectConstructor g_solar_system_constructor = nullptr;
GenerateSolarSystemFromAddress g_generate_solar_system = nullptr;
GenerateSolarSystemFromAddressObserved g_generate_solar_system_observed_original = nullptr;
std::uint8_t* g_generate_solar_system_target = nullptr;
std::uint8_t* g_generate_solar_system_trampoline = nullptr;
SolarSystemObjectDestructor g_solar_system_destructor = nullptr;
SystemSunCountFunction g_system_sun_count = nullptr;
SystemNameGeneratorFunction g_system_name_generator = nullptr;
GalaxyNameGeneratorFunction g_galaxy_name_generator = nullptr;
volatile std::uintptr_t g_name_generator_root_slot = 0;
std::uint32_t g_name_context_offset = 0;
const float* g_system_sun_threshold_a = nullptr;
const float* g_system_sun_threshold_b = nullptr;
PlanetDataCleanupFunction g_planet_data_cleanup_original = nullptr;
std::uint8_t* g_planet_data_cleanup_stub = nullptr;
std::uint8_t* g_planet_data_cleanup_call = nullptr;
PlanetCategoryStageFunction g_planet_category_stage_original = nullptr;
std::uint8_t* g_planet_category_stage_stub = nullptr;
std::uint8_t* g_planet_category_stage_call = nullptr;
std::uint8_t* g_planet_category_cleanup_thunk = nullptr;
PaletteWriterFunction g_grass_palette_writer_original = nullptr;
std::uint8_t* g_grass_palette_writer_stub = nullptr;
std::uint8_t* g_grass_palette_writer_call = nullptr;
PaletteWriterFunction g_grass_alt_palette_writer_original = nullptr;
std::uint8_t* g_grass_alt_palette_writer_stub = nullptr;
std::uint8_t* g_grass_alt_palette_writer_call = nullptr;
WaterSelectionFunction g_water_selection_original = nullptr;
std::uint8_t* g_water_selection_stub = nullptr;
std::uint8_t* g_water_selection_call = nullptr;
DescriptorRecursiveFunction g_descriptor_recursive_original = nullptr;
std::uint8_t* g_descriptor_recursive_stubs[3] = {};
std::uint8_t* g_descriptor_recursive_calls[3] = {};
std::uint8_t* g_descriptor_recursive_target = nullptr;
std::uint8_t* g_descriptor_recursive_trampoline = nullptr;
LoadModelFunction g_load_model_original = nullptr;
std::uint8_t* g_load_model_target = nullptr;
std::uint8_t* g_load_model_trampoline = nullptr;
DescriptorContextHostFunction g_descriptor_context_host_original = nullptr;
std::uint8_t* g_descriptor_context_host_target = nullptr;
std::uint8_t* g_descriptor_context_host_trampoline = nullptr;
thread_local const void* g_descriptor_planet_context = nullptr;
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
DescriptorBatchFunction g_descriptor_batch_original = nullptr;
std::uint8_t* g_descriptor_batch_target = nullptr;
std::uint8_t* g_descriptor_batch_trampoline = nullptr;
volatile LONG g_descriptor_batch_capture_count = 0;
volatile LONG g_load_model_diagnostic_count = 0;
volatile LONG g_descriptor_context_diagnostic_count = 0;
DescriptorRequestUpdateFunction g_descriptor_request_update_original = nullptr;
std::uint8_t* g_descriptor_request_update_target = nullptr;
std::uint8_t* g_descriptor_request_update_trampoline = nullptr;
volatile LONG g_descriptor_request_diagnostic_count = 0;
DescriptorSelectorWrapperFunction g_descriptor_selector_wrapper_original = nullptr;
std::uint8_t* g_descriptor_selector_wrapper_target = nullptr;
std::uint8_t* g_descriptor_selector_wrapper_trampoline = nullptr;
volatile LONG g_descriptor_selector_diagnostic_count = 0;
thread_local const void* g_descriptor_selector_context = nullptr;
thread_local std::uintptr_t g_descriptor_selector_caller_rva = 0;
RoleToSpawnDataFunction g_role_to_spawn_data_original = nullptr;
CreatureFilenameLookupFunction g_creature_filename_lookup_original = nullptr;
SpawnIndividualFunction g_spawn_individual_original = nullptr;
std::uint8_t* g_role_to_spawn_data_target = nullptr;
std::uint8_t* g_role_to_spawn_data_trampoline = nullptr;
std::uint8_t* g_creature_filename_lookup_target = nullptr;
std::uint8_t* g_creature_filename_lookup_trampoline = nullptr;
std::uint8_t* g_spawn_individual_target = nullptr;
std::uint8_t* g_spawn_individual_trampoline = nullptr;
volatile LONG g_role_to_spawn_diagnostic_count = 0;
volatile LONG g_filename_lookup_diagnostic_count = 0;
volatile LONG g_spawn_individual_diagnostic_count = 0;
std::uintptr_t g_spawn_async_lookup_call_return_rva = 0;
#endif
PlayerPositioningRaycastFunction g_player_positioning_raycast = nullptr;
PlayerPositioningRaycastFunction g_player_positioning_raycast_original = nullptr;
volatile std::uintptr_t g_captured_player_respawn = 0;
alignas(16) float g_captured_player_matrix[kBigPosMat34Size / sizeof(float)] = {};
volatile LONG g_captured_player_matrix_sequence = 0;
thread_local bool g_internal_surface_raycast = false;
#if STELLARRY_GNAT_NMS_CURRENT
DiscoveryRequestInitialiseFunction g_discovery_request_initialise = nullptr;
using DiscoveryPlanetKeyFunction = std::int64_t(__fastcall*)(
    std::uint64_t, std::uint64_t, std::int32_t, std::int32_t, void*);
using DiscoveryRecordLookupFunction = int(__fastcall*)(void*, const void*, void**);
using DiscoveryUiStatusFunction = int(__fastcall*)(const void*);
DiscoveryPlanetKeyFunction g_discovery_planet_key = nullptr;
DiscoveryRecordLookupFunction g_discovery_record_lookup = nullptr;
DiscoveryUiStatusFunction g_discovery_ui_status = nullptr;
std::uintptr_t g_discovery_ui_manager_slot = 0;
std::uint32_t g_discovery_record_offset = 0;
#endif

bool uninstall_game_state_probe(HMODULE bridge_module);
bool rearm_game_state_probe(HMODULE bridge_module);
extern "C" void __fastcall game_state_update_detour(void* self, float time_step);
std::uint8_t* allocate_near(std::uintptr_t target, std::size_t size);
void write_absolute_jump(std::uint8_t* destination, std::uintptr_t target);
void write_absolute_indirect_jump(std::uint8_t* destination, std::uintptr_t target);
bool suspend_other_threads_for_patch(
    const std::vector<std::pair<std::uintptr_t, std::size_t>>& ranges,
    std::vector<HANDLE>& handles);
void resume_suspended_threads(std::vector<HANDLE>& handles);
bool install_planet_data_capture(HMODULE bridge_module, HMODULE executable);
bool install_planet_category_gate(HMODULE bridge_module, HMODULE executable);
bool install_grass_palette_capture(HMODULE bridge_module, HMODULE executable);
bool install_grass_alt_palette_capture(HMODULE bridge_module, HMODULE executable);
bool install_natural_generation_capture(HMODULE bridge_module, HMODULE executable);
bool install_discovery_query(HMODULE bridge_module, HMODULE executable);
bool consume_discovery_request(HMODULE bridge_module);
void expire_discovery_requests(HMODULE bridge_module);
bool install_water_selection_capture(HMODULE bridge_module, HMODULE executable);
bool install_descriptor_capture(HMODULE bridge_module, HMODULE executable);
bool install_load_model_capture(HMODULE bridge_module, HMODULE executable);
bool install_descriptor_context_capture(HMODULE bridge_module, HMODULE executable);
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
bool install_descriptor_batch_capture(HMODULE bridge_module, HMODULE executable);
bool install_descriptor_request_capture(HMODULE bridge_module, HMODULE executable);
bool install_descriptor_selector_capture(HMODULE bridge_module, HMODULE executable);
bool install_creature_runtime_capture(HMODULE bridge_module, HMODULE executable);
void append_natural_seed_matches(
    std::ostringstream& line, const char* label, const void* memory,
    std::size_t size);
#endif

struct Target {
    const char* name;
    const char* signature;
};

constexpr Target kTargets[] = {
    {"cGcGameState::Update", kGameStateUpdate},
    {"cGcApplication::Update", kApplicationUpdate},
    {"cGcApplicationLocalLoadState::GetRespawnReason", kRespawnReason},
    {"cTkFSM::StateChange", kStateChange},
    {"cGcPlayerState::LoadFromData", kPlayerStateLoadFromData},
    {"SpawnState restore consumer", kSpawnStateConsumer},
    {"GcPlayerSpawnStateData native builder", kSpawnStateBuilder},
};

std::wstring log_path(HMODULE bridge_module) {
    wchar_t buffer[32768] = {};
    const DWORD length = GetModuleFileNameW(bridge_module, buffer, static_cast<DWORD>(std::size(buffer)));
    if (length == 0 || length >= std::size(buffer)) {
        return L"nms170268_bridge.log";
    }

    std::wstring path(buffer, length);
    const std::size_t separator = path.find_last_of(L"\\/");
    if (separator == std::wstring::npos) {
        return L"nms170268_bridge.log";
    }
    return path.substr(0, separator + 1) + L"nms170268_bridge.log";
}

void append_log(HMODULE bridge_module, const std::string& line) {
    static SRWLOCK log_lock = SRWLOCK_INIT;
    AcquireSRWLockExclusive(&log_lock);
    std::ofstream output(log_path(bridge_module), std::ios::app);
    if (output) {
        SYSTEMTIME now = {};
        GetLocalTime(&now);
        output << std::setfill('0') << std::setw(4) << now.wYear << '-'
               << std::setw(2) << now.wMonth << '-' << std::setw(2) << now.wDay << ' '
               << std::setw(2) << now.wHour << ':' << std::setw(2) << now.wMinute << ':'
               << std::setw(2) << now.wSecond << '.' << std::setw(3) << now.wMilliseconds << ' '
               << line << '\n';
    }
    ReleaseSRWLockExclusive(&log_lock);
}

std::string format_address(std::uintptr_t address) {
    std::ostringstream stream;
    stream << "0x" << std::hex << std::uppercase << address;
    return stream.str();
}

double monotonic_milliseconds() {
    LARGE_INTEGER counter = {};
    LARGE_INTEGER frequency = {};
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&counter);
    return frequency.QuadPart == 0
        ? 0.0
        : 1000.0 * static_cast<double>(counter.QuadPart) /
              static_cast<double>(frequency.QuadPart);
}

std::string dump_bytes(std::uintptr_t address, std::size_t count) {
    MEMORY_BASIC_INFORMATION info = {};
    if (VirtualQuery(reinterpret_cast<const void*>(address), &info, sizeof(info)) == 0 ||
        info.State != MEM_COMMIT ||
        (info.Protect & (PAGE_NOACCESS | PAGE_GUARD)) != 0) {
        return "unreadable";
    }

    const auto region_end = reinterpret_cast<std::uintptr_t>(info.BaseAddress) + info.RegionSize;
    if (address > region_end || count > region_end - address) {
        return "unreadable";
    }

    const auto* bytes = reinterpret_cast<const unsigned char*>(address);
    std::ostringstream stream;
    stream << std::hex << std::uppercase << std::setfill('0');
    for (std::size_t i = 0; i < count; ++i) {
        if (i != 0) {
            stream << ' ';
        }
        stream << std::setw(2) << static_cast<unsigned int>(bytes[i]);
    }
    return stream.str();
}

std::wstring sibling_path(const std::wstring& path, const wchar_t* filename) {
    const std::size_t separator = path.find_last_of(L"\\/");
    if (separator == std::wstring::npos) {
        return filename;
    }
    return path.substr(0, separator + 1) + filename;
}

bool respawn_probe_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kRespawnProbeMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool teleport_probe_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kTeleportMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool saved_spawn_probe_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kSavedSpawnProbeMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool player_state_load_probe_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kPlayerStateLoadProbeMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool spawn_state_consumer_probe_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kSpawnStateConsumerProbeMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool spawn_state_builder_probe_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kSpawnStateBuilderProbeMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool restore_reload_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kRestoreReloadMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool planet_positions_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kPlanetPositionsMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool surface_resolve_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kSurfaceResolveMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool discovery_requested(HMODULE bridge_module) {
    const DWORD attributes = GetFileAttributesW(
        sibling_path(log_path(bridge_module), kDiscoveryMarker).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

std::wstring runtime_directory(HMODULE bridge_module) {
    const std::wstring path = log_path(bridge_module);
    const std::size_t separator = path.find_last_of(L"\\/");
    return separator == std::wstring::npos ? L"." : path.substr(0, separator);
}

std::wstring discovery_directory(HMODULE bridge_module, const wchar_t* name) {
    return runtime_directory(bridge_module) + L"\\" + name;
}

bool expected_executable_file(HMODULE executable, HMODULE bridge_module) {
    wchar_t path[32768] = {};
    const DWORD length = GetModuleFileNameW(executable, path, static_cast<DWORD>(std::size(path)));
    if (length == 0 || length >= std::size(path)) {
        append_log(bridge_module, "runtime mutation disabled: could not resolve NMS.exe path");
        return false;
    }
    const wchar_t* filename = std::wcsrchr(path, L'\\');
    filename = filename == nullptr ? path : filename + 1;
    if (_wcsicmp(filename, L"NMS.exe") != 0) {
        append_log(bridge_module, "runtime mutation disabled: current image is not NMS.exe");
        return false;
    }

    const HANDLE file = CreateFileW(
        path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        append_log(bridge_module, "runtime mutation disabled: could not open NMS.exe");
        return false;
    }

    LARGE_INTEGER size = {};
    const bool read_size = GetFileSizeEx(file, &size) != FALSE;
    CloseHandle(file);
    std::ostringstream line;
    line << "NMS.exe accepted for live signature and ABI validation; size="
         << (read_size ? std::to_string(size.QuadPart) : "unreadable");
    append_log(bridge_module, line.str());
    return true;
}

bool read_small_file(const std::wstring& path, std::string& contents) {
    const HANDLE file = CreateFileW(
        path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        return false;
    }

    const DWORD size = GetFileSize(file, nullptr);
    if (size == INVALID_FILE_SIZE || size > 4096) {
        CloseHandle(file);
        return false;
    }

    contents.assign(size, '\0');
    DWORD read = 0;
    const bool ok = ReadFile(file, contents.data(), size, &read, nullptr) != FALSE && read == size;
    CloseHandle(file);
    if (!ok) {
        contents.clear();
    }
    return ok;
}

bool parse_json_string(const std::string& json, const char* key, std::string& value) {
    const std::string needle = std::string("\"") + key + "\"";
    const std::size_t key_pos = json.find(needle);
    if (key_pos == std::string::npos) {
        return false;
    }
    const std::size_t colon = json.find(':', key_pos + needle.size());
    const std::size_t start_quote = colon == std::string::npos ? std::string::npos : json.find('"', colon + 1);
    if (start_quote == std::string::npos) {
        return false;
    }
    const std::size_t end_quote = json.find('"', start_quote + 1);
    if (end_quote == std::string::npos) {
        return false;
    }
    value = json.substr(start_quote + 1, end_quote - start_quote - 1);
    return true;
}

bool parse_json_string_array(
    const std::string& json, const char* key, std::vector<std::string>& values) {
    const std::string needle = std::string("\"") + key + "\"";
    const std::size_t key_pos = json.find(needle);
    const std::size_t colon = key_pos == std::string::npos
        ? std::string::npos : json.find(':', key_pos + needle.size());
    const std::size_t open = colon == std::string::npos
        ? std::string::npos : json.find('[', colon + 1);
    const std::size_t close = open == std::string::npos
        ? std::string::npos : json.find(']', open + 1);
    if (open == std::string::npos || close == std::string::npos) {
        return false;
    }
    values.clear();
    std::size_t cursor = open + 1;
    while (cursor < close) {
        while (cursor < close && (json[cursor] == ' ' || json[cursor] == '\t' ||
               json[cursor] == '\r' || json[cursor] == '\n' || json[cursor] == ',')) {
            ++cursor;
        }
        if (cursor >= close) break;
        if (json[cursor] != '"') {
            values.clear();
            return false;
        }
        const std::size_t start = ++cursor;
        while (cursor < close && json[cursor] != '"') {
            if (json[cursor] == '\\') {
                values.clear();
                return false;
            }
            ++cursor;
        }
        if (cursor >= close) {
            values.clear();
            return false;
        }
        values.push_back(json.substr(start, cursor - start));
        ++cursor;
    }
    return !values.empty();
}

bool parse_json_integer(const std::string& json, const char* key, std::int32_t& value) {
    const std::string needle = std::string("\"") + key + "\"";
    const std::size_t key_pos = json.find(needle);
    if (key_pos == std::string::npos) {
        return false;
    }
    const std::size_t colon = json.find(':', key_pos + needle.size());
    if (colon == std::string::npos) {
        return false;
    }

    std::size_t cursor = colon + 1;
    while (cursor < json.size() && (json[cursor] == ' ' || json[cursor] == '\t')) {
        ++cursor;
    }
    bool negative = false;
    if (cursor < json.size() && json[cursor] == '-') {
        negative = true;
        ++cursor;
    }
    if (cursor == json.size() || json[cursor] < '0' || json[cursor] > '9') {
        return false;
    }

    std::int64_t parsed = 0;
    while (cursor < json.size() && json[cursor] >= '0' && json[cursor] <= '9') {
        parsed = parsed * 10 + (json[cursor] - '0');
        if (parsed > 255) {
            return false;
        }
        ++cursor;
    }
    value = static_cast<std::int32_t>(negative ? -parsed : parsed);
    return true;
}

bool parse_json_boolean(const std::string& json, const char* key, bool& value) {
    const std::string needle = std::string("\"") + key + "\"";
    const std::size_t key_pos = json.find(needle);
    if (key_pos == std::string::npos) {
        return false;
    }
    const std::size_t colon = json.find(':', key_pos + needle.size());
    if (colon == std::string::npos) {
        return false;
    }
    std::size_t cursor = colon + 1;
    while (cursor < json.size() && (json[cursor] == ' ' || json[cursor] == '\t')) {
        ++cursor;
    }
    if (json.compare(cursor, 4, "true") == 0) {
        value = true;
        return true;
    }
    if (json.compare(cursor, 5, "false") == 0) {
        value = false;
        return true;
    }
    return false;
}

bool parse_json_double(const std::string& json, const char* key, double& value) {
    const std::string needle = std::string("\"") + key + "\"";
    const std::size_t key_pos = json.find(needle);
    const std::size_t colon = key_pos == std::string::npos
        ? std::string::npos : json.find(':', key_pos + needle.size());
    if (colon == std::string::npos) {
        return false;
    }
    const char* begin = json.c_str() + colon + 1;
    char* end = nullptr;
    value = std::strtod(begin, &end);
    return end != begin && std::isfinite(value) && std::fabs(value) <= 1000000000.0;
}

bool parse_json_integer_array(
    const std::string& json, const char* key, std::vector<std::int32_t>& values) {
    const std::string needle = std::string("\"") + key + "\"";
    const std::size_t key_pos = json.find(needle);
    const std::size_t colon = key_pos == std::string::npos
        ? std::string::npos : json.find(':', key_pos + needle.size());
    const std::size_t open = colon == std::string::npos
        ? std::string::npos : json.find('[', colon + 1);
    const std::size_t close = open == std::string::npos
        ? std::string::npos : json.find(']', open + 1);
    if (open == std::string::npos || close == std::string::npos) {
        return false;
    }
    values.clear();
    std::size_t cursor = open + 1;
    while (cursor < close) {
        while (cursor < close && (json[cursor] == ' ' || json[cursor] == '\t' ||
               json[cursor] == '\r' || json[cursor] == '\n' || json[cursor] == ',')) {
            ++cursor;
        }
        if (cursor == close) break;
        bool negative = false;
        if (json[cursor] == '-') {
            negative = true;
            ++cursor;
        }
        if (cursor == close || json[cursor] < '0' || json[cursor] > '9') {
            values.clear();
            return false;
        }
        std::int64_t parsed = 0;
        while (cursor < close && json[cursor] >= '0' && json[cursor] <= '9') {
            parsed = parsed * 10 + (json[cursor++] - '0');
            if (parsed > INT32_MAX) {
                values.clear();
                return false;
            }
        }
        values.push_back(static_cast<std::int32_t>(negative ? -parsed : parsed));
        while (cursor < close && (json[cursor] == ' ' || json[cursor] == '\t' ||
               json[cursor] == '\r' || json[cursor] == '\n')) {
            ++cursor;
        }
        if (cursor < close && json[cursor] != ',') {
            values.clear();
            return false;
        }
    }
    return true;
}

bool parse_json_float_array(
    const std::string& json, const char* key, float* values, std::size_t count) {
    const std::string needle = std::string("\"") + key + "\"";
    const std::size_t key_pos = json.find(needle);
    const std::size_t colon = key_pos == std::string::npos
        ? std::string::npos : json.find(':', key_pos + needle.size());
    const std::size_t open = colon == std::string::npos
        ? std::string::npos : json.find('[', colon + 1);
    const std::size_t close = open == std::string::npos
        ? std::string::npos : json.find(']', open + 1);
    if (open == std::string::npos || close == std::string::npos) return false;
    const char* cursor = json.c_str() + open + 1;
    const char* end = json.c_str() + close;
    for (std::size_t index = 0; index < count; ++index) {
        while (cursor < end && (*cursor == ' ' || *cursor == '\t' ||
               *cursor == '\r' || *cursor == '\n' || *cursor == ',')) ++cursor;
        if (cursor >= end) return false;
        char* parsed_end = nullptr;
        const double parsed = std::strtod(cursor, &parsed_end);
        if (parsed_end == cursor || parsed_end > end || !std::isfinite(parsed) ||
            std::fabs(parsed) > 1000000000.0) return false;
        values[index] = static_cast<float>(parsed);
        cursor = parsed_end;
    }
    while (cursor < end && (*cursor == ' ' || *cursor == '\t' ||
           *cursor == '\r' || *cursor == '\n' || *cursor == ',')) ++cursor;
    return cursor == end;
}

int hex_digit(char value) {
    if (value >= '0' && value <= '9') {
        return value - '0';
    }
    if (value >= 'A' && value <= 'F') {
        return value - 'A' + 10;
    }
    if (value >= 'a' && value <= 'f') {
        return value - 'a' + 10;
    }
    return -1;
}

std::int32_t signed_bits(unsigned value, unsigned bits) {
    const unsigned sign = 1U << (bits - 1);
    return static_cast<std::int32_t>(value & sign ? value - (1U << bits) : value);
}

bool parse_teleport_request(const std::string& json, Destination& destination) {
    std::string address;
    if (!parse_json_string(json, "address", address) || address.size() != 12) {
        return false;
    }

    int digits[12] = {};
    for (std::size_t index = 0; index < address.size(); ++index) {
        digits[index] = hex_digit(address[index]);
        if (digits[index] < 0) {
            return false;
        }
    }

    int planet = digits[0];
    int system = (digits[1] << 8) | (digits[2] << 4) | digits[3];
    unsigned voxel_y = static_cast<unsigned>((digits[4] << 4) | digits[5]);
    unsigned voxel_z = static_cast<unsigned>((digits[6] << 8) | (digits[7] << 4) | digits[8]);
    unsigned voxel_x = static_cast<unsigned>((digits[9] << 8) | (digits[10] << 4) | digits[11]);

    if (planet == 0 || planet > 6) {
        planet = 1;
    }
    if (system == 0 || system == 0xFFF) {
        system = 1;
    }
    if (voxel_y == 0x80) {
        voxel_y = 0x81;
    }
    if (voxel_z == 0x800) {
        voxel_z = 0x801;
    }
    if (voxel_x == 0x800) {
        voxel_x = 0x801;
    }

    // Portal glyphs are one-based; GcGalacticAddressData::PlanetIndex is zero-based.
    destination.planet = planet - 1;
    destination.system = system;
    destination.voxel_y = signed_bits(voxel_y, 8);
    destination.voxel_z = signed_bits(voxel_z, 12);
    destination.voxel_x = signed_bits(voxel_x, 12);
    destination.reality = -1;
    std::int32_t reality = 0;
    if (parse_json_integer(json, "reality", reality)) {
        if (reality < 0 || reality > 254) {
            return false;
        }
        destination.reality = reality;
    }
    float position[3] = {};
    if (parse_json_float_array(json, "player_position", position, 3)) {
        destination.player_position[0] = position[0];
        destination.player_position[1] = position[1];
        destination.player_position[2] = position[2];
        destination.player_position[3] = 1.0f;
        destination.has_player_position = true;
    }
    return true;
}

bool readable_range(std::uintptr_t address, std::size_t size) {
    MEMORY_BASIC_INFORMATION info = {};
    if (VirtualQuery(reinterpret_cast<const void*>(address), &info, sizeof(info)) == 0 ||
        info.State != MEM_COMMIT || (info.Protect & (PAGE_NOACCESS | PAGE_GUARD)) != 0) {
        return false;
    }
    const auto region_end = reinterpret_cast<std::uintptr_t>(info.BaseAddress) + info.RegionSize;
    return address <= region_end && size <= region_end - address;
}

bool write_location_slot(std::uintptr_t location, const std::int32_t* values) {
    if (!readable_range(location, sizeof(std::int32_t) * 6)) {
        return false;
    }
    std::memcpy(reinterpret_cast<void*>(location), values, sizeof(std::int32_t) * 6);
    return true;
}

bool player_state_data_matches_destination(
    std::uintptr_t player_state_data, const Destination& destination) {
    if (player_state_data == 0 ||
        !readable_range(player_state_data, sizeof(std::int32_t) * 6)) {
        return false;
    }
    const std::int32_t expected[6] = {
        destination.planet, destination.system, destination.voxel_x,
        destination.voxel_y, destination.voxel_z, destination.reality,
    };
    return std::memcmp(reinterpret_cast<const void*>(player_state_data), expected,
        sizeof(expected)) == 0;
}

bool spawn_position_matches_destination(
    std::uintptr_t spawn_state, const Destination& destination) {
    if (spawn_state == 0 || !destination.has_player_position) return false;
    const auto position = spawn_state + 0x80;
    if (!readable_range(position, sizeof(destination.player_position))) return false;
    const auto* actual = reinterpret_cast<const float*>(position);
    for (std::size_t index = 0; index < 3; ++index) {
        if (std::fabs(actual[index] - destination.player_position[index]) > 0.25f) {
            return false;
        }
    }
    return true;
}

bool log_location_slot(const char* prefix, std::uintptr_t location, HMODULE bridge_module) {
    if (!readable_range(location, sizeof(std::int32_t) * 6)) {
        append_log(bridge_module, std::string(prefix) + "; location unreadable");
        return false;
    }

    std::int32_t values[6] = {};
    std::memcpy(values, reinterpret_cast<const void*>(location), sizeof(values));
    std::ostringstream line;
    line << prefix << "; planet=" << values[0] << " system=" << values[1]
         << " voxel=(" << values[2] << ',' << values[3] << ',' << values[4]
         << ") reality=" << values[5];
    append_log(bridge_module, line.str());
    return true;
}

bool log_saved_spawn_state(const char* prefix, HMODULE bridge_module) {
    const auto game_state = g_game_state;
    if (game_state == 0) {
        append_log(bridge_module, std::string(prefix) + "; game state unavailable");
        return false;
    }

    const auto saved_spawn = game_state + kSavedSpawnStateOffset;
    if (!readable_range(saved_spawn, 0xD8)) {
        append_log(bridge_module, std::string(prefix) + "; saved spawn state unreadable");
        return false;
    }

    float death_position[4] = {};
    float player_position[4] = {};
    float player_transform_at[4] = {};
    float ship_position[4] = {};
    std::uint32_t last_known_state = 0;
    std::uint8_t ship_hovering = 0;
    std::memcpy(death_position, reinterpret_cast<const void*>(saved_spawn + 0x60), sizeof(death_position));
    std::memcpy(player_position, reinterpret_cast<const void*>(saved_spawn + 0x80), sizeof(player_position));
    std::memcpy(player_transform_at, reinterpret_cast<const void*>(saved_spawn + 0x90), sizeof(player_transform_at));
    std::memcpy(ship_position, reinterpret_cast<const void*>(saved_spawn + 0xA0), sizeof(ship_position));
    std::memcpy(&last_known_state, reinterpret_cast<const void*>(saved_spawn + 0xD0), sizeof(last_known_state));
    std::memcpy(&ship_hovering, reinterpret_cast<const void*>(saved_spawn + 0xD4), sizeof(ship_hovering));

    std::ostringstream line;
    line << std::fixed << std::setprecision(3) << prefix
         << "; saved_spawn=" << format_address(saved_spawn)
         << " death_pos=(" << death_position[0] << ',' << death_position[1] << ','
         << death_position[2] << ',' << death_position[3] << ')'
         << " player_pos=(" << player_position[0] << ',' << player_position[1] << ','
         << player_position[2] << ',' << player_position[3] << ')'
         << " player_at=(" << player_transform_at[0] << ',' << player_transform_at[1] << ','
         << player_transform_at[2] << ',' << player_transform_at[3] << ')'
         << " ship_pos=(" << ship_position[0] << ',' << ship_position[1] << ','
         << ship_position[2] << ',' << ship_position[3] << ')'
         << " last_known=" << last_known_state
         << " hovering=" << static_cast<unsigned int>(ship_hovering);
    append_log(bridge_module, line.str());
    return true;
}

bool log_spawn_state_at(
    const char* prefix, std::uintptr_t spawn_state, HMODULE bridge_module) {
    if (!readable_range(spawn_state, 0xD8)) {
        append_log(bridge_module, std::string(prefix) + "; spawn state unreadable");
        return false;
    }

    float death_position[4] = {};
    float player_position[4] = {};
    float player_transform_at[4] = {};
    float ship_position[4] = {};
    std::uint32_t last_known_state = 0;
    std::uint8_t ship_hovering = 0;
    std::memcpy(death_position, reinterpret_cast<const void*>(spawn_state + 0x60), sizeof(death_position));
    std::memcpy(player_position, reinterpret_cast<const void*>(spawn_state + 0x80), sizeof(player_position));
    std::memcpy(player_transform_at, reinterpret_cast<const void*>(spawn_state + 0x90), sizeof(player_transform_at));
    std::memcpy(ship_position, reinterpret_cast<const void*>(spawn_state + 0xA0), sizeof(ship_position));
    std::memcpy(&last_known_state, reinterpret_cast<const void*>(spawn_state + 0xD0), sizeof(last_known_state));
    std::memcpy(&ship_hovering, reinterpret_cast<const void*>(spawn_state + 0xD4), sizeof(ship_hovering));

    std::ostringstream line;
    line << std::fixed << std::setprecision(6) << prefix
         << "; spawn_state=" << format_address(spawn_state)
         << " death_pos=(" << death_position[0] << ',' << death_position[1] << ','
         << death_position[2] << ',' << death_position[3] << ')'
         << " player_pos=(" << player_position[0] << ',' << player_position[1] << ','
         << player_position[2] << ',' << player_position[3] << ')'
         << " player_at=(" << player_transform_at[0] << ',' << player_transform_at[1] << ','
         << player_transform_at[2] << ',' << player_transform_at[3] << ')'
         << " ship_pos=(" << ship_position[0] << ',' << ship_position[1] << ','
         << ship_position[2] << ',' << ship_position[3] << ')'
         << " last_known=" << last_known_state
         << " hovering=" << static_cast<unsigned int>(ship_hovering);
    append_log(bridge_module, line.str());
    return true;
}

bool write_player_location(const Destination& destination, HMODULE bridge_module) {
    const auto game_state = g_game_state;
    const auto location = game_state + kPlayerStateOffset + kLocationOffset;
    const auto previous_location = game_state + kPlayerStateOffset + kPreviousLocationOffset;
    if (game_state == 0) {
        append_log(bridge_module, "teleport request failed: player location unreadable");
        return false;
    }

    std::int32_t values[6] = {
        destination.planet,
        destination.system,
        destination.voxel_x,
        destination.voxel_y,
        destination.voxel_z,
        destination.reality,
    };
    if (values[5] < 0) {
        std::memcpy(&values[5], reinterpret_cast<const void*>(location + 20), sizeof(values[5]));
    }
    if (!write_location_slot(location, values)) {
        append_log(bridge_module, "teleport request failed: player location unreadable");
        return false;
    }
    if (!write_location_slot(previous_location, values)) {
        append_log(bridge_module, "previous player location unavailable; primary location written");
    }
    std::ostringstream line;
    line << "teleport location written; game_state=" << format_address(game_state)
         << " location=" << format_address(location)
         << " planet=" << values[0] << " system=" << values[1]
         << " voxel=(" << values[2] << ',' << values[3] << ',' << values[4]
         << ") reality=" << values[5];
    append_log(bridge_module, line.str());
    return true;
}

bool log_player_location(const char* prefix, HMODULE bridge_module) {
    const auto game_state = g_game_state;
    const auto location = game_state + kPlayerStateOffset + kLocationOffset;
    if (game_state == 0) {
        append_log(bridge_module, std::string(prefix) + "; player location unreadable");
        return false;
    }
    return log_location_slot(prefix, location, bridge_module);
}

bool state_name_is(std::uintptr_t state, const char* expected) {
    if (state == 0 || !readable_range(state, 16)) {
        return false;
    }

    char value[17] = {};
    std::memcpy(value, reinterpret_cast<const void*>(state), 16);
    return std::strncmp(value, expected, 16) == 0;
}

bool reapply_pending_destination(const char* prefix, HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_pending_destination_valid, 1, 1) != 1) {
        return false;
    }

    const Destination destination = g_pending_destination;
    if (!write_player_location(destination, bridge_module)) {
        return false;
    }

    log_player_location(prefix, bridge_module);
    const auto previous_location = g_game_state + kPlayerStateOffset + kPreviousLocationOffset;
    const std::string previous_prefix = std::string("previous ") + prefix;
    log_location_slot(previous_prefix.c_str(), previous_location, bridge_module);
    return true;
}

constexpr std::size_t kCapturedExternalMaximumCount = 64;
constexpr std::size_t kCapturedExternalOptionMaximumCount = 256;
constexpr std::size_t kCapturedExternalOptionMaximumLength = 4096;
constexpr std::size_t kPlanetPaletteCount = 64;

struct CapturedExternalGroup {
    std::string name;
    std::vector<std::string> options;
};

struct CapturedCreatureRole {
    char temperament[24] = {};
    char require_tag[17] = {};
    char creature_id[17] = {};
    std::uint64_t appearance_seed = 0;
    bool appearance_seed_valid = false;
    std::int32_t terrain_tile_type = 0;
    std::int32_t creature_type = 0;
};

#include "survey_bounds.hpp"
#include "survey_dispatch.hpp"

struct CapturedPlanetSemantic {
    bool score_rejected = false;
    bool available = false;
    std::int32_t biome = 0;
    std::int32_t biome_subtype = 0;
    std::int32_t terrain_setting_index = 0;
    std::int32_t day_colour_index = 0;
    std::int32_t rainbow_type = 0;
    std::int32_t screen_filter_index = 0;
    std::int32_t storm_frequency = 0;
    std::int32_t weather_intensity = 0;
    std::int32_t weather_type = 0;
    std::int32_t atmosphere_type = 0;
    std::int32_t dusk_colour_index = 0;
    std::int32_t night_colour_index = 0;
    std::int32_t storm_screen_filter_index = 0;
    float sea_level = 0.0f;
    float high_water_active_frequency = 0.0f;
    float water_active_frequency = 0.0f;
    bool force_continental_noise = false;
    bool water_selection_available = false;
    std::uint32_t water_candidate_count = 0;
    std::int32_t water_selected_index = -1;
    float water_selection_weight = 0.0f;
    std::uint8_t water_selected_record[0x80] = {};
    std::int32_t sentinel_levels[4] = {};
    std::int32_t water_colour_index = 0;
    std::int32_t foam_emission = 0;
    float water_murkiness = 0.0f;
    std::int32_t water_emission = 0;
    bool has_sandworms = false;
    std::uint64_t planet_seed = 0;
    bool planet_seed_enabled = false;
    std::int32_t planet_class = 0;
    std::int32_t star_type = 0;
    std::int32_t planet_index = 0;
    std::int32_t resource_level = 0;
    std::int32_t building_level = 0;
    std::int32_t creature_life = 0;
    std::int32_t inhabiting_race = 0;
    std::int32_t life = 0;
    bool prime = false;
    bool has_scrap = false;
    bool in_abandoned_system = false;
    bool in_empty_system = false;
    bool in_gas_giant_system = false;
    bool weather_extreme = false;
    bool special_fauna = false;
    float hazard_life_support_drain[6] = {};
    float hazard_radiation[6] = {};
    float hazard_spook_level[6] = {};
    float hazard_temperature[6] = {};
    float hazard_toxicity[6] = {};
    std::string creature_air_file;
    std::string creature_cave_file;
    std::string creature_extra_water_file;
    std::string creature_land_file;
    std::string creature_robot_file;
    std::string creature_water_file;
    std::string generation_terrain_file;
    std::string terrain_file;
    char name[129] = {};
    char common_substance[17] = {};
    char uncommon_substance[17] = {};
    char rare_substance[17] = {};
    char sentinel_descriptions[4][129] = {};
    char fauna_description[129] = {};
    char flora_description[129] = {};
    char planet_description[129] = {};
    char planet_type_description[129] = {};
    char resources_description[129] = {};
    char weather_description[129] = {};
    float palette_colours[kPlanetPaletteCount][5][4] = {};
    std::int32_t palette_colour_indices[kPlanetPaletteCount][5] = {};
    bool grass_palette_available = false;
    float grass_colours[5][4] = {};
    std::int32_t grass_colour_indices[5] = {};
    bool grass_alt_palette_available = false;
    float grass_alt_colours[5][4] = {};
    std::int32_t grass_alt_colour_indices[5] = {};
    float leaf_colours[5][4] = {};
    std::int32_t leaf_colour_indices[5] = {};
    float sand_colours[5][4] = {};
    std::int32_t sand_colour_indices[5] = {};
    std::uint8_t external_header[0x30] = {};
    std::uint32_t external_name_count = 0;
    char external_names[kCapturedExternalMaximumCount][17] = {};
    std::vector<std::string> external_options;
    std::vector<CapturedExternalGroup> external_groups;
    bool creature_roles_available = false;
    std::vector<CapturedCreatureRole> creature_roles;
    std::vector<std::uint8_t> diagnostic_planet_data;
    std::vector<std::uint8_t> diagnostic_owner_header;
    std::vector<std::uint8_t> diagnostic_creature_roles;
};

struct CapturedWaterSelection {
    bool available = false;
    std::uint32_t candidate_count = 0;
    std::int32_t selected_index = -1;
    float selection_weight = 0.0f;
    std::uint8_t record[0x80] = {};
};

struct CapturedDescriptorCall {
    std::uint32_t callsite_kind = 0;
    std::string resource_path;
    std::string filter_a;
    std::string filter_b;
    std::uint8_t primary_seed[0x10] = {};
    std::uint8_t secondary_seed[0x10] = {};
    std::vector<std::uint8_t> resource_snapshot;
    std::uint32_t token_count = 0;
    std::vector<std::uint8_t> tokens;
};

struct CachedPlanetDescriptors {
    std::uint64_t planet_seed = 0;
    std::vector<CapturedDescriptorCall> calls;
};

struct SurveyPlanOptions {
    bool diagnostic_capture = false;
    bool appearance_preview_diagnostic = false;
    bool object_preview_diagnostic = false;
    bool category_gate_enabled = false;
    bool category_subtypes[32] = {};
    std::string execution_plan_sha256;
    SurveyBounds survey_bounds;
};

struct GeneratedPlanetPositions {
    std::string portal;
    std::int32_t galaxy = 0;
    std::uint64_t packed_address = 0;
    std::uint32_t planet_count = 0;
    std::uint32_t prime_planet_count = 0;
    std::int32_t conflict_level = 0;
    std::int32_t system_sun_count = 0;
    std::int32_t system_sun_count_runtime_final = 0;
    bool system_sun_count_context_override = false;
    std::uint64_t system_seed = 0;
    bool system_seed_enabled = false;
    std::int32_t system_class = 0;
    std::int32_t system_race = 0;
    std::int32_t system_star_type = 0;
    std::int32_t system_screen_filter = 0;
    std::int32_t trading_class = 0;
    std::int32_t wealth_class = 0;
    std::int32_t space_sky_colour_index = -1;
    std::int32_t space_sky_colour_set = -1;
    bool system_visual_detail_available = false;
    char system_name[129] = {};
    char galaxy_name[129] = {};
    float system_palette_colours[kPlanetPaletteCount][5][4] = {};
    std::int32_t system_palette_colour_indices[kPlanetPaletteCount][5] = {};
    float positions[kPlanetPositionCapacity][4] = {};
    std::uint32_t planet_sizes[kPlanetPositionCapacity] = {};
    bool planet_has_rings[kPlanetPositionCapacity] = {};
    bool planet_in_pirate_system[kPlanetPositionCapacity] = {};
    bool planet_is_prime[kPlanetPositionCapacity] = {};
    bool planet_force_continents[kPlanetPositionCapacity] = {};
    std::uint64_t planet_input_seeds[kPlanetPositionCapacity] = {};
    std::uint32_t planet_input_classes[kPlanetPositionCapacity] = {};
    std::uint32_t planet_input_discovery_variants[kPlanetPositionCapacity] = {};
    std::uint32_t planet_input_star_types[kPlanetPositionCapacity] = {};
    std::uint8_t planet_records[kPlanetPositionCapacity][kGeneratedPlanetRecordStride] = {};
    std::vector<std::uint8_t> planet_arrays_20[kPlanetPositionCapacity];
    std::vector<std::uint8_t> planet_arrays_10[kPlanetPositionCapacity];
    CapturedPlanetSemantic semantics[kPlanetPositionCapacity] = {};
    CapturedWaterSelection water_selections[kPlanetPositionCapacity] = {};
    std::vector<CapturedDescriptorCall> descriptor_calls[kPlanetPositionCapacity];
    bool diagnostic_capture = false;
    bool appearance_preview_diagnostic = false;
    bool object_preview_diagnostic = false;
    bool category_gate_enabled = false;
    bool category_subtypes[32] = {};
    std::string execution_plan_sha256;
    SurveyBounds survey_bounds;
    bool category_rejected[kPlanetPositionCapacity] = {};
    std::int32_t category_stage_biomes[kPlanetPositionCapacity] = {};
    std::int32_t category_stage_subtypes[kPlanetPositionCapacity] = {};
    std::uint32_t category_stage_count = 0;
    std::uint32_t full_detail_count = 0;
    std::uint64_t game_call_ms = 0;
    std::uint64_t post_game_ms = 0;
    std::vector<std::uint8_t> diagnostic_solar_system_data;
};

struct PlanetBatchState {
    bool active = false;
    std::string batch_id;
    std::int32_t galaxy = 0;
    std::vector<std::string> portals;
    std::size_t next = 0;
    std::vector<std::string> responses;
    SurveyPlanOptions plan;
};

PlanetBatchState g_planet_batch;

// This request-local sink suppresses world/model loading only for the owned
// object-group diagnostic invocation. Natural game calls retain their route.
thread_local GeneratedPlanetPositions* g_remote_object_output = nullptr;
thread_local void* g_remote_object_generator = nullptr;
thread_local const void* g_remote_object_owner = nullptr;
thread_local LONG g_remote_object_slot = -1;

const float* resolve_rip_float(
    std::uintptr_t instruction, std::size_t displacement_offset,
    std::size_t instruction_length) {
    if (!readable_range(instruction + displacement_offset, sizeof(std::int32_t))) {
        return nullptr;
    }
    std::int32_t displacement = 0;
    std::memcpy(
        &displacement,
        reinterpret_cast<const void*>(instruction + displacement_offset),
        sizeof(displacement));
    const auto target = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(instruction + instruction_length) + displacement);
    if (!readable_range(target, sizeof(float))) {
        return nullptr;
    }
    return reinterpret_cast<const float*>(target);
}

std::int32_t generated_system_sun_count(const void* solar_system_data) {
    if (solar_system_data == nullptr || g_system_sun_threshold_a == nullptr ||
        g_system_sun_threshold_b == nullptr) {
        return 0;
    }
    constexpr std::size_t kSunSelectionValueOffset = 0x2080;
    const auto base = reinterpret_cast<std::uintptr_t>(solar_system_data);
    if (!readable_range(base + kSunSelectionValueOffset, sizeof(float)) ||
        !readable_range(reinterpret_cast<std::uintptr_t>(g_system_sun_threshold_a), sizeof(float)) ||
        !readable_range(reinterpret_cast<std::uintptr_t>(g_system_sun_threshold_b), sizeof(float))) {
        return 0;
    }
    float selection = 0.0f;
    float threshold_a = 0.0f;
    float threshold_b = 0.0f;
    std::memcpy(&selection, reinterpret_cast<const void*>(base + kSunSelectionValueOffset), sizeof(float));
    std::memcpy(&threshold_a, g_system_sun_threshold_a, sizeof(float));
    std::memcpy(&threshold_b, g_system_sun_threshold_b, sizeof(float));
    const std::int32_t count = 1 +
        (selection > 1.0f - threshold_a ? 1 : 0) +
        (selection > 1.0f - threshold_b ? 1 : 0);
    return count >= 1 && count <= 3 ? count : 0;
}

thread_local GeneratedPlanetPositions* g_active_generation_output = nullptr;
thread_local bool g_public_generation_call = false;
// Reloading belongs exclusively to the game. Attached probes remain pass-through
// until its native world-view state returns; no resource inspection during load.
volatile LONG g_restore_capture_suspended = 0;
thread_local LONG g_current_category_slot = -1;
thread_local bool g_current_category_rejected = false;
volatile LONG g_active_generation_semantic_count = 0;
volatile LONG g_active_generation_water_count = 0;
volatile LONG g_active_generation_grass_count = 0;
volatile LONG g_active_generation_grass_alt_count = 0;

struct NaturalPlanetObservation {
    std::uintptr_t owner = 0;
    std::uint64_t seed = 0;
    std::int32_t planet_index = -1;
    std::int32_t biome = -1;
    std::int32_t biome_subtype = -1;
};

struct NaturalGenerationObservation {
    bool active = false;
    std::uint64_t packed_address = 0;
    int mode = 0;
    NaturalPlanetObservation planets[kPlanetPositionCapacity] = {};
    std::size_t planet_count = 0;
};

thread_local NaturalGenerationObservation g_natural_generation_observation;
volatile LONG g_natural_generation_log_count = 0;

#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
struct RecentNaturalSeed {
    std::uint64_t packed_address = 0;
    std::uint32_t planet_slot = 0;
};

constexpr std::size_t kRecentNaturalSeedLimit = 1024;
std::mutex g_recent_natural_seed_mutex;
std::unordered_map<std::uint64_t, RecentNaturalSeed> g_recent_natural_seeds;
#endif

constexpr std::size_t kDescriptorResourceSnapshotSize = 0x100;
constexpr std::uint32_t kDescriptorMaximumCallsPerPlanet = 64;
constexpr std::uint32_t kDescriptorMaximumTokensPerCall = 4096;
constexpr std::size_t kDescriptorMaximumStringLength = 1024;
constexpr std::size_t kDescriptorCachedPlanetLimit = 32;
std::mutex g_descriptor_cache_mutex;
std::vector<CachedPlanetDescriptors> g_descriptor_cache;

template <typename Value>
bool copy_semantic_value(const std::uint8_t* base, std::size_t offset, Value& output) {
    const auto address = reinterpret_cast<std::uintptr_t>(base + offset);
    if (!readable_range(address, sizeof(Value))) {
        return false;
    }
    std::memcpy(&output, base + offset, sizeof(Value));
    return true;
}

// Use only when the caller has already validated the complete fixed-size
// planet-data record. Avoid repeating VirtualQuery for every scalar copied
// from that same contiguous block.
template <typename Value>
void copy_validated_semantic_value(
    const std::uint8_t* base, std::size_t offset, Value& output) {
    std::memcpy(&output, base + offset, sizeof(Value));
}

// Use only inside an already validated contiguous record. Indirect strings
// still require their own range check.
template <std::size_t Size>
void copy_record_text(const std::uint8_t* source, char (&output)[Size]) {
    std::memcpy(output, source, Size - 1);
    output[Size - 1] = '\0';
}

template <std::size_t Size>
void copy_fixed_runtime_string(
    const std::uint8_t* source, char (&output)[Size]) {
    static_assert(Size > 1, "fixed string buffer must include a terminator");
    std::memset(output, 0, sizeof(output));
    if (!readable_range(reinterpret_cast<std::uintptr_t>(source), Size - 1)) {
        return;
    }
    std::memcpy(output, source, Size - 1);
    output[Size - 1] = '\0';
}

bool copy_runtime_filename_payload(
    std::uintptr_t data_pointer, std::size_t length, std::string& output) {
    if (length == 0 || length > kCapturedExternalOptionMaximumLength ||
        data_pointer == 0 || !readable_range(data_pointer, length)) {
        return false;
    }
    const auto* bytes = reinterpret_cast<const char*>(data_pointer);
    // GcFilename stores the allocated byte count, including its trailing NUL.
    // Normalize it to the textual length before validating the payload.
    if (length > 0 && bytes[length - 1] == '\0') {
        --length;
    }
    if (length == 0) {
        return false;
    }
    for (std::size_t index = 0; index < length; ++index) {
        const unsigned char value = static_cast<unsigned char>(bytes[index]);
        if (value < 0x20 || value > 0x7E) {
            return false;
        }
    }
    output.assign(bytes, length);
    return true;
}

bool copy_runtime_ascii_c_string(
    const void* value, std::size_t maximum_length, std::string& output) {
    output.clear();
    if (value == nullptr || maximum_length == 0) {
        return false;
    }
    const auto address = reinterpret_cast<std::uintptr_t>(value);
    std::uintptr_t checked_region_end = address;
    for (std::size_t index = 0; index < maximum_length; ++index) {
        if (index > UINTPTR_MAX - address) {
            output.clear();
            return false;
        }
        const auto current = address + index;
        if (current >= checked_region_end) {
            MEMORY_BASIC_INFORMATION info = {};
            if (VirtualQuery(reinterpret_cast<const void*>(current), &info, sizeof(info)) == 0 ||
                info.State != MEM_COMMIT || (info.Protect & (PAGE_NOACCESS | PAGE_GUARD)) != 0) {
                output.clear();
                return false;
            }
            const auto start = reinterpret_cast<std::uintptr_t>(info.BaseAddress);
            if (info.RegionSize > UINTPTR_MAX - start || current < start) {
                output.clear();
                return false;
            }
            checked_region_end = start + info.RegionSize;
            if (current >= checked_region_end) {
                output.clear();
                return false;
            }
        }
        const unsigned char character =
            *reinterpret_cast<const unsigned char*>(address + index);
        if (character == 0) {
            return !output.empty();
        }
        if (character < 0x20 || character > 0x7E) {
            output.clear();
            return false;
        }
        output.push_back(static_cast<char>(character));
    }
    output.clear();
    return false;
}

bool copy_runtime_filename(const std::uint8_t* element, std::string& output,
                           bool checked_record = false) {
    // Current GcFilename entries are pointer/length records.  Some call paths
    // add one owner-pointer level, so accept both layouts while retaining only
    // a bounded copy of the filename and never exposing a game pointer.
    std::uintptr_t candidate = 0;
    std::uint32_t length = 0;
    if (checked_record) {
        std::memcpy(&candidate, element, sizeof(candidate));
        std::memcpy(&length, element + 8, sizeof(length));
    } else if (!copy_semantic_value(element, 0, candidate) ||
               !copy_semantic_value(element, 8, length)) {
        return false;
    }
    if (copy_runtime_filename_payload(candidate, length, output)) {
        return true;
    }
    if (candidate == 0 || !readable_range(candidate, 12)) {
        return false;
    }
    std::uintptr_t nested_data = 0;
    std::uint32_t nested_length = 0;
    const auto* nested = reinterpret_cast<const std::uint8_t*>(candidate);
    std::memcpy(&nested_data, nested, sizeof(nested_data));
    std::memcpy(&nested_length, nested + 8, sizeof(nested_length));
    return copy_runtime_filename_payload(nested_data, nested_length, output);
}

void capture_external_object_names(
    const std::uint8_t* planet_data, CapturedPlanetSemantic& semantic) {
    // GcPlanetGenerationIntermediateData is at +0x30A0.  Its selected
    // GcExternalObjectListOptions vector is at +0x90.  Only bounded textual
    // identifiers are retained; runtime pointers never leave the game.
    const auto* header = planet_data + 0x3130;
    // capture_planet_semantic has already validated the complete contiguous
    // planet-data record containing this header. Do not re-walk the same
    // VirtualQuery regions once for the snapshot and again for each member.
    std::memcpy(semantic.external_header, header,
                sizeof(semantic.external_header));
    std::uint32_t count = 0;
    std::uint32_t capacity = 0;
    std::uintptr_t pointer = 0;
    // Current game containers store pointer/count/capacity.  This differs
    // from the compact generated-record arrays, which use
    // capacity/count/pointer.
    copy_validated_semantic_value(header, 0, pointer);
    copy_validated_semantic_value(header, 8, count);
    copy_validated_semantic_value(header, 12, capacity);
    if (count > capacity || pointer == 0) {
        return;
    }
    constexpr std::size_t kExternalStride = 0x58;
    const std::uint32_t bounded_count = static_cast<std::uint32_t>(
        (std::min)(static_cast<std::size_t>(count), kCapturedExternalMaximumCount));
    if (!readable_range(pointer, static_cast<std::size_t>(bounded_count) * kExternalStride)) {
        return;
    }
    for (std::uint32_t index = 0; index < bounded_count; ++index) {
        const auto* item = reinterpret_cast<const std::uint8_t*>(pointer) +
            static_cast<std::size_t>(index) * kExternalStride;
        copy_record_text(
            item, semantic.external_names[semantic.external_name_count++]);
        CapturedExternalGroup group;
        group.name = semantic.external_names[semantic.external_name_count - 1];

        std::uint32_t option_count = 0;
        std::uint32_t option_capacity = 0;
        std::uintptr_t option_pointer = 0;
        std::memcpy(&option_pointer, item + 0x10, sizeof(option_pointer));
        std::memcpy(&option_count, item + 0x18, sizeof(option_count));
        std::memcpy(&option_capacity, item + 0x1C, sizeof(option_capacity));
        if (option_count > option_capacity || option_pointer == 0) {
            semantic.external_groups.push_back(std::move(group));
            continue;
        }
        const std::size_t remaining = kCapturedExternalOptionMaximumCount -
            semantic.external_options.size();
        const std::uint32_t bounded_options = static_cast<std::uint32_t>(
            (std::min)(static_cast<std::size_t>(option_count), remaining));
        if (!readable_range(option_pointer, static_cast<std::size_t>(bounded_options) * 0x10)) {
            semantic.external_groups.push_back(std::move(group));
            continue;
        }
        for (std::uint32_t option = 0; option < bounded_options; ++option) {
            std::string filename;
            const auto* element = reinterpret_cast<const std::uint8_t*>(option_pointer) +
                option * 0x10;
            if (copy_runtime_filename(element, filename, true)) {
                group.options.push_back(filename);
                semantic.external_options.push_back(std::move(filename));
            }
        }
        semantic.external_groups.push_back(std::move(group));
    }
}

void capture_creature_roles(
    const std::uint8_t* planet_data, CapturedPlanetSemantic& semantic) {
    // GcCreatureRoleDataTable begins at GcPlanetGenerationIntermediateData.
    constexpr std::size_t kRoleTableOffset = 0x30A0;
    constexpr std::size_t kRoleStride = 0x5D8;
    constexpr std::uint32_t kMaximumRoleCount = 256;
    std::uintptr_t roles = 0;
    std::uint32_t count = 0;
    std::memcpy(&roles, planet_data + kRoleTableOffset, sizeof(roles));
    std::memcpy(&count, planet_data + kRoleTableOffset + 0x08, sizeof(count));
    semantic.creature_roles.clear();
    semantic.creature_roles_available = false;
    if (count > kMaximumRoleCount || (count != 0 && roles == 0) ||
        (count != 0 && !readable_range(roles, count * kRoleStride))) {
        return;
    }
    semantic.creature_roles.reserve(count);
    for (std::uint32_t index = 0; index < count; ++index) {
        const auto* role = reinterpret_cast<const std::uint8_t*>(
            roles + index * kRoleStride);
        CapturedCreatureRole captured;
        copy_record_text(role + 0x60, captured.temperament);
        copy_record_text(role + 0x548, captured.require_tag);
        copy_record_text(role + 0x5A0, captured.creature_id);
        // Preserve the target request's native species seed, not a live
        // instance or a seed from the planet on which the player is standing.
        std::memcpy(&captured.appearance_seed, role + 0x5B0,
                    sizeof(captured.appearance_seed));
        captured.appearance_seed_valid = role[0x5B8] != 0;
        std::memcpy(&captured.terrain_tile_type, role + 0x5CC,
                    sizeof(captured.terrain_tile_type));
        std::memcpy(&captured.creature_type, role + 0x5D0,
                    sizeof(captured.creature_type));
        semantic.creature_roles.push_back(captured);
    }
    semantic.creature_roles_available = true;
}

void capture_remote_creature_appearances(
    const std::uint8_t* data, GeneratedPlanetPositions& output, LONG slot);
void capture_remote_object_appearances(
    void* owner, GeneratedPlanetPositions& output, LONG slot);

void capture_planet_semantic(void* owner) {
    auto* output = const_cast<GeneratedPlanetPositions*>(g_active_generation_output);
    if (output == nullptr || owner == nullptr) {
        return;
    }
    const LONG index = InterlockedIncrement(&g_active_generation_semantic_count) - 1;
    if (index < 0 || index >= static_cast<LONG>(kPlanetPositionCapacity)) {
        return;
    }
    const auto* data = static_cast<const std::uint8_t*>(owner) + 0xE0;
    if (!readable_range(reinterpret_cast<std::uintptr_t>(data), 0x39F2)) {
        return;
    }
    auto& value = output->semantics[index];
    if (output->diagnostic_capture) {
        value.diagnostic_planet_data.assign(data, data + kPlanetDataSnapshotSize);
        // Preserve the request-owned inputs before native cleanup. Never use
        // pointer values from a completed request to read freed game objects.
        const auto* owner_bytes = static_cast<const std::uint8_t*>(owner);
        if (readable_range(reinterpret_cast<std::uintptr_t>(owner_bytes), 0xE0)) {
            value.diagnostic_owner_header.assign(owner_bytes, owner_bytes + 0xE0);
        }
        std::uintptr_t roles = 0;
        std::uint32_t role_count = 0;
        if (copy_semantic_value(data, 0x30A0, roles) &&
            copy_semantic_value(data, 0x30A8, role_count) &&
            role_count > 0 && role_count <= 256 && roles != 0 &&
            readable_range(roles, static_cast<std::size_t>(role_count) * 0x5D8)) {
            const auto* role_bytes = reinterpret_cast<const std::uint8_t*>(roles);
            value.diagnostic_creature_roles.assign(
                role_bytes, role_bytes + static_cast<std::size_t>(role_count) * 0x5D8);
        }
    }
    const auto& water = output->water_selections[index];
    value.water_selection_available = water.available;
    value.water_candidate_count = water.candidate_count;
    value.water_selected_index = water.selected_index;
    value.water_selection_weight = water.selection_weight;
    std::memcpy(value.water_selected_record, water.record,
                sizeof(value.water_selected_record));
    value.available = true;
    copy_validated_semantic_value(data, 0x31D8, value.biome);
    copy_validated_semantic_value(data, 0x31DC, value.biome_subtype);
    copy_validated_semantic_value(data, 0x31EC, value.terrain_setting_index);
    copy_validated_semantic_value(data, 0x31E0, value.planet_class);
    copy_validated_semantic_value(data, 0x31E8, value.star_type);
    copy_validated_semantic_value(data, 0x31F0, value.prime);
    copy_validated_semantic_value(data, 0x1D54, value.day_colour_index);
    copy_validated_semantic_value(data, 0x1D50, value.atmosphere_type);
    copy_validated_semantic_value(data, 0x1D58, value.dusk_colour_index);
    copy_validated_semantic_value(data, 0x1D5C, value.night_colour_index);
    copy_validated_semantic_value(data, 0x1D60, value.rainbow_type);
    copy_validated_semantic_value(data, 0x1D64, value.screen_filter_index);
    copy_validated_semantic_value(data, 0x1D68, value.storm_frequency);
    copy_validated_semantic_value(data, 0x1D6C, value.storm_screen_filter_index);
    copy_validated_semantic_value(data, 0x1D70, value.weather_intensity);
    copy_validated_semantic_value(data, 0x1D74, value.weather_type);
    copy_validated_semantic_value(data, 0x3098, value.sea_level);
    copy_validated_semantic_value(data, 0x31C4, value.high_water_active_frequency);
    copy_validated_semantic_value(data, 0x31D0, value.water_active_frequency);
    copy_validated_semantic_value(data, 0x31D4, value.force_continental_noise);
    copy_validated_semantic_value(data, 0x3438, value.water_colour_index);
    copy_validated_semantic_value(data, 0x343C, value.foam_emission);
    copy_validated_semantic_value(data, 0x3440, value.water_murkiness);
    copy_validated_semantic_value(data, 0x3444, value.water_emission);
    copy_validated_semantic_value(data, 0x30B8, value.has_sandworms);
    copy_validated_semantic_value(data, 0x3140, value.planet_seed);
    copy_validated_semantic_value(data, 0x3148, value.planet_seed_enabled);
    copy_validated_semantic_value(data, 0x3448, value.building_level);
    copy_validated_semantic_value(data, 0x344C, value.creature_life);
    copy_validated_semantic_value(data, 0x3454, value.inhabiting_race);
    copy_validated_semantic_value(data, 0x3458, value.life);
    copy_validated_semantic_value(data, 0x345C, value.planet_index);
    copy_validated_semantic_value(data, 0x3460, value.resource_level);
    copy_validated_semantic_value(data, 0x396C, value.weather_extreme);
    copy_validated_semantic_value(data, 0x396D, value.special_fauna);
    copy_validated_semantic_value(data, 0x39EE, value.has_scrap);
    copy_validated_semantic_value(data, 0x39EF, value.in_abandoned_system);
    copy_validated_semantic_value(data, 0x39F0, value.in_empty_system);
    copy_validated_semantic_value(data, 0x39F1, value.in_gas_giant_system);
    for (std::size_t difficulty = 0; difficulty < 4; ++difficulty) {
        copy_validated_semantic_value(
            data, 0x33D8 + difficulty * 0x18 + 0x14,
            value.sentinel_levels[difficulty]);
    }
    if (!output->diagnostic_capture && !output->appearance_preview_diagnostic &&
        !output->object_preview_diagnostic && output->survey_bounds.rejects(value)) {
        value.score_rejected = true;
        return;
    }
    std::memcpy(value.hazard_life_support_drain, data + 0x3360,
                sizeof(value.hazard_life_support_drain));
    std::memcpy(value.hazard_radiation, data + 0x3378,
                sizeof(value.hazard_radiation));
    std::memcpy(value.hazard_spook_level, data + 0x3390,
                sizeof(value.hazard_spook_level));
    std::memcpy(value.hazard_temperature, data + 0x33A8,
                sizeof(value.hazard_temperature));
    std::memcpy(value.hazard_toxicity, data + 0x33C0,
                sizeof(value.hazard_toxicity));
    copy_runtime_filename(data + 0x30C0, value.creature_air_file);
    copy_runtime_filename(data + 0x30D0, value.creature_cave_file);
    copy_runtime_filename(data + 0x30E0, value.creature_extra_water_file);
    copy_runtime_filename(data + 0x30F0, value.creature_land_file);
    copy_runtime_filename(data + 0x3100, value.creature_robot_file);
    copy_runtime_filename(data + 0x3110, value.creature_water_file);
    copy_runtime_filename(data + 0x3150, value.generation_terrain_file);
    copy_runtime_filename(data + 0x3330, value.terrain_file);
    for (std::size_t palette = 0; palette < kPlanetPaletteCount; ++palette) {
        std::memcpy(
            value.palette_colours[palette], data + palette * 0x70,
            sizeof(value.palette_colours[palette]));
        std::memcpy(
            value.palette_colour_indices[palette], data + palette * 0x70 + 0x50,
            sizeof(value.palette_colour_indices[palette]));
    }
    // Grass is captured at its writer call site because later generation
    // stages overwrite final palette slot zero. Final slot zero is Leaf and
    // final slot five is Sand in the current runtime layout.
    std::memcpy(value.leaf_colours, value.palette_colours[0], sizeof(value.leaf_colours));
    std::memcpy(
        value.leaf_colour_indices, value.palette_colour_indices[0],
        sizeof(value.leaf_colour_indices));
    std::memcpy(value.sand_colours, value.palette_colours[5], sizeof(value.sand_colours));
    std::memcpy(
        value.sand_colour_indices, value.palette_colour_indices[5],
        sizeof(value.sand_colour_indices));
    copy_fixed_runtime_string(data + 0x396E, value.name);
    copy_fixed_runtime_string(data + 0x32F0, value.common_substance);
    copy_fixed_runtime_string(data + 0x3350, value.uncommon_substance);
    copy_fixed_runtime_string(data + 0x3320, value.rare_substance);
    for (std::size_t difficulty = 0; difficulty < 4; ++difficulty) {
        copy_fixed_runtime_string(
            data + 0x3468 + difficulty * 0x80,
            value.sentinel_descriptions[difficulty]);
    }
    copy_fixed_runtime_string(data + 0x3668, value.fauna_description);
    copy_fixed_runtime_string(data + 0x36E8, value.flora_description);
    copy_fixed_runtime_string(data + 0x3768, value.planet_description);
    copy_fixed_runtime_string(data + 0x37E8, value.planet_type_description);
    copy_fixed_runtime_string(data + 0x3868, value.resources_description);
    copy_fixed_runtime_string(data + 0x38E8, value.weather_description);
    capture_external_object_names(data, value);
    capture_creature_roles(data, value);
    if (output->appearance_preview_diagnostic) {
        capture_remote_creature_appearances(data, *output, index);
    }
    if (output->object_preview_diagnostic) {
        capture_remote_object_appearances(owner, *output, index);
    }
}

extern "C" std::int64_t __fastcall grass_palette_writer_detour(
    std::int64_t palette_context, std::int32_t biome,
    std::int32_t biome_subtype, std::int32_t palette_index,
    std::int32_t colour_count, const float (*colours)[4],
    std::int64_t colour_indices, const std::uint32_t* rng_state) {
    const PaletteWriterFunction original = g_grass_palette_writer_original;
    const std::int64_t result = original == nullptr ? 0 : original(
        palette_context, biome, biome_subtype, palette_index, colour_count,
        colours, colour_indices, rng_state);
    auto* output = const_cast<GeneratedPlanetPositions*>(g_active_generation_output);
    if (output == nullptr || colours == nullptr || colour_indices == 0 ||
        !readable_range(reinterpret_cast<std::uintptr_t>(colours),
                        sizeof(output->semantics[0].grass_colours)) ||
        !readable_range(static_cast<std::uintptr_t>(colour_indices),
                        sizeof(output->semantics[0].grass_colour_indices))) {
        return result;
    }
    const LONG slot = g_current_category_slot;
    if (slot < 0 || slot >= static_cast<LONG>(kPlanetPositionCapacity)) {
        return result;
    }
    InterlockedIncrement(&g_active_generation_grass_count);
    auto& semantic = output->semantics[slot];
    std::memcpy(semantic.grass_colours, colours, sizeof(semantic.grass_colours));
    std::memcpy(
        semantic.grass_colour_indices,
        reinterpret_cast<const void*>(colour_indices),
        sizeof(semantic.grass_colour_indices));
    semantic.grass_palette_available = true;
    return result;
}

extern "C" std::int64_t __fastcall grass_alt_palette_writer_detour(
    std::int64_t palette_context, std::int32_t biome,
    std::int32_t biome_subtype, std::int32_t palette_index,
    std::int32_t colour_count, const float (*colours)[4],
    std::int64_t colour_indices, const std::uint32_t* rng_state) {
    const PaletteWriterFunction original = g_grass_alt_palette_writer_original;
    const std::int64_t result = original == nullptr ? 0 : original(
        palette_context, biome, biome_subtype, palette_index, colour_count,
        colours, colour_indices, rng_state);
    auto* output = const_cast<GeneratedPlanetPositions*>(g_active_generation_output);
    if (output == nullptr || colours == nullptr || colour_indices == 0 ||
        !readable_range(reinterpret_cast<std::uintptr_t>(colours),
                        sizeof(output->semantics[0].grass_alt_colours)) ||
        !readable_range(static_cast<std::uintptr_t>(colour_indices),
                        sizeof(output->semantics[0].grass_alt_colour_indices))) {
        return result;
    }
    const LONG slot = g_current_category_slot;
    if (slot < 0 || slot >= static_cast<LONG>(kPlanetPositionCapacity)) {
        return result;
    }
    InterlockedIncrement(&g_active_generation_grass_alt_count);
    auto& semantic = output->semantics[slot];
    std::memcpy(
        semantic.grass_alt_colours, colours,
        sizeof(semantic.grass_alt_colours));
    std::memcpy(
        semantic.grass_alt_colour_indices,
        reinterpret_cast<const void*>(colour_indices),
        sizeof(semantic.grass_alt_colour_indices));
    semantic.grass_alt_palette_available = true;
    return result;
}

void capture_natural_planet_observation(void* owner) {
    auto& generation = g_natural_generation_observation;
    if (!generation.active || owner == nullptr ||
        generation.planet_count >= kPlanetPositionCapacity) {
        return;
    }
    const auto* data = static_cast<const std::uint8_t*>(owner) + 0xE0;
    if (!readable_range(reinterpret_cast<std::uintptr_t>(data), 0x3460)) {
        return;
    }
    NaturalPlanetObservation value;
    value.owner = reinterpret_cast<std::uintptr_t>(owner);
    if (!copy_semantic_value(data, 0x3140, value.seed) || value.seed == 0) {
        return;
    }
    copy_semantic_value(data, 0x345C, value.planet_index);
    copy_semantic_value(data, 0x31D8, value.biome);
    copy_semantic_value(data, 0x31DC, value.biome_subtype);
    for (std::size_t index = 0; index < generation.planet_count; ++index) {
        if (generation.planets[index].owner == value.owner ||
            generation.planets[index].seed == value.seed) {
            return;
        }
    }
    generation.planets[generation.planet_count++] = value;
}

void capture_water_selection(void* context, void* owner) {
    auto* output = const_cast<GeneratedPlanetPositions*>(g_active_generation_output);
    if (output == nullptr || context == nullptr || owner == nullptr) {
        return;
    }
    const LONG slot = g_current_category_slot;
    if (slot < 0 || slot >= static_cast<LONG>(kPlanetPositionCapacity)) {
        return;
    }
    InterlockedIncrement(&g_active_generation_water_count);
    auto& capture = output->water_selections[slot];
    const auto* context_bytes = static_cast<const std::uint8_t*>(context);
    const auto* owner_bytes = static_cast<const std::uint8_t*>(owner);
    std::uintptr_t table = 0;
    std::uintptr_t records = 0;
    std::int32_t count = 0;
    std::int32_t selected = -1;
    if (!copy_semantic_value(context_bytes, 0x530, table) || table == 0 ||
        !readable_range(table, 0x0C) ||
        !copy_semantic_value(
            reinterpret_cast<const std::uint8_t*>(table), 0x00, records) ||
        !copy_semantic_value(
            reinterpret_cast<const std::uint8_t*>(table), 0x08, count) ||
        !copy_semantic_value(owner_bytes, 0x3518, selected) ||
        records == 0 || count <= 0 || count > 4096 || selected < 0 ||
        selected >= count) {
        return;
    }
    const auto selected_address = records + static_cast<std::uintptr_t>(selected) * 0x80;
    if (!readable_range(selected_address, sizeof(capture.record))) {
        return;
    }
    capture.available = true;
    capture.candidate_count = static_cast<std::uint32_t>(count);
    capture.selected_index = selected;
    std::memcpy(capture.record, reinterpret_cast<const void*>(selected_address),
                sizeof(capture.record));
    std::memcpy(&capture.selection_weight, capture.record + 0x70,
                sizeof(capture.selection_weight));
}

extern "C" void __fastcall water_selection_detour(void* context, void* owner) {
    const WaterSelectionFunction original = g_water_selection_original;
    if (original != nullptr) {
        original(context, owner);
    }
    capture_water_selection(context, owner);
}

bool build_descriptor_capture(
    std::uint32_t callsite_kind,
    void* descriptor_output,
    void* resource,
    const void* primary_seed,
    const void* secondary_seed,
    const void* filter_a,
    const void* filter_b,
    CapturedDescriptorCall& capture) {
    if (descriptor_output == nullptr) {
        return false;
    }
    capture.callsite_kind = callsite_kind;
    copy_runtime_ascii_c_string(
        resource, kDescriptorMaximumStringLength, capture.resource_path);
    copy_runtime_ascii_c_string(
        filter_a, kDescriptorMaximumStringLength, capture.filter_a);
    copy_runtime_ascii_c_string(
        filter_b, kDescriptorMaximumStringLength, capture.filter_b);
    if (primary_seed != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(primary_seed),
            sizeof(capture.primary_seed))) {
        std::memcpy(capture.primary_seed, primary_seed, sizeof(capture.primary_seed));
    }
    if (secondary_seed != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(secondary_seed),
            sizeof(capture.secondary_seed))) {
        std::memcpy(
            capture.secondary_seed, secondary_seed, sizeof(capture.secondary_seed));
    }
    if (callsite_kind < 4 && resource != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(resource),
            kDescriptorResourceSnapshotSize)) {
        const auto* bytes = static_cast<const std::uint8_t*>(resource);
        capture.resource_snapshot.assign(
            bytes, bytes + kDescriptorResourceSnapshotSize);
    }

    const auto* descriptor = static_cast<const std::uint8_t*>(descriptor_output);
    std::int32_t count = 0;
    std::uintptr_t tokens = 0;
    if (copy_semantic_value(descriptor, 0x4, count) &&
        copy_semantic_value(descriptor, 0x8, tokens) && count >= 0 &&
        count <= static_cast<std::int32_t>(kDescriptorMaximumTokensPerCall)) {
        capture.token_count = static_cast<std::uint32_t>(count);
        const std::size_t bytes = static_cast<std::size_t>(count) * 0x20;
        if (bytes != 0 && tokens != 0 && readable_range(tokens, bytes)) {
            const auto* token_bytes = reinterpret_cast<const std::uint8_t*>(tokens);
            capture.tokens.assign(token_bytes, token_bytes + bytes);
        } else if (bytes != 0) {
            capture.token_count = 0;
        }
    }
    return true;
}

void capture_remote_creature_appearances(
    const std::uint8_t* data, GeneratedPlanetPositions& output, LONG slot) {
#if STELLARRY_GNAT_NMS_CURRENT
    if (g_descriptor_context_host_original == nullptr || slot < 0 ||
        slot >= static_cast<LONG>(kPlanetPositionCapacity)) return;
    const HMODULE executable = GetModuleHandleW(nullptr);
    static const auto root = scan_executable_text(executable, kAppearanceCatalogueRoot);
    static const auto table_lookup = scan_executable_text(executable, kAppearanceCatalogueTable);
    static const auto release = scan_executable_text_call(
        executable, kAppearanceArrayReleaseCall, 0);
    if (root.count != 1 || release.count != 1 || table_lookup.count != 1) return;
    std::int32_t displacement = 0;
    std::memcpy(&displacement, reinterpret_cast<const void*>(root.address + 3), 4);
    const auto root_slot = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(root.address + 7) + displacement);
    std::uintptr_t manager = 0, table = 0, rows = 0;
    std::uint32_t count = 0;
    if (!readable_range(root_slot, 8)) return;
    std::memcpy(&manager, reinterpret_cast<const void*>(root_slot), 8);
    std::uint32_t catalogue_offset = 0;
    std::memcpy(&catalogue_offset, reinterpret_cast<const void*>(root.address + 13), 4);
    std::uint32_t table_offset = 0;
    std::memcpy(&table_offset, reinterpret_cast<const void*>(table_lookup.address + 8), 4);
    if (catalogue_offset < 0x10000 || catalogue_offset > 0x1000000 ||
        catalogue_offset % 8 || table_offset < 0x100 ||
        table_offset > 0x1000000 || table_offset % 8) return;
    const auto table_slot = manager + catalogue_offset + table_offset;
    if (manager == 0 || !readable_range(table_slot, 8)) return;
    std::memcpy(&table, reinterpret_cast<const void*>(table_slot), 8);
    if (table == 0 || !readable_range(table, 16)) return;
    std::memcpy(&rows, reinterpret_cast<const void*>(table), 8);
    std::memcpy(&count, reinterpret_cast<const void*>(table + 8), 4);
    if (count == 0 || count > 4096 || !readable_range(rows, count * 0x30)) return;
    const auto* release_call = reinterpret_cast<const std::uint8_t*>(release.address);
    if (release_call[0] != 0xE8) return;
    std::memcpy(&displacement, release_call + 1, 4);
    using ReleaseArray = void(__fastcall*)(void*, void*, int);
    const auto release_array = reinterpret_cast<ReleaseArray>(
        release_call + 5 + displacement);
    std::uintptr_t roles = 0;
    std::uint32_t role_count = 0;
    if (!copy_semantic_value(data, 0x30A0, roles) ||
        !copy_semantic_value(data, 0x30A8, role_count) || role_count > 256 ||
        !readable_range(roles, static_cast<std::size_t>(role_count) * 0x5D8)) return;
    for (std::uint32_t ordinal = 0; ordinal < role_count; ++ordinal) {
        const auto* role = reinterpret_cast<const std::uint8_t*>(roles + ordinal * 0x5D8);
        if (role[0x5B8] == 0) continue;
        std::string scene;
        for (std::uint32_t row_index = 0; row_index < count; ++row_index) {
            const auto* row = reinterpret_cast<const std::uint8_t*>(rows + row_index * 0x30);
            if (std::memcmp(row + 0x20, role + 0x5A0, 16) == 0) {
                copy_runtime_filename(row + 0x10, scene);
                break;
            }
        }
        if (scene.empty()) continue;
        // Only the synchronous descriptor host is invoked. No entity, model
        // loading request, world registration, or live planet object is used.
        alignas(16) std::uint8_t resource[0x148] = {};
        alignas(16) std::uint8_t descriptor[0x40] = {};
        const char* scene_pointer = scene.c_str();
        std::memcpy(resource + 0x10, &scene_pointer, sizeof(scene_pointer));
        std::memcpy(resource + 0xA0, &scene_pointer, sizeof(scene_pointer));
        std::memcpy(resource + 0xC0, role + 0x5B0, 16);
        auto* previous_output = g_active_generation_output;
        const void* previous_context = g_descriptor_planet_context;
        g_active_generation_output = nullptr;
        g_descriptor_planet_context = nullptr;
        g_descriptor_context_host_original(
            const_cast<std::uint8_t*>(role), descriptor,
            output.semantics[slot].biome, output.semantics[slot].biome_subtype,
            resource, const_cast<std::uint8_t*>(role));
        g_descriptor_planet_context = previous_context;
        g_active_generation_output = previous_output;
        CapturedDescriptorCall capture;
        if (build_descriptor_capture(4, descriptor,
                const_cast<char*>(scene_pointer), descriptor + 0x10,
                descriptor + 0x20, nullptr, role + 0x580, capture)) {
            // Native seed padding is not initialized and is not evidence.
            std::memset(capture.primary_seed + 9, 0, 7);
            output.descriptor_calls[slot].push_back(std::move(capture));
        }
        std::uintptr_t allocation = 0;
        std::memcpy(&allocation, descriptor + 8, 8);
        if (allocation != 0) {
            std::uint32_t zero = 0;
            std::memcpy(descriptor + 4, &zero, 4);
            release_array(descriptor, reinterpret_cast<void*>(allocation), -1);
        }
    }
#else
    (void)data;
    (void)output;
    (void)slot;
#endif
}

void capture_remote_object_appearances(
    void* owner, GeneratedPlanetPositions& output, LONG slot) {
#if STELLARRY_GNAT_NMS_CURRENT
    if (g_load_model_original == nullptr || g_descriptor_recursive_original == nullptr ||
        g_descriptor_context_host_original == nullptr ||
        owner == nullptr || slot < 0 || slot >= static_cast<LONG>(kPlanetPositionCapacity) ||
        output.semantics[slot].biome != 0) return;
    const HMODULE executable = GetModuleHandleW(nullptr);
    static const auto prepare = scan_executable_function_entry(executable, kAppearanceObjectPrepare);
    static const auto group = scan_executable_function_entry(executable, kAppearanceObjectGroup);
    static const auto stage = scan_executable_function_entry(executable, kAppearanceStageSeed);
    static const auto destroy = scan_executable_function_entry(executable, kAppearanceRecordDestroy);
    static const auto release = scan_executable_text_call(
        executable, kAppearanceArrayReleaseCall, 0);
    if (prepare.count != 1 || group.count != 1 || stage.count != 1 ||
        destroy.count != 1 || release.count != 1) return;
    const auto* release_call = reinterpret_cast<const std::uint8_t*>(release.address);
    if (release_call[0] != 0xE8) return;
    std::int32_t displacement = 0;
    std::memcpy(&displacement, release_call + 1, 4);
    using ReleaseArray = void(__fastcall*)(void*, void*, int);
    using Prepare = void(__fastcall*)(void*, void*, void*, void*, void*, void*);
    using Group = std::int64_t(__fastcall*)(void*, void*, void*);
    using Stage = void(__fastcall*)(void*, void*, int);
    using Destroy = void(__fastcall*)(void*, void*, void*);
    const auto release_array = reinterpret_cast<ReleaseArray>(release_call + 5 + displacement);
    // Every native container in this scratch is capacity/count/pointer and
    // starts empty. The preparation function owns new buffers only; selected
    // game metadata pointers remain borrowed and must never be freed here.
    alignas(16) std::uint8_t generator[0xC00] = {};
    alignas(16) std::uint8_t groups[4][0x10] = {};
    reinterpret_cast<Stage>(stage.address)(generator, owner, 8);
    reinterpret_cast<Prepare>(prepare.address)(
        generator, owner, groups[0], groups[1], groups[2], groups[3]);
    g_remote_object_output = &output;
    g_remote_object_generator = generator;
    g_remote_object_owner = owner;
    g_remote_object_slot = slot;
    for (auto& records : groups) {
        reinterpret_cast<Group>(group.address)(generator, owner, records);
    }
    g_remote_object_slot = -1;
    g_remote_object_owner = nullptr;
    g_remote_object_generator = nullptr;
    g_remote_object_output = nullptr;
    for (auto& records : groups) {
        std::uint32_t count = 0;
        std::uintptr_t allocation = 0;
        std::memcpy(&count, records + 4, 4);
        std::memcpy(&allocation, records + 8, 8);
        if (allocation != 0) {
            auto* begin = reinterpret_cast<std::uint8_t*>(allocation);
            auto* end = begin + static_cast<std::size_t>(count) * 0x70;
            reinterpret_cast<Destroy>(destroy.address)(begin, end, end);
            std::memset(records + 4, 0, 4);
            release_array(records, begin, -1);
        }
    }
    for (std::size_t offset : {0x4C8u, 0x4D8u, 0x4E8u}) {
        std::uintptr_t allocation = 0;
        std::memcpy(&allocation, generator + offset + 8, 8);
        if (allocation != 0) {
            std::memset(generator + offset + 4, 0, 4);
            release_array(generator + offset, reinterpret_cast<void*>(allocation), -1);
        }
    }
#else
    (void)owner; (void)output; (void)slot;
#endif
}

bool same_descriptor_call(
    const CapturedDescriptorCall& left,
    const CapturedDescriptorCall& right) {
    return left.callsite_kind == right.callsite_kind &&
        left.resource_path == right.resource_path &&
        left.filter_a == right.filter_a && left.filter_b == right.filter_b &&
        std::memcmp(left.primary_seed, right.primary_seed,
                    sizeof(left.primary_seed)) == 0 &&
        std::memcmp(left.secondary_seed, right.secondary_seed,
                    sizeof(left.secondary_seed)) == 0 &&
        left.tokens == right.tokens;
}

bool full_detail_trace_resource(const std::string& value);

void cache_descriptor_call(
    std::uint64_t planet_seed,
    const CapturedDescriptorCall& capture) {
    if (planet_seed == 0) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_descriptor_cache_mutex);
    auto planet = std::find_if(
        g_descriptor_cache.begin(), g_descriptor_cache.end(),
        [planet_seed](const CachedPlanetDescriptors& value) {
            return value.planet_seed == planet_seed;
        });
    if (planet == g_descriptor_cache.end()) {
        if (g_descriptor_cache.size() >= kDescriptorCachedPlanetLimit) {
            g_descriptor_cache.erase(g_descriptor_cache.begin());
        }
        g_descriptor_cache.push_back({planet_seed, {}});
        planet = std::prev(g_descriptor_cache.end());
    }
    if (planet->calls.size() >= kDescriptorMaximumCallsPerPlanet ||
        std::any_of(
            planet->calls.begin(), planet->calls.end(),
            [&capture](const CapturedDescriptorCall& value) {
                return same_descriptor_call(value, capture);
            })) {
        return;
    }
    planet->calls.push_back(capture);
}

void capture_descriptor_call(
    std::uint32_t callsite_kind,
    void* descriptor_output,
    void* resource,
    const void* primary_seed,
    const void* secondary_seed,
    const void* filter_a,
    const void* filter_b) {
    if (InterlockedCompareExchange(&g_restore_capture_suspended, 0, 0) != 0) return;
    CapturedDescriptorCall capture;
    if (!build_descriptor_capture(
            callsite_kind, descriptor_output, resource, primary_seed,
            secondary_seed, filter_a, filter_b, capture)) {
        return;
    }

    std::uint64_t planet_seed = 0;
    if (g_descriptor_planet_context != nullptr) {
        copy_semantic_value(
            static_cast<const std::uint8_t*>(g_descriptor_planet_context),
            0x3220, planet_seed);
    }
    // The asynchronous cache exists only to carry full-detail evidence into a
    // later request.  Caching every descriptor lets common building/object
    // calls fill the per-planet limit before late grass/tree selections arrive.
    if (full_detail_trace_resource(capture.resource_path)) {
        cache_descriptor_call(planet_seed, capture);
    }

    auto* output = const_cast<GeneratedPlanetPositions*>(g_active_generation_output);
    if (output == nullptr) {
        return;
    }
    const LONG slot = InterlockedCompareExchange(
        &g_active_generation_semantic_count, 0, 0);
    if (slot < 0 || slot >= static_cast<LONG>(kPlanetPositionCapacity)) {
        return;
    }
    auto& calls = output->descriptor_calls[slot];
    if (calls.size() < kDescriptorMaximumCallsPerPlanet &&
        std::none_of(
            calls.begin(), calls.end(),
            [&capture](const CapturedDescriptorCall& value) {
                return same_descriptor_call(value, capture);
            })) {
        calls.push_back(std::move(capture));
    }
}

void merge_cached_descriptor_calls(
    GeneratedPlanetPositions& output,
    std::uint64_t total) {
    std::lock_guard<std::mutex> lock(g_descriptor_cache_mutex);
    for (std::uint64_t slot = 0;
         slot < total && slot < kPlanetPositionCapacity; ++slot) {
        const std::uint64_t planet_seed = output.planet_input_seeds[slot];
        const auto planet = std::find_if(
            g_descriptor_cache.begin(), g_descriptor_cache.end(),
            [planet_seed](const CachedPlanetDescriptors& value) {
                return value.planet_seed == planet_seed;
            });
        if (planet == g_descriptor_cache.end()) {
            continue;
        }
        auto& destination = output.descriptor_calls[slot];
        for (const auto& capture : planet->calls) {
            if (destination.size() >= kDescriptorMaximumCallsPerPlanet) {
                break;
            }
            if (std::none_of(
                    destination.begin(), destination.end(),
                    [&capture](const CapturedDescriptorCall& value) {
                        return same_descriptor_call(value, capture);
                    })) {
                destination.push_back(capture);
            }
        }
    }
}

bool full_detail_trace_resource(const std::string& value) {
    return value.find("GRASS") != std::string::npos ||
        value.find("HQTREE") != std::string::npos ||
        value.find("CRYSTAL") != std::string::npos ||
        value.find("CREATURE") != std::string::npos ||
        value.find("SANDWORM") != std::string::npos ||
        value.find("GRUB") != std::string::npos ||
        value.find("FIEND") != std::string::npos;
}

std::string seed_prefix_hex(const void* seed) {
    std::uint64_t value = 0;
    if (seed != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(seed), sizeof(value))) {
        std::memcpy(&value, seed, sizeof(value));
    }
    std::ostringstream stream;
    stream << "0x" << std::hex << std::uppercase << std::setw(16)
           << std::setfill('0') << value;
    return stream.str();
}

std::string pointer_hex(const void* pointer) {
    std::ostringstream stream;
    stream << "0x" << std::hex << std::uppercase << std::setw(16)
           << std::setfill('0') << reinterpret_cast<std::uintptr_t>(pointer);
    return stream.str();
}

std::string planet_context_seed_hex(const void* context, std::size_t offset) {
    if (context == nullptr || !readable_range(
            reinterpret_cast<std::uintptr_t>(context) + offset,
            sizeof(std::uint64_t))) {
        return "0x0000000000000000";
    }
    return seed_prefix_hex(
        static_cast<const std::uint8_t*>(context) + offset);
}

void trace_descriptor_result(
    std::uint32_t callsite_kind,
    std::uintptr_t caller_return_address,
    void* descriptor_output,
    void* resource,
    const void* primary_seed,
    const void* secondary_seed,
    const void* filter_a,
    const void* filter_b) {
    if (InterlockedCompareExchange(&g_restore_capture_suspended, 0, 0) != 0) return;
#if !STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
    if (g_active_generation_output == nullptr && g_remote_object_output == nullptr) return;
#endif
    std::string path;
    if (!copy_runtime_ascii_c_string(
            resource, kDescriptorMaximumStringLength, path) ||
        !full_detail_trace_resource(path) || descriptor_output == nullptr) {
        return;
    }
    std::int32_t count = 0;
    std::uintptr_t tokens = 0;
    const auto* descriptor = static_cast<const std::uint8_t*>(descriptor_output);
    if (!copy_semantic_value(descriptor, 0x4, count) ||
        !copy_semantic_value(descriptor, 0x8, tokens) || count < 0 || count > 256) {
        return;
    }
    std::string filter_a_value;
    std::string filter_b_value;
    copy_runtime_ascii_c_string(
        filter_a, kDescriptorMaximumStringLength, filter_a_value);
    copy_runtime_ascii_c_string(
        filter_b, kDescriptorMaximumStringLength, filter_b_value);
    std::ostringstream line;
    line << "full-detail descriptor resource=" << path
         << " primary=" << seed_prefix_hex(primary_seed)
         << " secondary=" << seed_prefix_hex(secondary_seed)
         << " context_ptr=" << pointer_hex(g_descriptor_planet_context)
         << " context_seed_data="
         << planet_context_seed_hex(g_descriptor_planet_context, 0x3140)
         << " context_seed_owner="
         << planet_context_seed_hex(g_descriptor_planet_context, 0x3220);
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
    line << " selector_context=" << pointer_hex(g_descriptor_selector_context)
         << " selector_caller_rva=0x" << std::hex << std::uppercase
         << g_descriptor_selector_caller_rva << std::dec;
#endif
    line << " callsite=" << callsite_kind
         << " caller_rva=";
    const auto executable_base = reinterpret_cast<std::uintptr_t>(
        GetModuleHandleW(nullptr));
    if (caller_return_address >= executable_base + 5) {
        line << "0x" << std::hex << std::uppercase
             << (caller_return_address - executable_base - 5) << std::dec;
    } else {
        line << "0x0";
    }
    line
         << " thread=" << GetCurrentThreadId()
         << " filter_a=" << std::quoted(filter_a_value)
         << " filter_b=" << std::quoted(filter_b_value)
         << " tokens=";
    for (std::int32_t index = 0; index < count; ++index) {
        std::string token;
        const auto address = tokens + static_cast<std::uintptr_t>(index) * 0x20;
        if (copy_runtime_ascii_c_string(
                reinterpret_cast<const void*>(address), 0x20, token)) {
            if (index != 0) line << ',';
            line << token;
        }
    }
    append_log(g_bridge_module, line.str());
}

extern "C" std::int64_t __fastcall load_model_detour(
    void* self, const void* primary_seed, char a3, char a4,
    std::uint8_t a5, std::uint8_t a6, int a7, int a8,
    const void* a9, void* resource_element, const void* planet_data,
    char a12, const void* a13, const void* a14) {
    if (g_remote_object_output != nullptr && self == g_remote_object_generator &&
        planet_data == g_remote_object_owner) {
        // The native group determines record order and both seeds. This
        // diagnostic stops before any asynchronous model/world operation.
        auto* element = static_cast<std::uint8_t*>(resource_element);
        std::string explicit_descriptor, scene;
        if (element == nullptr || !copy_runtime_filename(element + 0x10, scene) ||
            scene.empty() || a12 != 0 || primary_seed == nullptr) return 0;
        if (scene.find("HQTREE") == std::string::npos &&
            scene.find("GRASS") == std::string::npos) return 0;
        copy_runtime_filename(element, explicit_descriptor);
        if (!explicit_descriptor.empty()) return 0;
        std::memcpy(element + 0x30, primary_seed, 16);
        alignas(16) std::uint8_t descriptor[0x40] = {};
        alignas(16) std::uint8_t scratch[0x10] = {};
        const void* previous_context = g_descriptor_planet_context;
        auto* previous_output = g_active_generation_output;
        g_descriptor_planet_context = nullptr;
        g_active_generation_output = nullptr;
        if (a4 != 0 && a9 != nullptr && static_cast<const std::uint8_t*>(a9)[8] != 0) {
            g_descriptor_recursive_original(descriptor, const_cast<char*>(scene.c_str()),
                a9, a9, a13, a14, reinterpret_cast<std::uintptr_t>(scratch));
        } else {
            // The synchronous host obtains the native secondary seed; do not
            // reproduce its random/hash algorithm in the application.
            alignas(16) std::uint8_t native_resource[0x148] = {};
            alignas(16) std::uint8_t filter_context[0x5D8] = {};
            const char* path = scene.c_str();
            std::memcpy(native_resource + 0x10, &path, 8);
            std::memcpy(native_resource + 0xA0, &path, 8);
            std::memcpy(native_resource + 0xC0, primary_seed, 16);
            if (a14 != nullptr) std::memcpy(filter_context + 0x580, a14, 0x20);
            g_descriptor_context_host_original(nullptr, descriptor, 0, 0,
                native_resource, filter_context);
        }
        g_active_generation_output = previous_output;
        g_descriptor_planet_context = previous_context;
        CapturedDescriptorCall capture;
        if (build_descriptor_capture(5, descriptor, const_cast<char*>(scene.c_str()),
                descriptor + 0x10, descriptor + 0x20, a13, a14, capture)) {
            std::memset(capture.primary_seed + 9, 0, 7);
            std::memset(capture.secondary_seed + 9, 0, 7);
            g_remote_object_output->descriptor_calls[g_remote_object_slot].push_back(std::move(capture));
        }
        const HMODULE executable = GetModuleHandleW(nullptr);
        static const auto release = scan_executable_text_call(
            executable, kAppearanceArrayReleaseCall, 0);
        if (release.count == 1) {
            const auto* call = reinterpret_cast<const std::uint8_t*>(release.address);
            std::int32_t displacement = 0;
            std::memcpy(&displacement, call + 1, 4);
            using ReleaseArray = void(__fastcall*)(void*, void*, int);
            const auto free_array = reinterpret_cast<ReleaseArray>(call + 5 + displacement);
            for (auto* header : {descriptor, scratch}) {
                std::uintptr_t allocation = 0;
                std::memcpy(&allocation, header + 8, 8);
                if (allocation != 0) {
                    std::memset(header + 4, 0, 4);
                    free_array(header, reinterpret_cast<void*>(allocation), -1);
                }
            }
        }
        return 0;
    }
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
    const LONG diagnostic_index = InterlockedIncrement(&g_load_model_diagnostic_count);
    if (diagnostic_index <= 256) {
        const auto caller_return_address = reinterpret_cast<std::uintptr_t>(
            _ReturnAddress());
        const auto executable_base = reinterpret_cast<std::uintptr_t>(
            GetModuleHandleW(nullptr));
        std::string diagnostic_resource;
        if (resource_element == nullptr || !copy_runtime_filename(
                static_cast<const std::uint8_t*>(resource_element),
                diagnostic_resource)) {
            diagnostic_resource = "<unresolved>";
        }
        std::ostringstream diagnostic;
        diagnostic << "load-model diagnostic index=" << diagnostic_index
                   << " caller_rva=";
        if (caller_return_address >= executable_base + 5) {
            diagnostic << "0x" << std::hex << std::uppercase
                       << (caller_return_address - executable_base - 5) << std::dec;
        } else {
            diagnostic << "0x0";
        }
        diagnostic << " thread=" << GetCurrentThreadId()
                   << " self=" << pointer_hex(self)
                   << " primary=" << seed_prefix_hex(primary_seed)
                   << " resource=" << std::quoted(diagnostic_resource)
                   << " resource_element=" << pointer_hex(resource_element)
                   << " planet_context=" << pointer_hex(planet_data)
                   << " a9=" << pointer_hex(a9)
                   << " a13=" << pointer_hex(a13)
                   << " a14=" << pointer_hex(a14);
        append_log(g_bridge_module, diagnostic.str());
    }
#endif
    std::string resource;
    if (InterlockedCompareExchange(&g_restore_capture_suspended, 0, 0) == 0 &&
        (g_active_generation_output != nullptr || g_remote_object_output != nullptr) &&
        resource_element != nullptr && copy_runtime_filename(
            static_cast<const std::uint8_t*>(resource_element), resource) &&
        full_detail_trace_resource(resource)) {
        const auto caller_return_address = reinterpret_cast<std::uintptr_t>(
            _ReturnAddress());
        const auto executable_base = reinterpret_cast<std::uintptr_t>(
            GetModuleHandleW(nullptr));
        std::ostringstream line;
        line << "full-detail load-model resource=" << resource
             << " primary=" << seed_prefix_hex(primary_seed)
             << " caller_rva=";
        if (caller_return_address >= executable_base + 5) {
            line << "0x" << std::hex << std::uppercase
                 << (caller_return_address - executable_base - 5) << std::dec;
        } else {
            line << "0x0";
        }
        line << " thread=" << GetCurrentThreadId()
             << " self=" << pointer_hex(self)
             << " resource_element=" << pointer_hex(resource_element)
             << " planet_context=" << pointer_hex(planet_data)
             << " a9=" << pointer_hex(a9)
             << " a13=" << pointer_hex(a13)
             << " a14=" << pointer_hex(a14);
        append_log(g_bridge_module, line.str());
    }
    const LoadModelFunction original = g_load_model_original;
    const void* previous_context = g_descriptor_planet_context;
    g_descriptor_planet_context = planet_data;
    const std::int64_t result = original == nullptr ? 0 : original(
        self, primary_seed, a3, a4, a5, a6, a7, a8, a9, resource_element,
        planet_data, a12, a13, a14);
    g_descriptor_planet_context = previous_context;
    return result;
}

extern "C" std::int64_t __fastcall descriptor_context_host_detour(
    void* a1, void* a2, int a3, int a4, void* a5, void* planet_context) {
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
    const LONG diagnostic_index = InterlockedIncrement(
        &g_descriptor_context_diagnostic_count);
    if (diagnostic_index <= 256) {
        const auto caller_return_address = reinterpret_cast<std::uintptr_t>(
            _ReturnAddress());
        const auto executable_base = reinterpret_cast<std::uintptr_t>(
            GetModuleHandleW(nullptr));
        std::ostringstream diagnostic;
        diagnostic << "descriptor-context diagnostic index=" << diagnostic_index
                   << " caller_rva=";
        if (caller_return_address >= executable_base + 5) {
            diagnostic << "0x" << std::hex << std::uppercase
                       << (caller_return_address - executable_base - 5) << std::dec;
        } else {
            diagnostic << "0x0";
        }
        diagnostic << " thread=" << GetCurrentThreadId()
                   << " a1=" << pointer_hex(a1)
                   << " a2=" << pointer_hex(a2)
                   << " a3=" << a3
                   << " a4=" << a4
                   << " a5=" << pointer_hex(a5)
                   << " planet_context=" << pointer_hex(planet_context)
                   << " planet_seed=" << planet_context_seed_hex(planet_context, 0x3220);
        append_log(g_bridge_module, diagnostic.str());
    }
#endif
    const void* previous_context = g_descriptor_planet_context;
    g_descriptor_planet_context = planet_context;
    const DescriptorContextHostFunction original = g_descriptor_context_host_original;
    const std::int64_t result = original == nullptr ? 0 : original(
        a1, a2, a3, a4, a5, planet_context);
    g_descriptor_planet_context = previous_context;
    return result;
}

#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
template <typename Value>
Value descriptor_batch_value(const void* base, std::size_t offset) {
    Value value = {};
    if (base != nullptr) {
        const auto address = reinterpret_cast<std::uintptr_t>(base) + offset;
        if (readable_range(address, sizeof(Value))) {
            std::memcpy(&value, reinterpret_cast<const void*>(address), sizeof(Value));
        }
    }
    return value;
}

extern "C" void __fastcall descriptor_request_update_detour(
    void* request, float time_step, void* entity_record) {
    std::int32_t state = -1;
    if (request != nullptr) {
        const auto address = reinterpret_cast<std::uintptr_t>(request) + 0x90;
        if (readable_range(address, sizeof(state))) {
            std::memcpy(&state, reinterpret_cast<const void*>(address), sizeof(state));
        }
    }
    if (state == 1) {
        const LONG capture_index = InterlockedIncrement(
            &g_descriptor_request_diagnostic_count);
        if (capture_index <= 128) {
            const auto return_address = reinterpret_cast<std::uintptr_t>(_ReturnAddress());
            const auto executable_base = reinterpret_cast<std::uintptr_t>(
                GetModuleHandleW(nullptr));
            std::uint64_t selector_seed = 0;
            std::int32_t entity_index = -1;
            if (request != nullptr && readable_range(
                    reinterpret_cast<std::uintptr_t>(request) + 8,
                    sizeof(selector_seed))) {
                std::memcpy(
                    &selector_seed, static_cast<const std::uint8_t*>(request) + 8,
                    sizeof(selector_seed));
            }
            if (request != nullptr && readable_range(
                    reinterpret_cast<std::uintptr_t>(request) + 0x88,
                    sizeof(entity_index))) {
                std::memcpy(
                    &entity_index,
                    static_cast<const std::uint8_t*>(request) + 0x88,
                    sizeof(entity_index));
            }
            std::ostringstream line;
            line << "descriptor-request diagnostic index=" << capture_index
                 << " thread=" << GetCurrentThreadId()
                 << " caller_rva=0x" << std::hex << std::uppercase
                 << (return_address >= executable_base + 5
                         ? return_address - executable_base - 5
                         : 0)
                 << " request=" << pointer_hex(request)
                 << " entity_record=" << pointer_hex(entity_record)
                 << " selector_seed=0x" << std::setw(16) << std::setfill('0')
                 << selector_seed << std::dec << std::setfill(' ')
                 << " entity_index=" << entity_index;
            append_natural_seed_matches(line, "request", request, 0x1D90);
            append_natural_seed_matches(line, "entity", entity_record, 0x4D0);
            append_log(g_bridge_module, line.str());
            if (capture_index <= 32) {
                append_log(
                    g_bridge_module,
                    "descriptor-request bytes index=" +
                        std::to_string(capture_index) + " request=" +
                        dump_bytes(reinterpret_cast<std::uintptr_t>(request), 0xA0) +
                        " entity=" +
                        dump_bytes(
                            reinterpret_cast<std::uintptr_t>(entity_record), 0x180));
            }
        }
    }
    const DescriptorRequestUpdateFunction original =
        g_descriptor_request_update_original;
    if (original != nullptr) {
        original(request, time_step, entity_record);
    }
}

extern "C" std::int64_t __fastcall descriptor_selector_wrapper_detour(
    void* selector, char* resource, void* output, char* primary_seed,
    char* secondary_seed, char use_direct_seed) {
    const auto return_address = reinterpret_cast<std::uintptr_t>(_ReturnAddress());
    const auto executable_base = reinterpret_cast<std::uintptr_t>(
        GetModuleHandleW(nullptr));
    const std::uintptr_t caller_rva = return_address >= executable_base + 5
        ? return_address - executable_base - 5
        : 0;
    const LONG capture_index = InterlockedIncrement(
        &g_descriptor_selector_diagnostic_count);
    if (capture_index <= 256) {
        std::uint64_t selector_seed = 0;
        std::int32_t selector_count = 0;
        std::int32_t selector_mode = -1;
        if (selector != nullptr && readable_range(
                reinterpret_cast<std::uintptr_t>(selector), 0x3C)) {
            const auto* bytes = static_cast<const std::uint8_t*>(selector);
            std::memcpy(&selector_seed, bytes + 8, sizeof(selector_seed));
            std::memcpy(&selector_count, bytes + 0x30, sizeof(selector_count));
            std::memcpy(&selector_mode, bytes + 0x38, sizeof(selector_mode));
        }
        std::string resource_path;
        copy_runtime_ascii_c_string(
            resource, kDescriptorMaximumStringLength, resource_path);
        std::ostringstream line;
        line << "descriptor-selector diagnostic index=" << capture_index
             << " thread=" << GetCurrentThreadId()
             << " caller_rva=0x" << std::hex << std::uppercase << caller_rva
             << " selector=" << pointer_hex(selector)
             << " seed=0x" << std::setw(16) << std::setfill('0')
             << selector_seed << std::dec << std::setfill(' ')
             << " count=" << selector_count
             << " mode=" << selector_mode
             << " direct=" << static_cast<int>(use_direct_seed)
             << " resource=" << std::quoted(resource_path);
        append_natural_seed_matches(line, "selector", selector, 0x40);
        append_log(g_bridge_module, line.str());
    }

    const void* previous_context = g_descriptor_selector_context;
    const std::uintptr_t previous_caller = g_descriptor_selector_caller_rva;
    g_descriptor_selector_context = selector;
    g_descriptor_selector_caller_rva = caller_rva;
    const DescriptorSelectorWrapperFunction original =
        g_descriptor_selector_wrapper_original;
    const std::int64_t result = original == nullptr ? 0 : original(
        selector, resource, output, primary_seed, secondary_seed, use_direct_seed);
    g_descriptor_selector_context = previous_context;
    g_descriptor_selector_caller_rva = previous_caller;
    return result;
}

void trace_descriptor_batch_phase(
    const char* phase, LONG capture_index, void* owner, void* work_seed,
    void* planet_work) {
    const auto owner_address = reinterpret_cast<std::uintptr_t>(owner);
    const auto seed_address = reinterpret_cast<std::uintptr_t>(work_seed);
    const auto work_address = reinterpret_cast<std::uintptr_t>(planet_work);
    const auto planet_seed = descriptor_batch_value<std::uint64_t>(owner, 0x3220);
    const auto resource_pointer = descriptor_batch_value<std::uintptr_t>(owner, 0x3338);
    const auto resource_count = descriptor_batch_value<std::int32_t>(owner, 0x3340);
    const auto context_pointer = descriptor_batch_value<std::uintptr_t>(planet_work, 0x31E0);
    const auto context_count = descriptor_batch_value<std::int32_t>(planet_work, 0x31E8);
    const auto selector_a = descriptor_batch_value<std::int32_t>(planet_work, 0x3318);
    const auto selector_b = descriptor_batch_value<std::int32_t>(planet_work, 0x331C);

    std::ostringstream header;
    header << "descriptor-batch phase=" << phase
           << " index=" << capture_index
           << " thread=" << GetCurrentThreadId()
           << " owner=" << format_address(owner_address)
           << " work_seed=" << format_address(seed_address)
           << " planet_work=" << format_address(work_address)
           << " planet_seed=" << format_address(planet_seed)
           << " resource_ptr=" << format_address(resource_pointer)
           << " resource_count=" << resource_count
           << " context_ptr=" << format_address(context_pointer)
           << " context_count=" << context_count
           << " selector_a=" << selector_a
           << " selector_b=" << selector_b;
    append_log(g_bridge_module, header.str());

    append_log(
        g_bridge_module,
        std::string("descriptor-batch planet-work phase=") + phase +
            " index=" + std::to_string(capture_index) + " hex=" +
            dump_bytes(work_address, 0x3420));
    append_log(
        g_bridge_module,
        std::string("descriptor-batch work-seed phase=") + phase +
            " index=" + std::to_string(capture_index) + " hex=" +
            dump_bytes(seed_address, 0x200));
    if (resource_count > 0 && resource_count <= 64) {
        append_log(
            g_bridge_module,
            std::string("descriptor-batch resources phase=") + phase +
                " index=" + std::to_string(capture_index) + " hex=" +
                dump_bytes(
                    resource_pointer,
                    static_cast<std::size_t>(resource_count) * 0x148));
    }
    if (context_count > 0 && context_count <= 64) {
        append_log(
            g_bridge_module,
            std::string("descriptor-batch contexts phase=") + phase +
                " index=" + std::to_string(capture_index) + " hex=" +
                dump_bytes(
                    context_pointer,
                    static_cast<std::size_t>(context_count) * 0x5D8));
    }
}

extern "C" void __fastcall descriptor_batch_detour(
    void* owner, void* work_seed, void* planet_work) {
    const LONG capture_index = InterlockedIncrement(&g_descriptor_batch_capture_count);
    trace_descriptor_batch_phase(
        "before", capture_index, owner, work_seed, planet_work);
    const DescriptorBatchFunction original = g_descriptor_batch_original;
    if (original != nullptr) {
        original(owner, work_seed, planet_work);
    }
    trace_descriptor_batch_phase(
        "after", capture_index, owner, work_seed, planet_work);
}

std::string creature_id_hex(const void* value) {
    std::uint64_t words[2] = {};
    if (value != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(value), sizeof(words))) {
        std::memcpy(words, value, sizeof(words));
    }
    std::ostringstream text;
    text << "0x" << std::hex << std::uppercase << std::setw(16)
         << std::setfill('0') << words[0] << ':' << std::setw(16) << words[1]
         << std::dec << std::setfill(' ');
    return text.str();
}

std::uintptr_t caller_rva_from_return_address(const void* value) {
    const auto return_address = reinterpret_cast<std::uintptr_t>(value);
    const auto executable_base = reinterpret_cast<std::uintptr_t>(
        GetModuleHandleW(nullptr));
    return return_address >= executable_base + 5
        ? return_address - executable_base - 5
        : 0;
}

extern "C" std::int64_t __fastcall role_to_spawn_data_detour(
    std::uint8_t* generator, std::uint8_t* final_role,
    std::uint8_t* spawn_data, std::uint8_t* planet) {
    const std::uintptr_t caller_rva = caller_rva_from_return_address(
        _ReturnAddress());
    const std::string source_id = creature_id_hex(
        final_role == nullptr ? nullptr : final_role + 0x5A0);
    std::uint64_t source_seed = 0;
    std::uint8_t source_seed_valid = 0;
    if (final_role != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(final_role + 0x5B0),
            sizeof(source_seed) + sizeof(source_seed_valid))) {
        std::memcpy(&source_seed, final_role + 0x5B0, sizeof(source_seed));
        std::memcpy(
            &source_seed_valid, final_role + 0x5B8,
            sizeof(source_seed_valid));
    }
    const RoleToSpawnDataFunction original = g_role_to_spawn_data_original;
    const std::int64_t result = original == nullptr
        ? 0
        : original(generator, final_role, spawn_data, planet);
    const LONG index = InterlockedIncrement(&g_role_to_spawn_diagnostic_count);
    if (index <= 512) {
        std::ostringstream line;
        line << "creature-role-to-spawn index=" << index
             << " thread=" << GetCurrentThreadId()
             << " caller_rva=0x" << std::hex << std::uppercase
             << caller_rva
             << " seed=0x" << std::setw(16) << std::setfill('0')
             << source_seed << std::dec << std::setfill(' ')
             << " seed_valid=" << static_cast<unsigned int>(source_seed_valid)
             << " source_id=" << source_id
             << " destination_id=" << creature_id_hex(
                    spawn_data == nullptr ? nullptr : spawn_data + 0xF8)
             << " planet=" << pointer_hex(planet);
        append_log(g_bridge_module, line.str());
    }
    return result;
}

extern "C" void* __fastcall creature_filename_lookup_detour(
    std::uint8_t* ecosystem, const std::uint64_t* creature_id) {
    const std::uintptr_t caller_rva = caller_rva_from_return_address(
        _ReturnAddress());
    const CreatureFilenameLookupFunction original =
        g_creature_filename_lookup_original;
    void* row = original == nullptr ? nullptr : original(ecosystem, creature_id);
    // The lookup is also used while validating/enumerating the entire creature
    // resource table. Logging those calls synchronously blocks save loading.
    // Only SpawnAsync's verified call site belongs to the instance chain.
    if (g_spawn_async_lookup_call_return_rva == 0 ||
        caller_rva != g_spawn_async_lookup_call_return_rva) {
        return row;
    }
    const LONG index = InterlockedIncrement(&g_filename_lookup_diagnostic_count);
    if (index <= 256) {
        std::string extra_filename;
        std::string filename;
        if (row != nullptr) {
            const auto* bytes = static_cast<const std::uint8_t*>(row);
            copy_runtime_filename(bytes, extra_filename);
            copy_runtime_filename(bytes + 0x10, filename);
        }
        std::ostringstream line;
        line << "creature-filename-lookup index=" << index
             << " thread=" << GetCurrentThreadId()
             << " caller_rva=0x" << std::hex << std::uppercase
             << caller_rva << std::dec
             << " creature_id=" << creature_id_hex(creature_id)
             << " matched=" << (row != nullptr ? 1 : 0)
             << " filename=" << std::quoted(filename)
             << " extra_filename=" << std::quoted(extra_filename);
        append_log(g_bridge_module, line.str());
    }
    return row;
}

extern "C" std::uint32_t* __fastcall spawn_individual_detour(
    std::uint8_t* ecosystem, std::uint32_t* output, std::uint64_t* guid,
    std::int32_t unknown4, std::uint32_t type, std::uint32_t role,
    std::uint8_t unknown7, const std::uint64_t* creature_id, void* routine,
    std::int32_t move_area, void* matrix, std::uint32_t resource1,
    std::uint32_t resource2, float scale, std::int32_t unknown15,
    std::uint8_t unknown16, float unknown17, float unknown18,
    std::uint8_t unknown19, std::uint8_t unknown20, std::int32_t unknown21,
    std::uint8_t unknown22, void* player_data) {
    const std::uintptr_t caller_rva = caller_rva_from_return_address(
        _ReturnAddress());
    std::uint32_t output_before = 0;
    if (output != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(output), sizeof(output_before))) {
        std::memcpy(&output_before, output, sizeof(output_before));
    }
    const std::string requested_id = creature_id_hex(creature_id);
    const SpawnIndividualFunction original = g_spawn_individual_original;
    std::uint32_t* result = original == nullptr ? output : original(
        ecosystem, output, guid, unknown4, type, role, unknown7, creature_id,
        routine, move_area, matrix, resource1, resource2, scale, unknown15,
        unknown16, unknown17, unknown18, unknown19, unknown20, unknown21,
        unknown22, player_data);
    std::uint32_t output_after = 0;
    if (output != nullptr && readable_range(
            reinterpret_cast<std::uintptr_t>(output), sizeof(output_after))) {
        std::memcpy(&output_after, output, sizeof(output_after));
    }
    const LONG index = InterlockedIncrement(&g_spawn_individual_diagnostic_count);
    if (index <= 256) {
        std::uint64_t guid_value = 0;
        if (guid != nullptr && readable_range(
                reinterpret_cast<std::uintptr_t>(guid), sizeof(guid_value))) {
            std::memcpy(&guid_value, guid, sizeof(guid_value));
        }
        std::ostringstream line;
        line << "creature-spawn-individual index=" << index
             << " thread=" << GetCurrentThreadId()
             << " caller_rva=0x" << std::hex << std::uppercase
             << caller_rva
             << " guid=0x" << std::setw(16) << std::setfill('0') << guid_value
             << std::dec << std::setfill(' ')
             << " creature_id=" << requested_id
             << " type=" << type << " role=" << role
             << " scale=" << scale
             << " output_before=" << output_before
             << " output_after=" << output_after
             << " returned=" << (result != nullptr ? 1 : 0);
        append_log(g_bridge_module, line.str());
    }
    return result;
}
#endif

char descriptor_recursive_detour_impl(
    std::uint32_t callsite_kind,
    std::uintptr_t caller_return_address,
    void* descriptor_output,
    void* resource,
    const void* primary_seed,
    const void* secondary_seed,
    const void* filter_a,
    const void* filter_b,
    std::uintptr_t extra) {
    const DescriptorRecursiveFunction original = g_descriptor_recursive_original;
    const char result = original == nullptr ? 0 : original(
        descriptor_output, resource, primary_seed, secondary_seed,
        filter_a, filter_b, extra);
    capture_descriptor_call(
        callsite_kind, descriptor_output, resource, primary_seed, secondary_seed,
        filter_a, filter_b);
    trace_descriptor_result(
        callsite_kind, caller_return_address, descriptor_output, resource, primary_seed,
        secondary_seed, filter_a, filter_b);
    return result;
}

extern "C" char __fastcall descriptor_recursive_detour_0(
    void* output, void* resource, const void* primary, const void* secondary,
    const void* filter_a, const void* filter_b, std::uintptr_t extra) {
    return descriptor_recursive_detour_impl(
        0, 0, output, resource, primary, secondary, filter_a, filter_b, extra);
}

extern "C" char __fastcall descriptor_recursive_detour_1(
    void* output, void* resource, const void* primary, const void* secondary,
    const void* filter_a, const void* filter_b, std::uintptr_t extra) {
    return descriptor_recursive_detour_impl(
        1, 0, output, resource, primary, secondary, filter_a, filter_b, extra);
}

extern "C" char __fastcall descriptor_recursive_detour_2(
    void* output, void* resource, const void* primary, const void* secondary,
    const void* filter_a, const void* filter_b, std::uintptr_t extra) {
    return descriptor_recursive_detour_impl(
        2, 0, output, resource, primary, secondary, filter_a, filter_b, extra);
}

extern "C" char __fastcall descriptor_recursive_entry_detour(
    void* output, void* resource, const void* primary, const void* secondary,
    const void* filter_a, const void* filter_b, std::uintptr_t extra) {
    const auto return_address = reinterpret_cast<std::uintptr_t>(_ReturnAddress());
    std::uint32_t kind = 3;
    for (std::uint32_t index = 0; index < 3; ++index) {
        if (g_descriptor_recursive_calls[index] != nullptr &&
            return_address == reinterpret_cast<std::uintptr_t>(
                g_descriptor_recursive_calls[index] + 5)) {
            kind = index;
            break;
        }
    }
    return descriptor_recursive_detour_impl(
        kind, return_address, output, resource, primary, secondary,
        filter_a, filter_b, extra);
}

extern "C" std::int64_t __fastcall planet_data_cleanup_detour(void* owner) {
    capture_natural_planet_observation(owner);
    auto* output = const_cast<GeneratedPlanetPositions*>(g_active_generation_output);
    if (output != nullptr && g_current_category_rejected &&
        g_current_category_slot >= 0 &&
        g_current_category_slot < static_cast<LONG>(kPlanetPositionCapacity)) {
        auto& semantic = output->semantics[g_current_category_slot];
        semantic.available = true;
        semantic.biome = output->category_stage_biomes[g_current_category_slot];
        semantic.biome_subtype = output->category_stage_subtypes[g_current_category_slot];
        InterlockedIncrement(&g_active_generation_semantic_count);
    } else {
        capture_planet_semantic(owner);
        if (output != nullptr) {
            ++output->full_detail_count;
        }
    }
    g_current_category_slot = -1;
    g_current_category_rejected = false;
    const PlanetDataCleanupFunction original = g_planet_data_cleanup_original;
    return original == nullptr ? 0 : original(owner);
}

extern "C" std::int64_t __fastcall planet_category_stage_detour(
    void* generation_context, void* planet_data, std::uint32_t star_type,
    void* seed_context) {
    const PlanetCategoryStageFunction original = g_planet_category_stage_original;
    const std::int64_t result = original == nullptr
        ? 0 : original(generation_context, planet_data, star_type, seed_context);
    auto* output = const_cast<GeneratedPlanetPositions*>(g_active_generation_output);
    if (!g_public_generation_call || output == nullptr || planet_data == nullptr) {
        return result;
    }
    const std::uint32_t slot = output->category_stage_count++;
    if (slot >= kPlanetPositionCapacity) {
        return result;
    }
    g_current_category_slot = static_cast<LONG>(slot);
    const auto* bytes = static_cast<const std::uint8_t*>(planet_data);
    std::int32_t biome = -1;
    std::int32_t subtype = -1;
    if (!copy_semantic_value(bytes, 0x32B8, biome) ||
        !copy_semantic_value(bytes, 0x32BC, subtype)) {
        return result;
    }
    output->category_stage_biomes[slot] = biome;
    output->category_stage_subtypes[slot] = subtype;
    const bool accepted = !output->category_gate_enabled ||
        (biome == 0 && subtype >= 0 && subtype < 32 &&
         output->category_subtypes[subtype]);
    if (!accepted && g_planet_category_cleanup_thunk != nullptr) {
        output->category_rejected[slot] = true;
        g_current_category_rejected = true;
        auto** return_address = reinterpret_cast<void**>(_AddressOfReturnAddress());
        *return_address = g_planet_category_cleanup_thunk;
    }
    return result;
}

#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
void remember_natural_generation_seeds(void* object, std::uint64_t packed_address) {
    if (object == nullptr) {
        return;
    }
    const auto* object_bytes = static_cast<const std::uint8_t*>(object);
    std::uint32_t normal_count = 0;
    std::uint32_t prime_count = 0;
    if (!readable_range(
            reinterpret_cast<std::uintptr_t>(object_bytes + kPlanetCountOffset),
            sizeof(normal_count) + sizeof(prime_count))) {
        return;
    }
    std::memcpy(&normal_count, object_bytes + kPlanetCountOffset, sizeof(normal_count));
    std::memcpy(&prime_count, object_bytes + kPrimePlanetCountOffset, sizeof(prime_count));
    const std::uint64_t total = static_cast<std::uint64_t>(normal_count) + prime_count;
    if (total == 0 || total > kPlanetPositionCapacity) {
        return;
    }
    std::uintptr_t solar_system_data = 0;
    std::memcpy(
        &solar_system_data, object_bytes + kSolarSystemDataPointerOffset,
        sizeof(solar_system_data));
    const std::uintptr_t inputs =
        solar_system_data + kPlanetGenerationInputsOffset;
    if (solar_system_data == 0 || !readable_range(
            inputs, total * kPlanetGenerationInputStride)) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_recent_natural_seed_mutex);
    for (std::uint64_t slot = 0; slot < total; ++slot) {
        std::uint64_t seed = 0;
        std::memcpy(
            &seed,
            reinterpret_cast<const void*>(
                inputs + slot * kPlanetGenerationInputStride + 0x20),
            sizeof(seed));
        if (seed != 0) {
            g_recent_natural_seeds[seed] = {
                packed_address, static_cast<std::uint32_t>(slot)};
        }
    }
    while (g_recent_natural_seeds.size() > kRecentNaturalSeedLimit) {
        g_recent_natural_seeds.erase(g_recent_natural_seeds.begin());
    }
}

void append_natural_seed_matches(
    std::ostringstream& line, const char* label, const void* memory,
    std::size_t size) {
    if (memory == nullptr || size < sizeof(std::uint64_t) || !readable_range(
            reinterpret_cast<std::uintptr_t>(memory), size)) {
        return;
    }
    std::unordered_map<std::uint64_t, RecentNaturalSeed> seeds;
    {
        std::lock_guard<std::mutex> lock(g_recent_natural_seed_mutex);
        seeds = g_recent_natural_seeds;
    }
    const auto* bytes = static_cast<const std::uint8_t*>(memory);
    std::size_t matches = 0;
    for (std::size_t offset = 0; offset + sizeof(std::uint64_t) <= size;
         offset += alignof(std::uint64_t)) {
        std::uint64_t value = 0;
        std::memcpy(&value, bytes + offset, sizeof(value));
        const auto found = seeds.find(value);
        if (found == seeds.end()) {
            continue;
        }
        line << ' ' << label << "+0x" << std::hex << std::uppercase << offset
             << "=seed:0x" << std::setw(16) << std::setfill('0') << value
             << "/packed:0x" << std::setw(16) << found->second.packed_address
             << std::dec << std::setfill(' ') << "/slot:"
             << found->second.planet_slot;
        if (++matches >= 16) {
            break;
        }
    }
}
#endif

extern "C" std::int64_t __fastcall generate_solar_system_observation_detour(
    void* object, std::uint64_t packed_address, int mode, std::uint8_t option) {
    const GenerateSolarSystemFromAddressObserved original =
        g_generate_solar_system_observed_original;
    if (original == nullptr) {
        return 0;
    }
    if (g_public_generation_call || g_natural_generation_observation.active) {
        return original(object, packed_address, mode, option);
    }

    auto& observation = g_natural_generation_observation;
    observation = {};
    observation.active = true;
    observation.packed_address = packed_address;
    observation.mode = mode;
    const std::int64_t result = original(object, packed_address, mode, option);
    observation.active = false;
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
    remember_natural_generation_seeds(object, packed_address);
#endif

    const LONG log_index = InterlockedIncrement(&g_natural_generation_log_count);
    if (log_index <= 128 && object != nullptr) {
        std::ostringstream line;
        line << "natural-generation packed=0x" << std::hex << std::uppercase
             << std::setw(16) << std::setfill('0') << packed_address << std::dec
             << std::setfill(' ') << " mode=" << mode
             << " option=" << static_cast<unsigned int>(option);
        const auto* object_bytes = static_cast<const std::uint8_t*>(object);
        std::uint32_t normal_count = 0;
        std::uint32_t prime_count = 0;
        if (readable_range(
                reinterpret_cast<std::uintptr_t>(object_bytes + kPlanetCountOffset),
                sizeof(normal_count) + sizeof(prime_count))) {
            std::memcpy(&normal_count, object_bytes + kPlanetCountOffset,
                        sizeof(normal_count));
            std::memcpy(&prime_count, object_bytes + kPrimePlanetCountOffset,
                        sizeof(prime_count));
            line << " counts=" << normal_count << '+' << prime_count;
        }
        const std::uintptr_t solar_system_data =
            readable_range(
                reinterpret_cast<std::uintptr_t>(
                    object_bytes + kSolarSystemDataPointerOffset),
                sizeof(std::uintptr_t))
            ? *reinterpret_cast<const std::uintptr_t*>(
                object_bytes + kSolarSystemDataPointerOffset)
            : 0;
        const std::uint64_t total = static_cast<std::uint64_t>(normal_count) + prime_count;
        if (total <= kPlanetPositionCapacity && solar_system_data != 0 &&
            readable_range(
                solar_system_data + kPlanetGenerationInputsOffset,
                total * kPlanetGenerationInputStride)) {
            line << " input_seeds=[";
            for (std::uint64_t slot = 0; slot < total; ++slot) {
                std::uint64_t seed = 0;
                std::memcpy(
                    &seed,
                    reinterpret_cast<const void*>(
                        solar_system_data + kPlanetGenerationInputsOffset +
                        slot * kPlanetGenerationInputStride + 0x20),
                    sizeof(seed));
                if (slot != 0) line << ',';
                line << "0x" << std::hex << std::uppercase << std::setw(16)
                     << std::setfill('0') << seed << std::dec << std::setfill(' ');
            }
            line << ']';
        }
        line << " cleanup=[";
        for (std::size_t index = 0; index < observation.planet_count; ++index) {
            const auto& planet = observation.planets[index];
            if (index != 0) line << ',';
            line << "{seed:0x" << std::hex << std::uppercase << std::setw(16)
                 << std::setfill('0') << planet.seed << std::dec << std::setfill(' ')
                 << ",index:" << planet.planet_index << ",biome:" << planet.biome
                 << ",subtype:" << planet.biome_subtype << '}';
        }
        line << ']';
        append_log(g_bridge_module, line.str());
    }
    observation = {};
    return result;
}

bool copy_generated_dynamic_array(
    const std::uint8_t* header,
    std::size_t element_size,
    std::vector<std::uint8_t>& output,
    std::uint64_t slot,
    const char* label,
    std::string& failure) {
    std::uint32_t capacity = 0;
    std::uint32_t count = 0;
    std::uintptr_t pointer = 0;
    std::memcpy(&capacity, header, sizeof(capacity));
    std::memcpy(&count, header + sizeof(capacity), sizeof(count));
    std::memcpy(&pointer, header + sizeof(capacity) + sizeof(count), sizeof(pointer));

    output.clear();
    if (count == 0) {
        return true;
    }
    if (count > capacity || count > kGeneratedArrayMaximumCount || pointer == 0) {
        std::ostringstream reason;
        reason << "slot=" << slot << " array=" << label << " capacity=" << capacity
               << " count=" << count << " pointer=" << format_address(pointer);
        failure = reason.str();
        return false;
    }
    const std::size_t byte_count = static_cast<std::size_t>(count) * element_size;
    if (!readable_range(pointer, byte_count)) {
        std::ostringstream reason;
        reason << "slot=" << slot << " array=" << label << " unreadable pointer="
               << format_address(pointer) << " bytes=" << byte_count;
        failure = reason.str();
        return false;
    }
    try {
        output.resize(byte_count);
    } catch (...) {
        output.clear();
        failure = "dynamic array allocation failed";
        return false;
    }
    std::memcpy(output.data(), reinterpret_cast<const void*>(pointer), byte_count);
    return true;
}

bool parse_portal_address(
    std::string address, int& galaxy_index, std::string& normalized,
    std::uint64_t& packed_address) {
    if (address.size() != 12) return false;
    int digits[12] = {};
    for (std::size_t index = 0; index < address.size(); ++index) {
        digits[index] = hex_digit(address[index]);
        if (digits[index] < 0) return false;
        if (address[index] >= 'a' && address[index] <= 'f') {
            address[index] = static_cast<char>(address[index] - 'a' + 'A');
        }
    }
    if (digits[0] < 1 || digits[0] > 6 || galaxy_index < 0 || galaxy_index > 255) {
        return false;
    }
    const std::uint64_t system = static_cast<std::uint64_t>(
        (digits[1] << 8) | (digits[2] << 4) | digits[3]);
    const std::uint64_t y = static_cast<std::uint64_t>((digits[4] << 4) | digits[5]);
    const std::uint64_t z = static_cast<std::uint64_t>(
        (digits[6] << 8) | (digits[7] << 4) | digits[8]);
    const std::uint64_t x = static_cast<std::uint64_t>(
        (digits[9] << 8) | (digits[10] << 4) | digits[11]);
    normalized = address;
    packed_address = x | (z << 12) | (y << 24) |
        (static_cast<std::uint64_t>(galaxy_index) << 32) | (system << 40);
    return true;
}

bool parse_survey_plan(const std::string& json, SurveyPlanOptions& options) {
    bool diagnostic_capture = false;
    if (parse_json_boolean(json, "diagnostic_capture", diagnostic_capture)) {
        options.diagnostic_capture = diagnostic_capture;
    }
    bool appearance_preview_diagnostic = false;
    if (parse_json_boolean(json, "appearance_preview_diagnostic", appearance_preview_diagnostic)) {
        options.appearance_preview_diagnostic = appearance_preview_diagnostic;
    }
    bool object_preview_diagnostic = false;
    if (parse_json_boolean(json, "object_preview_diagnostic", object_preview_diagnostic)) {
        options.object_preview_diagnostic = object_preview_diagnostic;
    }
    std::string plan_schema;
    std::vector<std::int32_t> category_subtypes;
    if (parse_json_string(json, "schema", plan_schema)) {
        if (plan_schema != "stellarry-gnat-runtime-stage-plan-v1") {
            return false;
        }
        if (json.find("\"survey_bounds_v1\"") != std::string::npos) {
            auto& rows = options.survey_bounds.rows;
            if (!parse_json_integer_array(json, "survey_bounds_v1", rows) ||
                rows.size() > 32 * SurveyBounds::width || rows.size() % SurveyBounds::width)
                return false;
        }
        const bool has_category_gate =
            json.find("\"native_category_subtypes\"") != std::string::npos;
        if (has_category_gate) {
            if (!parse_json_integer_array(
                    json, "native_category_subtypes", category_subtypes)) {
                return false;
            }
            if (category_subtypes.size() > 32) {
                return false;
            }
            options.category_gate_enabled = true;
            for (const std::int32_t subtype : category_subtypes) {
                if (subtype < 0 || subtype >= 32) {
                    return false;
                }
                options.category_subtypes[subtype] = true;
            }
        }
        std::string sha256;
        if (parse_json_string(json, "sha256", sha256) && sha256.size() == 64 &&
            std::all_of(sha256.begin(), sha256.end(), [](char value) {
                return (value >= '0' && value <= '9') ||
                    (value >= 'A' && value <= 'F') ||
                    (value >= 'a' && value <= 'f');
            })) {
            options.execution_plan_sha256 = sha256;
        } else {
            return false;
        }
    }
    return true;
}

void apply_survey_plan(
    GeneratedPlanetPositions& output, const SurveyPlanOptions& options) {
    output.diagnostic_capture = options.diagnostic_capture;
    output.appearance_preview_diagnostic = options.appearance_preview_diagnostic;
    output.object_preview_diagnostic = options.object_preview_diagnostic;
    output.category_gate_enabled = options.category_gate_enabled;
    std::memcpy(output.category_subtypes, options.category_subtypes,
                sizeof(output.category_subtypes));
    output.execution_plan_sha256 = options.execution_plan_sha256;
    output.survey_bounds = options.survey_bounds;
}

bool parse_planet_positions_request(
    const std::string& json, GeneratedPlanetPositions& output) {
    std::string address;
    std::int32_t galaxy = 0;
    if (!parse_json_string(json, "portal", address) || address.size() != 12 ||
        !parse_json_integer(json, "galaxy_index", galaxy) || galaxy < 0 || galaxy > 255) {
        return false;
    }
    std::string normalized;
    std::uint64_t packed_address = 0;
    if (!parse_portal_address(address, galaxy, normalized, packed_address)) {
        return false;
    }
    SurveyPlanOptions plan;
    if (!parse_survey_plan(json, plan)) {
        return false;
    }
    output.portal = normalized;
    output.galaxy = galaxy;
    output.packed_address = packed_address;
    apply_survey_plan(output, plan);
    return true;
}

bool parse_planet_positions_batch_request(
    const std::string& json, std::string& batch_id, std::int32_t& galaxy,
    std::vector<std::string>& portals, SurveyPlanOptions& plan) {
    if (!parse_json_string(json, "batch_id", batch_id) || batch_id.empty() ||
        batch_id.size() > 96 ||
        !parse_json_integer(json, "galaxy_index", galaxy) ||
        galaxy < 0 || galaxy > 255 ||
        !parse_json_string_array(json, "portals", portals) ||
        portals.empty() || portals.size() > 8 ||
        !parse_survey_plan(json, plan)) {
        return false;
    }
    for (std::string& portal : portals) {
        std::string normalized;
        std::uint64_t packed = 0;
        if (!parse_portal_address(portal, galaxy, normalized, packed) ||
            normalized != portal) {
            return false;
        }
    }
    return true;
}

bool write_text_atomic(const std::wstring& path, const std::string& text) {
    const std::wstring temporary = path + L".tmp";
    {
        std::ofstream output(temporary, std::ios::binary | std::ios::trunc);
        if (!output) {
            return false;
        }
        output.write(text.data(), static_cast<std::streamsize>(text.size()));
        if (!output) {
            return false;
        }
    }
    if (!MoveFileExW(
            temporary.c_str(), path.c_str(),
            MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(temporary.c_str());
        return false;
    }
    return true;
}

#if STELLARRY_GNAT_NMS_CURRENT
std::uintptr_t relative_target(const std::uint8_t* instruction, std::size_t displacement_offset,
                               std::size_t instruction_size) {
    std::int32_t displacement = 0;
    std::memcpy(&displacement, instruction + displacement_offset, sizeof(displacement));
    return reinterpret_cast<std::uintptr_t>(instruction + instruction_size) + displacement;
}

bool parse_discovery_request(const std::string& json, PendingDiscoveryQuery& query,
                             std::uint64_t& packed) {
    std::string portal;
    std::int32_t galaxy = 0;
    if (!parse_json_string(json, "system_portal", portal) || portal.size() != 12 ||
        !parse_json_integer(json, "galaxy_index", galaxy) || galaxy < 0 || galaxy > 255) {
        return false;
    }
    int digits[12] = {};
    for (std::size_t index = 0; index < portal.size(); ++index) {
        digits[index] = hex_digit(portal[index]);
        if (digits[index] < 0) return false;
        if (portal[index] >= 'a' && portal[index] <= 'f') {
            portal[index] = static_cast<char>(portal[index] - 'a' + 'A');
        }
    }
    if (digits[0] > 6) return false;
    parse_json_string(json, "request_id", query.request_id);
    if (query.request_id.empty()) return false;
    if (digits[0] != 0) {
        std::string seed;
        if (!parse_json_string(json, "planet_seed", seed) || seed.empty() ||
            !parse_json_integer(json, "planet_variant", query.planet_variant) ||
            !parse_json_integer(json, "planet_class", query.planet_class)) return false;
        char* end = nullptr;
        query.planet_seed = std::strtoull(seed.c_str(), &end, 0);
        if (end == seed.c_str() || *end != '\0' ||
            query.planet_variant < 0 || query.planet_class < 0) return false;
    }
    const std::uint64_t system = static_cast<std::uint64_t>(
        (digits[1] << 8) | (digits[2] << 4) | digits[3]);
    const std::uint64_t y = static_cast<std::uint64_t>((digits[4] << 4) | digits[5]);
    const std::uint64_t z = static_cast<std::uint64_t>(
        (digits[6] << 8) | (digits[7] << 4) | digits[8]);
    const std::uint64_t x = static_cast<std::uint64_t>(
        (digits[9] << 8) | (digits[10] << 4) | digits[11]);
    packed = x | (z << 12) | (y << 24) |
        (static_cast<std::uint64_t>(galaxy) << 32) | (system << 40) |
        (static_cast<std::uint64_t>(digits[0]) << 52);
    query.portal = portal;
    query.galaxy = galaxy;
    query.requested_tick = GetTickCount64();
    return true;
}

std::wstring discovery_response_path(HMODULE bridge_module, const PendingDiscoveryQuery& query) {
    std::wostringstream name;
    name << std::setw(3) << std::setfill(L'0') << query.galaxy << L"_";
    for (char value : query.portal) name << static_cast<wchar_t>(value);
    name << L".json";
    const std::wstring directory = discovery_directory(
        bridge_module, kDiscoveryResponseDirectory);
    CreateDirectoryW(directory.c_str(), nullptr);
    return directory + L"\\" + name.str();
}

void write_discovery_result(HMODULE bridge_module, const CompletedDiscoveryQuery& result) {
    FILETIME filetime = {};
    GetSystemTimeAsFileTime(&filetime);
    ULARGE_INTEGER timestamp = {};
    timestamp.LowPart = filetime.dwLowDateTime;
    timestamp.HighPart = filetime.dwHighDateTime;
    constexpr std::uint64_t unix_epoch_100ns = 116444736000000000ULL;
    const std::uint64_t checked_at_ns =
        (timestamp.QuadPart - unix_epoch_100ns) * 100ULL;
    std::ostringstream json;
    json << "{\"schema_version\":2,\"system_portal\":\""
         << result.query.portal << "\",\"galaxy_index\":" << result.query.galaxy
         << ",\"status\":\"" << result.status << "\",\"query_state\":\""
         << result.query_state << "\",\"checked_at_ns\":"
         << checked_at_ns << ",\"request_id\":\"" << result.query.request_id
         << "\",\"evidence\":\"NATIVE_DISCOVERY_UI_RECORD\"}";
    write_text_atomic(discovery_response_path(bridge_module, result.query), json.str());
}

// Read the same record and status function used by the game's Discovery UI.
// No network-success callback is an upload flag. No discovery callbacks are hooked.
bool install_discovery_query(HMODULE bridge_module, HMODULE executable) {
    if (g_discovery_ui_status != nullptr) return true;
    const auto status = scan_executable_function_entry(executable,
        "48 89 5C 24 ? 48 89 74 24 ? 57 48 83 EC 20 48 8B F1 4C 8D 44 24");
    const auto lookup = scan_executable_function_entry(executable,
        "48 89 5C 24 ? 48 89 6C 24 ? 48 89 74 24 ? 57 41 54 41 55 41 56 41 57 48 83 EC 20 4C 8B E9 4D 8B E0");
    const auto planet = scan_executable_text(executable, "33 C0 41 83 F9 02");
    const auto system = scan_executable_text(executable, kDiscoveryRequestInitialise);
    if (status.count != 1 || lookup.count != 1 || planet.count != 1 ||
        system.count != 1) {
        append_log(bridge_module, "Discovery UI resolver unavailable");
        return false;
    }
    const auto* entry = reinterpret_cast<const std::uint8_t*>(status.address);
    // Verified native instruction chain: RIP manager, add record offset, call lookup.
    if (entry[0x17] != 0x48 || entry[0x18] != 0x8B || entry[0x19] != 0x0D ||
        entry[0x20] != 0x48 || entry[0x21] != 0x81 || entry[0x22] != 0xC1 ||
        entry[0x2F] != 0xE8 ||
        relative_target(entry + 0x2F, 1, 5) != lookup.address) return false;
    g_discovery_ui_manager_slot = relative_target(entry + 0x17, 3, 7);
    std::memcpy(&g_discovery_record_offset, entry + 0x23,
                sizeof(g_discovery_record_offset));
    g_discovery_record_lookup = reinterpret_cast<DiscoveryRecordLookupFunction>(lookup.address);
    g_discovery_planet_key = reinterpret_cast<DiscoveryPlanetKeyFunction>(planet.address);
    g_discovery_request_initialise =
        reinterpret_cast<DiscoveryRequestInitialiseFunction>(system.address);
    g_discovery_ui_status = reinterpret_cast<DiscoveryUiStatusFunction>(status.address);
    append_log(bridge_module, "Discovery UI record status resolved (read only)");
    return true;
}

bool consume_discovery_request(HMODULE bridge_module) {
    if (g_discovery_ui_status == nullptr) return false;
    const auto directory = discovery_directory(bridge_module, kDiscoveryRequestDirectory);
    CreateDirectoryW(directory.c_str(), nullptr);
    WIN32_FIND_DATAW data = {};
    const HANDLE search = FindFirstFileW((directory + L"\\*.json").c_str(), &data);
    if (search == INVALID_HANDLE_VALUE) return false;
    const auto path = directory + L"\\" + data.cFileName;
    FindClose(search);
    std::string json;
    PendingDiscoveryQuery query;
    std::uint64_t packed = 0;
    const bool valid = read_small_file(path, json) && parse_discovery_request(json, query, packed);
    DeleteFileW(path.c_str());
    if (!valid) return true;
    DiscoveryExactRequest key = {};
    if (query.portal[0] == '0') {
        g_discovery_request_initialise(packed, &key);
    } else {
        g_discovery_planet_key(packed, query.planet_seed, query.planet_variant,
                              query.planet_class, &key);
    }
    CompletedDiscoveryQuery result{query, "PENDING_OR_UNAVAILABLE", "NO_RECORD"};
    if (!readable_range(g_discovery_ui_manager_slot, sizeof(std::uintptr_t))) {
        result.query_state = "UNAVAILABLE";
    } else {
        const auto manager = *reinterpret_cast<const std::uintptr_t*>(g_discovery_ui_manager_slot);
        void* record = nullptr;
        if (manager != 0 && readable_range(manager + g_discovery_record_offset, 8)) {
            const int lookup = g_discovery_record_lookup(
                reinterpret_cast<void*>(manager + g_discovery_record_offset), &key, &record);
            // Keep the exact-key lookup as the upload guard: the native status
            // function can report UploadedOther for a null record.  Still read
            // the status for a missing record so a definite native
            // NOT_UPLOADED result is not downgraded to an endless NO_RECORD.
            if (lookup > 0) {
                const int state = g_discovery_ui_status(&key);
                if (state == 1) {
                    result.status = "NOT_UPLOADED";
                    result.query_state = "NATIVE_NOT_UPLOADED";
                } else if (record != nullptr &&
                           readable_range(reinterpret_cast<std::uintptr_t>(record), 64) &&
                           (state == 2 || state == 4)) {
                    result.status = "UPLOADED";
                    result.query_state = state == 2 ? "NATIVE_UPLOADED_OTHER" : "NATIVE_UPLOADED";
                } else {
                    // State 3 is still in the upload queue, not a confirmed upload.
                    result.query_state = "UPLOAD_PENDING";
                }
            }
        }
    }
    write_discovery_result(bridge_module, result);
    return true;
}

void expire_discovery_requests(HMODULE) {}
#else
bool install_discovery_query(HMODULE, HMODULE) { return false; }
bool consume_discovery_request(HMODULE) { return false; }
void expire_discovery_requests(HMODULE) {}
#endif

bool resolve_planet_positions_generator(HMODULE bridge_module) {
    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "planet positions resolver failed: NMS module unavailable");
        return false;
    }
    const SignatureMatch constructor = scan_executable_function_entry(
        executable, kSolarSystemObjectConstructor);
    const SignatureMatch generator = scan_executable_function_entry(
        executable, kGenerateSolarSystemFromAddress);
    const SignatureMatch destructor = scan_executable_function_entry(
        executable, kSolarSystemObjectDestructor);
#if STELLARRY_GNAT_NMS_CURRENT
    const SignatureMatch sun_count = scan_executable_function_entry(executable, kSystemSunCount);
    const SignatureMatch name_generator = scan_executable_function_entry(
        executable, kSystemNameGenerator);
    const SignatureMatch name_callsite = scan_executable_text_call(
        executable, kProceduralNameCallSite, 0);
    const SignatureMatch galaxy_name_generator = scan_executable_function_entry(
        executable, kGalaxyNameGenerator);
#endif
    if (constructor.count != 1 || generator.count != 1 || destructor.count != 1 ||
        constructor.address == 0 || generator.address == 0 || destructor.address == 0
#if STELLARRY_GNAT_NMS_CURRENT
        || sun_count.count != 1 || sun_count.address == 0
        || name_generator.count != 1 || name_generator.address == 0
        || name_callsite.count != 1 || name_callsite.address == 0
        || galaxy_name_generator.count != 1 || galaxy_name_generator.address == 0
#endif
    ) {
        std::ostringstream line;
        line << "planet positions resolver failed: non-unique anchors constructor="
             << constructor.count << " generator=" << generator.count
             << " destructor=" << destructor.count;
#if STELLARRY_GNAT_NMS_CURRENT
        line << " sun_count=" << sun_count.count
             << " name_generator=" << name_generator.count
             << " name_callsite=" << name_callsite.count
             << " galaxy_name_generator=" << galaxy_name_generator.count;
#endif
        append_log(bridge_module, line.str());
        return false;
    }
    g_solar_system_constructor = reinterpret_cast<SolarSystemObjectConstructor>(
        constructor.address);
    g_generate_solar_system = reinterpret_cast<GenerateSolarSystemFromAddress>(
        generator.address);
    g_solar_system_destructor = reinterpret_cast<SolarSystemObjectDestructor>(
        destructor.address);
#if STELLARRY_GNAT_NMS_CURRENT
    g_system_sun_count = reinterpret_cast<SystemSunCountFunction>(sun_count.address);
    const auto* name_callsite_bytes = reinterpret_cast<const std::uint8_t*>(
        name_callsite.signature_address);
    // The per-planet call-site is used to locate the shared name-context root.
    // Its callee is a planet-name helper, not kSystemNameGenerator; requiring
    // those unrelated entries to be equal breaks every current build.
    std::uint32_t name_context_offset = 0;
    std::memcpy(&name_context_offset, name_callsite_bytes + 14,
                sizeof(name_context_offset));
    if (name_context_offset < 0x100 || name_context_offset > 0x10000 ||
        name_context_offset % sizeof(std::uintptr_t) != 0) {
        append_log(bridge_module, "planet positions resolver failed: invalid name-context displacement");
        g_solar_system_constructor = nullptr;
        g_generate_solar_system = nullptr;
        g_solar_system_destructor = nullptr;
        g_system_sun_count = nullptr;
        return false;
    }
    g_name_context_offset = name_context_offset;
    std::int32_t name_root_displacement = 0;
    std::memcpy(&name_root_displacement, name_callsite_bytes + 3,
                sizeof(name_root_displacement));
    g_name_generator_root_slot = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(name_callsite.address + 7) +
        name_root_displacement);
    if (!readable_range(g_name_generator_root_slot, sizeof(std::uintptr_t))) {
        append_log(bridge_module,
            "planet positions resolver failed: name-root anchor unreadable");
        g_solar_system_constructor = nullptr;
        g_generate_solar_system = nullptr;
        g_solar_system_destructor = nullptr;
        g_system_sun_count = nullptr;
        g_name_generator_root_slot = 0;
        return false;
    }
    g_system_name_generator =
        reinterpret_cast<SystemNameGeneratorFunction>(name_generator.address);
    g_galaxy_name_generator =
        reinterpret_cast<GalaxyNameGeneratorFunction>(galaxy_name_generator.address);
    // The native selector calculates the coordinate-derived count first, then
    // applies live current-system/debug overrides. Resolve its two data-table
    // thresholds so standalone generation can retain the unpolluted value.
    g_system_sun_threshold_a = resolve_rip_float(sun_count.address + 0x1A, 4, 8);
    g_system_sun_threshold_b = resolve_rip_float(sun_count.address + 0x22, 4, 8);
    if (g_system_sun_threshold_a == nullptr || g_system_sun_threshold_b == nullptr) {
        append_log(bridge_module, "planet positions resolver failed: sun-count thresholds unreadable");
        g_solar_system_constructor = nullptr;
        g_generate_solar_system = nullptr;
        g_solar_system_destructor = nullptr;
        g_system_sun_count = nullptr;
        g_system_name_generator = nullptr;
        g_galaxy_name_generator = nullptr;
        g_name_generator_root_slot = 0;
        return false;
    }
#endif
    if (!install_natural_generation_capture(bridge_module, executable) ||
        !install_planet_category_gate(bridge_module, executable) ||
        !install_planet_data_capture(bridge_module, executable) ||
        !install_grass_palette_capture(bridge_module, executable) ||
        !install_grass_alt_palette_capture(bridge_module, executable) ||
        !install_water_selection_capture(bridge_module, executable) ||
        !install_descriptor_capture(bridge_module, executable) ||
        !install_load_model_capture(bridge_module, executable) ||
        !install_descriptor_context_capture(bridge_module, executable)
#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
        || !install_descriptor_selector_capture(bridge_module, executable)
        || !install_descriptor_request_capture(bridge_module, executable)
        || !install_descriptor_batch_capture(bridge_module, executable)
        || !install_creature_runtime_capture(bridge_module, executable)
#endif
    ) {
        g_solar_system_constructor = nullptr;
        g_generate_solar_system = nullptr;
        g_solar_system_destructor = nullptr;
        g_system_sun_count = nullptr;
        g_system_name_generator = nullptr;
        g_galaxy_name_generator = nullptr;
        g_name_generator_root_slot = 0;
        g_system_sun_threshold_a = nullptr;
        g_system_sun_threshold_b = nullptr;
        return false;
    }
    std::ostringstream line;
    line << "planet positions generator resolved; constructor="
         << format_address(constructor.address) << " generator="
         << format_address(generator.address) << " destructor="
         << format_address(destructor.address);
#if STELLARRY_GNAT_NMS_CURRENT
    line << " sun_count=" << format_address(sun_count.address)
         << " name_generator=" << format_address(name_generator.address)
         << " name_root_slot=" << format_address(g_name_generator_root_slot)
         << " galaxy_name_generator=" << format_address(galaxy_name_generator.address);
#endif
    append_log(bridge_module, line.str());
    return true;
}

bool generate_planet_positions_native(
    GeneratedPlanetPositions& output,
    std::string& failure) {
    if (g_solar_system_constructor == nullptr || g_generate_solar_system == nullptr ||
        g_solar_system_destructor == nullptr
#if STELLARRY_GNAT_NMS_CURRENT
        || g_system_sun_count == nullptr
#endif
    ) {
        failure = "native functions unavailable";
        return false;
    }
    alignas(16) std::uint8_t object[kSolarSystemObjectSize] = {};
    g_solar_system_constructor(object);
    // Mode 1 runs the game's standalone full-planet path. It owns and releases
    // the temporary GcPlanetData used by each slot, then commits a 0x170 result
    // record into the cGcSolarSystem object at +0x280 + slot * 0x170.
    InterlockedExchange(&g_active_generation_semantic_count, 0);
    InterlockedExchange(&g_active_generation_water_count, 0);
    InterlockedExchange(&g_active_generation_grass_count, 0);
    InterlockedExchange(&g_active_generation_grass_alt_count, 0);
    g_current_category_slot = -1;
    g_current_category_rejected = false;
    output.category_stage_count = 0;
    output.full_detail_count = 0;
    g_active_generation_output = &output;
    g_public_generation_call = true;
    const ULONGLONG game_call_started = GetTickCount64();
    g_generate_solar_system(object, output.packed_address, 1);
    output.game_call_ms = GetTickCount64() - game_call_started;
    g_public_generation_call = false;
    g_active_generation_output = nullptr;
    const ULONGLONG post_game_started = GetTickCount64();
#if STELLARRY_GNAT_NMS_CURRENT
    if (g_galaxy_name_generator != nullptr) {
        char alternate_name[129] = {};
        g_galaxy_name_generator(
            output.galaxy, false, output.galaxy_name, alternate_name);
    }
#endif
    const auto solar_system_data = *reinterpret_cast<std::uintptr_t*>(
        object + kSolarSystemDataPointerOffset);
    bool valid = readable_range(solar_system_data, kPlanetPositionsOffset);
    if (!valid) {
        failure = "solar system data unreadable";
    }
    if (valid) {
#if STELLARRY_GNAT_NMS_CURRENT
        const auto generated_sun_count = generated_system_sun_count(
            reinterpret_cast<void*>(solar_system_data));
        const auto native_sun_count = g_system_sun_count(
            reinterpret_cast<void*>(solar_system_data));
        if (generated_sun_count < 1 || generated_sun_count > 3 ||
            native_sun_count < 1 || native_sun_count > 3) {
            valid = false;
            failure = "native system sun count outside 1..3";
        } else {
            output.system_sun_count = generated_sun_count;
            output.system_sun_count_runtime_final =
                static_cast<std::int32_t>(native_sun_count);
            output.system_sun_count_context_override =
                generated_sun_count != native_sun_count;
        }
#endif
    }
    if (valid) {
        std::memcpy(
            &output.planet_count,
            object + kPlanetCountOffset,
            sizeof(output.planet_count));
        std::memcpy(
            &output.prime_planet_count,
            object + kPrimePlanetCountOffset,
            sizeof(output.prime_planet_count));
        const std::uint64_t total = static_cast<std::uint64_t>(output.planet_count) +
            output.prime_planet_count;
        const LONG semantic_count = InterlockedCompareExchange(
            &g_active_generation_semantic_count, 0, 0);
        const LONG grass_count = InterlockedCompareExchange(
            &g_active_generation_grass_count, 0, 0);
        const LONG grass_alt_count = InterlockedCompareExchange(
            &g_active_generation_grass_alt_count, 0, 0);
        const LONG expected_full = output.category_gate_enabled
            ? static_cast<LONG>(output.full_detail_count)
            : static_cast<LONG>(total);
        valid = total <= kPlanetPositionCapacity &&
            output.category_stage_count == total &&
            semantic_count == static_cast<LONG>(total) &&
            grass_count == expected_full &&
            grass_alt_count == expected_full &&
            readable_range(
            solar_system_data + kPlanetPositionsOffset, sizeof(output.positions)) &&
            readable_range(
                solar_system_data + kPlanetGenerationInputsOffset,
                total * kPlanetGenerationInputStride) &&
            readable_range(solar_system_data + kSolarSystemConflictOffset,
                           sizeof(output.conflict_level));
        if (!valid) {
            std::ostringstream reason;
            reason << "invalid result ranges planet_count=" << output.planet_count
                   << " prime_planet_count=" << output.prime_planet_count
                   << " total=" << total
                   << " category_stage_count=" << output.category_stage_count
                   << " full_detail_count=" << output.full_detail_count
                   << " semantic_count=" << semantic_count
                   << " grass_count=" << grass_count
                   << " grass_alt_count=" << grass_alt_count;
            failure = reason.str();
        }
        if (valid) {
            if (output.diagnostic_capture && readable_range(
                    solar_system_data, kSolarSystemDataSnapshotSize)) {
                const auto* snapshot = reinterpret_cast<const std::uint8_t*>(
                    solar_system_data);
                output.diagnostic_solar_system_data.assign(
                    snapshot, snapshot + kSolarSystemDataSnapshotSize);
            }
            std::memcpy(
                &output.conflict_level,
                reinterpret_cast<const void*>(
                    solar_system_data + kSolarSystemConflictOffset),
                sizeof(output.conflict_level));
            std::memcpy(
                output.positions,
                reinterpret_cast<const void*>(solar_system_data + kPlanetPositionsOffset),
                sizeof(output.positions));
            const std::size_t layout_shift = STELLARRY_GNAT_NMS_CURRENT ? 0x2E0 : 0;
            std::memcpy(&output.system_seed,
                reinterpret_cast<const void*>(solar_system_data + 0x21A0 + layout_shift),
                sizeof(output.system_seed));
            std::memcpy(&output.system_seed_enabled,
                reinterpret_cast<const void*>(solar_system_data + 0x21A8 + layout_shift),
                sizeof(output.system_seed_enabled));
            std::memcpy(&output.trading_class,
                reinterpret_cast<const void*>(solar_system_data + 0x2240 + layout_shift),
                sizeof(output.trading_class));
            std::memcpy(&output.wealth_class,
                reinterpret_cast<const void*>(solar_system_data + 0x2244 + layout_shift),
                sizeof(output.wealth_class));
            std::memcpy(&output.system_class,
                reinterpret_cast<const void*>(solar_system_data + 0x224C + layout_shift),
                sizeof(output.system_class));
            std::memcpy(&output.system_race,
                reinterpret_cast<const void*>(solar_system_data + 0x2254 + layout_shift),
                sizeof(output.system_race));
            std::memcpy(&output.system_screen_filter,
                reinterpret_cast<const void*>(solar_system_data + 0x226C + layout_shift),
                sizeof(output.system_screen_filter));
            std::memcpy(&output.system_star_type,
                reinterpret_cast<const void*>(solar_system_data + 0x2270 + layout_shift),
                sizeof(output.system_star_type));
            // GcSolarSystemData.Sky is a GcSpaceSkyProperties. Keep the
            // selected table and index as direct Runtime facts; the final
            // colour arrays alone cannot prove which table entry produced
            // them.
            // When every planet is rejected at the category boundary, the game
            // intentionally never reaches the system visual-detail commit fed by
            // a completed planet.  Treat that state as unavailable instead of
            // validating bytes which the native path did not initialise.
            output.system_visual_detail_available = output.full_detail_count != 0;
            if (output.system_visual_detail_available) {
                constexpr std::size_t kSpaceSkyOffset = 0x1D40;
                constexpr std::size_t kSpaceSkyColourIndexOffset = 0x20;
                constexpr std::size_t kSpaceSkyColourSetOffset = 0x24;
                const std::size_t current_space_sky_offset =
                    kSpaceSkyOffset + layout_shift;
                std::memcpy(&output.space_sky_colour_index,
                    reinterpret_cast<const void*>(
                        solar_system_data + current_space_sky_offset +
                        kSpaceSkyColourIndexOffset),
                    sizeof(output.space_sky_colour_index));
                std::memcpy(&output.space_sky_colour_set,
                    reinterpret_cast<const void*>(
                        solar_system_data + current_space_sky_offset +
                        kSpaceSkyColourSetOffset),
                    sizeof(output.space_sky_colour_set));
                if (output.space_sky_colour_set < 0 || output.space_sky_colour_set > 1 ||
                    output.space_sky_colour_index < 0 ||
                    (output.space_sky_colour_set == 0 && output.space_sky_colour_index >= 10) ||
                    (output.space_sky_colour_set == 1 && output.space_sky_colour_index >= 48)) {
                    valid = false;
                    failure = "native space-sky colour selection outside table bounds";
                }
            }
            copy_fixed_runtime_string(
                reinterpret_cast<const std::uint8_t*>(solar_system_data + 0x2274 + layout_shift),
                output.system_name);
#if STELLARRY_GNAT_NMS_CURRENT
            const auto name_root = *reinterpret_cast<const std::uintptr_t*>(
                g_name_generator_root_slot);
            const std::size_t kNameContextOffset = g_name_context_offset;
            if (g_system_name_generator != nullptr &&
                readable_range(name_root + kNameContextOffset, sizeof(std::uintptr_t))) {
                // output.packed_address has the exact native current-address
                // packer layout used as the %SYSTEM% seed. Generate after the
                // structure copy because this standalone path leaves the
                // embedded display-name field empty.
                g_system_name_generator(
                    reinterpret_cast<void*>(name_root + kNameContextOffset),
                    output.packed_address,
                    output.system_name,
                    nullptr);
            }
#endif
            if (output.system_visual_detail_available) {
                for (std::size_t palette = 0; palette < kPlanetPaletteCount; ++palette) {
                    std::memcpy(
                        output.system_palette_colours[palette],
                        reinterpret_cast<const void*>(solar_system_data + palette * 0x70),
                        sizeof(output.system_palette_colours[palette]));
                    std::memcpy(
                        output.system_palette_colour_indices[palette],
                        reinterpret_cast<const void*>(
                            solar_system_data + palette * 0x70 + 0x50),
                        sizeof(output.system_palette_colour_indices[palette]));
                }
            }
            for (std::uint64_t slot = 0; slot < total; ++slot) {
                const auto* record = reinterpret_cast<const std::uint8_t*>(
                    object + kGeneratedPlanetRecordOffset +
                    slot * kGeneratedPlanetRecordStride);
                const auto generation_input =
                    solar_system_data + kPlanetGenerationInputsOffset +
                    slot * kPlanetGenerationInputStride;
                std::memcpy(
                    &output.planet_sizes[slot],
                    reinterpret_cast<const void*>(
                        generation_input + kPlanetSizeInGenerationInputOffset),
                    sizeof(output.planet_sizes[slot]));
                std::memcpy(&output.planet_input_seeds[slot],
                    reinterpret_cast<const void*>(generation_input + 0x20),
                    sizeof(output.planet_input_seeds[slot]));
                std::memcpy(&output.planet_input_classes[slot],
                    reinterpret_cast<const void*>(generation_input + 0x38),
                    sizeof(output.planet_input_classes[slot]));
                std::memcpy(&output.planet_input_discovery_variants[slot],
                    reinterpret_cast<const void*>(generation_input + 0x30),
                    sizeof(output.planet_input_discovery_variants[slot]));
                std::memcpy(&output.planet_input_star_types[slot],
                    reinterpret_cast<const void*>(generation_input + 0x48),
                    sizeof(output.planet_input_star_types[slot]));
                std::memcpy(&output.planet_force_continents[slot],
                    reinterpret_cast<const void*>(generation_input + 0x4C),
                    sizeof(output.planet_force_continents[slot]));
                std::memcpy(
                    &output.planet_has_rings[slot],
                    reinterpret_cast<const void*>(
                        generation_input + kHasRingsInGenerationInputOffset),
                    sizeof(output.planet_has_rings[slot]));
                std::memcpy(
                    &output.planet_in_pirate_system[slot],
                    reinterpret_cast<const void*>(
                        generation_input + kPirateSystemInGenerationInputOffset),
                    sizeof(output.planet_in_pirate_system[slot]));
                std::memcpy(
                    &output.planet_is_prime[slot],
                    reinterpret_cast<const void*>(
                        generation_input + kPrimeInGenerationInputOffset),
                    sizeof(output.planet_is_prime[slot]));
                if (output.category_rejected[slot] || output.semantics[slot].score_rejected) {
                    std::memset(output.planet_records[slot], 0,
                                kGeneratedPlanetRecordStride);
                    output.planet_arrays_20[slot].clear();
                    output.planet_arrays_10[slot].clear();
                    continue;
                }
                std::memcpy(
                    output.planet_records[slot],
                    record,
                    kGeneratedPlanetRecordStride);
                valid = copy_generated_dynamic_array(
                    record + kGeneratedArray20HeaderOffset,
                    kGeneratedArray20ElementSize,
                    output.planet_arrays_20[slot], slot, "20", failure) &&
                    copy_generated_dynamic_array(
                        record + kGeneratedArray10HeaderOffset,
                        kGeneratedArray10ElementSize,
                        output.planet_arrays_10[slot], slot, "10", failure);
                if (!valid) {
                    break;
                }
                std::memset(
                    output.planet_records[slot] + kGeneratedArray20HeaderOffset,
                    0,
                    kGeneratedArrayHeaderSize * 2);
            }
            if (valid) {
                merge_cached_descriptor_calls(output, total);
            }
        }
    }
    g_solar_system_destructor(object);
    output.post_game_ms = GetTickCount64() - post_game_started;
    return valid;
}

void write_runtime_string_json(
    std::ostringstream& json, const char* value, std::size_t maximum_length) {
    json << '"';
    for (std::size_t index = 0; index < maximum_length && value[index] != '\0'; ++index) {
        const unsigned char character = static_cast<unsigned char>(value[index]);
        if (character == '"' || character == '\\') {
            json << '\\' << static_cast<char>(character);
        } else if (character >= 0x20) {
            json << static_cast<char>(character);
        } else {
            json << "\\u00" << std::hex << std::setw(2) << std::setfill('0')
                 << static_cast<unsigned int>(character) << std::dec << std::setfill(' ');
        }
    }
    json << '"';
}

void write_runtime_identifier_json(std::ostringstream& json, const char* value) {
    write_runtime_string_json(json, value, 16);
}

void write_runtime_std_string_json(
    std::ostringstream& json, const std::string& value) {
    write_runtime_string_json(json, value.c_str(), value.size());
}

void write_colour_table_json(std::ostringstream& json, const float colours[5][4]) {
    json << '[';
    for (std::size_t row = 0; row < 5; ++row) {
        if (row != 0) {
            json << ',';
        }
        json << '[' << colours[row][0] << ',' << colours[row][1] << ','
             << colours[row][2] << ',' << colours[row][3] << ']';
    }
    json << ']';
}

void write_colour_indices_json(
    std::ostringstream& json, const std::int32_t indices[5]) {
    json << '[';
    for (std::size_t index = 0; index < 5; ++index) {
        if (index != 0) {
            json << ',';
        }
        json << indices[index];
    }
    json << ']';
}

void write_byte_vector_hex_json(
    std::ostringstream& json, const std::vector<std::uint8_t>& bytes) {
    json << '"' << std::hex << std::uppercase << std::setfill('0');
    for (const auto byte : bytes) {
        json << std::setw(2) << static_cast<unsigned int>(byte);
    }
    json << std::dec << std::setfill(' ') << '"';
}

std::string planet_positions_json(const GeneratedPlanetPositions& output) {
    const std::uint32_t total = output.planet_count + output.prime_planet_count;
    std::ostringstream json;
    json << std::setprecision(9)
         << "{\"schema_version\":3,\"source\":\"GAME_RUNTIME\"," 
         << "\"nms_version\":\"" << kRuntimeVersion << "\",\"portal\":\"" << output.portal
         << "\",\"galaxy_index\":" << output.galaxy
         << ",\"galaxy_name\":";
    write_runtime_string_json(json, output.galaxy_name, 128);
    json
         << ",\"packed_address\":\"0x" << std::hex << std::uppercase
         << output.packed_address << std::dec << "\",\"planet_count\":"
         << output.planet_count << ",\"prime_planet_count\":"
         << output.prime_planet_count << ",\"conflict_level\":"
         << output.conflict_level << ",\"system_sun_count\":"
         << output.system_sun_count << ",\"system_sun_count_status\":\""
         << (output.system_sun_count >= 1 && output.system_sun_count <= 3
                 ? "CURRENT_GAME_NATIVE_BASE_SELECTION" : "UNAVAILABLE")
         << "\",\"system_sun_count_runtime_final\":"
         << output.system_sun_count_runtime_final
         << ",\"system_sun_count_runtime_status\":\""
         << (output.system_sun_count_runtime_final >= 1 &&
                     output.system_sun_count_runtime_final <= 3
                 ? "CURRENT_GAME_NATIVE_CONTEXT_RESULT" : "UNAVAILABLE")
         << "\",\"system_sun_count_context_override\":"
         << (output.system_sun_count_context_override ? "true" : "false")
         << ",\"system_seed\":\"0x" << std::hex
         << std::uppercase << output.system_seed << std::dec
         << "\",\"system_seed_enabled\":"
         << (output.system_seed_enabled ? "true" : "false")
         << ",\"system_class\":" << output.system_class
         << ",\"system_race\":" << output.system_race
         << ",\"system_star_type\":" << output.system_star_type
         << ",\"system_screen_filter\":" << output.system_screen_filter
         << ",\"trading_class\":" << output.trading_class
         << ",\"wealth_class\":" << output.wealth_class
         << ",\"system_name\":";
    write_runtime_string_json(json, output.system_name, 128);
    json << ",\"diagnostic_capture\":"
         << (output.diagnostic_capture ? "true" : "false");
    json << ",\"appearance_preview_diagnostic\":"
         << (output.appearance_preview_diagnostic ? "true" : "false");
    json << ",\"object_preview_diagnostic\":"
         << (output.object_preview_diagnostic ? "true" : "false");
    json << ",\"execution_plan_sha256\":";
    write_runtime_std_string_json(json, output.execution_plan_sha256);
    json << ",\"native_category_gate\":"
         << (output.category_gate_enabled ? "true" : "false")
         << ",\"category_stage_count\":" << output.category_stage_count
         << ",\"full_detail_count\":" << output.full_detail_count;
    if (output.diagnostic_capture) {
        json << ",\"solar_system_data_snapshot_hex\":";
        write_byte_vector_hex_json(json, output.diagnostic_solar_system_data);
    }
    json << ",\"system_visual_detail_available\":"
         << (output.system_visual_detail_available ? "true" : "false")
         << ",\"space_sky_colour_set_raw\":" << output.space_sky_colour_set
         << ",\"space_sky_colour_set\":\""
         << (output.space_sky_colour_set == 1 ? "Rare" :
             output.space_sky_colour_set == 0 ? "Common" : "Unavailable") << "\""
         << ",\"space_sky_colour_index\":" << output.space_sky_colour_index
         << ",\"system_palettes\":[";
    const std::size_t system_palette_count =
        output.system_visual_detail_available ? kPlanetPaletteCount : 0;
    for (std::size_t palette = 0; palette < system_palette_count; ++palette) {
        if (palette != 0) json << ',';
        json << "{\"index\":" << palette << ",\"colours\":";
        write_colour_table_json(json, output.system_palette_colours[palette]);
        json << ",\"colour_indices\":";
        write_colour_indices_json(json, output.system_palette_colour_indices[palette]);
        json << '}';
    }
    json << "],\"positions\":[";
    for (std::uint32_t slot = 0; slot < total; ++slot) {
        if (slot != 0) {
            json << ',';
        }
        json << "{\"slot\":" << slot << ",\"planet_size\":"
             << output.planet_sizes[slot] << ",\"x\":" << output.positions[slot][0]
             << ",\"y\":" << output.positions[slot][1]
             << ",\"z\":" << output.positions[slot][2]
             << ",\"w\":" << output.positions[slot][3]
             << ",\"has_rings\":"
             << (output.planet_has_rings[slot] ? "true" : "false")
             << ",\"in_pirate_system\":"
             << (output.planet_in_pirate_system[slot] ? "true" : "false")
             << ",\"is_prime\":"
             << (output.planet_is_prime[slot] ? "true" : "false")
             << ",\"force_continents\":"
             << (output.planet_force_continents[slot] ? "true" : "false")
             << ",\"input_planet_seed\":\"0x" << std::hex << std::uppercase
             << output.planet_input_seeds[slot] << std::dec
             << "\",\"input_planet_class\":" << output.planet_input_classes[slot]
             << ",\"input_discovery_variant\":" << output.planet_input_discovery_variants[slot]
             << ",\"input_star_type\":" << output.planet_input_star_types[slot]
             << ",\"runtime_stage\":\""
             << (output.category_rejected[slot] ? "CATEGORY_REJECTED" :
                 output.semantics[slot].score_rejected ? "SCORE_REJECTED" : "FULL_DETAIL")
             << "\",\"full_detail_generated\":"
             << (output.category_rejected[slot] || output.semantics[slot].score_rejected ? "false" : "true");
        if (output.category_rejected[slot]) {
            // A category-stage rejection has no later semantic, Descriptor or
            // generated-record payload.  Return only the facts required to
            // explain and validate that early decision.
            json << ",\"runtime_semantic_available\":true"
                 << ",\"biome\":" << output.category_stage_biomes[slot]
                 << ",\"biome_subtype\":"
                 << output.category_stage_subtypes[slot]
                 << ",\"descriptor_calls\":[]}";
            continue;
        }
        const auto& semantic = output.semantics[slot];
        if (semantic.score_rejected) {
            json << ",\"runtime_semantic_available\":true,\"biome\":" << semantic.biome
                 << ",\"biome_subtype\":" << semantic.biome_subtype
                 << ",\"generation_prime\":" << (semantic.prime ? "true" : "false")
                 << ",\"grass_palette_available\":" << (semantic.grass_palette_available ? "true" : "false")
                 << ",\"grass_alt_palette_available\":" << (semantic.grass_alt_palette_available ? "true" : "false")
                 << ",\"descriptor_calls\":[]}";
            continue;
        }
        json << ",\"runtime_semantic_available\":"
             << (semantic.available ? "true" : "false");
        if (semantic.available) {
            json << ",\"biome\":" << semantic.biome
                 << ",\"biome_subtype\":" << semantic.biome_subtype
                 << ",\"terrain_setting_index\":" << semantic.terrain_setting_index
                 << ",\"planet_seed\":\"0x" << std::hex << std::uppercase
                 << semantic.planet_seed << std::dec
                 << "\",\"planet_seed_enabled\":"
                 << (semantic.planet_seed_enabled ? "true" : "false")
                 << ",\"planet_class\":" << semantic.planet_class
                 << ",\"star_type\":" << semantic.star_type
                 << ",\"planet_index\":" << semantic.planet_index
                 << ",\"resource_level\":" << semantic.resource_level
                 << ",\"building_level\":" << semantic.building_level
                 << ",\"creature_life\":" << semantic.creature_life
                 << ",\"inhabiting_race\":" << semantic.inhabiting_race
                 << ",\"life\":" << semantic.life
                 << ",\"generation_prime\":"
                 << (semantic.prime ? "true" : "false")
                 << ",\"day_colour_index\":" << semantic.day_colour_index
                 << ",\"dusk_colour_index\":" << semantic.dusk_colour_index
                 << ",\"night_colour_index\":" << semantic.night_colour_index
                 << ",\"atmosphere_type\":" << semantic.atmosphere_type
                 << ",\"rainbow_type\":" << semantic.rainbow_type
                 << ",\"screen_filter_index\":" << semantic.screen_filter_index
                 << ",\"storm_screen_filter_index\":"
                 << semantic.storm_screen_filter_index
                 << ",\"storm_frequency\":" << semantic.storm_frequency
                 << ",\"weather_intensity\":" << semantic.weather_intensity
                 << ",\"weather_index\":" << semantic.weather_type
                 << ",\"sea_level\":" << semantic.sea_level
                 << ",\"high_water_active_frequency\":"
                 << semantic.high_water_active_frequency
                 << ",\"water_active_frequency\":"
                 << semantic.water_active_frequency
                 << ",\"force_continental_noise\":"
                 << (semantic.force_continental_noise ? "true" : "false")
                 << ",\"water_selection_available\":"
                 << (semantic.water_selection_available ? "true" : "false")
                 << ",\"water_candidate_count\":"
                 << semantic.water_candidate_count
                 << ",\"water_selected_index\":"
                 << semantic.water_selected_index
                 << ",\"water_selection_weight\":"
                 << semantic.water_selection_weight
                 << ",\"water_selected_record_hex\":\"";
            for (const auto byte : semantic.water_selected_record) {
                json << std::hex << std::uppercase << std::setw(2)
                     << std::setfill('0') << static_cast<unsigned int>(byte);
            }
            json << std::dec << '"'
                 << ",\"sentinel_levels\":[" << semantic.sentinel_levels[0] << ','
                 << semantic.sentinel_levels[1] << ',' << semantic.sentinel_levels[2]
                 << ',' << semantic.sentinel_levels[3] << ']'
                 << ",\"sentinel_standard_level\":" << semantic.sentinel_levels[2]
                 << ",\"water_colour_index\":" << semantic.water_colour_index
                 << ",\"foam_emission_enum\":" << semantic.foam_emission
                 << ",\"water_murkiness\":" << semantic.water_murkiness
                 << ",\"water_emission_enum\":" << semantic.water_emission
                 << ",\"has_sandworms\":"
                 << (semantic.has_sandworms ? "true" : "false")
                 << ",\"has_scrap\":" << (semantic.has_scrap ? "true" : "false")
                 << ",\"in_abandoned_system\":"
                 << (semantic.in_abandoned_system ? "true" : "false")
                 << ",\"in_empty_system\":"
                 << (semantic.in_empty_system ? "true" : "false")
                 << ",\"in_gas_giant_system\":"
                 << (semantic.in_gas_giant_system ? "true" : "false")
                 << ",\"weather_extreme\":"
                 << (semantic.weather_extreme ? "true" : "false")
                 << ",\"special_fauna\":"
                 << (semantic.special_fauna ? "true" : "false")
                 << ",\"hazard_life_support_drain\":[";
            for (std::size_t index = 0; index < 6; ++index) {
                if (index != 0) json << ',';
                json << semantic.hazard_life_support_drain[index];
            }
            json << "],\"hazard_radiation\":[";
            for (std::size_t index = 0; index < 6; ++index) {
                if (index != 0) json << ',';
                json << semantic.hazard_radiation[index];
            }
            json << "],\"hazard_spook_level\":[";
            for (std::size_t index = 0; index < 6; ++index) {
                if (index != 0) json << ',';
                json << semantic.hazard_spook_level[index];
            }
            json << "],\"hazard_temperature\":[";
            for (std::size_t index = 0; index < 6; ++index) {
                if (index != 0) json << ',';
                json << semantic.hazard_temperature[index];
            }
            json << "],\"hazard_toxicity\":[";
            for (std::size_t index = 0; index < 6; ++index) {
                if (index != 0) json << ',';
                json << semantic.hazard_toxicity[index];
            }
            json << "],\"creature_air_file\":";
            write_runtime_std_string_json(json, semantic.creature_air_file);
            json << ",\"creature_cave_file\":";
            write_runtime_std_string_json(json, semantic.creature_cave_file);
            json << ",\"creature_extra_water_file\":";
            write_runtime_std_string_json(json, semantic.creature_extra_water_file);
            json << ",\"creature_land_file\":";
            write_runtime_std_string_json(json, semantic.creature_land_file);
            json << ",\"creature_robot_file\":";
            write_runtime_std_string_json(json, semantic.creature_robot_file);
            json << ",\"creature_water_file\":";
            write_runtime_std_string_json(json, semantic.creature_water_file);
            json << ",\"generation_terrain_file\":";
            write_runtime_std_string_json(json, semantic.generation_terrain_file);
            json << ",\"terrain_file\":";
            write_runtime_std_string_json(json, semantic.terrain_file);
            json << ",\"planet_name\":";
            write_runtime_string_json(json, semantic.name, 128);
            json << ",\"common_substance_id\":";
            write_runtime_identifier_json(json, semantic.common_substance);
            json << ",\"uncommon_substance_id\":";
            write_runtime_identifier_json(json, semantic.uncommon_substance);
            json << ",\"rare_substance_id\":";
            write_runtime_identifier_json(json, semantic.rare_substance);
            json << ",\"sentinel_descriptions\":[";
            for (std::size_t difficulty = 0; difficulty < 4; ++difficulty) {
                if (difficulty != 0) json << ',';
                write_runtime_string_json(
                    json, semantic.sentinel_descriptions[difficulty], 128);
            }
            json << "],\"fauna_description\":";
            write_runtime_string_json(json, semantic.fauna_description, 128);
            json << ",\"flora_description\":";
            write_runtime_string_json(json, semantic.flora_description, 128);
            json << ",\"planet_description\":";
            write_runtime_string_json(json, semantic.planet_description, 128);
            json << ",\"planet_type_description\":";
            write_runtime_string_json(json, semantic.planet_type_description, 128);
            json << ",\"resources_description\":";
            write_runtime_string_json(json, semantic.resources_description, 128);
            json << ",\"weather_description\":";
            write_runtime_string_json(json, semantic.weather_description, 128);
            json << ",\"creature_roles_available\":"
                 << (semantic.creature_roles_available ? "true" : "false")
                 << ",\"creature_roles\":[";
            for (std::size_t role_index = 0;
                 role_index < semantic.creature_roles.size(); ++role_index) {
                if (role_index != 0) json << ',';
                const auto& role = semantic.creature_roles[role_index];
                json << "{\"temperament\":";
                write_runtime_string_json(json, role.temperament, 23);
                json << ",\"require_tag\":";
                write_runtime_identifier_json(json, role.require_tag);
                json << ",\"creature_id\":";
                write_runtime_identifier_json(json, role.creature_id);
                json << ",\"appearance_seed\":\"0x" << std::hex
                     << std::setw(16) << std::setfill('0')
                     << role.appearance_seed << std::dec << std::setfill(' ')
                     << "\",\"appearance_seed_valid\":"
                     << (role.appearance_seed_valid ? "true" : "false");
                json << ",\"terrain_tile_type\":" << role.terrain_tile_type
                     << ",\"creature_type\":" << role.creature_type << '}';
            }
            json << ']';
            json << ",\"palettes\":[";
            for (std::size_t palette = 0; palette < kPlanetPaletteCount; ++palette) {
                if (palette != 0) json << ',';
                json << "{\"index\":" << palette << ",\"colours\":";
                write_colour_table_json(json, semantic.palette_colours[palette]);
                json << ",\"colour_indices\":";
                write_colour_indices_json(json, semantic.palette_colour_indices[palette]);
                json << '}';
            }
            json << "],\"grass_palette_available\":"
                 << (semantic.grass_palette_available ? "true" : "false")
                 << ",\"grass_colours\":";
            write_colour_table_json(json, semantic.grass_colours);
            json << ",\"grass_colour_indices\":";
            write_colour_indices_json(json, semantic.grass_colour_indices);
            json << ",\"grass_alt_palette_available\":"
                 << (semantic.grass_alt_palette_available ? "true" : "false")
                 << ",\"grass_alt_colours\":";
            write_colour_table_json(json, semantic.grass_alt_colours);
            json << ",\"grass_alt_colour_indices\":";
            write_colour_indices_json(json, semantic.grass_alt_colour_indices);
            json << ",\"leaf_colours\":";
            write_colour_table_json(json, semantic.leaf_colours);
            json << ",\"leaf_colour_indices\":";
            write_colour_indices_json(json, semantic.leaf_colour_indices);
            json << ",\"sand_colours\":";
            write_colour_table_json(json, semantic.sand_colours);
            json << ",\"sand_colour_indices\":";
            write_colour_indices_json(json, semantic.sand_colour_indices);
            json << ",\"external_header_hex\":\"" << std::hex
                 << std::setfill('0');
            for (const auto byte : semantic.external_header) {
                json << std::setw(2) << static_cast<unsigned int>(byte);
            }
            json << std::dec << std::setfill(' ')
                 << "\",\"external_object_names\":[";
            for (std::uint32_t index = 0; index < semantic.external_name_count; ++index) {
                if (index != 0) json << ',';
                write_runtime_identifier_json(json, semantic.external_names[index]);
            }
            json << "],\"external_object_options\":[";
            for (std::size_t index = 0; index < semantic.external_options.size(); ++index) {
                if (index != 0) json << ',';
                write_runtime_std_string_json(json, semantic.external_options[index]);
            }
            json << "],\"external_object_groups\":[";
            for (std::size_t group_index = 0;
                 group_index < semantic.external_groups.size(); ++group_index) {
                if (group_index != 0) json << ',';
                const auto& group = semantic.external_groups[group_index];
                json << "{\"name\":";
                write_runtime_std_string_json(json, group.name);
                json << ",\"options\":[";
                for (std::size_t option_index = 0;
                     option_index < group.options.size(); ++option_index) {
                    if (option_index != 0) json << ',';
                    write_runtime_std_string_json(json, group.options[option_index]);
                }
                json << "]}";
            }
            json << ']';
            if (output.diagnostic_capture) {
                json << ",\"planet_data_snapshot_hex\":";
                write_byte_vector_hex_json(json, semantic.diagnostic_planet_data);
                json << ",\"planet_owner_header_snapshot_hex\":";
                write_byte_vector_hex_json(json, semantic.diagnostic_owner_header);
                json << ",\"creature_role_table_snapshot_hex\":";
                write_byte_vector_hex_json(json, semantic.diagnostic_creature_roles);
            }
        }
        json << ",\"descriptor_calls\":[";
        const auto& descriptor_calls = output.descriptor_calls[slot];
        for (std::size_t call_index = 0;
             call_index < descriptor_calls.size(); ++call_index) {
            if (call_index != 0) json << ',';
            const auto& call = descriptor_calls[call_index];
            json << "{\"callsite_kind\":" << call.callsite_kind
                 << ",\"resource_path\":";
            write_runtime_std_string_json(json, call.resource_path);
            json << ",\"filter_a\":";
            write_runtime_std_string_json(json, call.filter_a);
            json << ",\"filter_b\":";
            write_runtime_std_string_json(json, call.filter_b);
            json << ",\"primary_seed_hex\":\"" << std::hex << std::uppercase
                 << std::setfill('0');
            for (const auto byte : call.primary_seed) {
                json << std::setw(2) << static_cast<unsigned int>(byte);
            }
            json << "\",\"secondary_seed_hex\":\"";
            for (const auto byte : call.secondary_seed) {
                json << std::setw(2) << static_cast<unsigned int>(byte);
            }
            json << std::dec << std::setfill(' ')
                 << "\",\"resource_snapshot_hex\":";
            write_byte_vector_hex_json(json, call.resource_snapshot);
            json << ",\"token_count\":" << call.token_count
                 << ",\"tokens_hex\":";
            write_byte_vector_hex_json(json, call.tokens);
            json << '}';
        }
        json << "],\"record_hex\":\"";
        for (std::size_t byte = 0; byte < kGeneratedPlanetRecordStride; ++byte) {
            json << std::hex << std::setw(2) << std::setfill('0')
                 << static_cast<unsigned int>(output.planet_records[slot][byte]);
        }
        json << std::dec << std::setfill(' ') << "\",\"array_20_count\":"
             << output.planet_arrays_20[slot].size() / kGeneratedArray20ElementSize
             << ",\"array_20_hex\":\"";
        for (const std::uint8_t value : output.planet_arrays_20[slot]) {
            json << std::hex << std::setw(2) << std::setfill('0')
                 << static_cast<unsigned int>(value);
        }
        json << std::dec << std::setfill(' ') << "\",\"array_10_count\":"
             << output.planet_arrays_10[slot].size() / kGeneratedArray10ElementSize
             << ",\"array_10_hex\":\"";
        for (const std::uint8_t value : output.planet_arrays_10[slot]) {
            json << std::hex << std::setw(2) << std::setfill('0')
                 << static_cast<unsigned int>(value);
        }
        json << std::dec << std::setfill(' ') << "\"}";
    }
    json << "]}";
    return json.str();
}

bool consume_planet_positions_batch_request(HMODULE bridge_module) {
    const std::wstring directory_anchor = log_path(bridge_module);
    const std::wstring request_path = sibling_path(
        directory_anchor, kPlanetPositionsBatchRequestFile);
    const std::wstring response_path = sibling_path(
        directory_anchor, kPlanetPositionsBatchResponseFile);
    if (!g_planet_batch.active) {
        if (!planet_positions_requested(bridge_module) ||
            InterlockedCompareExchange(&g_planet_positions_request_state, 1, 0) != 0) {
            return false;
        }
        const DWORD attributes = GetFileAttributesW(request_path.c_str());
        if (attributes == INVALID_FILE_ATTRIBUTES ||
            (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
            InterlockedExchange(&g_planet_positions_request_state, 0);
            return false;
        }
        std::string request;
        PlanetBatchState parsed;
        if (!read_small_file(request_path, request) ||
            !parse_planet_positions_batch_request(
                request, parsed.batch_id, parsed.galaxy,
                parsed.portals, parsed.plan)) {
            append_log(bridge_module, "planet positions batch rejected: invalid request");
            write_text_atomic(
                response_path,
                "{\"schema_version\":3,\"batch\":true,"
                "\"error\":\"INVALID_REQUEST\"}");
            DeleteFileW(request_path.c_str());
            InterlockedExchange(&g_planet_positions_request_state, 0);
            return true;
        }
        parsed.active = true;
        g_planet_batch = std::move(parsed);
    }

    // Stay on the game-state thread and process a small frame-bounded batch.
    // Category rejects cost effectively zero native generation time, so several
    // can complete in one frame. As soon as a real full-detail generation has
    // spent the frame budget, stop and continue the batch on the next frame.
    constexpr double kBatchFrameBudgetMilliseconds = 4.0;
    const double frame_started = monotonic_milliseconds();
    while (g_planet_batch.next < g_planet_batch.portals.size()) {
        const std::string& portal = g_planet_batch.portals[g_planet_batch.next];
        GeneratedPlanetPositions generated;
        generated.portal = portal;
        generated.galaxy = g_planet_batch.galaxy;
        std::string normalized;
        std::uint64_t packed_address = 0;
        if (!parse_portal_address(
                portal, generated.galaxy, normalized, packed_address)) {
            g_planet_batch.responses.push_back(
                "{\"schema_version\":3,\"error\":\"INVALID_REQUEST\"}");
        } else {
            generated.packed_address = packed_address;
            apply_survey_plan(generated, g_planet_batch.plan);
            std::string generation_failure;
            if (!generate_planet_positions_native(generated, generation_failure)) {
                append_log(bridge_module,
                    "planet positions batch item failed: " + generation_failure);
                g_planet_batch.responses.push_back(
                    "{\"schema_version\":3,\"portal\":\"" + portal +
                    "\",\"error\":\"GAME_RESULT_INVALID\"}");
            } else {
                g_planet_batch.responses.push_back(planet_positions_json(generated));
            }
        }
        ++g_planet_batch.next;
        if (monotonic_milliseconds() - frame_started >=
            kBatchFrameBudgetMilliseconds) {
            break;
        }
    }
    if (g_planet_batch.next < g_planet_batch.portals.size()) {
        return false;
    }

    std::size_t response_size = 128;
    for (const std::string& item : g_planet_batch.responses) {
        response_size += item.size() + 1;
    }
    std::string response;
    response.reserve(response_size);
    response += "{\"schema_version\":3,\"batch\":true,\"batch_id\":\"";
    response += g_planet_batch.batch_id;
    response += "\",\"responses\":[";
    for (std::size_t index = 0; index < g_planet_batch.responses.size(); ++index) {
        if (index != 0) response.push_back(',');
        response += g_planet_batch.responses[index];
    }
    response += "]}";
    const std::size_t completed = g_planet_batch.responses.size();
    if (!write_text_atomic(response_path, response)) {
        append_log(bridge_module, "planet positions batch failed: response write failed");
        InterlockedExchange(&g_planet_positions_request_state, 0);
        g_planet_batch = PlanetBatchState{};
        return false;
    }
    if (!DeleteFileW(request_path.c_str())) {
        DeleteFileW(response_path.c_str());
        append_log(bridge_module, "planet positions batch failed: request consume failed");
        InterlockedExchange(&g_planet_positions_request_state, 0);
        g_planet_batch = PlanetBatchState{};
        return false;
    }
    append_log(bridge_module,
        "planet positions batch consumed; systems=" + std::to_string(completed));
    InterlockedExchange(&g_planet_positions_request_state, 0);
    g_planet_batch = PlanetBatchState{};
    return true;
}

bool consume_planet_positions_request(HMODULE bridge_module) {
    if (!planet_positions_requested(bridge_module) ||
        InterlockedCompareExchange(&g_planet_positions_request_state, 1, 0) != 0) {
        return false;
    }
    const std::wstring directory_anchor = log_path(bridge_module);
    const std::wstring request_path = sibling_path(
        directory_anchor, kPlanetPositionsRequestFile);
    const std::wstring response_path = sibling_path(
        directory_anchor, kPlanetPositionsResponseFile);
    const DWORD attributes = GetFileAttributesW(request_path.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
        InterlockedExchange(&g_planet_positions_request_state, 0);
        return false;
    }
    std::string request;
    GeneratedPlanetPositions generated;
    if (!read_small_file(request_path, request) ||
        !parse_planet_positions_request(request, generated)) {
        append_log(bridge_module, "planet positions request rejected: invalid request");
        write_text_atomic(
            response_path,
            "{\"schema_version\":3,\"error\":\"INVALID_REQUEST\"}");
        DeleteFileW(request_path.c_str());
        InterlockedExchange(&g_planet_positions_request_state, 0);
        return true;
    }
    std::string generation_failure;
    if (!generate_planet_positions_native(generated, generation_failure)) {
        append_log(bridge_module,
            "planet positions request failed: native output invalid; " + generation_failure);
        std::ostringstream error;
        error << "{\"schema_version\":3,\"portal\":\"" << generated.portal
              << "\",\"error\":\"GAME_RESULT_INVALID\"}";
        write_text_atomic(response_path, error.str());
        DeleteFileW(request_path.c_str());
        InterlockedExchange(&g_planet_positions_request_state, 0);
        return true;
    }
    const ULONGLONG serialization_started = GetTickCount64();
    const std::string serialized = planet_positions_json(generated);
    const ULONGLONG serialization_ms = GetTickCount64() - serialization_started;
    if (!write_text_atomic(response_path, serialized)) {
        append_log(bridge_module, "planet positions request failed: response write failed");
        InterlockedExchange(&g_planet_positions_request_state, 0);
        return false;
    }
    if (!DeleteFileW(request_path.c_str())) {
        DeleteFileW(response_path.c_str());
        append_log(bridge_module, "planet positions request failed: request consume failed");
        InterlockedExchange(&g_planet_positions_request_state, 0);
        return false;
    }
    append_log(bridge_module,
        "planet positions request consumed; game_ms=" +
        std::to_string(generated.game_call_ms) + " post_ms=" +
        std::to_string(generated.post_game_ms) + " json_ms=" +
        std::to_string(serialization_ms) + " full=" +
        std::to_string(generated.full_detail_count));
    InterlockedExchange(&g_planet_positions_request_state, 0);
    return true;
}

bool consume_survey_release_request(HMODULE bridge_module) {
    const std::wstring directory_anchor = log_path(bridge_module);
    const std::wstring request_path = sibling_path(
        directory_anchor, kSurveyReleaseRequestFile);
    const DWORD attributes = GetFileAttributesW(request_path.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
        return false;
    }

    // This runs on the same game-state thread as native survey generation. If a
    // generation call is in flight, the callback cannot reach this point until
    // that call has returned and its temporary game objects have been destroyed.
    g_active_generation_output = nullptr;
    g_public_generation_call = false;
    g_current_category_slot = -1;
    g_current_category_rejected = false;
    InterlockedExchange(&g_planet_positions_request_state, 0);
    g_planet_batch = PlanetBatchState{};

    DeleteFileW(sibling_path(
        directory_anchor, kPlanetPositionsRequestFile).c_str());
    DeleteFileW(sibling_path(
        directory_anchor, kPlanetPositionsResponseFile).c_str());
    DeleteFileW(sibling_path(
        directory_anchor, kPlanetPositionsBatchRequestFile).c_str());
    DeleteFileW(sibling_path(
        directory_anchor, kPlanetPositionsBatchResponseFile).c_str());
    const std::wstring response_path = sibling_path(
        directory_anchor, kSurveyReleaseResponseFile);
    const bool written = write_text_atomic(
        response_path,
        "{\"schema_version\":1,\"released\":true,\"native_idle\":true}");
    if (written) {
        DeleteFileW(request_path.c_str());
        append_log(bridge_module, "survey dispatch released; native generation idle");
    }
    return written;
}

extern "C" std::uintptr_t __fastcall player_positioning_raycast_capture_detour(
    void* self, void* matrix, bool use_ship) {
    if (!g_internal_surface_raycast && self != nullptr && matrix != nullptr &&
        readable_range(reinterpret_cast<std::uintptr_t>(matrix), kBigPosMat34Size)) {
        g_captured_player_respawn = reinterpret_cast<std::uintptr_t>(self);
        std::memcpy(g_captured_player_matrix, matrix, kBigPosMat34Size);
        InterlockedIncrement(&g_captured_player_matrix_sequence);
    }
    const PlayerPositioningRaycastFunction original =
        g_player_positioning_raycast_original;
    return original != nullptr ? original(self, matrix, use_ship) : 0;
}

bool resolve_surface_positioning(HMODULE bridge_module) {
    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "surface resolver failed: NMS module unavailable");
        return false;
    }
    const SignatureMatch match = scan_executable_function_entry(
        executable, kPlayerPositioningRaycast);
    if (match.count != 1 || match.address == 0) {
        std::ostringstream line;
        line << "surface resolver failed: positioning raycast anchor matches=" << match.count;
        append_log(bridge_module, line.str());
        return false;
    }
#if STELLARRY_GNAT_NMS_CURRENT
    constexpr std::size_t copied = 15;
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    auto* trampoline = allocate_near(match.address, copied + 16);
    if (trampoline == nullptr) {
        append_log(bridge_module, "surface resolver failed: capture trampoline allocation");
        return false;
    }
    std::memcpy(trampoline, target, copied);
    // The copied prologue keeps the entry RSP in RAX and consumes it again
    // after the first 15 bytes.  A `mov rax, target; jmp rax` trampoline tail
    // corrupts that live value and crashes at the following MOVAPS during a
    // restore-point load.  Use the register-preserving RIP-indirect form.
    write_absolute_indirect_jump(trampoline + copied, match.address + copied);
    g_player_positioning_raycast_original =
        reinterpret_cast<PlayerPositioningRaycastFunction>(trampoline);
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch({{match.address, copied}}, suspended)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_player_positioning_raycast_original = nullptr;
        append_log(bridge_module, "surface resolver failed: could not suspend game threads");
        return false;
    }
    DWORD old_protection = 0;
    if (!VirtualProtect(target, copied, PAGE_EXECUTE_READWRITE, &old_protection)) {
        resume_suspended_threads(suspended);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_player_positioning_raycast_original = nullptr;
        append_log(bridge_module, "surface resolver failed: capture target protection");
        return false;
    }
    write_absolute_jump(target,
        reinterpret_cast<std::uintptr_t>(&player_positioning_raycast_capture_detour));
    std::memset(target + 12, 0x90, copied - 12);
    FlushInstructionCache(GetCurrentProcess(), target, copied);
    DWORD ignored = 0;
    VirtualProtect(target, copied, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_player_positioning_raycast = g_player_positioning_raycast_original;
#else
    g_player_positioning_raycast = reinterpret_cast<PlayerPositioningRaycastFunction>(
        match.address);
#endif
    append_log(bridge_module, "surface resolver resolved; positioning_raycast=" +
        format_address(match.address));
    return true;
}

std::string surface_position_json(
    const float* before, const float* after, bool changed, const char* status,
    int sweep_attempts, double radial_offset) {
    const double before_x = static_cast<double>(before[12]) + before[16];
    const double before_y = static_cast<double>(before[13]) + before[17];
    const double before_z = static_cast<double>(before[14]) + before[18];
    const double after_x = static_cast<double>(after[12]) + after[16];
    const double after_y = static_cast<double>(after[13]) + after[17];
    const double after_z = static_cast<double>(after[14]) + after[18];
    std::ostringstream json;
    json << std::setprecision(12)
         << "{\"schema_version\":1,\"source\":\"LIVE_NATIVE_RUNTIME\"," 
         << "\"nms_version\":\"" << kRuntimeVersion << "\",\"status\":\"" << status
         << "\",\"changed\":" << (changed ? "true" : "false")
         << ",\"sweep_attempts\":" << sweep_attempts
         << ",\"radial_offset\":" << radial_offset
         << ",\"before\":{\"local\":[" << before[12] << ',' << before[13] << ','
         << before[14] << ',' << before[15] << "],\"origin\":[" << before[16] << ','
         << before[17] << ',' << before[18] << ',' << before[19]
         << "],\"absolute\":[" << before_x << ',' << before_y << ',' << before_z << "]}"
         << ",\"after\":{\"local\":[" << after[12] << ',' << after[13] << ','
         << after[14] << ',' << after[15] << "],\"origin\":[" << after[16] << ','
         << after[17] << ',' << after[18] << ',' << after[19]
         << "],\"absolute\":[" << after_x << ',' << after_y << ',' << after_z << "]}}";
    return json.str();
}

bool consume_surface_resolve_request(HMODULE bridge_module) {
    if (!surface_resolve_requested(bridge_module) ||
        g_player_positioning_raycast == nullptr ||
        InterlockedCompareExchange(&g_surface_resolve_request_state, 1, 0) != 0) {
        return false;
    }
    const std::wstring anchor = log_path(bridge_module);
    const std::wstring request_path = sibling_path(anchor, kSurfaceResolveRequestFile);
    const std::wstring response_path = sibling_path(anchor, kSurfaceResolveResponseFile);
    const DWORD attributes = GetFileAttributesW(request_path.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
        InterlockedExchange(&g_surface_resolve_request_state, 0);
        return false;
    }
    std::string request;
    double requested_x = 0.0;
    double requested_y = 0.0;
    double requested_z = 0.0;
    double center_x = 0.0;
    double center_y = 0.0;
    double center_z = 0.0;
    if (!read_small_file(request_path, request) ||
        !parse_json_double(request, "x", requested_x) ||
        !parse_json_double(request, "y", requested_y) ||
        !parse_json_double(request, "z", requested_z) ||
        !parse_json_double(request, "center_x", center_x) ||
        !parse_json_double(request, "center_y", center_y) ||
        !parse_json_double(request, "center_z", center_z)) {
        append_log(bridge_module, "surface resolve rejected: invalid requested position");
        InterlockedExchange(&g_surface_resolve_request_state, 0);
        return false;
    }
    if (!readable_range(g_root_global_slot, sizeof(std::uintptr_t))) {
        append_log(bridge_module, "surface resolve rejected: root global slot unreadable");
        InterlockedExchange(&g_surface_resolve_request_state, 0);
        return false;
    }
    const std::uintptr_t root = *reinterpret_cast<volatile std::uintptr_t*>(g_root_global_slot);
    const std::uintptr_t captured_respawn = g_captured_player_respawn;
    if (root == 0 || captured_respawn == 0 ||
        !readable_range(captured_respawn, 0x100)) {
        append_log(bridge_module,
            "surface resolve rejected: no validated runtime-captured player object");
        InterlockedExchange(&g_surface_resolve_request_state, 0);
        return false;
    }
    const std::uintptr_t respawn = captured_respawn;

    alignas(16) float before[kBigPosMat34Size / sizeof(float)] = {};
    alignas(16) float after[kBigPosMat34Size / sizeof(float)] = {};
    const double radial[3] = {
        requested_x - center_x, requested_y - center_y, requested_z - center_z};
    const double radial_length = std::sqrt(
        radial[0] * radial[0] + radial[1] * radial[1] + radial[2] * radial[2]);
    if (!(radial_length > 1.0)) {
        append_log(bridge_module, "surface resolve rejected: invalid radial vector");
        InterlockedExchange(&g_surface_resolve_request_state, 0);
        return false;
    }
    const double unit[3] = {
        radial[0] / radial_length, radial[1] / radial_length, radial[2] / radial_length};
    // The native function casts only 60 units in either gravity direction.
    // Search overlapping 100-unit shells from the known atmospheric point:
    // first inward toward terrain, then a smaller outward guard range.
    const double offsets[] = {
        0.0, -100.0, -200.0, -300.0, -400.0, -500.0, -600.0,
        -700.0, -800.0, -900.0, -1000.0,
        100.0, 200.0, 300.0, 400.0, 500.0};
    bool changed = false;
    int sweep_attempts = 0;
    double matched_offset = 0.0;
    for (double offset : offsets) {
        if (InterlockedCompareExchange(&g_captured_player_matrix_sequence, 0, 0) > 0) {
            std::memcpy(before, g_captured_player_matrix, sizeof(before));
        } else {
            std::memset(before, 0, sizeof(before));
            before[0] = 1.0f;
            before[5] = 1.0f;
            before[10] = 1.0f;
            before[15] = -1024.0f;
            before[19] = 1024.0f;
        }
        const double candidate[3] = {
            requested_x + unit[0] * offset,
            requested_y + unit[1] * offset,
            requested_z + unit[2] * offset};
        for (std::size_t axis = 0; axis < 3; ++axis) {
            const double origin = std::round(candidate[axis] / 1024.0) * 1024.0;
            before[12 + axis] = static_cast<float>(candidate[axis] - origin);
            before[16 + axis] = static_cast<float>(origin);
        }
        std::memcpy(after, before, kBigPosMat34Size);
        // Operate on a copy: no live player matrix is supplied or overwritten.
        g_internal_surface_raycast = true;
        g_player_positioning_raycast(reinterpret_cast<void*>(respawn), after, false);
        g_internal_surface_raycast = false;
        ++sweep_attempts;
        const double dx = (static_cast<double>(after[12]) + after[16]) -
            (static_cast<double>(before[12]) + before[16]);
        const double dy = (static_cast<double>(after[13]) + after[17]) -
            (static_cast<double>(before[13]) + before[17]);
        const double dz = (static_cast<double>(after[14]) + after[18]) -
            (static_cast<double>(before[14]) + before[18]);
        changed = dx * dx + dy * dy + dz * dz > 0.0001;
        if (changed) {
            matched_offset = offset;
            break;
        }
    }
    const char* status = changed
        ? "native_surface_candidate_resolved"
        : "terrain_not_ready_or_no_collision";
    if (!write_text_atomic(
            response_path, surface_position_json(
                before, after, changed, status, sweep_attempts, matched_offset))) {
        append_log(bridge_module, "surface resolve failed: response write failed");
        InterlockedExchange(&g_surface_resolve_request_state, 0);
        return false;
    }
    if (!DeleteFileW(request_path.c_str())) {
        DeleteFileW(response_path.c_str());
        append_log(bridge_module, "surface resolve failed: request consume failed");
        InterlockedExchange(&g_surface_resolve_request_state, 0);
        return false;
    }
    // This dispatcher is shared by surface resolution, restore reload,
    // scanning and discovery requests.  Keep it installed after a surface
    // response so the second restore reload in a two-stage jump can still be
    // consumed.  Runtime shutdown performs the single coordinated uninstall.
    append_log(bridge_module, std::string("surface resolve request consumed; status=") + status);
    InterlockedExchange(&g_surface_resolve_request_state, 0);
    return true;
}

bool resolve_manual_restore_ui_action(HMODULE bridge_module) {
    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module,
            "manual restore UI action resolver failed: NMS module unavailable");
        return false;
    }
    const SignatureMatch match = scan_executable_function_entry(
        executable, kManualRestoreUiAction);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module,
            "manual restore UI action resolver failed: function signature is not unique");
        return false;
    }
    const auto* target = reinterpret_cast<const std::uint8_t*>(match.address);
    if (target[0] != 0x48 || target[1] != 0x83 || target[2] != 0xEC ||
        target[3] < 0x20 || (target[3] & 7) != 0 ||
        target[4] != 0x48 || target[5] != 0x8B || target[6] != 0x0D) {
        append_log(bridge_module,
            "manual restore UI action resolver failed: match is not a function prologue");
        return false;
    }
    std::int32_t displacement = 0;
    std::memcpy(&displacement, target + 7, sizeof(displacement));
    g_root_global_slot = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(match.address + 11) + displacement);
    const SignatureMatch legacy_prepare =
        scan_executable_text(executable, kRestoreOptionsPrepare);
    const SignatureMatch constructor_prepare =
        scan_executable_text(executable, kRestoreOptionsPrepareCurrent);
    const bool legacy_unique = legacy_prepare.count == 1 && legacy_prepare.address != 0;
    const bool constructor_unique =
        constructor_prepare.count == 1 && constructor_prepare.address != 0;
    if (legacy_unique == constructor_unique ||
        legacy_prepare.count > 1 || constructor_prepare.count > 1) {
        append_log(bridge_module,
            "manual restore UI action resolver failed: restore layout is missing or ambiguous");
        g_root_global_slot = 0;
        return false;
    }
    const bool constructor_layout = constructor_unique;
    const SignatureMatch prepare = constructor_layout
        ? constructor_prepare : legacy_prepare;
    std::int32_t prepare_displacement = 0;
    std::memcpy(&prepare_displacement,
        reinterpret_cast<const std::uint8_t*>(prepare.address) + 23,
        sizeof(prepare_displacement));
    const auto prepare_root_slot = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(prepare.address + 27) + prepare_displacement);
    if (prepare_root_slot != g_root_global_slot) {
        append_log(bridge_module,
            "manual restore UI action resolver failed: options root does not match callback root");
        g_root_global_slot = 0;
        return false;
    }
    const auto* bytes = reinterpret_cast<const std::uint8_t*>(prepare.address);
    std::uint32_t kind = 0, pending = 0;
    std::memcpy(&kind, bytes + 2, sizeof(kind));
    std::memcpy(&pending, bytes + (constructor_layout ? 15 : 8), sizeof(pending));
    if (kind != pending + 4 || pending <= 0x10000 || pending >= 0x1000000 ||
        (pending & 3) != 0) {
        append_log(bridge_module,
            "manual restore UI action resolver failed: embedded restore offsets are invalid");
        g_root_global_slot = 0;
        return false;
    }
    if (constructor_layout) {
        const auto constructor = relative_target(bytes + 27, 1, 5);
        if (!readable_range(constructor, 15)) {
            append_log(bridge_module,
                "manual restore UI action resolver failed: restore constructor is unreadable");
            g_root_global_slot = 0;
            return false;
        }
        const auto* ctor = reinterpret_cast<const std::uint8_t*>(constructor);
        if (ctor[0] != 0x48 || ctor[1] != 0x8D || ctor[2] != 0x05) {
            append_log(bridge_module,
                "manual restore UI action resolver failed: constructor layout is invalid");
            g_root_global_slot = 0;
            return false;
        }
        const auto table = relative_target(ctor, 3, 7);
        if (!readable_range(table, 24) ||
            *reinterpret_cast<const std::uintptr_t*>(table + 16) != match.address) {
            append_log(bridge_module,
                "manual restore UI action resolver failed: constructor vtable does not point to callback");
            g_root_global_slot = 0;
            return false;
        }
    }
    kReloadSaveKindOffset = kind;
    kReloadPendingOffset = pending;
    std::ostringstream layout;
    layout << "restore layout verified; source="
           << (constructor_layout ? "live-executable-constructor" : "live-executable-instructions")
           << "; save_kind_offset=0x" << std::hex << kReloadSaveKindOffset
           << "; pending_offset=0x" << kReloadPendingOffset;
    append_log(bridge_module, layout.str());
    g_manual_restore_ui_action =
        reinterpret_cast<ManualRestoreUiActionFunction>(match.address);
    std::ostringstream line;
    line << "manual restore UI action resolved; callback="
         << format_address(match.address)
         << " root_global_slot=" << format_address(g_root_global_slot);
    append_log(bridge_module, line.str());
    return true;
}

bool consume_restore_reload_request(HMODULE bridge_module) {
    if (!restore_reload_requested(bridge_module) ||
        g_manual_restore_ui_action == nullptr ||
        InterlockedCompareExchange(&g_restore_reload_request_state, 1, 0) != 0) {
        return false;
    }
    const std::wstring request_path = sibling_path(
        log_path(bridge_module), kRestoreReloadRequestFile);
    const DWORD attributes = GetFileAttributesW(request_path.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES ||
        (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
        InterlockedExchange(&g_restore_reload_request_state, 0);
        return false;
    }
    std::string request_json;
    Destination destination;
    if (!read_small_file(request_path, request_json) ||
        !parse_teleport_request(request_json, destination) ||
        !destination.has_player_position) {
        append_log(bridge_module,
            "manual restore rejected: request requires address, reality and player_position");
        InterlockedExchange(&g_restore_reload_request_state, 0);
        return false;
    }
    if (!readable_range(g_root_global_slot, sizeof(std::uintptr_t))) {
        append_log(bridge_module,
            "manual restore rejected: native root global slot unreadable");
        InterlockedExchange(&g_restore_reload_request_state, 0);
        return false;
    }
    const std::uintptr_t root =
        *reinterpret_cast<volatile std::uintptr_t*>(g_root_global_slot);
    if (root == 0 || !readable_range(root + kReloadPendingOffset, 8)) {
        append_log(bridge_module,
            "manual restore rejected: native options root unavailable");
        InterlockedExchange(&g_restore_reload_request_state, 0);
        return false;
    }
    if (!DeleteFileW(request_path.c_str())) {
        append_log(bridge_module,
            "manual restore rejected: request file could not be consumed");
        InterlockedExchange(&g_restore_reload_request_state, 0);
        return false;
    }

    // Current DoGameSwitcher writes 1 for GAME_SAVE_02 (restore point), then
    // raises the pending byte before invoking this exact native UI action.
    *reinterpret_cast<volatile std::int32_t*>(root + kReloadSaveKindOffset) = 1;
    *reinterpret_cast<volatile std::uint8_t*>(root + kReloadPendingOffset) = 1;
    const std::wstring response_path = sibling_path(
        log_path(bridge_module), kRestoreReloadResponseFile);
    DeleteFileW(response_path.c_str());
    const std::string response =
        "{\"schema_version\":1,\"submitted\":true,"
        "\"load_kind\":\"restore_point\",\"save_kind\":1,"
        "\"trigger\":\"native_options_manual_restore\"}";
    if (!write_text_atomic(response_path, response)) {
        append_log(bridge_module,
            "manual restore aborted: submission response could not be written");
        *reinterpret_cast<volatile std::uint8_t*>(root + kReloadPendingOffset) = 0;
        InterlockedExchange(&g_restore_reload_request_state, 0);
        return false;
    }
    if (!uninstall_game_state_probe(bridge_module)) {
        append_log(bridge_module,
            "manual restore aborted: one-shot game-state hook could not be removed");
        *reinterpret_cast<volatile std::uint8_t*>(root + kReloadPendingOffset) = 0;
        InterlockedExchange(&g_restore_reload_request_state, 0);
        return false;
    }
    append_log(bridge_module,
        "native options manual-restore action submitted; save_kind=1, pending=1");
    InterlockedExchange(&g_restore_capture_suspended, 1);
    g_manual_restore_ui_action();
    InterlockedExchange(&g_restore_reload_request_state, 0);
    return true;
}

void write_absolute_jump(std::uint8_t* destination, std::uintptr_t target) {
    std::uint8_t instruction[12] = {
        0x48, 0xB8, 0, 0, 0, 0, 0, 0, 0, 0, 0xFF, 0xE0,
    };
    std::memcpy(instruction + 2, &target, sizeof(target));
    std::memcpy(destination, instruction, sizeof(instruction));
}

void write_absolute_indirect_jump(std::uint8_t* destination, std::uintptr_t target) {
    std::uint8_t instruction[14] = {
        0xFF, 0x25, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    };
    std::memcpy(instruction + 6, &target, sizeof(target));
    std::memcpy(destination, instruction, sizeof(instruction));
}

void resume_suspended_threads(std::vector<HANDLE>& handles) {
    for (HANDLE handle : handles) {
        ResumeThread(handle);
        CloseHandle(handle);
    }
    handles.clear();
}

bool suspend_other_threads_for_patch(
    const std::vector<std::pair<std::uintptr_t, std::size_t>>& ranges,
    std::vector<HANDLE>& handles) {
    const DWORD process_id = GetCurrentProcessId();
    const DWORD current_thread = GetCurrentThreadId();
    for (int attempt = 0; attempt < 50; ++attempt) {
        bool complete = true;
        bool conflict = false;
        const HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if (snapshot == INVALID_HANDLE_VALUE) {
            return false;
        }
        THREADENTRY32 entry = {};
        entry.dwSize = sizeof(entry);
        if (Thread32First(snapshot, &entry)) {
            do {
                if (entry.th32OwnerProcessID != process_id ||
                    entry.th32ThreadID == current_thread) {
                    continue;
                }
                HANDLE thread = OpenThread(
                    THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION,
                    FALSE, entry.th32ThreadID);
                if (thread == nullptr || SuspendThread(thread) == static_cast<DWORD>(-1)) {
                    if (thread != nullptr) CloseHandle(thread);
                    complete = false;
                    break;
                }
                handles.push_back(thread);
                CONTEXT context = {};
                context.ContextFlags = CONTEXT_CONTROL;
                if (!GetThreadContext(thread, &context)) {
                    complete = false;
                    break;
                }
                const std::uintptr_t instruction = static_cast<std::uintptr_t>(context.Rip);
                for (const auto& range : ranges) {
                    if (instruction >= range.first && instruction < range.first + range.second) {
                        conflict = true;
                        break;
                    }
                }
                if (conflict) break;
            } while (Thread32Next(snapshot, &entry));
        } else {
            complete = false;
        }
        CloseHandle(snapshot);
        if (complete && !conflict) {
            return true;
        }
        resume_suspended_threads(handles);
        Sleep(1);
    }
    return false;
}

std::uint8_t* allocate_near(std::uintptr_t target, std::size_t size) {
    SYSTEM_INFO system_info = {};
    GetSystemInfo(&system_info);
    const std::uintptr_t granularity = system_info.dwAllocationGranularity == 0
        ? 0x10000
        : system_info.dwAllocationGranularity;
    constexpr std::uintptr_t kMaxDistance = 0x7FFF0000;

    for (std::uintptr_t distance = 0; distance <= kMaxDistance; distance += granularity) {
        const std::uintptr_t candidates[] = {
            target + distance,
            target >= distance ? target - distance : 0,
        };
        for (const std::uintptr_t candidate : candidates) {
            if (candidate == 0) {
                continue;
            }
            auto* allocated = static_cast<std::uint8_t*>(VirtualAlloc(
                reinterpret_cast<void*>(candidate), size,
                MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
            if (allocated == nullptr) {
                continue;
            }
            const std::uintptr_t difference = allocated > reinterpret_cast<std::uint8_t*>(target)
                ? reinterpret_cast<std::uintptr_t>(allocated) - target
                : target - reinterpret_cast<std::uintptr_t>(allocated);
            if (difference <= kMaxRel32Distance) {
                return allocated;
            }
            VirtualFree(allocated, 0, MEM_RELEASE);
        }
    }
    return nullptr;
}

bool install_natural_generation_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_generate_solar_system_observed_original != nullptr) {
        return true;
    }
    const SignatureMatch match = scan_executable_function_entry(
        executable, kGenerateSolarSystemFromAddress);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module,
            "natural generation capture unavailable: matches=" +
            std::to_string(match.count));
        return false;
    }

    // The current prologue has an exact 12-byte instruction boundary:
    // mov [rsp+18h],r9b; push rbx/rsi/rdi/r12/r13. The signature above and
    // this byte check prevent installing the trampoline on a changed build.
    constexpr std::size_t copied = 12;
    const std::uint8_t expected[copied] = {
        0x44, 0x88, 0x4C, 0x24, 0x20, 0x53, 0x56, 0x57,
        0x41, 0x54, 0x41, 0x55,
    };
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    if (!readable_range(match.address, copied) ||
        std::memcmp(target, expected, copied) != 0) {
        append_log(bridge_module,
            "natural generation capture unavailable: prologue contract changed");
        return false;
    }
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, copied + 16, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) {
        return false;
    }
    std::memcpy(trampoline, target, copied);
    write_absolute_indirect_jump(trampoline + copied, match.address + copied);
    g_generate_solar_system_observed_original =
        reinterpret_cast<GenerateSolarSystemFromAddressObserved>(trampoline);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, copied, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_generate_solar_system_observed_original = nullptr;
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch({{match.address, copied}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(target, copied, old_protection, &ignored);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_generate_solar_system_observed_original = nullptr;
        append_log(bridge_module,
            "natural generation capture unavailable: could not safely suspend game threads");
        return false;
    }
    write_absolute_jump(
        target,
        reinterpret_cast<std::uintptr_t>(&generate_solar_system_observation_detour));
    FlushInstructionCache(GetCurrentProcess(), target, copied);
    DWORD ignored = 0;
    VirtualProtect(target, copied, old_protection, &ignored);
    resume_suspended_threads(suspended);

    g_generate_solar_system_target = target;
    g_generate_solar_system_trampoline = trampoline;
    g_generate_solar_system = reinterpret_cast<GenerateSolarSystemFromAddress>(trampoline);
    append_log(bridge_module, "natural generation capture installed; entry=" +
        format_address(match.address));
    return true;
#endif
}

bool install_planet_data_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_planet_data_cleanup_original != nullptr) {
        return true;
    }
    const SignatureMatch match = scan_executable_text_call(
        executable, kPlanetDataCleanupCallSite);
    if (match.count != 1 || match.address == 0) {
        std::ostringstream line;
        line << "planet semantic capture unavailable: cleanup boundary matches="
             << match.count;
        append_log(bridge_module, line.str());
        return false;
    }
    auto* call = reinterpret_cast<std::uint8_t*>(match.address);
    if (!readable_range(reinterpret_cast<std::uintptr_t>(call), 5) || call[0] != 0xE8) {
        append_log(bridge_module,
            "planet semantic capture unavailable: cleanup call opcode invalid");
        return false;
    }
    std::int32_t original_relative = 0;
    std::memcpy(&original_relative, call + 1, sizeof(original_relative));
    g_planet_data_cleanup_original = reinterpret_cast<PlanetDataCleanupFunction>(
        reinterpret_cast<std::uintptr_t>(call + 5) + original_relative);

    auto* stub = allocate_near(reinterpret_cast<std::uintptr_t>(call), 32);
    if (stub == nullptr) {
        g_planet_data_cleanup_original = nullptr;
        append_log(bridge_module,
            "planet semantic capture unavailable: near stub allocation failed");
        return false;
    }
    write_absolute_jump(
        stub, reinterpret_cast<std::uintptr_t>(&planet_data_cleanup_detour));
    const std::intptr_t difference = stub - (call + 5);
    if (difference < kMinRel32 || difference > kMaxRel32) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_planet_data_cleanup_original = nullptr;
        append_log(bridge_module,
            "planet semantic capture unavailable: near stub outside rel32 range");
        return false;
    }
    const std::int32_t relative = static_cast<std::int32_t>(difference);
    DWORD old_protection = 0;
    if (!VirtualProtect(call, 5, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_planet_data_cleanup_original = nullptr;
        append_log(bridge_module,
            "planet semantic capture unavailable: cleanup call protection failed");
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{reinterpret_cast<std::uintptr_t>(call), 5}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(call, 5, old_protection, &ignored);
        VirtualFree(stub, 0, MEM_RELEASE);
        g_planet_data_cleanup_original = nullptr;
        append_log(bridge_module,
            "planet semantic capture unavailable: could not safely suspend game threads");
        return false;
    }
    call[0] = 0xE8;
    std::memcpy(call + 1, &relative, sizeof(relative));
    FlushInstructionCache(GetCurrentProcess(), call, 5);
    DWORD ignored = 0;
    VirtualProtect(call, 5, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_planet_data_cleanup_stub = stub;
    g_planet_data_cleanup_call = call;
    std::ostringstream line;
    line << "planet semantic capture installed; boundary="
         << format_address(reinterpret_cast<std::uintptr_t>(call))
         << " cleanup=" << format_address(
             reinterpret_cast<std::uintptr_t>(g_planet_data_cleanup_original));
    append_log(bridge_module, line.str());
    return true;
#endif
}

bool install_planet_category_gate(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_planet_category_stage_original != nullptr) {
        return true;
    }
    const SignatureMatch stage = scan_executable_text_call(
        executable, kPlanetCategoryStageCallSite);
    const SignatureMatch cleanup = scan_executable_text_call(
        executable, kPlanetDataCleanupCallSite);
    if (stage.count != 1 || stage.address == 0 ||
        cleanup.count != 1 || cleanup.address == 0) {
        append_log(bridge_module,
            "category stage gate unavailable: stage=" +
            std::to_string(stage.count) + " cleanup=" +
            std::to_string(cleanup.count));
        return false;
    }
    auto* call = reinterpret_cast<std::uint8_t*>(stage.address);
    if (!readable_range(reinterpret_cast<std::uintptr_t>(call), 5) ||
        call[0] != 0xE8) {
        append_log(bridge_module,
            "category stage gate unavailable: call opcode invalid");
        return false;
    }
    std::int32_t original_relative = 0;
    std::memcpy(&original_relative, call + 1, sizeof(original_relative));
    g_planet_category_stage_original =
        reinterpret_cast<PlanetCategoryStageFunction>(
            reinterpret_cast<std::uintptr_t>(call + 5) + original_relative);
    // Category-stage rejection cannot return to the cleanup block directly:
    // its two final-result stores use R14, which is not initialized until
    // later stages (confirmed by the 179292 crash RVA 0x167D0B3).  Build a
    // tiny caller-frame thunk that recreates RCX=&GcPlanetData and jumps to
    // the function's own cleanup call, preserving the normal destructor and
    // epilogue without touching those uninitialized result stores.
    auto* cleanup_thunk = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, 32, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (cleanup_thunk == nullptr) {
        g_planet_category_stage_original = nullptr;
        append_log(bridge_module,
            "category stage gate unavailable: cleanup thunk allocation failed");
        return false;
    }
    const std::uint8_t load_planet_data[7] = {
        0x48, 0x8D, 0x8D, 0xA0, 0x01, 0x00, 0x00,
    };
    std::memcpy(cleanup_thunk, load_planet_data, sizeof(load_planet_data));
    write_absolute_jump(
        cleanup_thunk + sizeof(load_planet_data),
        cleanup.address);
    FlushInstructionCache(GetCurrentProcess(), cleanup_thunk, 19);
    g_planet_category_cleanup_thunk = cleanup_thunk;

    auto* stub = allocate_near(reinterpret_cast<std::uintptr_t>(call), 32);
    if (stub == nullptr) {
        g_planet_category_stage_original = nullptr;
        VirtualFree(cleanup_thunk, 0, MEM_RELEASE);
        g_planet_category_cleanup_thunk = nullptr;
        append_log(bridge_module,
            "category stage gate unavailable: near stub allocation failed");
        return false;
    }
    write_absolute_jump(
        stub, reinterpret_cast<std::uintptr_t>(&planet_category_stage_detour));
    const std::intptr_t difference = stub - (call + 5);
    if (difference < kMinRel32 || difference > kMaxRel32) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_planet_category_stage_original = nullptr;
        VirtualFree(cleanup_thunk, 0, MEM_RELEASE);
        g_planet_category_cleanup_thunk = nullptr;
        return false;
    }
    const std::int32_t relative = static_cast<std::int32_t>(difference);
    DWORD old_protection = 0;
    if (!VirtualProtect(call, 5, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_planet_category_stage_original = nullptr;
        VirtualFree(cleanup_thunk, 0, MEM_RELEASE);
        g_planet_category_cleanup_thunk = nullptr;
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{reinterpret_cast<std::uintptr_t>(call), 5}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(call, 5, old_protection, &ignored);
        VirtualFree(stub, 0, MEM_RELEASE);
        g_planet_category_stage_original = nullptr;
        VirtualFree(cleanup_thunk, 0, MEM_RELEASE);
        g_planet_category_cleanup_thunk = nullptr;
        return false;
    }
    call[0] = 0xE8;
    std::memcpy(call + 1, &relative, sizeof(relative));
    FlushInstructionCache(GetCurrentProcess(), call, 5);
    DWORD ignored = 0;
    VirtualProtect(call, 5, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_planet_category_stage_stub = stub;
    g_planet_category_stage_call = call;
    append_log(bridge_module,
        "category stage gate installed; call=" +
        format_address(reinterpret_cast<std::uintptr_t>(call)) +
        " cleanup_thunk=" + format_address(
            reinterpret_cast<std::uintptr_t>(g_planet_category_cleanup_thunk)));
    return true;
#endif
}

bool install_grass_palette_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_grass_palette_writer_original != nullptr) {
        return true;
    }
    const SignatureMatch match = scan_executable_text_call(
        executable, kGrassPaletteWriterCallSite);
    if (match.count != 1 || match.address == 0) {
        std::ostringstream line;
        line << "grass palette capture unavailable: call-site matches="
             << match.count;
        append_log(bridge_module, line.str());
        return false;
    }
    auto* call = reinterpret_cast<std::uint8_t*>(match.address);
    if (!readable_range(reinterpret_cast<std::uintptr_t>(call), 5) ||
        call[0] != 0xE8) {
        append_log(bridge_module,
            "grass palette capture unavailable: call opcode invalid");
        return false;
    }
    std::int32_t original_relative = 0;
    std::memcpy(&original_relative, call + 1, sizeof(original_relative));
    g_grass_palette_writer_original = reinterpret_cast<PaletteWriterFunction>(
        reinterpret_cast<std::uintptr_t>(call + 5) + original_relative);

    auto* stub = allocate_near(reinterpret_cast<std::uintptr_t>(call), 32);
    if (stub == nullptr) {
        g_grass_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass palette capture unavailable: near stub allocation failed");
        return false;
    }
    write_absolute_jump(
        stub, reinterpret_cast<std::uintptr_t>(&grass_palette_writer_detour));
    const std::intptr_t difference = stub - (call + 5);
    if (difference < kMinRel32 || difference > kMaxRel32) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_grass_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass palette capture unavailable: near stub outside rel32 range");
        return false;
    }
    const std::int32_t relative = static_cast<std::int32_t>(difference);
    DWORD old_protection = 0;
    if (!VirtualProtect(call, 5, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_grass_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass palette capture unavailable: call protection failed");
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{reinterpret_cast<std::uintptr_t>(call), 5}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(call, 5, old_protection, &ignored);
        VirtualFree(stub, 0, MEM_RELEASE);
        g_grass_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass palette capture unavailable: could not safely suspend game threads");
        return false;
    }
    call[0] = 0xE8;
    std::memcpy(call + 1, &relative, sizeof(relative));
    FlushInstructionCache(GetCurrentProcess(), call, 5);
    DWORD ignored = 0;
    VirtualProtect(call, 5, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_grass_palette_writer_stub = stub;
    g_grass_palette_writer_call = call;
    std::ostringstream line;
    line << "grass palette capture installed; call="
         << format_address(reinterpret_cast<std::uintptr_t>(call))
         << " writer=" << format_address(
             reinterpret_cast<std::uintptr_t>(g_grass_palette_writer_original));
    append_log(bridge_module, line.str());
    return true;
#endif
}

bool install_grass_alt_palette_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_grass_alt_palette_writer_original != nullptr) {
        return true;
    }
    const SignatureMatch match = scan_executable_text_call(
        executable, kGrassAltPaletteWriterCallSite);
    if (match.count != 1 || match.address == 0) {
        std::ostringstream line;
        line << "grass-alt palette capture unavailable: call-site matches="
             << match.count;
        append_log(bridge_module, line.str());
        return false;
    }
    auto* call = reinterpret_cast<std::uint8_t*>(match.address);
    if (!readable_range(reinterpret_cast<std::uintptr_t>(call), 5) ||
        call[0] != 0xE8) {
        append_log(bridge_module,
            "grass-alt palette capture unavailable: call opcode invalid");
        return false;
    }
    std::int32_t original_relative = 0;
    std::memcpy(&original_relative, call + 1, sizeof(original_relative));
    g_grass_alt_palette_writer_original = reinterpret_cast<PaletteWriterFunction>(
        reinterpret_cast<std::uintptr_t>(call + 5) + original_relative);

    auto* stub = allocate_near(reinterpret_cast<std::uintptr_t>(call), 32);
    if (stub == nullptr) {
        g_grass_alt_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass-alt palette capture unavailable: near stub allocation failed");
        return false;
    }
    write_absolute_jump(
        stub, reinterpret_cast<std::uintptr_t>(&grass_alt_palette_writer_detour));
    const std::intptr_t difference = stub - (call + 5);
    if (difference < kMinRel32 || difference > kMaxRel32) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_grass_alt_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass-alt palette capture unavailable: near stub outside rel32 range");
        return false;
    }
    const std::int32_t relative = static_cast<std::int32_t>(difference);
    DWORD old_protection = 0;
    if (!VirtualProtect(call, 5, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_grass_alt_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass-alt palette capture unavailable: call protection failed");
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{reinterpret_cast<std::uintptr_t>(call), 5}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(call, 5, old_protection, &ignored);
        VirtualFree(stub, 0, MEM_RELEASE);
        g_grass_alt_palette_writer_original = nullptr;
        append_log(bridge_module,
            "grass-alt palette capture unavailable: could not safely suspend game threads");
        return false;
    }
    call[0] = 0xE8;
    std::memcpy(call + 1, &relative, sizeof(relative));
    FlushInstructionCache(GetCurrentProcess(), call, 5);
    DWORD ignored = 0;
    VirtualProtect(call, 5, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_grass_alt_palette_writer_stub = stub;
    g_grass_alt_palette_writer_call = call;
    std::ostringstream line;
    line << "grass-alt palette capture installed; call="
         << format_address(reinterpret_cast<std::uintptr_t>(call))
         << " writer=" << format_address(
             reinterpret_cast<std::uintptr_t>(g_grass_alt_palette_writer_original));
    append_log(bridge_module, line.str());
    return true;
#endif
}

bool install_water_selection_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_water_selection_original != nullptr) {
        return true;
    }
    const SignatureMatch match = scan_executable_text_call(
        executable, kWaterSelectionCallSite);
    if (match.count != 1 || match.address == 0) {
        std::ostringstream line;
        line << "water selection capture unavailable: call-site matches="
             << match.count;
        append_log(bridge_module, line.str());
        return false;
    }
    auto* call = reinterpret_cast<std::uint8_t*>(match.address);
    if (!readable_range(reinterpret_cast<std::uintptr_t>(call), 5) || call[0] != 0xE8) {
        append_log(bridge_module,
            "water selection capture unavailable: call opcode invalid");
        return false;
    }
    std::int32_t original_relative = 0;
    std::memcpy(&original_relative, call + 1, sizeof(original_relative));
    g_water_selection_original = reinterpret_cast<WaterSelectionFunction>(
        reinterpret_cast<std::uintptr_t>(call + 5) + original_relative);

    auto* stub = allocate_near(reinterpret_cast<std::uintptr_t>(call), 32);
    if (stub == nullptr) {
        g_water_selection_original = nullptr;
        append_log(bridge_module,
            "water selection capture unavailable: near stub allocation failed");
        return false;
    }
    write_absolute_jump(stub, reinterpret_cast<std::uintptr_t>(&water_selection_detour));
    const std::intptr_t difference = stub - (call + 5);
    if (difference < kMinRel32 || difference > kMaxRel32) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_water_selection_original = nullptr;
        append_log(bridge_module,
            "water selection capture unavailable: near stub outside rel32 range");
        return false;
    }
    const std::int32_t relative = static_cast<std::int32_t>(difference);
    DWORD old_protection = 0;
    if (!VirtualProtect(call, 5, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(stub, 0, MEM_RELEASE);
        g_water_selection_original = nullptr;
        append_log(bridge_module,
            "water selection capture unavailable: call protection failed");
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{reinterpret_cast<std::uintptr_t>(call), 5}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(call, 5, old_protection, &ignored);
        VirtualFree(stub, 0, MEM_RELEASE);
        g_water_selection_original = nullptr;
        append_log(bridge_module,
            "water selection capture unavailable: could not safely suspend game threads");
        return false;
    }
    call[0] = 0xE8;
    std::memcpy(call + 1, &relative, sizeof(relative));
    FlushInstructionCache(GetCurrentProcess(), call, 5);
    DWORD ignored = 0;
    VirtualProtect(call, 5, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_water_selection_stub = stub;
    g_water_selection_call = call;
    std::ostringstream line;
    line << "water selection capture installed; call="
         << format_address(reinterpret_cast<std::uintptr_t>(call))
         << " selector=" << format_address(
             reinterpret_cast<std::uintptr_t>(g_water_selection_original));
    append_log(bridge_module, line.str());
    return true;
#endif
}

bool install_load_model_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_load_model_original != nullptr) return true;
    const SignatureMatch match = scan_executable_function_entry(executable, kLoadModel);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module, "load-model capture unavailable: matches=" +
            std::to_string(match.count));
        return false;
    }
    constexpr std::size_t copied = 15;
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, copied + 16, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) return false;
    std::memcpy(trampoline, target, copied);
    write_absolute_indirect_jump(trampoline + copied, match.address + copied);
    g_load_model_original = reinterpret_cast<LoadModelFunction>(trampoline);
    DWORD old_protection = 0;
    if (!VirtualProtect(target, copied, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_load_model_original = nullptr;
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch({{match.address, copied}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(target, copied, old_protection, &ignored);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_load_model_original = nullptr;
        return false;
    }
    write_absolute_jump(target, reinterpret_cast<std::uintptr_t>(&load_model_detour));
    std::memset(target + 12, 0x90, copied - 12);
    FlushInstructionCache(GetCurrentProcess(), target, copied);
    DWORD ignored = 0;
    VirtualProtect(target, copied, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_load_model_target = target;
    g_load_model_trampoline = trampoline;
    append_log(bridge_module, "load-model capture installed; entry=" +
        format_address(match.address));
    return true;
#endif
}

bool install_descriptor_context_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_descriptor_context_host_original != nullptr) return true;
    const SignatureMatch match = scan_executable_function_entry(
        executable, kDescriptorContextHost);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module, "descriptor context capture unavailable: matches=" +
            std::to_string(match.count));
        return false;
    }
    constexpr std::size_t copied = 19;
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, copied + 16, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) return false;
    std::memcpy(trampoline, target, copied);
    write_absolute_indirect_jump(trampoline + copied, match.address + copied);
    g_descriptor_context_host_original =
        reinterpret_cast<DescriptorContextHostFunction>(trampoline);
    DWORD old_protection = 0;
    if (!VirtualProtect(target, copied, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_context_host_original = nullptr;
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch({{match.address, copied}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(target, copied, old_protection, &ignored);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_context_host_original = nullptr;
        return false;
    }
    write_absolute_jump(
        target, reinterpret_cast<std::uintptr_t>(&descriptor_context_host_detour));
    std::memset(target + 12, 0x90, copied - 12);
    FlushInstructionCache(GetCurrentProcess(), target, copied);
    DWORD ignored = 0;
    VirtualProtect(target, copied, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_descriptor_context_host_target = target;
    g_descriptor_context_host_trampoline = trampoline;
    append_log(bridge_module, "descriptor context capture installed; entry=" +
        format_address(match.address));
    return true;
#endif
}

#if STELLARRY_GNAT_DESCRIPTOR_BATCH_DIAGNOSTIC
bool install_descriptor_selector_capture(HMODULE bridge_module, HMODULE executable) {
    if (g_descriptor_selector_wrapper_original != nullptr) return true;
    const SignatureMatch match = scan_executable_text(
        executable, kDescriptorSelectorWrapper);
    if (match.count != 1 || match.address == 0) {
        append_log(
            bridge_module,
            "descriptor selector diagnostic unavailable: matches=" +
                std::to_string(match.count));
        return false;
    }
    // Complete instruction boundary: mov [rsp+10h],rbx (5), push rdi (1),
    // sub rsp,80h (7), xor edi,edi (2) = 15 bytes.
    constexpr std::size_t copied = 15;
    const std::uint8_t expected[copied] = {
        0x48, 0x89, 0x5C, 0x24, 0x10, 0x57, 0x48,
        0x81, 0xEC, 0x80, 0x00, 0x00, 0x00, 0x33, 0xFF,
    };
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    if (!readable_range(match.address, copied) ||
        std::memcmp(target, expected, copied) != 0) {
        append_log(
            bridge_module,
            "descriptor selector diagnostic unavailable: prologue contract changed");
        return false;
    }
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, copied + 16, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) return false;
    std::memcpy(trampoline, target, copied);
    write_absolute_indirect_jump(trampoline + copied, match.address + copied);
    g_descriptor_selector_wrapper_original =
        reinterpret_cast<DescriptorSelectorWrapperFunction>(trampoline);
    DWORD old_protection = 0;
    if (!VirtualProtect(target, copied, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_selector_wrapper_original = nullptr;
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch({{match.address, copied}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(target, copied, old_protection, &ignored);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_selector_wrapper_original = nullptr;
        return false;
    }
    write_absolute_jump(
        target,
        reinterpret_cast<std::uintptr_t>(&descriptor_selector_wrapper_detour));
    std::memset(target + 12, 0x90, copied - 12);
    FlushInstructionCache(GetCurrentProcess(), target, copied);
    DWORD ignored = 0;
    VirtualProtect(target, copied, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_descriptor_selector_wrapper_target = target;
    g_descriptor_selector_wrapper_trampoline = trampoline;
    append_log(
        bridge_module,
        "descriptor selector diagnostic installed; entry=" +
            format_address(match.address));
    return true;
}

bool install_descriptor_request_capture(HMODULE bridge_module, HMODULE executable) {
    if (g_descriptor_request_update_original != nullptr) return true;
    const SignatureMatch match = scan_executable_text(
        executable, kDescriptorRequestUpdate);
    if (match.count != 1 || match.address == 0) {
        append_log(
            bridge_module,
            "descriptor request diagnostic unavailable: matches=" +
                std::to_string(match.count));
        return false;
    }
    constexpr std::size_t copied = 14;
    const std::uint8_t expected[copied] = {
        0x40, 0x53, 0x56, 0x57, 0x48, 0x81, 0xEC,
        0x00, 0x01, 0x00, 0x00, 0x48, 0x8B, 0xF9,
    };
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    if (!readable_range(match.address, copied) ||
        std::memcmp(target, expected, copied) != 0) {
        append_log(
            bridge_module,
            "descriptor request diagnostic unavailable: prologue contract changed");
        return false;
    }
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, copied + 16, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) return false;
    std::memcpy(trampoline, target, copied);
    write_absolute_indirect_jump(trampoline + copied, match.address + copied);
    g_descriptor_request_update_original =
        reinterpret_cast<DescriptorRequestUpdateFunction>(trampoline);
    DWORD old_protection = 0;
    if (!VirtualProtect(target, copied, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_request_update_original = nullptr;
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch({{match.address, copied}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(target, copied, old_protection, &ignored);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_request_update_original = nullptr;
        return false;
    }
    write_absolute_jump(
        target,
        reinterpret_cast<std::uintptr_t>(&descriptor_request_update_detour));
    std::memset(target + 12, 0x90, copied - 12);
    FlushInstructionCache(GetCurrentProcess(), target, copied);
    DWORD ignored = 0;
    VirtualProtect(target, copied, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_descriptor_request_update_target = target;
    g_descriptor_request_update_trampoline = trampoline;
    append_log(
        bridge_module,
        "descriptor request diagnostic installed; entry=" +
            format_address(match.address));
    return true;
}

bool install_descriptor_batch_capture(HMODULE bridge_module, HMODULE executable) {
    if (g_descriptor_batch_original != nullptr) return true;
    const SignatureMatch match = scan_executable_text(executable, kDescriptorBatch);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module, "descriptor batch diagnostic unavailable: matches=" +
            std::to_string(match.count));
        return false;
    }
    constexpr std::size_t copied = 15;
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, copied + 16, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) return false;
    std::memcpy(trampoline, target, copied);
    write_absolute_indirect_jump(trampoline + copied, match.address + copied);
    g_descriptor_batch_original = reinterpret_cast<DescriptorBatchFunction>(trampoline);
    DWORD old_protection = 0;
    if (!VirtualProtect(target, copied, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_batch_original = nullptr;
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch({{match.address, copied}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(target, copied, old_protection, &ignored);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_batch_original = nullptr;
        return false;
    }
    write_absolute_jump(
        target, reinterpret_cast<std::uintptr_t>(&descriptor_batch_detour));
    std::memset(target + 12, 0x90, copied - 12);
    FlushInstructionCache(GetCurrentProcess(), target, copied);
    DWORD ignored = 0;
    VirtualProtect(target, copied, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_descriptor_batch_target = target;
    g_descriptor_batch_trampoline = trampoline;
    append_log(bridge_module, "descriptor batch diagnostic installed; entry=" +
        format_address(match.address));
    return true;
}

bool install_creature_runtime_capture(
    HMODULE bridge_module, HMODULE executable) {
    if (g_role_to_spawn_data_original != nullptr &&
        g_creature_filename_lookup_original != nullptr &&
        g_spawn_individual_original != nullptr) {
        return true;
    }
    const SignatureMatch role = scan_executable_function_entry(executable, kRoleToSpawnData);
    const SignatureMatch filename = scan_executable_function_entry(
        executable, kCreatureFilenameLookup);
    const SignatureMatch spawn = scan_executable_function_entry(executable, kSpawnIndividual);
    const SignatureMatch spawn_async = scan_executable_function_entry(
        executable, kSpawnAsyncFilenameLookupHost);
    if (role.count != 1 || role.address == 0 ||
        filename.count != 1 || filename.address == 0 ||
        spawn.count != 1 || spawn.address == 0 ||
        spawn_async.count != 1 || spawn_async.address == 0) {
        std::ostringstream line;
        line << "creature runtime diagnostic unavailable: role_matches="
             << role.count << " filename_matches=" << filename.count
             << " spawn_matches=" << spawn.count
             << " spawn_async_matches=" << spawn_async.count;
        append_log(bridge_module, line.str());
        return false;
    }

    constexpr std::size_t role_copied = 15;
    constexpr std::size_t spawn_copied = 14;
    const std::uint8_t role_expected[role_copied] = {
        0x48, 0x89, 0x5C, 0x24, 0x08,
        0x48, 0x89, 0x6C, 0x24, 0x10,
        0x48, 0x89, 0x74, 0x24, 0x18,
    };
    const std::uint8_t spawn_expected[spawn_copied] = {
        0x4C, 0x89, 0x44, 0x24, 0x18,
        0x48, 0x89, 0x4C, 0x24, 0x08,
        0x55, 0x53, 0x56, 0x57,
    };
    auto* role_target = reinterpret_cast<std::uint8_t*>(role.address);
    auto* spawn_target = reinterpret_cast<std::uint8_t*>(spawn.address);
    const SignatureMatch filename_call_match = scan_executable_text_call(
        executable, kSpawnAsyncFilenameLookupHost);
    auto* filename_call = reinterpret_cast<std::uint8_t*>(filename_call_match.address);
    std::int32_t original_filename_relative = 0;
    if (filename_call_match.count != 1 ||
        !readable_range(
            reinterpret_cast<std::uintptr_t>(filename_call), 5) ||
        filename_call[0] != 0xE8) {
        append_log(
            bridge_module,
            "creature runtime diagnostic unavailable: SpawnAsync lookup opcode changed");
        return false;
    }
    std::memcpy(
        &original_filename_relative, filename_call + 1,
        sizeof(original_filename_relative));
    const auto filename_call_target = reinterpret_cast<std::uintptr_t>(
        filename_call + 5) + original_filename_relative;
    if (!readable_range(role.address, role_copied) ||
        !readable_range(spawn.address, spawn_copied) ||
        std::memcmp(role_target, role_expected, role_copied) != 0 ||
        std::memcmp(spawn_target, spawn_expected, spawn_copied) != 0 ||
        filename_call_target != filename.address) {
        append_log(
            bridge_module,
            "creature runtime diagnostic unavailable: entry/call target contract changed");
        return false;
    }

    auto* role_trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, role_copied + 16, MEM_COMMIT | MEM_RESERVE,
        PAGE_EXECUTE_READWRITE));
    auto* filename_stub = allocate_near(
        reinterpret_cast<std::uintptr_t>(filename_call), 32);
    auto* spawn_trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, spawn_copied + 16, MEM_COMMIT | MEM_RESERVE,
        PAGE_EXECUTE_READWRITE));
    if (role_trampoline == nullptr || filename_stub == nullptr ||
        spawn_trampoline == nullptr) {
        if (role_trampoline != nullptr) VirtualFree(role_trampoline, 0, MEM_RELEASE);
        if (filename_stub != nullptr) VirtualFree(filename_stub, 0, MEM_RELEASE);
        if (spawn_trampoline != nullptr) VirtualFree(spawn_trampoline, 0, MEM_RELEASE);
        append_log(
            bridge_module,
            "creature runtime diagnostic unavailable: trampoline allocation");
        return false;
    }
    std::memcpy(role_trampoline, role_target, role_copied);
    std::memcpy(spawn_trampoline, spawn_target, spawn_copied);
    write_absolute_indirect_jump(
        role_trampoline + role_copied, role.address + role_copied);
    write_absolute_indirect_jump(
        spawn_trampoline + spawn_copied, spawn.address + spawn_copied);
    write_absolute_jump(
        filename_stub,
        reinterpret_cast<std::uintptr_t>(&creature_filename_lookup_detour));
    const std::intptr_t filename_difference = filename_stub - (filename_call + 5);
    if (filename_difference < kMinRel32 || filename_difference > kMaxRel32) {
        VirtualFree(role_trampoline, 0, MEM_RELEASE);
        VirtualFree(filename_stub, 0, MEM_RELEASE);
        VirtualFree(spawn_trampoline, 0, MEM_RELEASE);
        append_log(
            bridge_module,
            "creature runtime diagnostic unavailable: SpawnAsync stub outside rel32 range");
        return false;
    }
    const std::int32_t filename_relative = static_cast<std::int32_t>(
        filename_difference);

    DWORD role_protection = 0;
    DWORD filename_protection = 0;
    DWORD spawn_protection = 0;
    const bool role_writable = VirtualProtect(
        role_target, role_copied, PAGE_EXECUTE_READWRITE, &role_protection) != 0;
    const bool filename_writable = VirtualProtect(
        filename_call, 5, PAGE_EXECUTE_READWRITE, &filename_protection) != 0;
    const bool spawn_writable = VirtualProtect(
        spawn_target, spawn_copied, PAGE_EXECUTE_READWRITE, &spawn_protection) != 0;
    if (!role_writable || !filename_writable || !spawn_writable) {
        DWORD ignored = 0;
        if (role_writable) {
            VirtualProtect(role_target, role_copied, role_protection, &ignored);
        }
        if (filename_writable) {
            VirtualProtect(
                filename_call, 5, filename_protection, &ignored);
        }
        if (spawn_writable) {
            VirtualProtect(spawn_target, spawn_copied, spawn_protection, &ignored);
        }
        VirtualFree(role_trampoline, 0, MEM_RELEASE);
        VirtualFree(filename_stub, 0, MEM_RELEASE);
        VirtualFree(spawn_trampoline, 0, MEM_RELEASE);
        append_log(
            bridge_module,
            "creature runtime diagnostic unavailable: target protection");
        return false;
    }

    g_role_to_spawn_data_original = reinterpret_cast<RoleToSpawnDataFunction>(
        role_trampoline);
    g_creature_filename_lookup_original =
        reinterpret_cast<CreatureFilenameLookupFunction>(filename.address);
    g_spawn_individual_original = reinterpret_cast<SpawnIndividualFunction>(
        spawn_trampoline);
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{role.address, role_copied},
             {reinterpret_cast<std::uintptr_t>(filename_call), 5},
             {spawn.address, spawn_copied}},
            suspended)) {
        DWORD ignored = 0;
        VirtualProtect(role_target, role_copied, role_protection, &ignored);
        VirtualProtect(
            filename_call, 5, filename_protection, &ignored);
        VirtualProtect(spawn_target, spawn_copied, spawn_protection, &ignored);
        VirtualFree(role_trampoline, 0, MEM_RELEASE);
        VirtualFree(filename_stub, 0, MEM_RELEASE);
        VirtualFree(spawn_trampoline, 0, MEM_RELEASE);
        g_role_to_spawn_data_original = nullptr;
        g_creature_filename_lookup_original = nullptr;
        g_spawn_individual_original = nullptr;
        return false;
    }
    write_absolute_jump(
        role_target,
        reinterpret_cast<std::uintptr_t>(&role_to_spawn_data_detour));
    std::memset(role_target + 12, 0x90, role_copied - 12);
    filename_call[0] = 0xE8;
    std::memcpy(filename_call + 1, &filename_relative, sizeof(filename_relative));
    write_absolute_jump(
        spawn_target,
        reinterpret_cast<std::uintptr_t>(&spawn_individual_detour));
    std::memset(spawn_target + 12, 0x90, spawn_copied - 12);
    FlushInstructionCache(GetCurrentProcess(), role_target, role_copied);
    FlushInstructionCache(GetCurrentProcess(), filename_call, 5);
    FlushInstructionCache(GetCurrentProcess(), spawn_target, spawn_copied);
    DWORD ignored = 0;
    VirtualProtect(role_target, role_copied, role_protection, &ignored);
    VirtualProtect(
        filename_call, 5, filename_protection, &ignored);
    VirtualProtect(spawn_target, spawn_copied, spawn_protection, &ignored);
    resume_suspended_threads(suspended);

    g_role_to_spawn_data_target = role_target;
    g_role_to_spawn_data_trampoline = role_trampoline;
    g_creature_filename_lookup_target = filename_call;
    g_spawn_async_lookup_call_return_rva =
        reinterpret_cast<std::uintptr_t>(filename_call + 5) -
        reinterpret_cast<std::uintptr_t>(GetModuleHandleW(nullptr));
    g_creature_filename_lookup_trampoline = filename_stub;
    g_spawn_individual_target = spawn_target;
    g_spawn_individual_trampoline = spawn_trampoline;
    append_log(
        bridge_module,
        "creature runtime diagnostic installed; role=" +
            format_address(role.address) + " filename=" +
            format_address(filename.address) + " filename_call=" +
            format_address(reinterpret_cast<std::uintptr_t>(filename_call)) +
            " spawn=" +
            format_address(spawn.address));
    return true;
}
#endif

bool install_descriptor_capture(HMODULE bridge_module, HMODULE executable) {
#if !STELLARRY_GNAT_NMS_CURRENT
    (void)bridge_module;
    (void)executable;
    return true;
#else
    if (g_descriptor_recursive_original != nullptr) {
        return true;
    }
    append_log(bridge_module, "descriptor capture resolution started");
    const SignatureMatch recursive = scan_executable_function_entry(
        executable, kDescriptorRecursive);
    if (recursive.count != 1 || recursive.address == 0) {
        std::ostringstream line;
        line << "descriptor capture unavailable: recursive entry matches="
             << recursive.count;
        append_log(bridge_module, line.str());
        return false;
    }

    std::uint8_t* calls[3] = {};
    for (std::size_t kind = 0; kind < 3; ++kind) {
        const auto candidates = scan_executable_text_call_addresses(
            executable, kDescriptorCallSites[kind]);
        append_log(bridge_module, "descriptor callsite resolution completed; kind=" +
            std::to_string(kind) + " candidates=" + std::to_string(candidates.size()));
        std::size_t matching_targets = 0;
        for (const auto candidate : candidates) {
            auto* call = reinterpret_cast<std::uint8_t*>(candidate);
            if (!readable_range(reinterpret_cast<std::uintptr_t>(call), 5) ||
                call[0] != 0xE8) {
                continue;
            }
            std::int32_t displacement = 0;
            std::memcpy(&displacement, call + 1, sizeof(displacement));
            const auto target = reinterpret_cast<std::uintptr_t>(call + 5) +
                displacement;
            if (target == recursive.address) {
                calls[kind] = call;
                ++matching_targets;
            }
        }
        if (matching_targets != 1 || calls[kind] == nullptr) {
            std::ostringstream line;
            line << "descriptor capture unavailable: callsite kind=" << kind
                 << " candidates=" << candidates.size()
                 << " matching_recursive=" << matching_targets;
            append_log(bridge_module, line.str());
            return false;
        }
    }

    constexpr std::size_t kDescriptorCopiedBytes = 15;
    auto* target = reinterpret_cast<std::uint8_t*>(recursive.address);
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, kDescriptorCopiedBytes + 16,
        MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) {
        append_log(bridge_module,
            "descriptor capture unavailable: entry trampoline allocation failed");
        return false;
    }
    std::memcpy(trampoline, target, kDescriptorCopiedBytes);
    write_absolute_indirect_jump(
        trampoline + kDescriptorCopiedBytes, recursive.address + kDescriptorCopiedBytes);
    for (std::size_t kind = 0; kind < 3; ++kind) {
        g_descriptor_recursive_calls[kind] = calls[kind];
    }
    g_descriptor_recursive_original =
        reinterpret_cast<DescriptorRecursiveFunction>(trampoline);
    DWORD old_protection = 0;
    if (!VirtualProtect(
            target, kDescriptorCopiedBytes, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_recursive_original = nullptr;
        append_log(bridge_module,
            "descriptor capture unavailable: entry protection failed");
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{recursive.address, kDescriptorCopiedBytes}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(target, kDescriptorCopiedBytes, old_protection, &ignored);
        VirtualFree(trampoline, 0, MEM_RELEASE);
        g_descriptor_recursive_original = nullptr;
        append_log(bridge_module,
            "descriptor capture unavailable: could not safely suspend game threads");
        return false;
    }
    write_absolute_jump(
        target, reinterpret_cast<std::uintptr_t>(&descriptor_recursive_entry_detour));
    std::memset(target + 12, 0x90, kDescriptorCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kDescriptorCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kDescriptorCopiedBytes, old_protection, &ignored);
    resume_suspended_threads(suspended);
    g_descriptor_recursive_target = target;
    g_descriptor_recursive_trampoline = trampoline;
    std::ostringstream line;
    line << "descriptor capture installed; recursive="
         << format_address(recursive.address);
    for (std::size_t kind = 0; kind < 3; ++kind) {
        line << " call" << kind << '='
             << format_address(reinterpret_cast<std::uintptr_t>(calls[kind]));
    }
    append_log(bridge_module, line.str());
    return true;
#endif
}

extern "C" std::int64_t __fastcall respawn_probe_detour(void* self) {
    if (InterlockedCompareExchange(&g_warp_pending, 0, 1) == 1) {
        if (InterlockedCompareExchange(&g_pending_destination_valid, 1, 1) == 1) {
            reapply_pending_destination("respawn location after reapply", g_bridge_module);
        } else {
            log_player_location("respawn location without pending destination", g_bridge_module);
        }
        append_log(g_bridge_module, "respawn probe returning Portal=0xB");
        return kRespawnPortal;
    }

    const RespawnReasonFunction original = g_respawn_original;
    const std::int64_t result = original == nullptr ? 0 : original(self);
    if (InterlockedCompareExchange(&g_respawn_call_logged, 1, 0) == 0) {
        append_log(g_bridge_module, "respawn probe invoked; original result=" + std::to_string(result));
    }
    return result;
}

extern "C" std::int64_t __fastcall application_update_detour(void* self) {
    const auto global_slot = g_application_global_slot;
    std::uintptr_t global_value = 0;
    if (global_slot != 0 && readable_range(global_slot, sizeof(global_value))) {
        global_value = *reinterpret_cast<volatile std::uintptr_t*>(global_slot);
    }
    if (InterlockedCompareExchange(&g_application_callback_logged, 1, 0) == 0) {
        std::ostringstream line;
        line << "application update callback; self="
             << format_address(reinterpret_cast<std::uintptr_t>(self))
             << " global_slot=" << format_address(global_slot)
             << " global_value=" << format_address(global_value)
             << " application=" << format_address(g_application);
        append_log(g_bridge_module, line.str());
    }
    const ApplicationUpdateFunction original = g_application_original;
    std::int64_t result = 0;
    if (original != nullptr) {
        result = original(self);
    }

    static volatile LONG update_count = 0;
    InterlockedIncrement(&update_count);
    return result;
}

extern "C" void __fastcall state_change_detour(
    void* self, std::uintptr_t new_state, std::uintptr_t user_data, bool force) {
    const StateChangeFunction original = g_state_change_original;

    char state_name[17] = {};
    if (new_state != 0 && readable_range(new_state, 16)) {
        std::memcpy(state_name, reinterpret_cast<const void*>(new_state), 16);
    }
    std::ostringstream state_line;
    state_line << "application state change; state="
               << (state_name[0] != '\0' ? state_name : "<unreadable>")
               << " address=" << format_address(new_state)
               << " force=" << static_cast<int>(force);
    append_log(g_bridge_module, state_line.str());

    if (self != nullptr && g_application == 0) {
        g_application = reinterpret_cast<std::uintptr_t>(self);
        append_log(g_bridge_module, "application captured from StateChange; this=" +
            format_address(reinterpret_cast<std::uintptr_t>(self)));
    }

    if (original != nullptr) {
        original(self, new_state, user_data, force);
    }

    if (std::strncmp(state_name, "APPVIEW", sizeof(state_name)) == 0) {
        if (InterlockedCompareExchange(&g_game_state_install_state, 2, 2) == 2) {
            rearm_game_state_probe(g_bridge_module);
        }
        InterlockedExchange(&g_restore_capture_suspended, 0);
    }

}

extern "C" void __fastcall player_state_load_detour(
    void* self, void* data, std::uintptr_t a3, bool network_client_load,
    bool loading_for_reset, std::uint32_t a6) {
    const PlayerStateLoadFunction original = g_player_state_load_original;
    if (InterlockedCompareExchange(&g_pending_destination_valid, 1, 1) == 1) {
        const Destination destination = g_pending_destination;
        if (player_state_data_matches_destination(
                reinterpret_cast<std::uintptr_t>(data), destination)) {
            InterlockedExchange(&g_player_state_destination_applied, 1);
            append_log(g_bridge_module,
                "LoadFromData destination confirmed in refreshed native player-state data");
        } else {
            append_log(g_bridge_module,
                "LoadFromData destination mismatch after native cache reset");
        }
    }

    if (original != nullptr) {
        original(self, data, a3, network_client_load, loading_for_reset, a6);
    }

    std::ostringstream line;
    line << "player state LoadFromData callback; self="
         << format_address(reinterpret_cast<std::uintptr_t>(self))
         << " data=" << format_address(reinterpret_cast<std::uintptr_t>(data))
         << " a3=" << format_address(a3)
         << " network=" << static_cast<int>(network_client_load)
         << " reset=" << static_cast<int>(loading_for_reset)
         << " a6=" << a6
         << " pending=" << InterlockedCompareExchange(&g_pending_destination_valid, 1, 1);
    append_log(g_bridge_module, line.str());
}

bool install_player_state_load_probe(HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_player_state_load_install_state, 1, 0) != 0) {
        return true;
    }

    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "player state load probe install failed: NMS module unavailable");
        InterlockedExchange(&g_player_state_load_install_state, -1);
        return false;
    }

    const SignatureMatch match = scan_executable_function_entry(
        executable, kPlayerStateLoadFromData);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module, "player state load probe install skipped: signature is not unique");
        InterlockedExchange(&g_player_state_load_install_state, -1);
        return false;
    }

    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    if (target[0] != 0x44 || target[1] != 0x88 || target[5] != 0x4C ||
        target[10] != 0x48 || target[15] != 0x48 || target[48] != 0x48 ||
        target[49] != 0x8D || target[50] != 0x0D || target[58] != 0xE8) {
        append_log(bridge_module, "player state load probe install skipped: unexpected prologue");
        InterlockedExchange(&g_player_state_load_install_state, -1);
        return false;
    }

    auto* trampoline = allocate_near(match.address, kPlayerStateLoadCopiedBytes + 16);
    if (trampoline == nullptr) {
        append_log(bridge_module, "player state load probe install failed: near trampoline allocation");
        InterlockedExchange(&g_player_state_load_install_state, -1);
        return false;
    }
    std::memcpy(trampoline, target, kPlayerStateLoadCopiedBytes);

    std::int32_t old_disp = 0;
    std::memcpy(&old_disp, target + 51, sizeof(old_disp));
    const auto rip_target = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(match.address + 55) + old_disp);
    const auto new_rip_disp = static_cast<std::intptr_t>(rip_target) -
        static_cast<std::intptr_t>(reinterpret_cast<std::uintptr_t>(trampoline) + 55);
    if (new_rip_disp < kMinRel32 || new_rip_disp > kMaxRel32) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "player state load probe install failed: RIP relocation out of range");
        InterlockedExchange(&g_player_state_load_install_state, -1);
        return false;
    }
    const auto relocated_rip_disp = static_cast<std::int32_t>(new_rip_disp);
    std::memcpy(trampoline + 51, &relocated_rip_disp, sizeof(relocated_rip_disp));

    std::memcpy(&old_disp, target + 59, sizeof(old_disp));
    const auto call_target = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(match.address + 63) + old_disp);
    const auto new_call_disp = static_cast<std::intptr_t>(call_target) -
        static_cast<std::intptr_t>(reinterpret_cast<std::uintptr_t>(trampoline) + 63);
    if (new_call_disp < kMinRel32 || new_call_disp > kMaxRel32) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "player state load probe install failed: CALL relocation out of range");
        InterlockedExchange(&g_player_state_load_install_state, -1);
        return false;
    }
    const auto relocated_call_disp = static_cast<std::int32_t>(new_call_disp);
    std::memcpy(trampoline + 59, &relocated_call_disp, sizeof(relocated_call_disp));
    write_absolute_indirect_jump(trampoline + kPlayerStateLoadCopiedBytes,
        match.address + kPlayerStateLoadCopiedBytes);
    g_player_state_load_original = reinterpret_cast<PlayerStateLoadFunction>(trampoline);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, kPlayerStateLoadCopiedBytes, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "player state load probe install failed: target protection");
        InterlockedExchange(&g_player_state_load_install_state, -1);
        return false;
    }
    write_absolute_jump(target, reinterpret_cast<std::uintptr_t>(&player_state_load_detour));
    std::memset(target + 12, 0x90, kPlayerStateLoadCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kPlayerStateLoadCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kPlayerStateLoadCopiedBytes, old_protection, &ignored);

    std::ostringstream line;
    line << "player state load probe installed; target=" << format_address(match.address)
         << " trampoline=" << format_address(reinterpret_cast<std::uintptr_t>(trampoline))
         << " copied=" << kPlayerStateLoadCopiedBytes;
    append_log(bridge_module, line.str());
    return true;
}

extern "C" std::int64_t __fastcall spawn_state_consumer_detour(
    void* self, std::int32_t respawn_reason, std::uintptr_t a3,
    std::uintptr_t a4, std::uintptr_t a5, void* source_spawn_state) {
    const LONG call_index = InterlockedIncrement(&g_spawn_state_consumer_call_count);
    if (call_index <= 8) {
        std::ostringstream line;
        line << "spawn state consumer enter; call=" << call_index
             << " self=" << format_address(reinterpret_cast<std::uintptr_t>(self))
             << " respawn_reason=" << respawn_reason
             << " a3=" << format_address(a3)
             << " a4=" << format_address(a4)
             << " a5=" << format_address(a5)
             << " source=" << format_address(reinterpret_cast<std::uintptr_t>(source_spawn_state));
        append_log(g_bridge_module, line.str());
        log_spawn_state_at("spawn state source before native consumer",
            reinterpret_cast<std::uintptr_t>(source_spawn_state), g_bridge_module);
    }

    if (InterlockedCompareExchange(&g_pending_destination_valid, 1, 1) == 1 &&
        source_spawn_state != nullptr) {
        const Destination destination = g_pending_destination;
        if (spawn_position_matches_destination(
                reinterpret_cast<std::uintptr_t>(source_spawn_state), destination)) {
            InterlockedExchange(&g_spawn_position_applied, 1);
            append_log(g_bridge_module,
                "spawn position confirmed in refreshed native source spawn state");
        } else {
            append_log(g_bridge_module,
                "spawn position mismatch after native cache reset");
        }
    }

    const SpawnStateConsumerFunction original = g_spawn_state_consumer_original;
    const std::int64_t result = original == nullptr
        ? 0
        : original(self, respawn_reason, a3, a4, a5, source_spawn_state);

    if (call_index <= 8) {
        if (self != nullptr) {
            log_spawn_state_at("saved spawn after native consumer",
                reinterpret_cast<std::uintptr_t>(self) + kSavedSpawnStateOffset,
                g_bridge_module);
        }
        append_log(g_bridge_module, "spawn state consumer leave; call=" +
            std::to_string(call_index) + " result=" + std::to_string(result));
    }
    return result;
}

bool install_spawn_state_consumer_probe(HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_spawn_state_consumer_install_state, 1, 0) != 0) {
        return true;
    }

    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "spawn state consumer probe failed: NMS module unavailable");
        InterlockedExchange(&g_spawn_state_consumer_install_state, -1);
        return false;
    }
    const SignatureMatch match = scan_executable_function_entry(
        executable, kSpawnStateConsumer);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module,
            "spawn state consumer probe skipped: signature is not unique");
        InterlockedExchange(&g_spawn_state_consumer_install_state, -1);
        return false;
    }

    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    if (target[0] != 0x44 || target[5] != 0x4C || target[10] != 0x89 ||
        target[14] != 0x55 || target[18] != 0x41 || target[24] != 0x41) {
        append_log(bridge_module,
            "spawn state consumer probe skipped: unexpected prologue");
        InterlockedExchange(&g_spawn_state_consumer_install_state, -1);
        return false;
    }

    auto* trampoline = allocate_near(match.address, kSpawnStateConsumerCopiedBytes + 16);
    if (trampoline == nullptr) {
        append_log(bridge_module,
            "spawn state consumer probe failed: near trampoline allocation");
        InterlockedExchange(&g_spawn_state_consumer_install_state, -1);
        return false;
    }
    std::memcpy(trampoline, target, kSpawnStateConsumerCopiedBytes);
    write_absolute_indirect_jump(trampoline + kSpawnStateConsumerCopiedBytes,
        match.address + kSpawnStateConsumerCopiedBytes);
    g_spawn_state_consumer_original =
        reinterpret_cast<SpawnStateConsumerFunction>(trampoline);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, kSpawnStateConsumerCopiedBytes,
            PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module,
            "spawn state consumer probe failed: target protection");
        InterlockedExchange(&g_spawn_state_consumer_install_state, -1);
        return false;
    }
    write_absolute_jump(target,
        reinterpret_cast<std::uintptr_t>(&spawn_state_consumer_detour));
    std::memset(target + 12, 0x90, kSpawnStateConsumerCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kSpawnStateConsumerCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kSpawnStateConsumerCopiedBytes, old_protection, &ignored);

    std::ostringstream line;
    line << "spawn state consumer probe installed; target="
         << format_address(match.address)
         << " trampoline=" << format_address(reinterpret_cast<std::uintptr_t>(trampoline))
         << " copied=" << kSpawnStateConsumerCopiedBytes;
    append_log(bridge_module, line.str());
    return true;
}

extern "C" void __fastcall spawn_state_builder_detour(
    void* game_state, void* spawn_state, bool use_death_position) {
    const LONG call_index = InterlockedIncrement(&g_spawn_state_builder_call_count);
    if (call_index <= 12) {
        std::ostringstream line;
        line << "spawn state builder enter; call=" << call_index
             << " game_state=" << format_address(reinterpret_cast<std::uintptr_t>(game_state))
             << " spawn_state=" << format_address(reinterpret_cast<std::uintptr_t>(spawn_state))
             << " use_death_position=" << static_cast<int>(use_death_position);
        append_log(g_bridge_module, line.str());
        log_spawn_state_at("spawn state before native builder",
            reinterpret_cast<std::uintptr_t>(spawn_state), g_bridge_module);
    }

    const SpawnStateBuilderFunction original = g_spawn_state_builder_original;
    if (original != nullptr) {
        original(game_state, spawn_state, use_death_position);
    }

    if (call_index <= 12) {
        log_spawn_state_at("spawn state after native builder",
            reinterpret_cast<std::uintptr_t>(spawn_state), g_bridge_module);
        append_log(g_bridge_module,
            "spawn state builder leave; call=" + std::to_string(call_index));
    }
}

bool install_spawn_state_builder_probe(HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_spawn_state_builder_install_state, 1, 0) != 0) {
        return true;
    }
    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "spawn state builder probe failed: NMS module unavailable");
        InterlockedExchange(&g_spawn_state_builder_install_state, -1);
        return false;
    }
    const SignatureMatch match = scan_executable_function_entry(
        executable, kSpawnStateBuilder);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module,
            "spawn state builder probe skipped: signature is not unique");
        InterlockedExchange(&g_spawn_state_builder_install_state, -1);
        return false;
    }
    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    auto* trampoline = allocate_near(match.address, kSpawnStateBuilderCopiedBytes + 16);
    if (trampoline == nullptr) {
        append_log(bridge_module,
            "spawn state builder probe failed: near trampoline allocation");
        InterlockedExchange(&g_spawn_state_builder_install_state, -1);
        return false;
    }
    std::memcpy(trampoline, target, kSpawnStateBuilderCopiedBytes);
    write_absolute_indirect_jump(trampoline + kSpawnStateBuilderCopiedBytes,
        match.address + kSpawnStateBuilderCopiedBytes);
    g_spawn_state_builder_original = reinterpret_cast<SpawnStateBuilderFunction>(trampoline);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, kSpawnStateBuilderCopiedBytes,
            PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "spawn state builder probe failed: target protection");
        InterlockedExchange(&g_spawn_state_builder_install_state, -1);
        return false;
    }
    write_absolute_jump(target,
        reinterpret_cast<std::uintptr_t>(&spawn_state_builder_detour));
    std::memset(target + 12, 0x90, kSpawnStateBuilderCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kSpawnStateBuilderCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kSpawnStateBuilderCopiedBytes, old_protection, &ignored);

    append_log(bridge_module, "spawn state builder probe installed; target=" +
        format_address(match.address) + " trampoline=" +
        format_address(reinterpret_cast<std::uintptr_t>(trampoline)));
    return true;
}

bool install_state_change_probe(HMODULE bridge_module) {
    const LONG previous_state = InterlockedCompareExchange(&g_state_change_install_state, 1, 0);
    if (previous_state != 0) {
        return previous_state == 2;
    }

    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "state change probe install failed: NMS module unavailable");
        InterlockedExchange(&g_state_change_install_state, -1);
        return false;
    }

    const SignatureMatch match = scan_executable_function_entry(executable, kStateChange);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module, "state change probe install skipped: signature is not unique");
        InterlockedExchange(&g_state_change_install_state, -1);
        return false;
    }

    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    if (target[22] != 0x4C || target[23] != 0x8B || target[24] != 0x1D ||
        target[32] != 0x48 || target[33] != 0x8B || target[34] != 0x35) {
        append_log(bridge_module, "state change probe install skipped: unexpected RIP prologue");
        InterlockedExchange(&g_state_change_install_state, -1);
        return false;
    }

    auto* trampoline = allocate_near(match.address, kStateChangeCopiedBytes + 16);
    if (trampoline == nullptr) {
        append_log(bridge_module, "state change probe install failed: near trampoline allocation");
        InterlockedExchange(&g_state_change_install_state, -1);
        return false;
    }
    std::memcpy(trampoline, target, kStateChangeCopiedBytes);

    std::int32_t old_rip_disp = 0;
    std::memcpy(&old_rip_disp, target + 25, sizeof(old_rip_disp));
    const auto first_rip_target = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(match.address + 29) + old_rip_disp);
    const auto first_new_disp = static_cast<std::intptr_t>(first_rip_target) -
        static_cast<std::intptr_t>(reinterpret_cast<std::uintptr_t>(trampoline) + 29);
    if (first_new_disp < kMinRel32 || first_new_disp > kMaxRel32) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "state change probe install failed: first RIP relocation out of range");
        InterlockedExchange(&g_state_change_install_state, -1);
        return false;
    }
    const auto first_relocated_disp = static_cast<std::int32_t>(first_new_disp);
    std::memcpy(trampoline + 25, &first_relocated_disp, sizeof(first_relocated_disp));

    std::memcpy(&old_rip_disp, target + 35, sizeof(old_rip_disp));
    const auto second_rip_target = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(match.address + 39) + old_rip_disp);
    const auto second_new_disp = static_cast<std::intptr_t>(second_rip_target) -
        static_cast<std::intptr_t>(reinterpret_cast<std::uintptr_t>(trampoline) + 39);
    if (second_new_disp < kMinRel32 || second_new_disp > kMaxRel32) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "state change probe install failed: second RIP relocation out of range");
        InterlockedExchange(&g_state_change_install_state, -1);
        return false;
    }
    const auto second_relocated_disp = static_cast<std::int32_t>(second_new_disp);
    std::memcpy(trampoline + 35, &second_relocated_disp, sizeof(second_relocated_disp));
    write_absolute_indirect_jump(trampoline + kStateChangeCopiedBytes,
        match.address + kStateChangeCopiedBytes);
    g_state_change_original = reinterpret_cast<StateChangeFunction>(trampoline);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, kStateChangeCopiedBytes, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "state change probe install failed: target protection");
        InterlockedExchange(&g_state_change_install_state, -1);
        return false;
    }
    write_absolute_jump(target, reinterpret_cast<std::uintptr_t>(&state_change_detour));
    std::memset(target + 12, 0x90, kStateChangeCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kStateChangeCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kStateChangeCopiedBytes, old_protection, &ignored);

    std::ostringstream line;
    line << "state change probe installed; target=" << format_address(match.address)
         << " trampoline=" << format_address(reinterpret_cast<std::uintptr_t>(trampoline))
         << " copied=" << kStateChangeCopiedBytes;
    append_log(bridge_module, line.str());
    InterlockedExchange(&g_state_change_install_state, 2);
    return true;
}

bool install_application_probe(HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_application_install_state, 1, 0) != 0) {
        return true;
    }

    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "application probe install failed: NMS module unavailable");
        InterlockedExchange(&g_application_install_state, -1);
        return false;
    }

    const SignatureMatch application_match = scan_executable_function_entry(
        executable, kApplicationUpdate);
    if (application_match.count != 1 || application_match.address == 0) {
        append_log(bridge_module, "application probe install skipped: signature is unavailable");
        InterlockedExchange(&g_application_install_state, -1);
        return false;
    }

    auto* target = reinterpret_cast<std::uint8_t*>(application_match.address);
    if (target[6] != 0xE8 || target[11] != 0x48 || target[12] != 0x89 || target[13] != 0x05) {
        append_log(bridge_module, "application probe install skipped: unexpected relative prologue");
        InterlockedExchange(&g_application_install_state, -1);
        return false;
    }

    auto* trampoline = allocate_near(application_match.address, kApplicationCopiedBytes + 16);
    if (trampoline == nullptr) {
        append_log(bridge_module, "application probe install failed: near trampoline allocation");
        InterlockedExchange(&g_application_install_state, -1);
        return false;
    }

    std::memcpy(trampoline, target, kApplicationCopiedBytes);
    std::int32_t old_call_disp = 0;
    std::memcpy(&old_call_disp, target + 7, sizeof(old_call_disp));
    const auto absolute_call_target = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(application_match.address + 11) + old_call_disp);
    const auto new_call_disp = static_cast<std::intptr_t>(absolute_call_target) -
        static_cast<std::intptr_t>(reinterpret_cast<std::uintptr_t>(trampoline) + 11);
    if (new_call_disp < kMinRel32 || new_call_disp > kMaxRel32) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "application probe install failed: CALL relocation out of range");
        InterlockedExchange(&g_application_install_state, -1);
        return false;
    }
    const auto relocated_call_disp = static_cast<std::int32_t>(new_call_disp);
    std::memcpy(trampoline + 7, &relocated_call_disp, sizeof(relocated_call_disp));

    std::int32_t old_disp = 0;
    std::memcpy(&old_disp, target + 14, sizeof(old_disp));
    const auto absolute_rip_target = static_cast<std::uintptr_t>(
        static_cast<std::intptr_t>(application_match.address + 18) + old_disp);
    g_application_global_slot = absolute_rip_target;
    const auto new_disp = static_cast<std::intptr_t>(absolute_rip_target) -
        static_cast<std::intptr_t>(reinterpret_cast<std::uintptr_t>(trampoline) + 18);
    if (new_disp < kMinRel32 || new_disp > kMaxRel32) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "application probe install failed: RIP relocation out of range");
        InterlockedExchange(&g_application_install_state, -1);
        return false;
    }
    const auto relocated_disp = static_cast<std::int32_t>(new_disp);
    std::memcpy(trampoline + 14, &relocated_disp, sizeof(relocated_disp));
    write_absolute_indirect_jump(trampoline + kApplicationCopiedBytes,
        application_match.address + kApplicationCopiedBytes);

    g_application_original = reinterpret_cast<ApplicationUpdateFunction>(trampoline);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, kApplicationCopiedBytes, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "application probe install failed: target protection");
        InterlockedExchange(&g_application_install_state, -1);
        return false;
    }

    write_absolute_jump(target, reinterpret_cast<std::uintptr_t>(&application_update_detour));
    std::memset(target + 12, 0x90, kApplicationCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kApplicationCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kApplicationCopiedBytes, old_protection, &ignored);

    std::ostringstream line;
    line << "application probe installed; target=" << format_address(application_match.address)
         << " trampoline=" << format_address(reinterpret_cast<std::uintptr_t>(trampoline));
    append_log(bridge_module, line.str());
    return true;
}

bool install_respawn_probe(HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_respawn_install_state, 1, 0) != 0) {
        return true;
    }

    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "respawn probe install failed: NMS module unavailable");
        InterlockedExchange(&g_respawn_install_state, -1);
        return false;
    }

    const SignatureMatch match = scan_executable_function_entry(executable, kRespawnReason);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module, "respawn probe install skipped: respawn signature is not unique");
        InterlockedExchange(&g_respawn_install_state, -1);
        return false;
    }

    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr,
        kRespawnCopiedBytes + 16,
        MEM_COMMIT | MEM_RESERVE,
        PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) {
        append_log(bridge_module, "respawn probe install failed: trampoline allocation");
        InterlockedExchange(&g_respawn_install_state, -1);
        return false;
    }

    // The validated 170671 prologue is 17 bytes and contains no RIP-relative operand.
    std::memcpy(trampoline, target, kRespawnCopiedBytes);
    write_absolute_indirect_jump(trampoline + kRespawnCopiedBytes, match.address + kRespawnCopiedBytes);
    g_respawn_original = reinterpret_cast<RespawnReasonFunction>(trampoline);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, kRespawnCopiedBytes, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "respawn probe install failed: target protection");
        InterlockedExchange(&g_respawn_install_state, -1);
        return false;
    }

    write_absolute_jump(target, reinterpret_cast<std::uintptr_t>(&respawn_probe_detour));
    std::memset(target + 12, 0x90, kRespawnCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kRespawnCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kRespawnCopiedBytes, old_protection, &ignored);

    std::ostringstream line;
    line << "respawn probe installed; target=" << format_address(match.address)
         << " trampoline=" << format_address(reinterpret_cast<std::uintptr_t>(trampoline));
    append_log(bridge_module, line.str());
    return true;
}

bool uninstall_game_state_probe(HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_game_state_install_state, 2, 1) != 1) {
        return g_game_state_install_state == 2;
    }
    if (g_game_state_target == nullptr) {
        InterlockedExchange(&g_game_state_install_state, -1);
        return false;
    }
    DWORD old_protection = 0;
    if (!VirtualProtect(
            g_game_state_target, kGameStateCopiedBytes,
            PAGE_EXECUTE_READWRITE, &old_protection)) {
        InterlockedExchange(&g_game_state_install_state, -1);
        return false;
    }
    std::memcpy(
        g_game_state_target, g_game_state_saved_bytes,
        kGameStateCopiedBytes);
    FlushInstructionCache(
        GetCurrentProcess(), g_game_state_target, kGameStateCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(
        g_game_state_target, kGameStateCopiedBytes,
        old_protection, &ignored);
    append_log(bridge_module, "one-shot game state hook removed");
    return true;
}

bool rearm_game_state_probe(HMODULE bridge_module) {
    if (InterlockedCompareExchange(&g_game_state_install_state, 3, 2) != 2) {
        return InterlockedCompareExchange(&g_game_state_install_state, 1, 1) == 1;
    }
    if (g_game_state_target == nullptr || g_game_state_original == nullptr) {
        InterlockedExchange(&g_game_state_install_state, -1);
        append_log(bridge_module,
            "game state hook rearm failed after APPVIEW: saved hook state unavailable");
        return false;
    }
    DWORD old_protection = 0;
    if (!VirtualProtect(
            g_game_state_target, kGameStateCopiedBytes,
            PAGE_EXECUTE_READWRITE, &old_protection)) {
        InterlockedExchange(&g_game_state_install_state, 2);
        append_log(bridge_module,
            "game state hook rearm failed after APPVIEW: target protection");
        return false;
    }
    std::vector<HANDLE> suspended;
    if (!suspend_other_threads_for_patch(
            {{reinterpret_cast<std::uintptr_t>(g_game_state_target),
              kGameStateCopiedBytes}}, suspended)) {
        DWORD ignored = 0;
        VirtualProtect(
            g_game_state_target, kGameStateCopiedBytes, old_protection, &ignored);
        InterlockedExchange(&g_game_state_install_state, 2);
        append_log(bridge_module,
            "game state hook rearm deferred after APPVIEW: target currently executing");
        return false;
    }
    write_absolute_jump(
        g_game_state_target,
        reinterpret_cast<std::uintptr_t>(&game_state_update_detour));
    std::memset(
        g_game_state_target + 12, 0x90, kGameStateCopiedBytes - 12);
    FlushInstructionCache(
        GetCurrentProcess(), g_game_state_target, kGameStateCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(
        g_game_state_target, kGameStateCopiedBytes, old_protection, &ignored);
    resume_suspended_threads(suspended);
    InterlockedExchange(&g_game_state_callback_logged, 0);
    InterlockedExchange(&g_game_state_install_state, 1);
    append_log(bridge_module, "game state hook rearmed after APPVIEW");
    return true;
}

extern "C" void __fastcall game_state_update_detour(void* self, float time_step) {
    g_game_state = reinterpret_cast<std::uintptr_t>(self);
    if (InterlockedCompareExchange(&g_game_state_callback_logged, 1, 0) == 0) {
        append_log(g_bridge_module, "game state update callback; self=" +
            format_address(reinterpret_cast<std::uintptr_t>(self)));
    }
    const LONG64 confirmation_tick = InterlockedCompareExchange64(
        &g_restore_confirmation_not_before_tick, 0, 0);
    if (InterlockedCompareExchange(&g_restore_load_confirmation_pending, 1, 1) == 1 &&
        confirmation_tick > 0 &&
        static_cast<LONG64>(GetTickCount64()) >= confirmation_tick &&
        InterlockedCompareExchange(&g_restore_load_confirmation_pending, 0, 1) == 1) {
        const std::wstring response_path = sibling_path(
            log_path(g_bridge_module), kRestoreReloadResponseFile);
        std::ostringstream response;
        response << "{\"schema_version\":1,\"loaded\":true,"
                 << "\"game_state_update\":true";
        const Destination destination = g_pending_destination;
        response << ",\"player_state_destination_applied\":"
                 << (InterlockedCompareExchange(&g_player_state_destination_applied, 0, 0) == 1
                     ? "true" : "false")
                 << ",\"spawn_position_applied\":"
                 << (InterlockedCompareExchange(&g_spawn_position_applied, 0, 0) == 1
                     ? "true" : "false")
                 << ",\"destination\":[" << destination.planet << ','
                 << destination.system << ',' << destination.voxel_x << ','
                 << destination.voxel_y << ',' << destination.voxel_z << ','
                 << destination.reality << ']'
                 << ",\"player_position\":[" << destination.player_position[0] << ','
                 << destination.player_position[1] << ',' << destination.player_position[2]
                 << ',' << destination.player_position[3] << ']';
        response << '}';
        if (write_text_atomic(response_path, response.str())) {
            append_log(g_bridge_module,
                "restore load confirmed by stable game-state update callback");
            InterlockedExchange(&g_pending_destination_valid, 0);
        } else {
            append_log(g_bridge_module,
                "restore load confirmation response could not be written");
        }
    }
    const GameStateUpdateFunction original = g_game_state_original;
    if (original != nullptr) {
        original(self, time_step);
    }

    if (saved_spawn_probe_requested(g_bridge_module) &&
        (InterlockedIncrement(&g_saved_spawn_probe_frames) % 120) == 0) {
        log_saved_spawn_state("saved spawn probe", g_bridge_module);
    }
    static thread_local SurveyDispatch dispatch;
    dispatch.frame(
        [] { return consume_survey_release_request(g_bridge_module); },
        [] { return InterlockedCompareExchange(&g_restore_capture_suspended, 0, 0) != 0 ||
                    InterlockedCompareExchange(&g_restore_load_confirmation_pending, 0, 0) != 0; },
        [] { return consume_restore_reload_request(g_bridge_module); },
        [] { return consume_surface_resolve_request(g_bridge_module); },
        [] {
            return consume_planet_positions_batch_request(g_bridge_module) ||
                   consume_planet_positions_request(g_bridge_module);
        },
        [] {
            const bool consumed = consume_discovery_request(g_bridge_module);
            expire_discovery_requests(g_bridge_module);
            return consumed;
        },
        [] {
            LARGE_INTEGER counter{}, frequency{};
            QueryPerformanceFrequency(&frequency);
            QueryPerformanceCounter(&counter);
            return 1000.0 * static_cast<double>(counter.QuadPart) /
                   static_cast<double>(frequency.QuadPart);
        });
}

bool install_game_state_probe(HMODULE bridge_module) {
    const LONG previous_state = InterlockedCompareExchange(
        &g_game_state_install_state, 1, 0);
    if (previous_state != 0) {
        return previous_state == 1;
    }

    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "game state probe install failed: NMS module unavailable");
        InterlockedExchange(&g_game_state_install_state, -1);
        return false;
    }

    const SignatureMatch match = scan_executable_function_entry(executable, kGameStateUpdate);
    if (match.count != 1 || match.address == 0) {
        append_log(bridge_module, "game state probe install skipped: signature is not unique");
        InterlockedExchange(&g_game_state_install_state, -1);
        return false;
    }

    auto* target = reinterpret_cast<std::uint8_t*>(match.address);
    auto* trampoline = static_cast<std::uint8_t*>(VirtualAlloc(
        nullptr, kGameStateCopiedBytes + 16,
        MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (trampoline == nullptr) {
        append_log(bridge_module, "game state probe install failed: trampoline allocation");
        InterlockedExchange(&g_game_state_install_state, -1);
        return false;
    }

    // The validated prologue has only register/stack-relative instructions in these 19 bytes.
    std::memcpy(trampoline, target, kGameStateCopiedBytes);
    write_absolute_indirect_jump(trampoline + kGameStateCopiedBytes, match.address + kGameStateCopiedBytes);
    g_game_state_original = reinterpret_cast<GameStateUpdateFunction>(trampoline);
    g_game_state_target = target;
    std::memcpy(g_game_state_saved_bytes, target, kGameStateCopiedBytes);

    DWORD old_protection = 0;
    if (!VirtualProtect(target, kGameStateCopiedBytes, PAGE_EXECUTE_READWRITE, &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        append_log(bridge_module, "game state probe install failed: target protection");
        InterlockedExchange(&g_game_state_install_state, -1);
        return false;
    }

    write_absolute_jump(target, reinterpret_cast<std::uintptr_t>(&game_state_update_detour));
    std::memset(target + 12, 0x90, kGameStateCopiedBytes - 12);
    FlushInstructionCache(GetCurrentProcess(), target, kGameStateCopiedBytes);
    DWORD ignored = 0;
    VirtualProtect(target, kGameStateCopiedBytes, old_protection, &ignored);

    std::ostringstream line;
    line << "game state probe installed; target=" << format_address(match.address)
         << " trampoline=" << format_address(reinterpret_cast<std::uintptr_t>(trampoline));
    append_log(bridge_module, line.str());
    return true;
}

int scan_and_log(HMODULE bridge_module) {
    const HMODULE executable = GetModuleHandleW(nullptr);
    if (executable == nullptr) {
        append_log(bridge_module, "ERROR NMS.exe module is unavailable");
        return 0;
    }

    const auto image_base = reinterpret_cast<std::uintptr_t>(executable);
    int unique_matches = 0;
    append_log(bridge_module, "bridge loaded; resolving entry-anchored executable map");
    for (const Target& target : kTargets) {
        const SignatureMatch match = scan_executable_function_entry(
            executable, target.signature);
        std::ostringstream line;
        line << target.name << " function-entry-matches=" << match.count;
        if (match.address != 0) {
            const auto match_rva = match.address - image_base;
            line << " address=" << format_address(match.address)
                 << " match_rva=" << format_address(match_rva)
                 << " function_end_rva=" << format_address(
                     match.function_end - image_base)
                 << " match_bytes=" << dump_bytes(match.address, 64);
            if (match.count == 1) {
                ++unique_matches;
            }
        }
        append_log(bridge_module, line.str());
    }
    return unique_matches;
}

}  // namespace

extern "C" __declspec(dllexport) const char* nms170268_bridge_version() {
    if (STELLARRY_GNAT_NMS_CURRENT) {
        return "179292.stellarry-gnat.survey-native-bridge.batch-v1";
    }
    return STELLARRY_GNAT_NMS700
        ? "178763.stellarry-gnat.restore-only-native-bridge.v1"
        : "170671.stellarry-gnat.survey-native-bridge.v8";
}

extern "C" __declspec(dllexport) int nms170268_bridge_scan() {
    HMODULE self = nullptr;
    GetModuleHandleExW(
        GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        reinterpret_cast<LPCWSTR>(&nms170268_bridge_scan),
        &self);
    return scan_and_log(self);
}

void bridge_worker(HMODULE bridge_module) {
    g_bridge_module = bridge_module;
    Sleep(250);
    scan_and_log(bridge_module);
    if (!kRuntimeMutationEnabled) {
        append_log(bridge_module, "runtime mutation disabled at compile time");
        return;
    }
    if (!expected_executable_file(GetModuleHandleW(nullptr), bridge_module)) {
        return;
    }
#if STELLARRY_GNAT_NMS700 || STELLARRY_GNAT_NMS_CURRENT
    append_log(bridge_module, "player state load probe disabled in restore-only builds");
#else
    if (player_state_load_probe_requested(bridge_module)) {
        install_player_state_load_probe(bridge_module);
    } else {
        append_log(bridge_module, "player state load probe disabled; marker file not present");
    }
#endif
    // Diagnostic markers alone do not install these hooks. Restore reload
    // installs the shared hooks below after all current-build anchors resolve.
    if (spawn_state_consumer_probe_requested(bridge_module)) {
        append_log(bridge_module,
            "spawn state consumer probe blocked: unsafe diagnostic hook retired");
    } else {
        append_log(bridge_module,
            "spawn state consumer probe disabled; unsafe diagnostic hook retired");
    }
    if (spawn_state_builder_probe_requested(bridge_module)) {
        append_log(bridge_module,
            "spawn state builder probe blocked: unsafe diagnostic hook retired");
    } else {
        append_log(bridge_module,
            "spawn state builder probe disabled; unsafe diagnostic hook retired");
    }
    const bool restore_reload_enabled = restore_reload_requested(bridge_module);
#if STELLARRY_GNAT_NMS700 && !STELLARRY_GNAT_NMS_CURRENT
    bool teleport_enabled = false;
    bool planet_positions_enabled = false;
    bool surface_resolve_enabled = false;
    bool respawn_enabled = false;
#elif STELLARRY_GNAT_NMS_CURRENT
    bool teleport_enabled = false;
    const bool planet_positions_enabled = planet_positions_requested(bridge_module);
    const bool surface_resolve_enabled = surface_resolve_requested(bridge_module);
    bool respawn_enabled = false;
#else
    const bool teleport_enabled = teleport_probe_requested(bridge_module);
    const bool planet_positions_enabled = planet_positions_requested(bridge_module);
    const bool surface_resolve_enabled = surface_resolve_requested(bridge_module);
    const bool respawn_enabled = respawn_probe_requested(bridge_module) || teleport_enabled;
#endif
    if (respawn_enabled) {
        install_respawn_probe(bridge_module);
    } else {
        append_log(bridge_module, "respawn probe disabled; marker file not present");
    }
    if (teleport_enabled) {
        if (install_state_change_probe(bridge_module) && install_game_state_probe(bridge_module)) {
            install_application_probe(bridge_module);
        } else {
            append_log(bridge_module, "application probe disabled; state/game-state probe failed");
        }
    } else {
        append_log(bridge_module, "teleport probe disabled; marker file not present");
    }
    if (restore_reload_enabled) {
        if (!resolve_manual_restore_ui_action(bridge_module) ||
            !install_state_change_probe(bridge_module) ||
            !install_game_state_probe(bridge_module)) {
            append_log(bridge_module,
                "manual restore disabled: native UI action/state lifecycle probe failed");
        }
    }
    if (planet_positions_enabled) {
        if (!resolve_planet_positions_generator(bridge_module) ||
            !install_game_state_probe(bridge_module)) {
            append_log(bridge_module,
                "planet positions generator disabled: resolver/game-state probe failed");
        }
    } else {
        append_log(bridge_module, "planet positions generator disabled; marker file not present");
    }
    if (discovery_requested(bridge_module)) {
        if (!install_discovery_query(bridge_module, GetModuleHandleW(nullptr)) ||
            !install_game_state_probe(bridge_module)) {
            append_log(bridge_module,
                "Discovery system status disabled: resolver/game-state probe failed");
        }
    } else {
        append_log(bridge_module, "Discovery system status disabled; marker file not present");
    }
    if (surface_resolve_enabled) {
        if (!resolve_surface_positioning(bridge_module) ||
            !install_game_state_probe(bridge_module)) {
            append_log(bridge_module,
                "surface resolver disabled: resolver/game-state probe failed");
        }
    } else {
        append_log(bridge_module, "surface resolver disabled; marker file not present");
    }
}
