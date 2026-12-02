#pragma once
#include "imgui_internal.h"

static inline void imgui_nav_setup(ImGuiContext *g) {
    g->ConfigNavWindowingKeyNext = g->ConfigNavWindowingKeyPrev = 0;
    g->NavWindowingToggleKey = ImGuiKey_LeftAlt;
}
