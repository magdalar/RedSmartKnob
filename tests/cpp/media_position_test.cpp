// Unit tests for RedSmartKnob/include/media_position.h. scripts/test.sh builds
// and runs every tests/cpp/*_test.cpp; each exits non-zero on a failure.

#include "media_position.h"

#include <cmath>
#include <cstdio>
#include <string_view>

namespace {

int failures = 0;

void expect(bool ok, const char* what, int line) {
  if (!ok) {
    std::fprintf(stderr, "line %d: failed: %s\n", line, what);
    failures++;
  }
}

#define EXPECT(cond) expect((cond), #cond, __LINE__)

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

void test_days_from_civil() {
  EXPECT(redsmartknob::days_from_civil(1970, 1, 1) == 0);
  EXPECT(redsmartknob::days_from_civil(2000, 3, 1) == 11017);
  EXPECT(redsmartknob::days_from_civil(2024, 2, 29) == 19782);
  EXPECT(redsmartknob::days_from_civil(1969, 12, 31) == -1);
}

void test_parses_ha_and_iso_forms() {
  EXPECT(parses_to("2026-12-09 17:05:49.123456+00:00", BASE + 0.123456));
  EXPECT(parses_to("2026-12-09 17:05:49+00:00", BASE));  // no microseconds
  EXPECT(parses_to("2026-12-09T17:05:49Z", BASE));
  EXPECT(parses_to("2026-12-09T17:05:49", BASE));  // no offset: UTC
  EXPECT(parses_to("2026-12-09 10:05:49-07:00", BASE));
  EXPECT(parses_to("2026-12-10 02:35:49.5+09:30", BASE + 0.5));
}

void test_rejects_malformed() {
  EXPECT(rejects(""));
  EXPECT(rejects("garbage"));
  EXPECT(rejects("2026-12-09"));
  EXPECT(rejects("2026-13-09 17:05:49"));         // month
  EXPECT(rejects("2026-12-32 17:05:49"));         // day
  EXPECT(rejects("2026-12-09 24:05:49"));         // hour
  EXPECT(rejects("2026-12-09 17:60:49"));         // minute
  EXPECT(rejects("2026-12-09 17:05:61"));         // second
  EXPECT(rejects("2026-12-09 17:05:-1"));         // sign in a field
  EXPECT(rejects("2026-12-09 17:05:4x"));         // not a digit
  EXPECT(rejects("2026-12-09_17:05:49"));         // separator
  EXPECT(rejects("2026-12-09 17:05:49."));        // empty fraction
  EXPECT(rejects("2026-12-09 17:05:49+24:00"));   // offset hour
  EXPECT(rejects("2026-12-09 17:05:49+00:60"));   // offset minute
  EXPECT(rejects("2026-12-09 17:05:49+00:00x"));  // trailing text
  EXPECT(rejects("2026-12-09 17:05:49+0000"));    // offset without colon
  EXPECT(rejects("2026-12-09 17:05:49Zx"));
  EXPECT(rejects("2026-12-09 17:05:49 junk"));
}

void test_position_now() {
  const std::string_view at = "2026-12-09 17:05:49+00:00";
  const time_t now = static_cast<time_t>(BASE) + 30;
  using redsmartknob::media_position_now;
  EXPECT(media_position_now(10, at, true, now) == 40);
  EXPECT(media_position_now(10, at, false, now) == 10);  // paused
  EXPECT(media_position_now(10, at, true, 0) == 10);     // no clock yet
  EXPECT(media_position_now(10, "", true, now) == 10);   // no timestamp
  EXPECT(media_position_now(10, "3000-01-01 00:00:00", true, now) == 10);
  EXPECT(media_position_now(10, "2026-12-07 17:05:49", true, now) == 10);
  EXPECT(std::isnan(media_position_now(NAN, at, true, now)));
}

}  // namespace

int main() {
  test_days_from_civil();
  test_parses_ha_and_iso_forms();
  test_rejects_malformed();
  test_position_now();
  if (failures > 0) {
    std::fprintf(stderr, "%d failed\n", failures);
    return 1;
  }
  return 0;
}
