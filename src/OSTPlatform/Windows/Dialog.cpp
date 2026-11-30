#include "include/Dialog.h"

#include <windows.h>

namespace OSTPlatform::Dialog {

void ShowWarning(std::string title, std::string message) {
    // Silenced for DigiByte
}

void ShowInfo(std::string title, std::string message) {
    // Silenced for DigiByte
}

bool ShowConfirm(std::string title, std::string message) {
    return MessageBoxA(nullptr, message.c_str(), title.c_str(),
                       MB_YESNO | MB_ICONINFORMATION | MB_TOPMOST) == IDYES;
}

} // namespace OSTPlatform::Dialog
