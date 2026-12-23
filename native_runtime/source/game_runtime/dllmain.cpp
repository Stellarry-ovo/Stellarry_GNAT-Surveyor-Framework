#include "bridge.hpp"

#include <windows.h>

namespace {

DWORD WINAPI bridge_thread(void* parameter) {
    bridge_worker(static_cast<HMODULE>(parameter));
    return 0;
}

}  // namespace

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance);
        HANDLE thread = CreateThread(nullptr, 0, bridge_thread, instance, 0, nullptr);
        if (thread != nullptr) {
            CloseHandle(thread);
        }
    }
    return TRUE;
}
