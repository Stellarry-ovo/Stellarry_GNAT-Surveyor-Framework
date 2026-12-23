#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <map>
#include <stdexcept>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace {

struct Breakpoint {
    std::uint8_t original = 0;
    std::uintptr_t caller_rva = 0;
    bool installed = false;
};

struct PendingStep {
    std::uintptr_t site = 0;
    std::uintptr_t caller_rva = 0;
};

bool read_byte(HANDLE process, std::uintptr_t address, std::uint8_t& value) {
    SIZE_T read = 0;
    return ReadProcessMemory(
        process, reinterpret_cast<const void*>(address), &value, sizeof(value), &read) &&
        read == sizeof(value);
}

bool write_byte(HANDLE process, std::uintptr_t address, std::uint8_t value) {
    DWORD previous = 0;
    auto* target = reinterpret_cast<void*>(address);
    if (!VirtualProtectEx(process, target, 1, PAGE_EXECUTE_READWRITE, &previous)) {
        return false;
    }
    SIZE_T written = 0;
    const bool result = WriteProcessMemory(process, target, &value, sizeof(value), &written) &&
        written == sizeof(value);
    FlushInstructionCache(process, target, 1);
    DWORD ignored = 0;
    VirtualProtectEx(process, target, 1, previous, &ignored);
    return result;
}

bool install_breakpoint(
    HANDLE process, std::uintptr_t address, Breakpoint& breakpoint) {
    if (breakpoint.installed) {
        return true;
    }
    if (!read_byte(process, address, breakpoint.original) ||
        !write_byte(process, address, 0xCC)) {
        return false;
    }
    breakpoint.installed = true;
    return true;
}

bool remove_breakpoint(HANDLE process, std::uintptr_t address, Breakpoint& breakpoint) {
    if (!breakpoint.installed) {
        return true;
    }
    if (!write_byte(process, address, breakpoint.original)) {
        return false;
    }
    breakpoint.installed = false;
    return true;
}

std::vector<std::pair<std::uintptr_t, std::uintptr_t>> load_sites(
    const std::wstring& path) {
    std::ifstream input(path);
    if (!input) {
        throw std::runtime_error("Could not open indirect-call site list");
    }
    std::vector<std::pair<std::uintptr_t, std::uintptr_t>> sites;
    std::string line;
    while (std::getline(input, line)) {
        if (line.empty()) {
            continue;
        }
        std::istringstream fields(line);
        std::string site_text;
        std::string caller_text;
        if (!std::getline(fields, site_text, '\t') ||
            !std::getline(fields, caller_text, '\t')) {
            throw std::runtime_error("Invalid site-list row");
        }
        sites.emplace_back(
            static_cast<std::uintptr_t>(std::stoull(site_text, nullptr, 16)),
            static_cast<std::uintptr_t>(std::stoull(caller_text, nullptr, 16)));
    }
    return sites;
}

std::wstring quote(const std::wstring& value) {
    return L"\"" + value + L"\"";
}

bool get_image_size(const std::wstring& path, std::uint32_t& image_size) {
    HANDLE file = CreateFileW(
        path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr,
        OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        return false;
    }
    IMAGE_DOS_HEADER dos = {};
    DWORD read = 0;
    bool ok = ReadFile(file, &dos, sizeof(dos), &read, nullptr) &&
        read == sizeof(dos) && dos.e_magic == IMAGE_DOS_SIGNATURE;
    LARGE_INTEGER offset = {};
    offset.QuadPart = dos.e_lfanew;
    if (ok) {
        ok = SetFilePointerEx(file, offset, nullptr, FILE_BEGIN) != FALSE;
    }
    IMAGE_NT_HEADERS64 nt = {};
    if (ok) {
        ok = ReadFile(file, &nt, sizeof(nt), &read, nullptr) &&
            read >= offsetof(IMAGE_NT_HEADERS64, OptionalHeader) +
                sizeof(nt.OptionalHeader) &&
            nt.Signature == IMAGE_NT_SIGNATURE &&
            nt.FileHeader.Machine == IMAGE_FILE_MACHINE_AMD64 &&
            nt.OptionalHeader.Magic == IMAGE_NT_OPTIONAL_HDR64_MAGIC;
    }
    if (ok) {
        image_size = nt.OptionalHeader.SizeOfImage;
    }
    CloseHandle(file);
    return ok;
}

