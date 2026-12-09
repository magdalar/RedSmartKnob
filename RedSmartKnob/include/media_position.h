#pragma once

#include <charconv>
#include <ctime>
#include <string>
#include <string_view>

namespace redsmartknob {

// Days from 1970-01-01 to a date in the proleptic Gregorian calendar
// (Howard Hinnant's days_from_civil).
inline long days_from_civil(int y, int m, int d) {
  y -= m <= 2;
  const long era = (y >= 0 ? y : y - 399) / 400;
  const long yoe = y - era * 400;
  const long doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const long doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + doe - 719468;
}

// The `len` digits of `text` at `pos` as a number in [min, max]: false if
// they're missing, aren't all digits or are out of range.
inline bool parse_fixed_digits(std::string_view text, size_t pos, size_t len,
                               int min, int max, int* out) {
  if (pos + len > text.size()) return false;
  const char* first = text.data() + pos;
  const char* last = first + len;
  int value;
  const auto [end, ec] = std::from_chars(first, last, value);
  if (ec != std::errc() || end != last || *first == '-' || *first == '+') {
    return false;
  }
  if (value < min || value > max) return false;
  *out = value;
  return true;
}

// Parses HA's `media_position_updated_at` into Unix seconds, or returns false.
// HA's ESPHome integration sends the datetime as Python's str() does
// ("2026-12-09 17:05:49.123456+00:00"); ISO 8601 with a "T" or a "Z" parses
// too. Without an offset the time is taken as UTC. Numbers are read with
// std::from_chars, so the C locale doesn't matter.
inline bool parse_media_updated_at(std::string_view text, double* out) {
  // YYYY-MM-DD?HH:MM:SS
  int y, mo, d, h, mi, s;
  if (text.size() < 19 || text[4] != '-' || text[7] != '-' ||
      (text[10] != ' ' && text[10] != 'T') || text[13] != ':' ||
      text[16] != ':' || !parse_fixed_digits(text, 0, 4, 0, 9999, &y) ||
      !parse_fixed_digits(text, 5, 2, 1, 12, &mo) ||
      !parse_fixed_digits(text, 8, 2, 1, 31, &d) ||
      !parse_fixed_digits(text, 11, 2, 0, 23, &h) ||
      !parse_fixed_digits(text, 14, 2, 0, 59, &mi) ||
      !parse_fixed_digits(text, 17, 2, 0, 60, &s)) {
    return false;
  }
  size_t pos = 19;
  // .ffffff: any number of digits, at least one.
  double fraction = 0;
  if (pos < text.size() && text[pos] == '.') {
    double scale = 0.1;
    const size_t start = ++pos;
    while (pos < text.size() && text[pos] >= '0' && text[pos] <= '9') {
      fraction += (text[pos++] - '0') * scale;
      scale /= 10;
    }
    if (pos == start) return false;
  }
  // Nothing, Z, or +HH:MM / -HH:MM, and then the end.
  long offset = 0;
  const std::string_view rest = text.substr(pos);
  if (rest == "Z") {
    // UTC
  } else if (!rest.empty()) {
    int oh, om;
    if (rest.size() != 6 || (rest[0] != '+' && rest[0] != '-') ||
        rest[3] != ':' || !parse_fixed_digits(rest, 1, 2, 0, 23, &oh) ||
        !parse_fixed_digits(rest, 4, 2, 0, 59, &om)) {
      return false;
    }
    offset = (oh * 60L + om) * 60 * (rest[0] == '-' ? -1 : 1);
  }
  *out = days_from_civil(y, mo, d) * 86400.0 + h * 3600.0 + mi * 60.0 + s +
         fraction - offset;
  return true;
}

// Where playback is now: HA's `media_position`, plus the time played since
// `media_position_updated_at` while playing. `now` is Unix seconds, or 0 if
// the clock isn't set yet; then (or if the timestamp doesn't parse, or the
// clocks disagree) it's HA's position as is.
inline float media_position_now(float position, std::string_view updated_at,
                                bool playing, time_t now) {
  double updated;
  if (!playing || now <= 0 || !parse_media_updated_at(updated_at, &updated)) {
    return position;
  }
  const double elapsed = static_cast<double>(now) - updated;
  // A little behind is clock skew; more than a day means the clocks disagree.
  if (!(elapsed >= 0 && elapsed <= 86400)) return position;
  return position + static_cast<float>(elapsed);
}

}  // namespace redsmartknob
