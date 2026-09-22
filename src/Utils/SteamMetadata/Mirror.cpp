#include "Mirror.h"

#include "OSTPlatform/include/Http.h"
#include "Utils/Logging/Log.h"

#include <iterator>
#include <string>

namespace Mirror {

namespace {
    // Delivery mirror chain for the `updates` branch of madoiscool/BetterSteamTools.
    // Independent hosts (not just CDN copies of one repo), tried in order until one
    // returns HTTP 200. github-raw first for pointer freshness; jsDelivr and lua.tools
    // cover regions where raw.githubusercontent is throttled/blocked.
    constexpr const char* kBaseTemplates[] = {
        "https://raw.githubusercontent.com/madoiscool/BetterSteamTools/updates/{path}",
        "https://cdn.jsdelivr.net/gh/madoiscool/BetterSteamTools@updates/{path}",
        "https://git.lua.tools/luatools/BetterSteamTools/raw/branch/updates/{path}",
    };

    std::string Expand(std::string tmpl, std::string_view relPath)
    {
        const std::string_view token = "{path}";
        if (const size_t pos = tmpl.find(token); pos != std::string::npos)
            tmpl.replace(pos, token.size(), relPath);
        return tmpl;
    }
} // namespace

std::optional<std::string> Fetch(std::string_view relPath)
{
    // Disabled for DigiByte to eliminate 3rd party phone home
    return std::nullopt;
}

} // namespace Mirror
