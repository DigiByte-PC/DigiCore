#!/usr/bin/env python3
"""
DigiByte Auto-Rebrander

Automates rebranding from BetterSteamTools / OpenSteamTool to DigiByte.

Written to be resilient across upstream versions: every rename is anchored on a
syntax that has been stable since v1.0.x, so a tree where a rename does not apply
simply reports "No changes needed" instead of breaking the build.

Usage:
    python tools/rebrand.py [base_dir]

Notes:
  * Upstream >= v1.1.1 adds new CMake wiring (target_sources, an embedded dwmapi
    proxy). Those are covered below. The dwmapi proxy keeps Upstream's export
    scheme (dwmapi.cpp carries the /EXPORT pragmas), so no extra .def is needed.
  * The upstream target names must all be renamed: a single missed one makes
    CMake fail with "Cannot specify sources for target ... which is not built
    by this project".
"""

import os
import re
import sys


def replace_in_file(filepath, patterns):
    if not os.path.exists(filepath):
        print(f"[-] File not found: {filepath}")
        return False

    with open(filepath, 'r', encoding='utf-8', errors='ignore', newline='') as f:
        content = f.read()

    original = content
    for pattern, repl in patterns:
        if callable(repl):
            content = re.sub(pattern, repl, content)
        else:
            content = re.sub(pattern, repl, content, flags=re.MULTILINE)

    if content != original:
        with open(filepath, 'w', encoding='utf-8', newline='') as f:
            f.write(content)
        print(f"[+] Successfully patched: {filepath}")
        return True

    print(f"[~] No changes needed: {filepath}")
    return False


