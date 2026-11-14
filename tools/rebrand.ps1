# ==============================================================================
# DigiByte Auto-Rebrander (PowerShell Edition)
# Automates rebranding from BetterSteamTools / OpenSteamTool to DigiByte
# ==============================================================================

param(
    [string]$BaseDir = "."
)

$ErrorActionPreference = "Stop"

function Patch-File {
    param(
        [string]$FilePath,
        [hashtable[]]$Rules
    )

    if (-not (Test-Path $FilePath)) {
        Write-Host "[-] File not found: $FilePath" -ForegroundColor Red
        return
    }

    $content = [System.IO.File]::ReadAllText($FilePath, [System.Text.Encoding]::UTF8)
    $original = $content

    foreach ($r in $Rules) {
        $content = [System.Text.RegularExpressions.Regex]::Replace($content, [string]$r.Pattern, [string]$r.Replacement)
    }

    if ($content -ne $original) {
        [System.IO.File]::WriteAllText($FilePath, $content, [System.Text.Encoding]::UTF8)
        Write-Host "[+] Successfully patched: $FilePath" -ForegroundColor Green
    } else {
        Write-Host "[~] No changes needed or already patched: $FilePath" -ForegroundColor Yellow
    }
}

Write-Host "[*] Rebranding codebase in $(Resolve-Path $BaseDir)..." -ForegroundColor Cyan

