#pragma once

// Settings import/export: every entity with entity_category "config" (the
// knob's settings, as HA shows them), as one JSON document keyed by object id:
//
//   {"format": "red-smart-knob-settings", "version": 1,
//    "device": "redknob-controls-a1b2c3", "firmware": "2026.12.1",
//    "settings": {"screen_timeout_delay": 120, "screen_rotation": "180°",
//                 "playlist_1": "library://playlist/1", "display_album_art":
//                 true, "theme_accent_color": {"on": true, "brightness": 1,
//                                        "rgb": [1, 0, 0.5]}, ...}}
//
// There is no list of settings to keep in step: export walks the entities, so
// a new config entity is exported and imported as soon as it exists.
// Importing sets each known setting through the entity's own call, as HA
// would, so its on_value actions run and it is saved; settings that already
// have the imported value are left alone. Settings the file lacks stay as they
// are ("missing"), ones this firmware lacks are skipped ("unknown"), and so
// are values that don't fit the entity as it is now ("invalid"): the wrong
// type, out of range, too long, or not one of a select's options.
//
// Renaming a setting changes its object id, and renaming a select option
// changes its value. Record each rename in renamed_settings() or
// renamed_options() below, so older files still import.
//
// Both functions must run in the main loop (they read and set entities).

#include <algorithm>
#include <cmath>
#include <cstring>
#include <set>
#include <string>
#include <vector>

#include "esphome/components/json/json_util.h"
#include "esphome/core/application.h"
#include "esphome/core/entity_base.h"

namespace settings_transfer {

static constexpr const char* FORMAT = "red-smart-knob-settings";

// The file format's version. Firmware refuses files with a higher version, so
// raising it makes every older firmware refuse files from this one. Change it
// sparingly: only when a file's meaning changes in a way older firmware would
// get wrong, such as a value whose type or units change under the same key.
// Don't change it for anything import already handles:
//   - a setting added or removed (reported as "missing" or "unknown")
//   - a setting or select option renamed (add it to the tables below)
//   - a select's options, a number's range or a text's length changed
//     (values that no longer fit are reported as "invalid")
// When you do raise it, make import convert older files rather than refuse
// them.
static constexpr int VERSION = 1;

struct SettingRename {
  const char *from, *to;  // object ids
};
struct OptionRename {
  const char* setting;  // object id, as it is now
  const char *from, *to;
};

// Settings renamed since the format began, oldest first. A rename changes the
// object id, and HA and the saved value follow the new id; this lets files
// with the old id still import.
inline std::vector<SettingRename>& renamed_settings() {
  static std::vector<SettingRename> renames{
      // {"old_object_id", "new_object_id"},
  };
  return renames;
}

// Select options renamed since the format began, oldest first.
inline std::vector<OptionRename>& renamed_options() {
  static std::vector<OptionRename> renames{
      // {"idle_page_preference", "old option", "new option"},
  };
  return renames;
}

// Follows renames (a chain of them too) to the name in use now.
inline std::string current_id(std::string id) {
  for (size_t hops = 0; hops <= renamed_settings().size(); hops++) {
    auto it =
        std::find_if(renamed_settings().begin(), renamed_settings().end(),
                     [&](const SettingRename& r) { return id == r.from; });
    if (it == renamed_settings().end()) break;
    id = it->to;
  }
  return id;
}

inline std::string current_option(const std::string& setting,
                                  std::string option) {
  for (size_t hops = 0; hops <= renamed_options().size(); hops++) {
    auto it = std::find_if(renamed_options().begin(), renamed_options().end(),
                           [&](const OptionRename& r) {
                             return setting == r.setting && option == r.from;
                           });
    if (it == renamed_options().end()) break;
    option = it->to;
  }
  return option;
}

inline bool is_setting(const esphome::EntityBase* entity) {
  return entity->get_entity_category() == esphome::ENTITY_CATEGORY_CONFIG &&
         !entity->is_internal();
}

inline std::string object_id(const esphome::EntityBase* entity) {
  char buf[esphome::OBJECT_ID_MAX_LEN];
  size_t len = entity->write_object_id_to(buf, sizeof(buf));
  return std::string(buf, len);
}

inline void export_settings(JsonObject root) {
  root["format"] = FORMAT;
  root["version"] = VERSION;
  root["device"] = esphome::App.get_name().c_str();
#ifdef ESPHOME_PROJECT_VERSION
  root["firmware"] = ESPHOME_PROJECT_VERSION;
#endif
  JsonObject settings = root["settings"].to<JsonObject>();
#ifdef USE_NUMBER
  for (auto* e : esphome::App.get_numbers())
    if (is_setting(e) && !std::isnan(e->state))
      settings[object_id(e)] = e->state;
#endif
#ifdef USE_SELECT
  for (auto* e : esphome::App.get_selects())
    if (is_setting(e) && e->has_state())
      settings[object_id(e)] = std::string(e->current_option().c_str());
#endif
#ifdef USE_TEXT
  for (auto* e : esphome::App.get_texts())
    if (is_setting(e)) settings[object_id(e)] = e->state;
#endif
#ifdef USE_SWITCH
  for (auto* e : esphome::App.get_switches())
    if (is_setting(e)) settings[object_id(e)] = e->state;
#endif
#ifdef USE_LIGHT
  for (auto* e : esphome::App.get_lights()) {
    if (!is_setting(e)) continue;
    const auto& v = e->remote_values;
    JsonObject light = settings[object_id(e)].to<JsonObject>();
    light["on"] = v.is_on();
    auto traits = e->get_traits();
    if (traits.supports_color_capability(
            esphome::light::ColorCapability::BRIGHTNESS))
      light["brightness"] = v.get_brightness();
    if (traits.supports_color_capability(
            esphome::light::ColorCapability::RGB)) {
      JsonArray rgb = light["rgb"].to<JsonArray>();
      rgb.add(v.get_red());
      rgb.add(v.get_green());
      rgb.add(v.get_blue());
    }
  }
#endif
}

// What an import did, by object id.
struct ImportResult {
  bool ok{false};     // the document was understood (some settings may still be
                      // skipped)
  std::string error;  // why not, when !ok
  std::vector<std::string> changed, unchanged, unknown, invalid;
  std::vector<std::string>
      missing;  // settings on this knob that the file lacks
  std::vector<std::string>
      renamed;  // "old_id -> new_id", for keys the file has under an old name