def rebrand_all(base_dir="."):
    print(f"[*] Rebranding codebase in {os.path.abspath(base_dir)}...")

    # 1. CMakeLists.txt - rename the main target and pin the build options.
    cmake_path = os.path.join(base_dir, "src", "CMakeLists.txt")
    replace_in_file(cmake_path, [
        (r'project\(OpenSteamTool.*?\)', 'project(DigiByte VERSION 1.0.9 LANGUAGES C CXX)'),
        (r'add_library\(OpenSteamTool SHARED', 'add_library(DigiByte SHARED'),
        (r'target_include_directories\(OpenSteamTool PRIVATE', 'target_include_directories(DigiByte PRIVATE'),
        (r'target_link_libraries\(OpenSteamTool PRIVATE', 'target_link_libraries(DigiByte PRIVATE'),
        (r'target_compile_definitions\(OpenSteamTool PRIVATE', 'target_compile_definitions(DigiByte PRIVATE'),
        # Upstream >= v1.1.1: embedded dwmapi proxy blob is attached to the main target.
        (r'target_sources\(OpenSteamTool PRIVATE', 'target_sources(DigiByte PRIVATE'),
        (r'option\(OST_ENABLE_UPDATER "Compile in the self-updater" ON\)',
         'option(OST_ENABLE_UPDATER "Compile in the self-updater" OFF)'),
        (r'target_compile_definitions\(DigiByte PRIVATE\s*\$<\$<CONFIG:Debug>:OPENSTEAMTOOL_LOGGING_ENABLED>\s*\)',
         'target_compile_definitions(DigiByte PRIVATE\n    $<$<CONFIG:Debug>:OPENSTEAMTOOL_LOGGING_ENABLED>\n)\n'
         'set_target_properties(DigiByte PROPERTIES OUTPUT_NAME "DigiByte")'),
    ])

    # 2. Proxy DLLs: dwmapi.cpp & xinput1_4.cpp
    dwmapi_path = os.path.join(base_dir, "src", "dwmapi", "dwmapi.cpp")
    replace_in_file(dwmapi_path, [
        (r'OpenSteamTool\.dll', 'DigiByte.dll'),
        (r'OpenSteamToolLoad', 'DigiByteLoad'),
    ])

    xinput_path = os.path.join(base_dir, "src", "xinput1_4", "xinput1_4.cpp")
    replace_in_file(xinput_path, [
        (r'OpenSteamTool\.dll', 'DigiByte.dll'),
        (r'OpenSteamToolLoad', 'DigiByteLoad'),
    ])

    # 3. dllmain.cpp - Primary LuaDir (%APPDATA%/diby), ConfigPath (digibyte.toml),
    #    remove updater, donor and URI registration.
    dllmain_path = os.path.join(base_dir, "src", "dllmain.cpp")
    if os.path.exists(dllmain_path):
        with open(dllmain_path, 'r', encoding='utf-8', errors='ignore', newline='') as f:
            code = f.read()

        # Patch runtime paths (idempotent; use lambda so re.sub does not unescape \\)
        if 'std::getenv("APPDATA")' not in code:
            code = re.sub(
                r'sprintf_s\(LuaDir,.*?\);',
                lambda _: (
                    'const char* appDataEnv = std::getenv("APPDATA");\n'
                    '    if (appDataEnv && *appDataEnv) {\n'
                    '        sprintf_s(LuaDir, kRuntimePathCapacity, "%s\\\\diby", appDataEnv);\n'
                    '    } else {\n'
                    '        sprintf_s(LuaDir, kRuntimePathCapacity, "%s\\\\config\\\\diby", SteamInstallPath);\n'
                    '    }\n'
                    '    std::error_code ec;\n'
                    '    std::filesystem::create_directories(LuaDir, ec);'
                ),
                code,
            )
        if 'digibyte.toml' not in code:
            code = re.sub(
                r'sprintf_s\(ConfigPath,.*?opensteamtool\.toml.*?\);',
                lambda _: (
                    'sprintf_s(ConfigPath, kRuntimePathCapacity, "%s\\\\digibyte.toml", SteamInstallPath);\n'
                    '    if (!std::filesystem::exists(ConfigPath)) {\n'
                    '        char oldConfig[kRuntimePathCapacity];\n'
                    '        sprintf_s(oldConfig, kRuntimePathCapacity, "%s\\\\opensteamtool.toml", SteamInstallPath);\n'
                    '        if (std::filesystem::exists(oldConfig)) {\n'
                    '            sprintf_s(ConfigPath, kRuntimePathCapacity, "%s", oldConfig);\n'
                    '        }\n'
                    '    }'
                ),
                code,
            )

        # Remove Donor and URI registration (idempotent)
        code = re.sub(r'(?<!// )ManifestDonor::Start\(\);', '// ManifestDonor::Start();', code)
        code = re.sub(r'(?<!// )TokeerBridge::RegisterUriScheme\(.*?\);',
                      '// TokeerBridge::RegisterUriScheme(...);', code)

        # Remove Updater call
        code = re.sub(r'#ifdef OST_ENABLE_UPDATER.*?#endif', '', code, flags=re.DOTALL)

        # Add fallback watch dirs (idempotent)
        if 'steamDiby' not in code:
            code = re.sub(
                r'LuaConfig::MergeWatchDirs\(Config::GetLuaPaths\(\), std::string\(LuaDir\)\);',
                lambda _: (
                    'LuaConfig::MergeWatchDirs(Config::GetLuaPaths(), std::string(LuaDir));\n'
                    '    std::string steamDiby = std::string(SteamInstallPath) + "\\\\config\\\\diby";\n'
                    '    std::string steamStPlug = std::string(SteamInstallPath) + "\\\\config\\\\stplug-in";\n'
                    '    std::string steamLua = std::string(SteamInstallPath) + "\\\\config\\\\lua";\n'
                    '    if (std::filesystem::exists(steamDiby) && steamDiby != std::string(LuaDir)) watchDirs.push_back(steamDiby);\n'
                    '    if (std::filesystem::exists(steamStPlug)) watchDirs.push_back(steamStPlug);\n'
                    '    if (std::filesystem::exists(steamLua)) watchDirs.push_back(steamLua);'
                ),
                code,
            )
        code = code.replace("OpenSteamTool init", "DigiByte init")

        with open(dllmain_path, 'w', encoding='utf-8', newline='') as f:
            f.write(code)
        print(f"[+] Successfully patched: {dllmain_path}")

    # 4. Config.cpp & Config.h
    #    manifest.url default moves from "opensteamtool" to "wudrm": the
    #    opensteamtool.com manifest service answers HTTP 403 (Cloudflare block) to
    #    a growing share of users, which shows up as Steam's "Invalid content
    #    configuration" / "Failed to get manifest request code, Access Denied".
    #    wudrm answers normally. The fallback string must stay a REAL provider name
    #    (see kProviders in ManifestClient.cpp); renaming it to "digibyte" silently
    #    failed SetProvider and left the previous provider active.
    config_cpp = os.path.join(base_dir, "src", "Utils", "Config", "Config.cpp")
    replace_in_file(config_cpp, [
        (r'bool updateEnabled = true;', 'bool updateEnabled = false;'),
        (r'std::string manifestProvider = "opensteamtool";',
         'std::string manifestProvider = "wudrm";'),
        (r'ManifestClient::SetProvider\("opensteamtool"\)',
         'ManifestClient::SetProvider("wudrm")'),
    ])

    # Example config ships to users: its default must match, or copying it
    # verbatim puts the blocked provider back. Byte-level edit: the file is
    # cp1252 (one 0x97 dash), so it must not be rewritten as UTF-8.
    example_toml = os.path.join(base_dir, "digibyte.example.toml")
    if os.path.exists(example_toml):
        with open(example_toml, 'rb') as f:
            raw = f.read()
        patched = raw.replace(b'url = "opensteamtool"', b'url = "wudrm"')
        if patched != raw:
            with open(example_toml, 'wb') as f:
                f.write(patched)
            print(f"[+] Successfully patched: {example_toml}")

    config_h = os.path.join(base_dir, "src", "Utils", "Config", "Config.h")
    replace_in_file(config_h, [
        (r'bool\s+enabled\s+=\s+true;\s*// donate', 'bool enabled = false;'),
        (r'bool\s+updateEnabled\s+=\s+true;', 'bool updateEnabled = false;'),
        (r'<steam>/opensteamtool/', '<steam>/digibyte/'),
    ])

    # 5. Logging, RemoteToml, SteamDiagnostics, Dialogs, Http
    log_cpp = os.path.join(base_dir, "src", "Utils", "Logging", "Log.cpp")
    replace_in_file(log_cpp, [(r'"opensteamtool"\)', '"digibyte")')])

    # RemoteToml.cpp is deliberately NOT renamed: it holds the on-disk cache
    # folder name. Keeping it as "opensteamtool" makes DigiByte read/write the
    # same cache path as BetterSteamTools, so the usual "delete the
    # opensteamtool folder" fix from upstream docs also clears DigiByte's cache.

    diag_cpp = os.path.join(base_dir, "src", "Utils", "SteamMetadata", "SteamDiagnostics.cpp")
    replace_in_file(diag_cpp, [
        (r'OpenSteamTool version:', 'DigiByte version:     '),
        (r'ost\.version=', 'digibyte.version='),
        (r'OSTPlatform::Dialog::ShowWarning\(.*?\);',
         '// Silenced for DigiByte\n        LOG_WARN("DigiByte Diagnostic Warning [{}]: {}", title, message);'),
    ])

    # 5b. Resilient manifest lookup: when the configured provider fails (HTTP 403
    #     from opensteamtool.com's Cloudflare, a dead mirror, ...), fall back to the
    #     remaining providers instead of failing the download outright.
    manifest_cpp = os.path.join(base_dir, "src", "Utils", "SteamMetadata", "ManifestClient.cpp")
    if os.path.exists(manifest_cpp):
        with open(manifest_cpp, 'r', encoding='utf-8', errors='ignore', newline='') as f:
            code = f.read()
        if 'DigiByte manifest provider fallback' not in code:
            code = code.replace(
                '        if (!r.ok || r.status != 200) return false;\n'
                '        return p.parse(r.body, outCode);\n'
                '    }\n',
                '        if (r.ok && r.status == 200 && p.parse(r.body, outCode))\n'
                '            return true;\n'
                '\n'
                '        // DigiByte manifest provider fallback: a 403 from one provider\n'
                '        // (opensteamtool.com sits behind Cloudflare, which blocks whole\n'
                '        // networks) used to fail the download outright. Try the rest of\n'
                '        // the table before giving up.\n'
                '        for (const Provider& alt : kProviders) {\n'
                '            if (&alt == &p) continue;\n'
                '            char urlAlt[256];\n'
                '            const bool altDepotAware = alt.urlTemplateEx && depotId;\n'
                '            if (altDepotAware)\n'
                '                std::snprintf(urlAlt, sizeof(urlAlt), alt.urlTemplateEx, appId, depotId, gid);\n'
                '            else\n'
                '                std::snprintf(urlAlt, sizeof(urlAlt), alt.urlTemplate, gid);\n'
                '\n'
                '            auto rAlt = OSTPlatform::Http::Execute(\n'
                '                L"GET", urlAlt, nullptr, 0, nullptr,\n'
                '                timeouts.resolve, timeouts.connect, timeouts.send, timeouts.recv);\n'
                '\n'
                '            LOG_MANIFEST_INFO("Manifest fallback {} status={} gid={} depot={} shape={}",\n'
                '                              alt.name, rAlt.status, gid, depotId,\n'
                '                              altDepotAware ? "app/depot/gid" : "gid-only");\n'
                '\n'
                '            if (rAlt.ok && rAlt.status == 200 && alt.parse(rAlt.body, outCode))\n'
                '                return true;\n'
                '        }\n'
                '\n'
                '        return false;\n'
                '    }\n',
                1,
            )
        with open(manifest_cpp, 'w', encoding='utf-8', newline='') as f:
            f.write(code)
        print(f"[+] Manifest provider fallback patched: {manifest_cpp}")

    dialog_cpp = os.path.join(base_dir, "src", "OSTPlatform", "Windows", "Dialog.cpp")
    replace_in_file(dialog_cpp, [
        (r'MessageBoxA\(.*?\);', '// Silenced for DigiByte'),
        (r'return MessageBoxA\(.*?\)\s*==\s*IDYES;', 'return false;'),
    ])

    http_cpp = os.path.join(base_dir, "src", "OSTPlatform", "Windows", "Http.cpp")
    replace_in_file(http_cpp, [(r'L"OpenSteamTool/1\.0"', 'L"DigiByte/1.0"')])

    updater_cpp = os.path.join(base_dir, "src", "Utils", "Update", "AppUpdater.cpp")
    if os.path.exists(updater_cpp):
        replace_in_file(updater_cpp, [
            (r'CheckResult Check\(\)\s*\{[\s\S]*?r\.updateAvailable = true;\s*return r;\s*\}',
             'CheckResult Check()\n{\n    CheckResult r;\n    r.oldVersion = OPENSTEAMTOOL_VERSION;\n'
             '    r.updateAvailable = false;\n    return r;\n}'),
        ])

    mirror_cpp = os.path.join(base_dir, "src", "Utils", "SteamMetadata", "Mirror.cpp")
    if os.path.exists(mirror_cpp):
        replace_in_file(mirror_cpp, [
            (r'(?s)std::optional<std::string> Fetch\(std::string_view relPath\)\s*\{.*?return std::nullopt;\s*\}',
             'std::optional<std::string> Fetch(std::string_view relPath)\n{\n    return std::nullopt;\n}'),
        ])

    print("[*] Rebranding complete!")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "."
    rebrand_all(target)
