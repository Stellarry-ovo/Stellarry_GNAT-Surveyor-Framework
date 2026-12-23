#include <windows.h>
#include <tlhelp32.h>

#include <cstdlib>
#include <iostream>
#include <string>

namespace {

void print_usage() {
    std::wcout << L"Usage:\n"
               << L"  nms170268_loader.exe --pid <pid> --dll <absolute-path>\n"
               << L"  nms170268_loader.exe --process NMS.exe --dll <absolute-path>\n"
               << L"\nThis tool only loads the DLL when explicitly given a target.\n";
}

DWORD find_process(const std::wstring& name) {
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return 0;
    }

    PROCESSENTRY32W entry = {};
    entry.dwSize = sizeof(entry);
    DWORD result = 0;
    if (Process32FirstW(snapshot, &entry)) {
        do {
            if (name == entry.szExeFile) {
                result = entry.th32ProcessID;
                break;
            }
        } while (Process32NextW(snapshot, &entry));
    }
    CloseHandle(snapshot);
    return result;
}

bool inject(DWORD pid, const std::wstring& dll_path) {
    const HANDLE process = OpenProcess(
        PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION | PROCESS_VM_WRITE,
        FALSE,
        pid);
    if (process == nullptr) {
        std::wcerr << L"OpenProcess failed: " << GetLastError() << L"\n";
        return false;
    }

    const SIZE_T bytes = (dll_path.size() + 1) * sizeof(wchar_t);
    LPVOID remote_path = VirtualAllocEx(process, nullptr, bytes, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (remote_path == nullptr) {
        std::wcerr << L"VirtualAllocEx failed: " << GetLastError() << L"\n";
        CloseHandle(process);
        return false;
    }

    SIZE_T written = 0;
    const bool wrote = WriteProcessMemory(process, remote_path, dll_path.c_str(), bytes, &written) && written == bytes;
    if (!wrote) {
        std::wcerr << L"WriteProcessMemory failed: " << GetLastError() << L"\n";
        VirtualFreeEx(process, remote_path, 0, MEM_RELEASE);
        CloseHandle(process);
        return false;
    }

    const HMODULE kernel32 = GetModuleHandleW(L"kernel32.dll");
    const auto load_library = kernel32 == nullptr
        ? nullptr
        : GetProcAddress(kernel32, "LoadLibraryW");
    if (load_library == nullptr) {
        std::wcerr << L"LoadLibraryW address unavailable\n";
        VirtualFreeEx(process, remote_path, 0, MEM_RELEASE);
        CloseHandle(process);
        return false;
    }

    const HANDLE thread = CreateRemoteThread(
        process,
        nullptr,
        0,
        reinterpret_cast<LPTHREAD_START_ROUTINE>(load_library),
        remote_path,
        0,
        nullptr);
    if (thread == nullptr) {
        std::wcerr << L"CreateRemoteThread failed: " << GetLastError() << L"\n";
        VirtualFreeEx(process, remote_path, 0, MEM_RELEASE);
        CloseHandle(process);
        return false;
    }

    WaitForSingleObject(thread, 10000);
    DWORD module_result = 0;
    GetExitCodeThread(thread, &module_result);
    CloseHandle(thread);
    VirtualFreeEx(process, remote_path, 0, MEM_RELEASE);
    CloseHandle(process);

    if (module_result == 0) {
        std::wcerr << L"LoadLibraryW returned NULL\n";
        return false;
    }
    std::wcout << L"Injected module handle: 0x" << std::hex << module_result << L"\n";
    return true;
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    DWORD pid = 0;
    std::wstring process_name;
    std::wstring dll_path;

    for (int i = 1; i < argc; ++i) {
        const std::wstring argument = argv[i];
        if (argument == L"--pid" && i + 1 < argc) {
            pid = static_cast<DWORD>(std::wcstoul(argv[++i], nullptr, 10));
        } else if (argument == L"--process" && i + 1 < argc) {
            process_name = argv[++i];
        } else if (argument == L"--dll" && i + 1 < argc) {
            dll_path = argv[++i];
        } else if (argument == L"--help" || argument == L"-h") {
            print_usage();
            return 0;
        } else {
            print_usage();
            return 2;
        }
    }

    if (pid == 0 && !process_name.empty()) {
        pid = find_process(process_name);
    }
    if (pid == 0 || dll_path.empty()) {
        print_usage();
        return 2;
    }

    wchar_t full_path[MAX_PATH] = {};
    const DWORD length = GetFullPathNameW(dll_path.c_str(), MAX_PATH, full_path, nullptr);
    if (length == 0 || length >= MAX_PATH) {
        std::wcerr << L"Invalid DLL path\n";
        return 2;
    }
    return inject(pid, full_path) ? 0 : 1;
}
