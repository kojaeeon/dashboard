#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

static int fail(const wchar_t *message) {
    MessageBoxW(NULL, message, L"Dashboard Portable", MB_OK | MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR ignored, int show) {
    /* The package bootstraps only its own interpreter and entry script. */
    wchar_t root[4096], python[4096], command[8192];
    DWORD count = GetModuleFileNameW(NULL, root, ARRAYSIZE(root));
    if (!count || count >= ARRAYSIZE(root)) return fail(L"Cannot locate Dashboard.exe.");
    wchar_t *separator = wcsrchr(root, L'\\');
    if (!separator) return fail(L"Invalid Dashboard path.");
    *separator = L'\0';
    if (swprintf_s(python, ARRAYSIZE(python), L"%ls\\runtime\\pythonw.exe", root) < 0 ||
        swprintf_s(command, ARRAYSIZE(command), L"\"%ls\" -X utf8 \"%ls\\runtime\\launch.py\"",
                   python, root) < 0) {
        return fail(L"Dashboard path is too long.");
    }
    STARTUPINFOW startup = { .cb = sizeof(startup) };
    PROCESS_INFORMATION child = { 0 };
    /* A full executable path avoids PATH lookup; argv is fixed, not shell input. */
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, root, &startup, &child)) {
        return fail(L"Cannot start the bundled runtime. Extract the entire ZIP before running Dashboard.exe.");
    }
    CloseHandle(child.hThread);
    DWORD status = 1;
    if (WaitForSingleObject(child.hProcess, INFINITE) == WAIT_OBJECT_0)
        GetExitCodeProcess(child.hProcess, &status);
    CloseHandle(child.hProcess);
    return (int)status;
}
