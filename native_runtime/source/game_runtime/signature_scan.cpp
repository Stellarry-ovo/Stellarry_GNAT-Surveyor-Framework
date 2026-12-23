#include "signature_scan.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace {

struct ResolvedSignature {
    std::vector<std::uint32_t> signatures;
    std::unordered_map<std::size_t, std::vector<std::uint32_t>> calls;
};

struct ResolutionTable {
    bool loaded = false;
    std::unordered_map<std::uint64_t, ResolvedSignature> entries;
};

bool is_wildcard(const char* token) {
    return token[0] == '?' && (token[1] == '\0' || token[1] == '?');
}

bool get_nt_headers(
    HMODULE module, const std::uint8_t*& base,
    const IMAGE_NT_HEADERS64*& nt) {
    base = reinterpret_cast<const std::uint8_t*>(module);
    nt = nullptr;
    if (base == nullptr) {
        return false;
    }
    const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
    if (dos->e_magic != IMAGE_DOS_SIGNATURE ||
        dos->e_lfanew < static_cast<LONG>(sizeof(IMAGE_DOS_HEADER)) ||
        dos->e_lfanew > 0x100000) {
        return false;
    }
    const auto* candidate =
        reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + dos->e_lfanew);
    if (candidate->Signature != IMAGE_NT_SIGNATURE ||
        candidate->FileHeader.Machine != IMAGE_FILE_MACHINE_AMD64 ||
        candidate->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC ||
        candidate->FileHeader.SizeOfOptionalHeader < sizeof(IMAGE_OPTIONAL_HEADER64) ||
        candidate->FileHeader.NumberOfSections == 0 ||
        candidate->OptionalHeader.SizeOfImage == 0) {
        return false;
    }
    const std::uintptr_t image_base = reinterpret_cast<std::uintptr_t>(base);
    const std::uintptr_t image_size = candidate->OptionalHeader.SizeOfImage;
    const std::uintptr_t image_end = image_base + image_size;
    if (image_end < image_base) {
        return false;
    }
    const std::uintptr_t section_table = reinterpret_cast<std::uintptr_t>(
        IMAGE_FIRST_SECTION(candidate));
    const std::uintptr_t section_bytes =
        static_cast<std::uintptr_t>(candidate->FileHeader.NumberOfSections) *
        sizeof(IMAGE_SECTION_HEADER);
    if (section_table < image_base || section_table > image_end ||
        section_bytes > image_end - section_table) {
        return false;
    }
    nt = candidate;
    return true;
}

const RUNTIME_FUNCTION* find_record(
    const RUNTIME_FUNCTION* functions, std::size_t count,
    std::uint32_t begin) {
    for (std::size_t index = 0; index < count; ++index) {
        if (functions[index].BeginAddress == begin) {
            return functions + index;
        }
    }
    return nullptr;
}

std::uint32_t primary_root(
    const std::uint8_t* base, const RUNTIME_FUNCTION* functions,
    std::size_t count, std::size_t index) {
    std::uint32_t current = functions[index].BeginAddress;
    for (std::size_t depth = 0; depth < 64; ++depth) {
        const RUNTIME_FUNCTION* record = find_record(functions, count, current);
        if (record == nullptr) {
            return current;
        }
        std::uint32_t unwind_rva = 0;
        std::memcpy(
            &unwind_rva,
            reinterpret_cast<const std::uint8_t*>(record) + 8,
            sizeof(unwind_rva));
        if (unwind_rva == 0) {
            return current;
        }
        const std::uint8_t version_flags = base[unwind_rva];
        if (((version_flags >> 3) & 4) == 0) {
            return current;
        }
        const std::uint8_t code_count = base[unwind_rva + 2];
        const std::uint32_t chained_offset =
            unwind_rva + 4 + ((static_cast<std::uint32_t>(code_count) + 1) & ~1u) * 2;
        RUNTIME_FUNCTION chained = {};
        std::memcpy(&chained, base + chained_offset, sizeof(chained));
        if (chained.BeginAddress == 0 || chained.BeginAddress == current) {
            return current;
        }
        current = chained.BeginAddress;
    }
    return current;
}

