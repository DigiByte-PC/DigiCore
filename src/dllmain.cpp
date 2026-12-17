#include "dllmain.h"
#include "Hook/HookManager.h"
#include "Utils/Config/Config.h"
#include "Utils/Config/ConfigFileWatcher.h"
#include "Utils/Config/LuaFileWatcher.h"
#include "Utils/CloudRedirect/CloudRedirectHost.h"
#include "Utils/SteamMetadata/IPCLoader.h"
#include "Utils/SteamMetadata/ManifestDonor.h"
#include "Utils/SteamMetadata/PatternLoader.h"
#include "Utils/SteamMetadata/SteamDiagnostics.h"
#include "Utils/Tokeer/TokeerBridge.h"
#include "Utils/Update/ProxyHeal.h"

#include "OSTPlatform/include/Dialog.h"
#include "OSTPlatform/include/DynamicLibrary.h"
#include "OSTPlatform/include/Thread.h"

#include <string>
#include <windows.h>

// prepare key runtime paths.
bool InitializeSteamComponents()
{
    const std::string steamInstallPath = OSTPlatform::DynamicLibrary::GetCurrentDirectoryPath();
    if (steamInstallPath.empty()) {
        return false;
    }
    sprintf_s(SteamInstallPath, kRuntimePathCapacity, "%s", steamInstallPath.c_str());
    sprintf_s(SteamclientPath, kRuntimePathCapacity, "%s\\steamclient64.dll",  SteamInstallPath);
    sprintf_s(SteamUIPath,     kRuntimePathCapacity, "%s\\steamui.dll",        SteamInstallPath);
    sprintf_s(DiversionPath,   kRuntimePathCapacity, "%s\\bin\\diversion.dll", SteamInstallPath);
    const char* appDataEnv = std::getenv("APPDATA");
    if (appDataEnv && *appDataEnv) {
        sprintf_s(LuaDir, kRuntimePathCapacity, "%s\\diby", appDataEnv);
    } else {
        sprintf_s(LuaDir, kRuntimePathCapacity, "%s\\config\\diby", SteamInstallPath);
    }
    std::error_code ec;
    std::filesystem::create_directories(LuaDir, ec);
    sprintf_s(ConfigPath, kRuntimePathCapacity, "%s\\digibyte.toml", SteamInstallPath);
    if (!std::filesystem::exists(ConfigPath)) {
        char oldConfig[kRuntimePathCapacity];
        sprintf_s(oldConfig, kRuntimePathCapacity, "%s\\opensteamtool.toml", SteamInstallPath);
        if (std::filesystem::exists(oldConfig)) {
            sprintf_s(ConfigPath, kRuntimePathCapacity, "%s", oldConfig);
        }
    }
    
    client_hModule = OSTPlatform::DynamicLibrary::Load(SteamclientPath);
    if (!client_hModule) {
        LOG_ERROR("Load steamclient64.dll failed: {} (err={})",
                  SteamclientPath, OSTPlatform::DynamicLibrary::GetLastErrorCode());
        return false;
    }
    LOG_INFO("Loaded steamclient64.dll from {}", SteamclientPath);
    
    ui_hModule = OSTPlatform::DynamicLibrary::Load(SteamUIPath);
    if(!ui_hModule) {
        LOG_ERROR("Load failed for steamui.dll: err={}", OSTPlatform::DynamicLibrary::GetLastErrorCode());
        return false;
    }
    return true;
}

