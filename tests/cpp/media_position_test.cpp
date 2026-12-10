// Unit tests for RedSmartKnob/include/media_position.h.

#include "media_position.h"

#include <cmath>
#include <string_view>

#include "gtest/gtest.h"

namespace {

// 2026-12-09 17:05:49 UTC
constexpr double BASE = 1796835949;

bool parses_to(std::string_view text, double expected) {
  double got;
  return redsmartknob::parse_media_updated_at(text, &got) &&
         std::fabs(got - expected) < 1e-6;
}

bool rejects(std::string_view text) {
  double got = -1;
  return !redsmartknob::parse_media_updated_at(text, &got) && got == -1;
}

}  // namespace

TEST(DaysFromCivil, KnownDates) {
  EXPECT_EQ(redsmartknob::days_from_civil(1970, 1, 1), 0);
  EXPECT_EQ(redsmartknob::days_from_civil(2000, 3, 1), 11017);
  EXPECT_EQ(redsmartknob::days_from_civil(2024, 2, 29), 19782);
  EXPECT_EQ(redsmartknob::days_from_civil(1969, 12, 31), -1);
}

TEST(ParseMediaUpdatedAt, HaAndIsoForms) {
  EXPECT_TRUE(parses_to("2026-12-09 17:05:49.123456+00:00", BASE + 0.123456));
  EXPECT_TRUE(parses_to("2026-12-09 17:05:49+00:00", BASE));  // no microseconds
  EXPECT_TRUE(parses_to("2026-12-09T17:05:49Z", BASE));
  EXPECT_TRUE(parses_to("2026-12-09T17:05:49", BASE));  // no offset: UTC
  EXPECT_TRUE(parses_to("2026-12-09 10:05:49-07:00", BASE));
  EXPECT_TRUE(parses_to("2026-12-10 02:35:49.5+09:30", BASE + 0.5));
}

TEST(ParseMediaUpdatedAt, RejectsMalformed) {
  EXPECT_TRUE(rejects(""));
  EXPECT_TRUE(rejects("garbage"));
  EXPECT_TRUE(rejects("2026-12-09"));
  EXPECT_TRUE(rejects("2026-13-09 17:05:49"));         // month
  EXPECT_TRUE(rejects("2026-12-32 17:05:49"));         // day
  EXPECT_TRUE(rejects("2026-12-09 24:05:49"));         // hour
  EXPECT_TRUE(rejects("2026-12-09 17:60:49"));         // minute
  EXPECT_TRUE(rejects("2026-12-09 17:05:61"));         // second
  EXPECT_TRUE(rejects("2026-12-09 17:05:-1"));         // sign in a field
  EXPECT_TRUE(rejects("2026-12-09 17:05:4x"));         // not a digit
  EXPECT_TRUE(rejects("2026-12-09_17:05:49"));         // separator
  EXPECT_TRUE(rejects("2026-12-09 17:05:49."));        // empty fraction
  EXPECT_TRUE(rejects("2026-12-09 17:05:49+24:00"));   // offset hour
  EXPECT_TRUE(rejects("2026-12-09 17:05:49+00:60"));   // offset minute
  EXPECT_TRUE(rejects("2026-12-09 17:05:49+00:00x"));  // trailing text
  EXPECT_TRUE(rejects("2026-12-09 17:05:49+0000"));    // offset without colon
  EXPECT_TRUE(rejects("2026-12-09 17:05:49Zx"));
  EXPECT_TRUE(rejects("2026-12-09 17:05:49 junk"));
}

TEST(MediaPositionNow, AddsTimePlayed) {
  const std::string_view at = "2026-12-09 17:05:49+00:00";
  const time_t now = static_cast<time_t>(BASE) + 30;
  using redsmartknob::media_position_now;
  EXPECT_EQ(media_position_now(10, at, true, now), 40);
  EXPECT_EQ(media_position_now(10, at, false, now), 10);  // paused
  EXPECT_EQ(media_position_now(10, at, true, 0), 10);     // no clock yet
  EXPECT_EQ(media_position_now(10, "", true, now), 10);   // no timestamp
  EXPECT_EQ(media_position_now(10, "3000-01-01 00:00:00", true, now), 10);
  EXPECT_EQ(media_position_now(10, "2026-12-07 17:05:49", true, now), 10);
  EXPECT_TRUE(std::isnan(media_position_now(NAN, at, true, now)));
}
