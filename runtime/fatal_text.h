#pragma once

#define FATAL_KEPT_CHARS 300

#define MEM_COMMIT_FATAL                                                                                               \
    "memory: commit %s %#llx+%#llx failed (%llu bytes, commit %.0f of %.0f MB in use, this process %.0f MB%s, %s)"
#define VK_OOM_NOTE "; fullest heap %d (%s, %.0f MiB): use %.0f of budget %.0f MiB, VMA %.0f MiB"
#define VK_OOM_VRAM "; VRAM heap %d (%.0f MiB): use %.0f of %.0f MiB, VMA %.0f MiB"
#define VK_OOM_MIRRORS "; VRAM mirrors %.0f MiB"
#define VK_UPLOAD_FATAL "vk: upload submit failed (%d)%s"
#define VK_HELD_FATAL "vk: vkQueueSubmit2 of %d held submissions up to value %llu failed (%d)%s"
#define VK_TRANSIENT_FATAL "vk: transient buffer of %llu bytes failed (%d)%s"
#define VK_LOST_FATAL                                                                                                  \
    "vk: the GPU device was lost (seen at: %.100s) in %.40s, %s%s. The run ends here; the lines above name what the "   \
    "GPU was doing"
#define VK_LOST_GTT_NOTE "; ENOMEM: GTT %.0f/%.0f MiB, %d spans %.0f MiB"
