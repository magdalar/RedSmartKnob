#pragma once

#include <string>

#include "media_label_text.h"

namespace redsmartknob {

// The three Now Playing lines (artist, track, album) as the labels show them.
struct NowPlayingText {
  std::string artist;
  std::string track;
  std::string album;
};

// What the Now Playing labels show: the track, or while there's no track, why
// not. Until the knob is on the network and Home Assistant has connected, the
// track line says "Not connected" and the album line what it waits for; once
// connected, a missing track is "Nothing playing". Sendspin can name a track
// before Home Assistant connects: a known track always shows.
inline NowPlayingText now_playing_text(const std::string& artist,
                                       const std::string& track,
                                       const std::string& album, bool network,
                                       bool home_assistant) {
  NowPlayingText out{media_label_text(artist), media_label_text(track),
                     media_label_text(album)};
  if (!out.track.empty()) return out;
  if (!network || !home_assistant) {
    return {"", "Not connected",
            network ? "Waiting for Home Assistant" : "Waiting for Wi-Fi"};
  }
  out.track = "Nothing playing";
  return out;
}

}  // namespace redsmartknob
