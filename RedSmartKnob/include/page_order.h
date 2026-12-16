#pragma once

// Stepping through the pages (ui_loop.yaml: page_step, menu_move).

#include <string>
#include <vector>

namespace redsmartknob::page_order {

// A page only the arc menu opens: page steps (knob turns, side swipes) pass
// over it, as there the knob and swipes move through the list
// (lvgl_page_media_browser.yaml).
static const char* const MENU_ONLY = "browse";

// The index `delta` steps from `from` among the first `n` of `pages`, wrapping
// around. A page step passes over MENU_ONLY; moving the selection in a menu
// opened with a swipe down doesn't.
inline int step(const std::vector<std::string>& pages, int n, int from,
                int delta, bool page_step) {
  if (n <= 0) return 0;
  int index = from;
  for (int tries = 0; tries < n; tries++) {
    index = ((index + delta) % n + n) % n;
    if (!page_step || pages[index] != MENU_ONLY) return index;
  }
  return from;
}

}  // namespace redsmartknob::page_order
