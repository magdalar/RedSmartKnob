#pragma once

#include <string>

namespace redsmartknob {

// Track, artist or album as the labels show it: one line, at most 80 bytes,
// not cut inside a UTF-8 character. Music Assistant sends an audiobook's
// description as its album: whole paragraphs, with line breaks that would
// otherwise stack lines over the rest of the page.
inline std::string media_label_text(const std::string& in) {
  constexpr size_t MAX_BYTES = 80;
  std::string out;
  bool pending_space = false;
  for (char c : in) {
    if (c == ' ' || c == '\n' || c == '\r' || c == '\t') {
      pending_space = !out.empty();
      continue;
    }
    if (pending_space) {
      out += ' ';
      pending_space = false;
    }
    out += c;
    // enough to find a character boundary
    if (out.size() > MAX_BYTES + 3) break;
  }
  if (out.size() > MAX_BYTES) {
    size_t n = MAX_BYTES;
    while (n > 0 && (static_cast<unsigned char>(out[n]) & 0xC0) == 0x80) n--;
    out.resize(n);
  }
  return out;
}

}  // namespace redsmartknob
