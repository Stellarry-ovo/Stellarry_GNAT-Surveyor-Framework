#pragma once

#include <windows.h>

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

struct SignatureMatch {
    std::uintptr_t address = 0;
    std::size_t count = 0;
    std::uintptr_t function_entry = 0;
    std::uintptr_t function_end = 0;
    std::uintptr_t signature_address = 0;
};

std::vector<int> parse_signature(const char* text);
SignatureMatch scan_executable_text(HMODULE module, const char* signature);
SignatureMatch scan_executable_function_entry(HMODULE module, const char* signature);
SignatureMatch scan_executable_text_call(
    HMODULE module, const char* signature, std::size_t call_ordinal = 0);
std::vector<std::uintptr_t> scan_executable_text_addresses(
    HMODULE module, const char* signature);
std::vector<std::uintptr_t> scan_executable_text_call_addresses(
    HMODULE module, const char* signature, std::size_t call_ordinal = 0);
