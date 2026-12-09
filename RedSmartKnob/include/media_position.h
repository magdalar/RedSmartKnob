#pragma once

#include <cstdio>
#include <ctime>
#include <string>

// Days from 1970-01-01 to a date in the proleptic Gregorian calendar
// (Howard Hinnant's days_from_civil).
inline long media_days_from_civil(int y, int m, int d) {
  y -= m <= 2;
  const long era = (y >= 0 ? y : y - 399) / 400;
  const long yoe = y - era * 400;
  const long doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const long doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + doe - 719468;
}

// Parses HA's `media_position_updated_at` into Unix seconds, or returns false.
// HA's ESPHome integration sends the datetime as Python's str() does
// ("2026-12-09 17:05:49.123456+00:00"); ISO 8601 with a "T" or a "Z" parses
// too. Without an offset the time is taken as UTC.
inline bool parse_media_updated_at(const std::string& text, double* out) {
  int y, mo, d, h, mi, n = 0;
  double s;
  char sep;
  if (std::sscanf(text.c_str(), "%4d-%2d-%2d%c%2d:%2d:%lf%n", &y, &mo, &d, &sep,
                  &h, &mi, &s, &n) != 7 ||
      (sep != ' ' && sep != 'T') || mo < 1 || mo > 12 || d < 1 || d > 31 ||
      h > 23 || mi > 59 || s < 0 || s >= 61) {
    return false;
  }
  long offset = 0;
  const char* rest = text.c_str() + n;
  if (*rest == '+' || *rest == '-') {
    int oh, om;
    if (std::sscanf(rest + 1, "%2d:%2d", &oh, &om) != 2) return false;
    offset = (oh * 60L + om) * 60 * (*rest == '-' ? -1 : 1);
  } else if (*rest != '\0' && *rest != 'Z') {
    return false;
  }
  *out = media_days_from_civil(y, mo, d) * 86400.0 + h * 3600.0 + mi * 60.0 +
         s - offset;
  return true;
}

// Where playback is now: HA's `media_position`, plus the time played since
// `media_position_updated_at` while playing. `now` is Unix seconds, or 0 if
// the clock isn't set yet; then (or if the timestamp doesn't parse, or the
// clocks disagree) it's HA's position as is.
inline float media_position_now(float position, const std::string& updated_at,
                                bool playing, time_t now) {
  double updated;
  if (!playing || now <= 0 || !parse_media_updated_at(updated_at, &updated)) {
    return position;
  }
  const double elapsed = static_cast<double>(now) - updated;
  // A little behind is clock skew; more than a day means the clocks disagree.
  if (elapsed < 0 || elapsed > 86400) return position;
  return position + static_cast<float>(elapsed);
}