bool find_containing_function(
    HMODULE module, std::uintptr_t address,
    std::uintptr_t& entry, std::uintptr_t& end) {
    const std::uint8_t* base = nullptr;
    const IMAGE_NT_HEADERS64* nt = nullptr;
    if (address == 0 || !get_nt_headers(module, base, nt) ||
        nt->OptionalHeader.NumberOfRvaAndSizes <= IMAGE_DIRECTORY_ENTRY_EXCEPTION) {
        return false;
    }
    const auto& directory =
        nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXCEPTION];
    if (directory.VirtualAddress == 0 ||
        directory.Size < sizeof(RUNTIME_FUNCTION) ||
        directory.Size % sizeof(RUNTIME_FUNCTION) != 0 ||
        directory.VirtualAddress >= nt->OptionalHeader.SizeOfImage ||
        directory.Size > nt->OptionalHeader.SizeOfImage - directory.VirtualAddress) {
        return false;
    }
    const std::uintptr_t image_base = reinterpret_cast<std::uintptr_t>(base);
    const std::uintptr_t image_end = image_base + nt->OptionalHeader.SizeOfImage;
    if (address < image_base || address >= image_end) {
        return false;
    }
    const auto rva = static_cast<std::uint32_t>(address - image_base);
    const auto* functions = reinterpret_cast<const RUNTIME_FUNCTION*>(
        base + directory.VirtualAddress);
    const std::size_t count = directory.Size / sizeof(RUNTIME_FUNCTION);
    for (std::size_t index = 0; index < count; ++index) {
        const auto& function = functions[index];
        if (function.BeginAddress >= function.EndAddress ||
            function.EndAddress > nt->OptionalHeader.SizeOfImage) {
            continue;
        }
        if (function.BeginAddress <= rva && rva < function.EndAddress) {
            const std::uint32_t root = primary_root(base, functions, count, index);
            const RUNTIME_FUNCTION* primary = find_record(functions, count, root);
            if (primary == nullptr) {
                return false;
            }
            entry = image_base + primary->BeginAddress;
            end = image_base + primary->EndAddress;
            return true;
        }
    }
    return false;
}

std::uint64_t hash_pattern(const std::vector<int>& pattern) {
    std::uint64_t value = 0xCBF29CE484222325ULL;
    for (const int word : pattern) {
        const std::uint32_t unsigned_word = static_cast<std::uint32_t>(word);
        for (unsigned shift = 0; shift < 32; shift += 8) {
            value ^= (unsigned_word >> shift) & 0xFFu;
            value *= 0x100000001B3ULL;
        }
    }
    return value;
}

std::wstring resolution_file_path() {
    HMODULE self = nullptr;
    const auto address = reinterpret_cast<LPCWSTR>(
        reinterpret_cast<const void*>(&scan_executable_text));
    if (!GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
            address, &self) || self == nullptr) {
        return L"";
    }
    std::wstring path(32768, L'\0');
    const DWORD length = GetModuleFileNameW(self, &path[0], static_cast<DWORD>(path.size()));
    if (length == 0 || length >= path.size()) {
        return L"";
    }
    path.resize(length);
    const std::size_t separator = path.find_last_of(L"\\/");
    if (separator == std::wstring::npos) {
        return L"";
    }
    path.resize(separator + 1);
    path += L"entry_resolution.txt";
    return path;
}

std::string read_resolution_text() {
    const std::wstring path = resolution_file_path();
    if (path.empty()) {
        return {};
    }
    HANDLE file = CreateFileW(
        path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
        nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        return {};
    }
    LARGE_INTEGER size = {};
    if (!GetFileSizeEx(file, &size) || size.QuadPart <= 0 || size.QuadPart > 16 * 1024 * 1024) {
        CloseHandle(file);
        return {};
    }
    std::string content(static_cast<std::size_t>(size.QuadPart), '\0');
    DWORD read = 0;
    const BOOL ok = ReadFile(file, &content[0], static_cast<DWORD>(content.size()), &read, nullptr);
    CloseHandle(file);
    if (!ok || read != content.size()) {
        return {};
    }
    return content;
}