bool find_module(
    DWORD process_id, const std::wstring& executable,
    std::uintptr_t& image_base, std::uint32_t& image_size) {
    HANDLE snapshot = CreateToolhelp32Snapshot(
        TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, process_id);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return false;
    }
    MODULEENTRY32W module = {};
    module.dwSize = sizeof(module);
    bool found = false;
    if (Module32FirstW(snapshot, &module)) {
        do {
            if (_wcsicmp(module.szExePath, executable.c_str()) == 0) {
                image_base = reinterpret_cast<std::uintptr_t>(module.modBaseAddr);
                image_size = module.modBaseSize;
                found = true;
                break;
            }
        } while (Module32NextW(snapshot, &module));
    }
    CloseHandle(snapshot);
    return found;
}

int run_trace(
    const std::wstring& executable, const std::wstring& site_file,
    const std::wstring& log_file, DWORD timeout_seconds, DWORD attach_pid) {
    std::uint32_t file_image_size = 0;
    if (!get_image_size(executable, file_image_size)) {
        std::wcerr << L"Could not read target PE headers\n";
        return 2;
    }
    const auto sites = load_sites(site_file);
    if (sites.empty()) {
        std::wcerr << L"No indirect call sites supplied\n";
        return 2;
    }

    std::ofstream log(log_file, std::ios::out | std::ios::trunc);
    if (!log) {
        std::wcerr << L"Could not create trace log\n";
        return 2;
    }

    PROCESS_INFORMATION process_info = {};
    std::uintptr_t expected_image_base = 0;
    std::uint32_t image_size = file_image_size;
    if (attach_pid == 0) {
        std::wstring command_line = quote(executable);
        std::vector<wchar_t> mutable_command(command_line.begin(), command_line.end());
        mutable_command.push_back(L'\0');
        STARTUPINFOW startup = {};
        startup.cb = sizeof(startup);
        const std::wstring working_directory =
            executable.substr(0, executable.find_last_of(L"\\/"));
        if (!CreateProcessW(
                executable.c_str(), mutable_command.data(), nullptr, nullptr, FALSE,
                DEBUG_ONLY_THIS_PROCESS, nullptr, working_directory.c_str(),
                &startup, &process_info)) {
            std::wcerr << L"CreateProcessW failed: " << GetLastError() << L"\n";
            return 2;
        }
    } else {
        if (!find_module(attach_pid, executable, expected_image_base, image_size)) {
            std::wcerr << L"Selected process does not contain the requested game EXE\n";
            return 2;
        }
        if (!DebugActiveProcess(attach_pid)) {
            std::wcerr << L"DebugActiveProcess failed: " << GetLastError() << L"\n";
            return 2;
        }
        process_info.dwProcessId = attach_pid;
        process_info.hProcess = OpenProcess(
            PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION | PROCESS_VM_READ |
                PROCESS_VM_WRITE | SYNCHRONIZE,
            FALSE, attach_pid);
        if (process_info.hProcess == nullptr) {
            DebugActiveProcessStop(attach_pid);
            std::wcerr << L"OpenProcess failed: " << GetLastError() << L"\n";
            return 2;
        }
    }

    HANDLE process = process_info.hProcess;
    const DWORD process_id = process_info.dwProcessId;
    std::uintptr_t image_base = expected_image_base;
    std::unordered_map<std::uintptr_t, Breakpoint> breakpoints;
    std::unordered_map<DWORD, PendingStep> pending_steps;
    std::uint64_t captured_edges = 0;
    const auto start = std::chrono::steady_clock::now();
    bool process_exited = false;
    bool attached = true;
    bool initial_breakpoint_consumed = false;

    while (!process_exited) {
        const auto elapsed = std::chrono::steady_clock::now() - start;
        if (elapsed >= std::chrono::seconds(timeout_seconds)) {
            break;
        }
        DEBUG_EVENT event = {};
        if (!WaitForDebugEvent(&event, 500)) {
            if (GetLastError() == ERROR_SEM_TIMEOUT) {
                continue;
            }
            log << "debug_wait_error\t" << GetLastError() << "\n";
            break;
        }

        DWORD continue_status = DBG_CONTINUE;
        if (event.dwDebugEventCode == CREATE_PROCESS_DEBUG_EVENT) {
            const auto event_image_base = reinterpret_cast<std::uintptr_t>(
                event.u.CreateProcessInfo.lpBaseOfImage);
            if (attach_pid == 0 || event_image_base == expected_image_base) {
                image_base = event_image_base;
                for (const auto& [site_rva, caller_rva] : sites) {
                    if (site_rva >= image_size) {
                        continue;
                    }
                    const auto address = image_base + site_rva;
                    auto& breakpoint = breakpoints[address];
                    breakpoint.caller_rva = caller_rva;
                    if (!install_breakpoint(process, address, breakpoint)) {
                        log << "breakpoint_install_failed\t" << std::hex << site_rva
                            << "\t" << GetLastError() << "\n";
                    }
                }
            }
            log << (attach_pid == 0 ? "process_started\t" : "process_attached\t")
                << std::hex << image_base << "\t" << process_id << "\n";
            if (event.u.CreateProcessInfo.hFile != nullptr) {
                CloseHandle(event.u.CreateProcessInfo.hFile);
            }
        } else if (event.dwDebugEventCode == EXCEPTION_DEBUG_EVENT) {
            const auto& exception = event.u.Exception.ExceptionRecord;
            if (exception.ExceptionCode == EXCEPTION_BREAKPOINT) {
                const auto address = reinterpret_cast<std::uintptr_t>(
                    exception.ExceptionAddress);
                auto found = breakpoints.find(address);
                if (found != breakpoints.end() && found->second.installed) {
                    HANDLE thread = OpenThread(
                        THREAD_GET_CONTEXT | THREAD_SET_CONTEXT, FALSE,
                        event.dwThreadId);
                    if (thread != nullptr) {
                        CONTEXT context = {};
                        context.ContextFlags = CONTEXT_CONTROL | CONTEXT_INTEGER;
                        const bool have_context = GetThreadContext(thread, &context) != FALSE;
                        if (have_context) {
                            context.Rip = address;
                            context.EFlags |= 0x100;
                        }
                        const bool restored = have_context && remove_breakpoint(
                            process, address, found->second);
                        const bool set = restored && SetThreadContext(thread, &context);
                        CloseHandle(thread);
                        if (set) {
                            pending_steps[event.dwThreadId] = {
                                address, found->second.caller_rva,
                            };
                        } else {
                            install_breakpoint(process, address, found->second);
                            log << "breakpoint_step_setup_failed\t" << std::hex
                                << found->second.caller_rva << "\n";
                        }
                    }
                } else if (!initial_breakpoint_consumed) {
                    initial_breakpoint_consumed = true;
                } else {
                    continue_status = DBG_EXCEPTION_NOT_HANDLED;
                }
            } else if (exception.ExceptionCode == EXCEPTION_SINGLE_STEP) {
                auto pending = pending_steps.find(event.dwThreadId);
                if (pending != pending_steps.end()) {
                    HANDLE thread = OpenThread(
                        THREAD_GET_CONTEXT | THREAD_SET_CONTEXT, FALSE,
                        event.dwThreadId);
                    if (thread != nullptr) {
                        CONTEXT context = {};
                        context.ContextFlags = CONTEXT_CONTROL;
                        if (GetThreadContext(thread, &context)) {
                            const auto target = static_cast<std::uintptr_t>(context.Rip);
                            if (target >= image_base &&
                                target < image_base + image_size) {
                                log << "edge\t" << std::hex
                                    << pending->second.caller_rva << "\t"
                                    << (target - image_base) << "\n";
                                ++captured_edges;
                            }
                            context.EFlags &= ~0x100u;
                            SetThreadContext(thread, &context);
                        }
                        CloseHandle(thread);
                    }
                    const auto site = pending->second.site;
                    auto found = breakpoints.find(site);
                    if (found != breakpoints.end() &&
                        !install_breakpoint(process, site, found->second)) {
                        log << "breakpoint_reinstall_failed\t" << std::hex
                            << found->second.caller_rva << "\n";
                    }
                    pending_steps.erase(pending);
                } else {
                    continue_status = DBG_EXCEPTION_NOT_HANDLED;
                }
            } else {
                continue_status = DBG_EXCEPTION_NOT_HANDLED;
            }
        } else if (event.dwDebugEventCode == EXIT_PROCESS_DEBUG_EVENT) {
            process_exited = true;
        } else if (event.dwDebugEventCode == LOAD_DLL_DEBUG_EVENT) {
            if (event.u.LoadDll.hFile != nullptr) {
                CloseHandle(event.u.LoadDll.hFile);
            }
        } else if (event.dwDebugEventCode == CREATE_THREAD_DEBUG_EVENT) {
            if (event.u.CreateThread.hThread != nullptr) {
                CloseHandle(event.u.CreateThread.hThread);
            }
        } else if (event.dwDebugEventCode == EXIT_THREAD_DEBUG_EVENT) {
            pending_steps.erase(event.dwThreadId);
        }
        ContinueDebugEvent(event.dwProcessId, event.dwThreadId, continue_status);
    }

    if (attached && !process_exited) {
        for (auto& [address, breakpoint] : breakpoints) {
            if (breakpoint.installed) {
                remove_breakpoint(process, address, breakpoint);
            }
        }
        DebugActiveProcessStop(process_id);
        attached = false;
        log << "detached_after_timeout\t" << timeout_seconds << "\n";
    }
    log << "captured_edges\t" << captured_edges << "\n";
    log.flush();

    if (process_info.hThread != nullptr) {
        CloseHandle(process_info.hThread);
    }
    if (process_exited && attach_pid == 0) {
        CloseHandle(process_info.hProcess);
        return 3;
    }
    CloseHandle(process_info.hProcess);
    return captured_edges == 0 ? 4 : 0;
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    if (argc == 6 && std::wstring(argv[1]) == L"--launch") {
        try {
            const DWORD timeout = static_cast<DWORD>(std::stoul(argv[5]));
            return run_trace(argv[2], argv[3], argv[4], timeout, 0);
        } catch (const std::exception& error) {
            std::cerr << error.what() << "\n";
            return 2;
        }
    }
    if (argc == 7 && std::wstring(argv[1]) == L"--attach") {
        try {
            const DWORD pid = static_cast<DWORD>(std::stoul(argv[2]));
            const DWORD timeout = static_cast<DWORD>(std::stoul(argv[6]));
            return run_trace(argv[3], argv[4], argv[5], timeout, pid);
        } catch (const std::exception& error) {
            std::cerr << error.what() << "\n";
            return 2;
        }
    }
    if (argc != 5) {
        std::wcerr << L"Usage:\n"
                      L"  entry_trace_debugger.exe --launch <NMS.exe> <sites.tsv> "
                      L"<trace.tsv> <timeout-seconds>\n"
                      L"  entry_trace_debugger.exe --attach <pid> <NMS.exe> "
                      L"<sites.tsv> <trace.tsv> <timeout-seconds>\n";
        return 2;
    }
    try {
        const DWORD timeout = static_cast<DWORD>(std::stoul(argv[4]));
        return run_trace(argv[1], argv[2], argv[3], timeout, 0);
    } catch (const std::exception& error) {
        std::cerr << error.what() << "\n";
        return 2;
    }
}
