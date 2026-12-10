#pragma once

// Stepping through the pages (ui_loop.yaml: page_step, menu_move).

#include <string>
#include <vector>

namespace page_order {

// The page the knob passes over: on it, the knob moves through the list
// instead (lvgl_page_media_browser.yaml). Swipes and the menu still reach it.
static const char* const KNOB_SKIPS = "browse";

// The index `delta` steps from `from` among the first `n` of `pages`, wrapping
// around. A knob step passes over KNOB_SKIPS.
inline int step(const std::vector<std::string>& pages, int n, int from,
                int delta, bool by_knob) {
  if (n <= 0) return 0;
  int index = from;
  for (int tries = 0; tries < n; tries++) {
    index = ((index + delta) % n + n) % n;
    if (!by_knob || pages[index] != KNOB_SKIPS) return index;
  }
  return from;
}

}  // namespace page_order