ResolutionTable load_resolution_table() {
    ResolutionTable table;
    const std::string content = read_resolution_text();
    if (content.empty()) {
        return table;
    }
    std::istringstream stream(content);
    std::string line;
    if (!std::getline(stream, line)) {
        return table;
    }
    if (!line.empty() && line.back() == '\r') {
        line.pop_back();
    }
    if (line != "STELLARRY_ENTRY_ANCHORS_V1") {
        return table;
    }
    while (std::getline(stream, line)) {
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (line.empty()) {
            continue;
        }
        std::istringstream fields(line);
        std::string kind;
        std::uint64_t digest = 0;
        fields >> kind;
        if (kind == "SIG") {
            std::size_t count = 0;
            fields >> std::hex >> digest >> std::dec >> count;
            if (!fields || count > 4096) {
                continue;
            }
            auto& resolved = table.entries[digest];
            resolved.signatures.reserve(count);
            for (std::size_t index = 0; index < count; ++index) {
                std::uint32_t rva = 0;
                fields >> std::hex >> rva;
                if (!fields) {
                    break;
                }
                resolved.signatures.push_back(rva);
            }
        } else if (kind == "CALL") {
            std::size_t ordinal = 0;
            std::size_t count = 0;
            fields >> std::hex >> digest >> std::dec >> ordinal >> count;
            if (!fields || count > 4096) {
                continue;
            }
            auto& calls = table.entries[digest].calls[ordinal];
            calls.reserve(count);
            for (std::size_t index = 0; index < count; ++index) {
                std::uint32_t rva = 0;
                fields >> std::hex >> rva;
                if (!fields) {
                    break;
                }
                calls.push_back(rva);
            }
        }
    }
    table.loaded = !table.entries.empty();
    return table;
}

const ResolutionTable& resolution_table() {
    static std::once_flag initialized;
    static ResolutionTable table;
    std::call_once(initialized, []() { table = load_resolution_table(); });
    return table;
}

const ResolvedSignature* resolve_signature(const char* signature) {
    const auto pattern = parse_signature(signature);
    if (pattern.empty()) {
        return nullptr;
    }
    const auto& table = resolution_table();
    if (!table.loaded) {
        return nullptr;
    }
    const auto found = table.entries.find(hash_pattern(pattern));
    return found == table.entries.end() ? nullptr : &found->second;
}

}  // namespace

std::vector<int> parse_signature(const char* text) {
    std::vector<int> pattern;
    if (text == nullptr) {
        return pattern;
    }
    const char* cursor = text;
    while (*cursor != '\0') {
        while (*cursor == ' ' || *cursor == '\t' || *cursor == '\r' || *cursor == '\n') {
            ++cursor;
        }
        if (*cursor == '\0') {
            break;
        }
        char token[3] = {0, 0, 0};
        std::size_t token_length = 0;
        while (*cursor != '\0' && *cursor != ' ' && *cursor != '\t' &&
               *cursor != '\r' && *cursor != '\n') {
            if (token_length < 2) {
                token[token_length] = *cursor;
            }
            ++token_length;
            ++cursor;
        }
        if (is_wildcard(token)) {
            pattern.push_back(-1);
        } else if (token_length == 2) {
            char* end = nullptr;
            const long value = std::strtol(token, &end, 16);
            if (end != token + 2 || value < 0 || value > 0xFF) {
                pattern.clear();
                return pattern;
            }
            pattern.push_back(static_cast<int>(value));
        } else {
            pattern.clear();
            return pattern;
        }
    }
    return pattern;
}

