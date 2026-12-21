// KaraokeH.exe: abre la app sin ventana negra. Busca Python al lado (runtime\ en la versión instalada, .venv\ en la de
// desarrollo) y avisa con claridad si falta algo.
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <string>

static std::string content(const std::wstring& p) {
    std::string s;
    HANDLE f = CreateFileW(p.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE) return s;
    static char b[65536];
    DWORD n = 0;
    while (ReadFile(f, b, sizeof b, &n, nullptr) && n) s.append(b, n);
    CloseHandle(f);
    return s;
}

static bool start(std::wstring cmd, const std::wstring& dir, PROCESS_INFORMATION& pi) {
    STARTUPINFOW si = {sizeof si};
    if (!CreateProcessW(nullptr, &cmd[0], nullptr, nullptr, FALSE, 0, nullptr, dir.c_str(), &si, &pi)) return false;
    AllowSetForegroundWindow(pi.dwProcessId);
    return true;
}

static bool exists(const std::wstring& p) { return GetFileAttributesW(p.c_str()) != INVALID_FILE_ATTRIBUTES; }

int WINAPI wWinMain(HINSTANCE, HINSTANCE, LPWSTR args, int) {
    wchar_t buf[2048];
    GetModuleFileNameW(nullptr, buf, 2048);
    std::wstring dir(buf);
    dir.resize(dir.find_last_of(L'\\'));
    std::wstring py = dir + L"\\runtime\\pythonw.exe";
    if (!exists(py)) py = dir + L"\\.venv\\Scripts\\pythonw.exe";
    if (!exists(py)) {
        MessageBoxW(nullptr, L"Falta instalar KaraokeH.\n\nVolvé a correr el instalador (o Instalar.bat) y después abrilo.", L"KaraokeH", MB_ICONINFORMATION);
        return 1;
    }
    PROCESS_INFORMATION pi = {};
    DWORD code = 0;
    std::wstring rest = args;
    if (exists(dir + L"\\instalado")) {
        // Que no se mezcle con otro Python que haya en la PC.
        SetEnvironmentVariableW(L"PYTHONPATH", nullptr);
        SetEnvironmentVariableW(L"PYTHONHOME", nullptr);
        SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
        // La primera vez, o si una actualización cambió las librerías: karaoke/preparar.py baja lo que falta.
        std::string want = content(dir + L"\\requisitos.lock");
        bool repair = rest.find(L"--reparar") != std::wstring::npos;
        if (repair) rest.clear();
        if (repair || want.empty() || want != content(dir + L"\\runtime\\listo.lock")) {
            if (!start(L"\"" + py + L"\" -m karaoke.preparar", dir, pi)) {
                MessageBoxW(nullptr, L"No se pudo preparar KaraokeH. Volvé a correr el instalador.", L"KaraokeH", MB_ICONERROR);
                return 1;
            }
            WaitForSingleObject(pi.hProcess, INFINITE);
            if (!GetExitCodeProcess(pi.hProcess, &code) || code != 0) return 1;
        }
    }
    if (!start(L"\"" + py + L"\" -m karaoke.app " + rest, dir, pi)) {
        MessageBoxW(nullptr, L"No se pudo abrir KaraokeH. Volvé a correr el instalador.", L"KaraokeH", MB_ICONERROR);
        return 1;
    }
    if (WaitForSingleObject(pi.hProcess, 8000) == WAIT_OBJECT_0 && GetExitCodeProcess(pi.hProcess, &code) && code != 0) {
        bool inst = exists(dir + L"\\instalado");
        std::wstring where = inst ? L"%LOCALAPPDATA%\\KaraokeH\\library\\logs" : L"library\\logs";
        std::wstring text = std::wstring(L"KaraokeH se cerró al abrir.\n\n") + (inst ? L"Probá con «Reparar KaraokeH» del menú Inicio.\n" : L"")
            + L"El motivo queda en " + where + L"\\pantalla.log.";
        MessageBoxW(nullptr, text.c_str(), L"KaraokeH", MB_ICONERROR);
        return 1;
    }
    return 0;
}
