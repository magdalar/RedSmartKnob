// Unit tests for RedSmartKnob/include/now_playing_text.h.

#include "now_playing_text.h"

#include "gtest/gtest.h"

namespace {

using redsmartknob::now_playing_text;
using redsmartknob::NowPlayingText;

void expect_lines(const NowPlayingText& got, const char* artist,
                  const char* track, const char* album) {
  EXPECT_EQ(got.artist, artist);
  EXPECT_EQ(got.track, track);
  EXPECT_EQ(got.album, album);
}

TEST(NowPlayingText, ShowsAKnownTrack) {
  expect_lines(now_playing_text("Miles Davis", "So What", "Kind of Blue", true,
                                true),
               "Miles Davis", "So What", "Kind of Blue");
}

TEST(NowPlayingText, ShowsAKnownTrackWhileDisconnected) {
  // Sendspin names the track before Home Assistant connects.
  expect_lines(now_playing_text("Miles Davis", "So What", "", true, false),
               "Miles Davis", "So What", "");
  expect_lines(now_playing_text("", "So What", "", false, false), "",
               "So What", "");
}

TEST(NowPlayingText, WaitsForWifi) {
  expect_lines(now_playing_text("", "", "", false, false), "", "Not connected",
               "Waiting for Wi-Fi");
}

TEST(NowPlayingText, WaitsForHomeAssistant) {
  // A stray artist or album without a track doesn't hide the status.
  expect_lines(now_playing_text("Miles Davis", " ", "Kind of Blue", true, false),
               "", "Not connected", "Waiting for Home Assistant");
}

TEST(NowPlayingText, NothingPlayingOnceConnected) {
  expect_lines(now_playing_text("", "", "", true, true), "", "Nothing playing",
               "");
  expect_lines(now_playing_text("Radio 1", "", "", true, true), "Radio 1",
               "Nothing playing", "");
}

TEST(NowPlayingText, CleansTheLines) {
  expect_lines(now_playing_text(" a\nb ", "c  d", "e", true, true), "a b",
               "c d", "e");
}

}  // namespace