# 1. CMakeLists.txt
$cmakePath = Join-Path $BaseDir "src\CMakeLists.txt"
Patch-File $cmakePath @(
    @{ Pattern = 'project\(OpenSteamTool.*?\)'; Replacement = 'project(DigiByte VERSION 1.0.9 LANGUAGES C CXX)' },
    @{ Pattern = 'add_library\(OpenSteamTool SHARED'; Replacement = 'add_library(DigiByte SHARED' },
    @{ Pattern = 'target_include_directories\(OpenSteamTool PRIVATE'; Replacement = 'target_include_directories(DigiByte PRIVATE' },
    @{ Pattern = 'target_link_libraries\(OpenSteamTool PRIVATE'; Replacement = 'target_link_libraries(DigiByte PRIVATE' },
    @{ Pattern = 'target_compile_definitions\(OpenSteamTool PRIVATE'; Replacement = 'target_compile_definitions(DigiByte PRIVATE' },
    @{ Pattern = 'option\(OST_ENABLE_UPDATER "Compile in the self-updater" ON\)'; Replacement = 'option(OST_ENABLE_UPDATER "Compile in the self-updater" OFF)' },
    @{ Pattern = 'target_compile_definitions\(DigiByte PRIVATE\s*\$<\$<CONFIG:Debug>:OPENSTEAMTOOL_LOGGING_ENABLED>\s*\)'; 
       Replacement = "target_compile_definitions(DigiByte PRIVATE`n    `$<$<CONFIG:Debug>:OPENSTEAMTOOL_LOGGING_ENABLED>`n)`nset_target_properties(DigiByte PROPERTIES OUTPUT_NAME `"DigiByte`")" }
)

# 2. Proxy DLLs: dwmapi.cpp & xinput1_4.cpp
$dwmapiPath = Join-Path $BaseDir "src\dwmapi\dwmapi.cpp"
Patch-File $dwmapiPath @(
    @{ Pattern = 'OpenSteamTool\.dll'; Replacement = 'DigiByte.dll' },
    @{ Pattern = 'OpenSteamToolLoad'; Replacement = 'DigiByteLoad' }
)

$xinputPath = Join-Path $BaseDir "src\xinput1_4\xinput1_4.cpp"
Patch-File $xinputPath @(
    @{ Pattern = 'OpenSteamTool\.dll'; Replacement = 'DigiByte.dll' },
    @{ Pattern = 'OpenSteamToolLoad'; Replacement = 'DigiByteLoad' }
)

# 3. dllmain.cpp
$dllmain = Join-Path $BaseDir "src\dllmain.cpp"
if (Test-Path $dllmain) {
    $code = [System.IO.File]::ReadAllText($dllmain, [System.Text.Encoding]::UTF8)

    # Patch runtime paths
    $luaReplacement = @'
const char* appDataEnv = std::getenv("APPDATA");
    if (appDataEnv && *appDataEnv) {
        sprintf_s(LuaDir, kRuntimePathCapacity, "%s\\diby", appDataEnv);
    } else {
        sprintf_s(LuaDir, kRuntimePathCapacity, "%s\\config\\diby", SteamInstallPath);
    }
    std::error_code ec;
    std::filesystem::create_directories(LuaDir, ec);
'@
    $code = [System.Text.RegularExpressions.Regex]::Replace($code, 'sprintf_s\(LuaDir,.*?\);', $luaReplacement)

    $configReplacement = @'
sprintf_s(ConfigPath, kRuntimePathCapacity, "%s\\digibyte.toml", SteamInstallPath);
    if (!std::filesystem::exists(ConfigPath)) {
        char oldConfig[kRuntimePathCapacity];
        sprintf_s(oldConfig, kRuntimePathCapacity, "%s\\opensteamtool.toml", SteamInstallPath);
        if (std::filesystem::exists(oldConfig)) {
            sprintf_s(ConfigPath, kRuntimePathCapacity, "%s", oldConfig);
        }
    }
'@
    $code = [System.Text.RegularExpressions.Regex]::Replace($code, 'sprintf_s\(ConfigPath,.*?opensteamtool\.toml.*?\);', $configReplacement)

    # Disable Donor and URI
    $code = [System.Text.RegularExpressions.Regex]::Replace($code, 'ManifestDonor::Start\(\);', '// ManifestDonor::Start();')
    $code = [System.Text.RegularExpressions.Regex]::Replace($code, 'TokeerBridge::RegisterUriScheme\(.*?\);', '// TokeerBridge::RegisterUriScheme(...);')

    # Remove Updater block
    $code = [System.Text.RegularExpressions.Regex]::Replace($code, '(?s)#ifdef OST_ENABLE_UPDATER.*?#endif', '')

    # Fallback watch dirs
    $dirsReplacement = @'
LuaConfig::MergeWatchDirs(Config::GetLuaPaths(), std::string(LuaDir));
    std::string steamDiby = std::string(SteamInstallPath) + "\\config\\diby";
    std::string steamStPlug = std::string(SteamInstallPath) + "\\config\\stplug-in";
    std::string steamLua = std::string(SteamInstallPath) + "\\config\\lua";
    if (std::filesystem::exists(steamDiby) && steamDiby != std::string(LuaDir)) watchDirs.push_back(steamDiby);
    if (std::filesystem::exists(steamStPlug)) watchDirs.push_back(steamStPlug);
    if (std::filesystem::exists(steamLua)) watchDirs.push_back(steamLua);
'@
    $code = [System.Text.RegularExpressions.Regex]::Replace($code, 'LuaConfig::MergeWatchDirs\(Config::GetLuaPaths\(\), std::string\(LuaDir\)\);', $dirsReplacement)
    $code = $code.Replace("OpenSteamTool init", "DigiByte init")

    [System.IO.File]::WriteAllText($dllmain, $code, [System.Text.Encoding]::UTF8)
    Write-Host "[+] Successfully patched: $dllmain" -ForegroundColor Green
}

# 4. Config.cpp & Config.h
$configCpp = Join-Path $BaseDir "src\Utils\Config\Config.cpp"
Patch-File $configCpp @(
    @{ Pattern = 'bool updateEnabled = true;'; Replacement = 'bool updateEnabled = false;' },
    @{ Pattern = '"opensteamtool"\)'; Replacement = '"digibyte")' }
)

$configH = Join-Path $BaseDir "src\Utils\Config\Config.h"
Patch-File $configH @(
    @{ Pattern = 'bool\s+enabled\s+=\s+true;\s*// donate'; Replacement = 'bool enabled = false;' },
    @{ Pattern = 'bool\s+updateEnabled\s+=\s+true;'; Replacement = 'bool updateEnabled = false;' },
    @{ Pattern = '<steam>/opensteamtool/'; Replacement = '<steam>/digibyte/' }
)

# 5. Logging, RemoteToml, SteamDiagnostics, Dialogs, Http
$logCpp = Join-Path $BaseDir "src\Utils\Logging\Log.cpp"
Patch-File $logCpp @(
    @{ Pattern = '"opensteamtool"\)'; Replacement = '"digibyte")' }
)

$remoteCpp = Join-Path $BaseDir "src\Utils\SteamMetadata\RemoteToml.cpp"
Patch-File $remoteCpp @(
    @{ Pattern = '"opensteamtool"'; Replacement = '"digibyte"' }
)

$diagCpp = Join-Path $BaseDir "src\Utils\SteamMetadata\SteamDiagnostics.cpp"
Patch-File $diagCpp @(
    @{ Pattern = 'OpenSteamTool version:'; Replacement = 'DigiByte version:     ' },
    @{ Pattern = 'ost\.version='; Replacement = 'digibyte.version=' },
    @{ Pattern = 'OSTPlatform::Dialog::ShowWarning\(.*?\);'; Replacement = '// Silenced for DigiByte`n        LOG_WARN("DigiByte Diagnostic Warning [{}]: {}", title, message);' }
)

$dialogCpp = Join-Path $BaseDir "src\OSTPlatform\Windows\Dialog.cpp"
Patch-File $dialogCpp @(
    @{ Pattern = 'MessageBoxA\(.*?\);'; Replacement = '// Silenced for DigiByte' },
    @{ Pattern = 'return MessageBoxA\(.*?\)\s*==\s*IDYES;'; Replacement = 'return false;' }
)

$httpCpp = Join-Path $BaseDir "src\OSTPlatform\Windows\Http.cpp"
Patch-File $httpCpp @(
    @{ Pattern = 'L"OpenSteamTool/1\.0"'; Replacement = 'L"DigiByte/1.0"' }
)

$updaterCpp = Join-Path $BaseDir "src\Utils\Update\AppUpdater.cpp"
if (Test-Path $updaterCpp) {
    Patch-File $updaterCpp @(
        @{ Pattern = '(?s)CheckResult Check\(\)\s*\{.*?r\.updateAvailable = true;\s*return r;\s*\}'; 
           Replacement = "CheckResult Check()`n{`n    CheckResult r;`n    r.oldVersion = OPENSTEAMTOOL_VERSION;`n    r.updateAvailable = false;`n    return r;`n}" }
    )
}

$mirrorCpp = Join-Path $BaseDir "src\Utils\SteamMetadata\Mirror.cpp"
if (Test-Path $mirrorCpp) {
    Patch-File $mirrorCpp @(
        @{ Pattern = '(?s)std::optional<std::string> Fetch\(std::string_view relPath\)\s*\{.*?return std::nullopt;\s*\}'; 
           Replacement = "std::optional<std::string> Fetch(std::string_view relPath)`n{`n    return std::nullopt;`n}" }
    )
}

$tokeerCpp = Join-Path $BaseDir "src\Utils\Tokeer\TokeerBridge.cpp"
if (Test-Path $tokeerCpp) {
    Patch-File $tokeerCpp @(
        @{ Pattern = 'Warn\("BetterSteamTools",'; Replacement = 'Warn("DigiByte",' },
        @{ Pattern = 'Software\\\\Classes\\\\bst'; Replacement = 'Software\\Classes\\digibyte' },
        @{ Pattern = 'URL:BetterSteamTools'; Replacement = 'URL:DigiByte' },
        @{ Pattern = 'registered bst:// scheme'; Replacement = 'registered digibyte:// scheme' }
    )
}

Write-Host "[*] Rebranding complete for DigiByte 1.0.9!" -ForegroundColor Green