// All initialisation that touches the filesystem, loads modules, scans
// memory, or installs detours runs here on a worker thread — we MUST NOT do
// any of that from inside DllMain (loader lock).
static uint32_t InitThread(OSTPlatform::DynamicLibrary::ModuleHandle selfModule) {
    Log::Init(selfModule);
    LOG_INFO("DigiByte init thread started");

    if (!InitializeSteamComponents()) {
        LOG_ERROR("InitializeSteamComponents failed");
        return 1;
    }

    Config::Load(ConfigPath);

    // Self-heal the dwmapi hijack proxy: if the on-disk <Steam>\dwmapi.dll is
    // missing or stale (e.g. the old same-name-forwarder build that breaks beta
    // SteamUI), replace it with the fixed copy embedded in this DLL. Runs
    // unconditionally — a broken proxy stops Steam launching, which no build wants,
    // and it's a local filesystem op with no network (unlike the self-updater).
    ProxyHeal::EnsureDwmapiProxy(SteamInstallPath);

    Log::InitModules();
    Log::InstallPlatformLogSink();
    SteamDiagnostics::Initialize(SteamclientPath, SteamUIPath);

    // Load pattern files for steamclient64.dll and steamui.dll.
    // Each call computes the SHA-256 of the DLL on disk, checks the local
    // cache, and downloads from GitHub if needed.  Both calls are synchronous
    // but run on this worker thread, never under the loader lock.
    PatternLoader::Load(ui_hModule, SteamUIPath, "steamui");
    PatternLoader::Load(client_hModule, SteamclientPath, "steamclient");

    // IPC method metadata (funcHash, fencepost, argc, ...)
    IPCLoader::Load(SteamclientPath);

    std::vector<std::string> watchDirs =
        LuaConfig::MergeWatchDirs(Config::GetLuaPaths(), std::string(LuaDir));
    std::string steamDiby = std::string(SteamInstallPath) + "\\config\\diby";
    std::string steamStPlug = std::string(SteamInstallPath) + "\\config\\stplug-in";
    std::string steamLua = std::string(SteamInstallPath) + "\\config\\lua";
    if (std::filesystem::exists(steamDiby) && steamDiby != std::string(LuaDir)) watchDirs.push_back(steamDiby);
    if (std::filesystem::exists(steamStPlug)) watchDirs.push_back(steamStPlug);
    if (std::filesystem::exists(steamLua)) watchDirs.push_back(steamLua);
    for (const auto& dir : watchDirs)
        LuaConfig::ParseDirectory(dir);

    LuaFileWatcher::Start(watchDirs);
    ConfigFileWatcher::Start(ConfigPath, LuaDir);

    SteamUI::CoreHook();
    SteamClient::CoreHook();

    // Surface any functions that FindPattern() could not locate.
    PatternLoader::ReportMissingFunctions();

    // Optional Steam Cloud save redirection (CloudRedirect). No-op unless
    // [cloud].enabled is set and cloud_redirect.dll is present.
    CloudRedirectHost::Initialize(SteamInstallPath);

    // Contributes manifest request codes for depots this account owns, on
    // request. Started after the hooks are in place because it needs the
    // netpacket send path; it idles until the license list resolves anyway.
    // ManifestDonor::Start();

    // Register the bst:// URI scheme so the website can drive code redemption via this
    // DLL (rundll32 handler). HKCU, no admin; idempotent.
    // TokeerBridge::RegisterUriScheme(...);

    // Optional self-update check. Runs on its own detached thread so the network
    // round-trip never delays hook installation; a staged DLL applies next launch.
    //
    // Compiled out entirely by -DOST_ENABLE_UPDATER=OFF. That is deliberately a
    // build-time cut rather than a runtime one: a pinned or private build should
    // not be replaceable by flipping [update] in opensteamtool.toml, and with the
    // updater absent the DLL makes no update request at all.


    LOG_INFO("DigiByte init complete");
    return 0;
}

// True only when the host process is steam.exe. The proxy DLLs already gate injection to
// Steam, but rundll32 loads this DLL directly to service a bst:// link — there we must NOT
// run the Steam-injection machinery (steamclient load, hooks, watchers); the TokeerUri
// export does its work standalone.
static bool IsSteamHost()
{
    char exePath[MAX_PATH];
    if (!GetModuleFileNameA(nullptr, exePath, MAX_PATH)) return false;
    const char* name = strrchr(exePath, '\\');
    name = name ? name + 1 : exePath;
    return _stricmp(name, "steam.exe") == 0;
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD dwReason, PVOID pvReserved)
{
    if (dwReason == DLL_PROCESS_ATTACH)
    {
        DisableThreadLibraryCalls(hModule);
        if (!IsSteamHost())
            return TRUE;   // e.g. rundll32 bst:// handler — no injection here
        // Hand off all real work to a worker thread to avoid running file I/O,
        // module loading and detour transactions under the loader lock.
        OSTPlatform::Thread::StartDetached([module = reinterpret_cast<OSTPlatform::DynamicLibrary::ModuleHandle>(hModule)] {
            return InitThread(module);
        });
    }
    else if (dwReason == DLL_PROCESS_DETACH && IsSteamHost())
    {
        ConfigFileWatcher::Stop();
        LuaFileWatcher::Stop();
        SteamUI::CoreUnhook();
        SteamClient::CoreUnhook();
        CloudRedirectHost::Shutdown();
    }

    return TRUE;
}