  void to_json(JsonObject root) const {
    root["ok"] = ok;
    if (!ok) root["error"] = error;
    auto add = [&](const char* key, const std::vector<std::string>& ids) {
      JsonArray a = root[key].to<JsonArray>();
      for (const auto& id : ids) a.add(id);
    };
    add("changed", changed);
    add("unchanged", unchanged);
    add("unknown", unknown);
    add("invalid", invalid);
    add("missing", missing);
    add("renamed", renamed);
  }
};

namespace detail {

inline bool same(float a, float b) { return std::fabs(a - b) < 1e-4f; }

// Each returns false if the value doesn't fit the entity; sets *changed.
#ifdef USE_NUMBER
inline bool apply(esphome::number::Number* e, const std::string&,
                  JsonVariantConst v, bool* changed) {
  if (!v.is<float>()) return false;
  float x = v.as<float>();
  if (std::isnan(x) || x < e->traits.get_min_value() ||
      x > e->traits.get_max_value())
    return false;
  *changed = !same(x, e->state);
  if (*changed) e->make_call().set_value(x).perform();
  return true;
}
#endif
#ifdef USE_SELECT
inline bool apply(esphome::select::Select* e, const std::string& id,
                  JsonVariantConst v, bool* changed) {
  if (!v.is<const char*>()) return false;
  std::string option = current_option(id, v.as<std::string>());
  if (!e->has_option(option)) return false;
  const char* x = option.c_str();
  *changed = !e->has_state() || strcmp(x, e->current_option().c_str()) != 0;
  if (*changed) e->make_call().set_option(x).perform();
  return true;
}
#endif
#ifdef USE_TEXT
inline bool apply(esphome::text::Text* e, const std::string&,
                  JsonVariantConst v, bool* changed) {
  if (!v.is<const char*>()) return false;
  std::string x = v.as<std::string>();
  if (x.size() < (size_t)e->traits.get_min_length() ||
      x.size() > (size_t)e->traits.get_max_length())
    return false;
  *changed = x != e->state;
  if (*changed) e->make_call().set_value(x).perform();
  return true;
}
#endif
#ifdef USE_SWITCH
inline bool apply(esphome::switch_::Switch* e, const std::string&,
                  JsonVariantConst v, bool* changed) {
  if (!v.is<bool>()) return false;
  bool x = v.as<bool>();
  *changed = x != e->state;
  if (*changed) {
    if (x)
      e->turn_on();
    else
      e->turn_off();
  }
  return true;
}
#endif
#ifdef USE_LIGHT
inline bool unit(JsonVariantConst v) {
  return v.is<float>() && v.as<float>() >= 0.0f && v.as<float>() <= 1.0f;
}

inline bool apply(esphome::light::LightState* e, const std::string&,
                  JsonVariantConst v, bool* changed) {
  if (!v.is<JsonObjectConst>()) return false;
  auto traits = e->get_traits();
  JsonVariantConst on = v["on"], brightness = v["brightness"];
  JsonArrayConst rgb = v["rgb"];
  if ((!on.isNull() && !on.is<bool>()) ||
      (!brightness.isNull() && !unit(brightness)))
    return false;
  if (!v["rgb"].isNull() && (rgb.isNull() || rgb.size() != 3 || !unit(rgb[0]) ||
                             !unit(rgb[1]) || !unit(rgb[2])))
    return false;
  const auto& cur = e->remote_values;
  auto call = e->make_call();
  *changed = false;
  if (!on.isNull() && on.as<bool>() != cur.is_on()) {
    call.set_state(on.as<bool>());
    *changed = true;
  }
  if (!brightness.isNull() &&
      traits.supports_color_capability(
          esphome::light::ColorCapability::BRIGHTNESS) &&
      !same(brightness.as<float>(), cur.get_brightness())) {
    call.set_brightness(brightness.as<float>());
    *changed = true;
  }
  if (!rgb.isNull() &&
      traits.supports_color_capability(esphome::light::ColorCapability::RGB) &&
      !(same(rgb[0].as<float>(), cur.get_red()) &&
        same(rgb[1].as<float>(), cur.get_green()) &&
        same(rgb[2].as<float>(), cur.get_blue()))) {
    call.set_rgb(rgb[0].as<float>(), rgb[1].as<float>(), rgb[2].as<float>());
    *changed = true;
  }
  if (*changed) {
    call.set_transition_length(0);
    call.perform();
  }
  return true;
}
#endif

template <typename List>
bool try_apply(const List& entities, const std::string& id,
               JsonVariantConst value, ImportResult& result) {
  for (auto* e : entities) {
    if (!is_setting(e) || object_id(e) != id) continue;
    bool changed = false;
    if (!apply(e, id, value, &changed))
      result.invalid.emplace_back(id);
    else
      (changed ? result.changed : result.unchanged).emplace_back(id);
    return true;
  }
  return false;
}

template <typename F>
void for_each_setting(F&& f) {
#ifdef USE_NUMBER
  for (auto* e : esphome::App.get_numbers())
    if (is_setting(e)) f(e);
#endif
#ifdef USE_SELECT
  for (auto* e : esphome::App.get_selects())
    if (is_setting(e)) f(e);
#endif
#ifdef USE_TEXT
  for (auto* e : esphome::App.get_texts())
    if (is_setting(e)) f(e);
#endif
#ifdef USE_SWITCH
  for (auto* e : esphome::App.get_switches())
    if (is_setting(e)) f(e);
#endif
#ifdef USE_LIGHT
  for (auto* e : esphome::App.get_lights())
    if (is_setting(e)) f(e);
#endif
}

}  // namespace detail

inline ImportResult import_settings(JsonObjectConst root) {
  ImportResult result;
  if (root["format"] != FORMAT) {
    result.error = "not a Red Smart Knob settings file";
    return result;
  }
  if (!root["version"].is<int>() || root["version"].as<int>() > VERSION) {
    result.error = "settings file from newer firmware (version " +
                   root["version"].as<std::string>() + ")";
    return result;
  }
  JsonObjectConst settings = root["settings"];
  if (settings.isNull()) {
    result.error = "no \"settings\" object";
    return result;
  }
  std::set<std::string> seen;  // ids in use now that the file has a value for
  for (JsonPairConst kv : settings) {
    std::string key = kv.key().c_str();
    std::string id = current_id(key);
    if (id != key) {
      // A file shouldn't have both, but if it does, the current name wins.
      if (!settings[id].isNull()) continue;
      result.renamed.push_back(key + " -> " + id);
    }
    seen.insert(id);
    JsonVariantConst value = kv.value();
    bool found = false;
#ifdef USE_NUMBER
    found = found ||
            detail::try_apply(esphome::App.get_numbers(), id, value, result);
#endif
#ifdef USE_SELECT
    found = found ||
            detail::try_apply(esphome::App.get_selects(), id, value, result);
#endif
#ifdef USE_TEXT
    found =
        found || detail::try_apply(esphome::App.get_texts(), id, value, result);
#endif
#ifdef USE_SWITCH
    found = found ||
            detail::try_apply(esphome::App.get_switches(), id, value, result);
#endif
#ifdef USE_LIGHT
    found = found ||
            detail::try_apply(esphome::App.get_lights(), id, value, result);
#endif
    if (!found) result.unknown.emplace_back(key);
  }
  detail::for_each_setting([&](esphome::EntityBase* e) {
    std::string id = object_id(e);
    if (seen.count(id) == 0) result.missing.push_back(id);
  });
  result.ok = true;
  if (!result.changed.empty()) esphome::global_preferences->sync();
  ESP_LOGI("settings",
           "Imported settings: %u changed, %u unchanged, %u unknown, %u "
           "invalid, %u missing",
           (unsigned)result.changed.size(), (unsigned)result.unchanged.size(),
           (unsigned)result.unknown.size(), (unsigned)result.invalid.size(),
           (unsigned)result.missing.size());
  return result;
}

inline ImportResult import_settings(const std::string& json) {
  JsonDocument doc = esphome::json::parse_json(json);
  if (!doc.is<JsonObject>()) {
    ImportResult result;
    result.error = "not valid JSON";
    return result;
  }
  return import_settings(doc.as<JsonObjectConst>());
}

}  // namespace settings_transfer