SignatureMatch scan_executable_text(HMODULE module, const char* signature) {
    SignatureMatch result;
    const std::uint8_t* base = nullptr;
    const IMAGE_NT_HEADERS64* nt = nullptr;
    if (!get_nt_headers(module, base, nt)) {
        return result;
    }
    const ResolvedSignature* resolved = resolve_signature(signature);
    if (resolved == nullptr) {
        return result;
    }
    std::vector<std::uintptr_t> addresses;
    for (const std::uint32_t rva : resolved->signatures) {
        if (rva < nt->OptionalHeader.SizeOfImage) {
            addresses.push_back(reinterpret_cast<std::uintptr_t>(base + rva));
        }
    }
    result.count = addresses.size();
    if (!addresses.empty()) {
        result.address = addresses.front();
        if (addresses.size() == 1) {
            find_containing_function(
                module, result.address, result.function_entry, result.function_end);
        }
    }
    return result;
}

SignatureMatch scan_executable_function_entry(HMODULE module, const char* signature) {
    // The resolution map is built only from entry-reachable functions and
    // validates exact entry ownership (or exact synthetic CALL targets for
    // compiler-generated leaf helpers without unwind records).
    return scan_executable_text(module, signature);
}

std::vector<std::uintptr_t> scan_executable_text_call_addresses(
    HMODULE module, const char* signature, std::size_t call_ordinal) {
    std::vector<std::uintptr_t> result;
    const std::uint8_t* base = nullptr;
    const IMAGE_NT_HEADERS64* nt = nullptr;
    if (!get_nt_headers(module, base, nt)) {
        return result;
    }
    const ResolvedSignature* resolved = resolve_signature(signature);
    if (resolved == nullptr) {
        return result;
    }
    const auto found = resolved->calls.find(call_ordinal);
    if (found == resolved->calls.end()) {
        return result;
    }
    for (const std::uint32_t rva : found->second) {
        if (rva >= nt->OptionalHeader.SizeOfImage ||
            nt->OptionalHeader.SizeOfImage - rva < 5) {
            continue;
        }
        const auto* call = base + rva;
        if (call[0] != 0xE8) {
            continue;
        }
        std::uintptr_t entry = 0;
        std::uintptr_t end = 0;
        if (!find_containing_function(
                module, reinterpret_cast<std::uintptr_t>(call), entry, end)) {
            continue;
        }
        result.push_back(reinterpret_cast<std::uintptr_t>(call));
    }
    return result;
}

SignatureMatch scan_executable_text_call(
    HMODULE module, const char* signature, std::size_t call_ordinal) {
    SignatureMatch result;
    const SignatureMatch shape = scan_executable_text(module, signature);
    if (shape.count != 1 || shape.address == 0) {
        result.count = shape.count;
        return result;
    }
    const auto calls = scan_executable_text_call_addresses(module, signature, call_ordinal);
    result.count = calls.size();
    if (calls.size() == 1) {
        result.address = calls.front();
        result.signature_address = shape.address;
        find_containing_function(
            module, result.address, result.function_entry, result.function_end);
        if (shape.function_entry != 0 && result.function_entry != 0 &&
            shape.function_entry != result.function_entry) {
            result.address = 0;
            result.count = 0;
            result.function_entry = 0;
            result.function_end = 0;
            result.signature_address = 0;
        }
    }
    return result;
}

std::vector<std::uintptr_t> scan_executable_text_addresses(
    HMODULE module, const char* signature) {
    const ResolvedSignature* resolved = resolve_signature(signature);
    std::vector<std::uintptr_t> result;
    const std::uint8_t* base = nullptr;
    const IMAGE_NT_HEADERS64* nt = nullptr;
    if (resolved == nullptr || !get_nt_headers(module, base, nt)) {
        return result;
    }
    for (const std::uint32_t rva : resolved->signatures) {
        if (rva < nt->OptionalHeader.SizeOfImage) {
            result.push_back(reinterpret_cast<std::uintptr_t>(base + rva));
        }
    }
    return result;
}
