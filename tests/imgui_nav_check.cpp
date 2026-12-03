#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define IM_ASSERT(_EXPR)                                                                                               \
    do {                                                                                                               \
        if (!(_EXPR)) {                                                                                                \
            printf("IM_ASSERT failed: %s (%s:%d)\n", #_EXPR, __FILE__, __LINE__);                                      \
            fflush(stdout);                                                                                            \
            exit(70);                                                                                                  \
        }                                                                                                              \
    } while (0)

#include "imgui.cpp"
#include "imgui_draw.cpp"
#include "imgui_tables.cpp"
#include "imgui_widgets.cpp"
#include "ui/imgui_nav.h"

struct Step {
    int frame;
    ImGuiKey key;
    bool down;
};

static const Step kSteps[] = {
    {1, ImGuiKey_GamepadFaceLeft, true}, {2, ImGuiKey_Escape, true},          {3, ImGuiKey_Escape, false},
    {4, ImGuiKey_GamepadFaceLeft, false}, {6, ImGuiKey_GamepadFaceLeft, true}, {6, ImGuiKey_LeftArrow, true},
    {7, ImGuiKey_LeftArrow, false},       {8, ImGuiKey_GamepadFaceLeft, false}, {10, ImGuiKey_LeftAlt, true},
    {11, ImGuiKey_LeftAlt, false},
};

int main(int argc, char **argv) {
    const bool old = argc > 1 && !strcmp(argv[1], "--old");
    ImGui::CreateContext();
    ImGuiIO &io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.LogFilename = nullptr;
    io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard | ImGuiConfigFlags_NavEnableGamepad;
    io.BackendFlags |= ImGuiBackendFlags_HasGamepad;
    io.DisplaySize = ImVec2(800, 600);
    io.DeltaTime = 1.0f / 60.0f;
    unsigned char *px = nullptr;
    int w = 0, h = 0;
    io.Fonts->GetTexDataAsAlpha8(&px, &w, &h);
    if (old) GImGui->ConfigNavWindowingKeyNext = GImGui->ConfigNavWindowingKeyPrev = 0;
    else imgui_nav_setup(GImGui);
    for (int f = 0; f < 14; f++) {
        for (const Step &s : kSteps)
            if (s.frame == f) io.AddKeyEvent(s.key, s.down);
        ImGui::NewFrame();
        ImGui::Begin("menu");
        ImGui::Button("first");
        ImGui::Button("second");
        ImGui::End();
        ImGui::Render();
    }
    ImGui::DestroyContext();
    printf("imgui_nav_check (%s): the pad's Menu button held while Escape, then an arrow, is pressed, and Alt alone: "
           "no assertion\n", old ? "without imgui_nav_setup" : "with imgui_nav_setup");
    return 0;
}
