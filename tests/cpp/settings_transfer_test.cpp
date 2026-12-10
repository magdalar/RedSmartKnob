// Unit tests for RedSmartKnob/include/settings_transfer.h, against the
// stand-in ESPHome entities in esphome_stubs/. tests/test_settings_transfer.py
// covers the same code in the host firmware, with ESPHome's real entities.

#include "settings_transfer.h"

#include <string>
#include <vector>

#include "gmock/gmock.h"
#include "gtest/gtest.h"

namespace {

using esphome::App;
using redsmartknob::settings_transfer::import_settings;
using redsmartknob::settings_transfer::ImportResult;
using ::testing::ElementsAre;
using ::testing::IsEmpty;

namespace st = redsmartknob::settings_transfer;

std::string export_json() {
  return esphome::json::build_json(
      [](JsonObject root) { st::export_settings(root); });
}

std::string settings_file(const std::string& settings) {
  return R"({"format": "red-smart-knob-settings", "version": 1,
             "settings": )" +
         settings + "}";
}

// A knob with one setting of each kind, plus entities that aren't settings.
class SettingsTransferTest : public ::testing::Test {
 protected:
  void SetUp() override {
    App.reset();
    st::renamed_settings().clear();
    st::renamed_options().clear();

    timeout.object_id = "screen_timeout";
    timeout.traits.min = 10;
    timeout.traits.max = 600;
    timeout.state = 120;
    App.numbers.push_back(&timeout);

    rotation.object_id = "screen_rotation";
    rotation.options = {"0°", "90°", "180°", "270°"};
    rotation.active = "0°";
    App.selects.push_back(&rotation);

    playlist.object_id = "playlist_1";
    playlist.traits.max_length = 16;
    playlist.state = "library://1";
    App.texts.push_back(&playlist);

    album_art.object_id = "display_album_art";
    album_art.state = true;
    App.switches.push_back(&album_art);

    accent.object_id = "accent";
    accent.traits.capabilities =
        static_cast<uint8_t>(esphome::light::ColorCapability::BRIGHTNESS) |
        static_cast<uint8_t>(esphome::light::ColorCapability::RGB);
    accent.remote_values.on = true;
    accent.remote_values.brightness = 0.5;
    accent.remote_values.red = 1;
    accent.remote_values.green = 0;
    accent.remote_values.blue = 0.25;
    App.lights.push_back(&accent);

    volume.object_id = "volume";  // not a setting: no entity category
    volume.entity_category = esphome::ENTITY_CATEGORY_NONE;
    volume.state = 30;
    App.numbers.push_back(&volume);

    hidden.object_id = "hidden";  // a config entity, but internal
    hidden.internal = true;
    hidden.state = 1;
    App.numbers.push_back(&hidden);
  }

  esphome::number::Number timeout, volume, hidden;
  esphome::select::Select rotation;
  esphome::text::Text playlist;
  esphome::switch_::Switch album_art;
  esphome::light::LightState accent;
};

TEST_F(SettingsTransferTest, ExportsEverySetting) {
  JsonDocument doc;
  ASSERT_FALSE(deserializeJson(doc, export_json()));
  EXPECT_EQ(doc["format"], "red-smart-knob-settings");
  EXPECT_EQ(doc["version"], 1);
  EXPECT_EQ(doc["device"], "knob-test");
  JsonObject settings = doc["settings"];
  EXPECT_EQ(settings.size(), 5u);
  EXPECT_EQ(settings["screen_timeout"], 120);
  EXPECT_EQ(settings["screen_rotation"], "0°");
  EXPECT_EQ(settings["playlist_1"], "library://1");
  EXPECT_EQ(settings["display_album_art"], true);
  EXPECT_EQ(settings["accent"]["on"], true);
  EXPECT_EQ(settings["accent"]["brightness"], 0.5);
  EXPECT_EQ(settings["accent"]["rgb"].as<std::string>(), "[1,0,0.25]");
}

TEST_F(SettingsTransferTest, ExportLeavesOutSettingsWithoutState) {
  timeout.state = NAN;
  rotation.active = "";
  JsonDocument doc;
  ASSERT_FALSE(deserializeJson(doc, export_json()));
  EXPECT_FALSE(doc["settings"]["screen_timeout"].is<float>());
  EXPECT_FALSE(doc["settings"]["screen_rotation"].is<const char*>());
}

TEST_F(SettingsTransferTest, ExportLeavesOutCapabilitiesTheLightLacks) {
  accent.traits.capabilities = 0;  // on/off only
  JsonDocument doc;
  ASSERT_FALSE(deserializeJson(doc, export_json()));
  JsonObject light = doc["settings"]["accent"];
  EXPECT_EQ(light["on"], true);
  EXPECT_FALSE(light["brightness"].is<float>());
  EXPECT_FALSE(light["rgb"].is<JsonArray>());
}

TEST_F(SettingsTransferTest, RoundTripChangesNothing) {
  const ImportResult r = import_settings(export_json());
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.changed, IsEmpty());
  EXPECT_EQ(r.unchanged.size(), 5u);
  EXPECT_THAT(r.unknown, IsEmpty());
  EXPECT_THAT(r.invalid, IsEmpty());
  EXPECT_THAT(r.missing, IsEmpty());
  EXPECT_EQ(timeout.calls + rotation.calls + playlist.calls + album_art.calls +
                accent.calls,
            0);
  EXPECT_EQ(esphome::global_preferences->syncs, 0);
}

TEST_F(SettingsTransferTest, ImportsChangedValues) {
  const ImportResult r = import_settings(settings_file(R"({
      "screen_timeout": 300, "screen_rotation": "180°",
      "playlist_1": "library://2", "display_album_art": false,
      "accent": {"on": false, "brightness": 1, "rgb": [0, 1, 0]}})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_EQ(r.changed.size(), 5u);
  EXPECT_EQ(timeout.state, 300);
  EXPECT_EQ(rotation.active, "180°");
  EXPECT_EQ(playlist.state, "library://2");
  EXPECT_FALSE(album_art.state);
  EXPECT_FALSE(accent.remote_values.on);
  EXPECT_EQ(accent.remote_values.brightness, 1);
  EXPECT_EQ(accent.remote_values.green, 1);
  ASSERT_TRUE(accent.last_call.has_value());
  EXPECT_EQ(accent.last_call->transition_, 0u);  // no fade
  EXPECT_GT(esphome::global_preferences->syncs, 0);
  EXPECT_EQ(volume.calls, 0);
}

TEST_F(SettingsTransferTest, ToleratesTinyFloatDifferences) {
  const ImportResult r = import_settings(settings_file(
      R"({"screen_timeout": 120.00001,
          "accent": {"brightness": 0.50001, "rgb": [1, 0, 0.25]}})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.changed, IsEmpty());
  EXPECT_EQ(timeout.calls + accent.calls, 0);
}

TEST_F(SettingsTransferTest, ReportsUnknownMissingAndNonSettings) {
  const ImportResult r = import_settings(settings_file(
      R"({"screen_timeout": 120, "gone": 1, "volume": 50, "hidden": 2})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.unchanged, ElementsAre("screen_timeout"));
  // Entities that aren't settings can't be set by a file.
  EXPECT_THAT(r.unknown, ElementsAre("gone", "volume", "hidden"));
  EXPECT_THAT(r.missing, ElementsAre("screen_rotation", "playlist_1",
                                     "display_album_art", "accent"));
  EXPECT_EQ(volume.state, 30);
  EXPECT_EQ(hidden.state, 1);
}

TEST_F(SettingsTransferTest, RejectsValuesThatDontFit) {
  const ImportResult r = import_settings(settings_file(R"({
      "screen_timeout": 5000,
      "screen_rotation": "45°",
      "playlist_1": "library://much-too-long",
      "display_album_art": "yes",
      "accent": {"rgb": [1, 2, 3]}})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.invalid,
              ElementsAre("screen_timeout", "screen_rotation", "playlist_1",
                          "display_album_art", "accent"));
  EXPECT_EQ(timeout.state, 120);
  EXPECT_EQ(rotation.active, "0°");
  EXPECT_EQ(playlist.state, "library://1");
  EXPECT_TRUE(album_art.state);
  EXPECT_EQ(accent.calls, 0);
}

TEST_F(SettingsTransferTest, RejectsWrongTypes) {
  const ImportResult r = import_settings(settings_file(R"({
      "screen_timeout": "120", "screen_rotation": 180,
      "playlist_1": null, "display_album_art": 1, "accent": true})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_EQ(r.invalid.size(), 5u);
  EXPECT_THAT(r.changed, IsEmpty());
}

TEST_F(SettingsTransferTest, RejectsMalformedLightValues) {
  for (const char* light : {
           R"({"on": "yes"})",
           R"({"brightness": -0.1})",
           R"({"brightness": 1.5})",
           R"({"rgb": [1, 0]})",
           R"({"rgb": [1, 0, 0, 0]})",
           R"({"rgb": "red"})",
           R"({"rgb": [1, "0", 0]})",
       }) {
    const ImportResult r = import_settings(
        settings_file(std::string(R"({"accent": )") + light + "}"));
    ASSERT_TRUE(r.ok) << r.error;
    EXPECT_THAT(r.invalid, ElementsAre("accent")) << light;
  }
  EXPECT_EQ(accent.calls, 0);
}

TEST_F(SettingsTransferTest, PartialLightValuesChangeOnlyWhatTheyName) {
  const ImportResult r =
      import_settings(settings_file(R"({"accent": {"brightness": 0.75}})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.changed, ElementsAre("accent"));
  ASSERT_TRUE(accent.last_call.has_value());
  EXPECT_FALSE(accent.last_call->on_.has_value());
  EXPECT_FALSE(accent.last_call->rgb_.has_value());
  EXPECT_EQ(accent.remote_values.brightness, 0.75f);
}

TEST_F(SettingsTransferTest, RefusesFilesItCantRead) {
  for (const char* json : {
           "",
           "not json",
           "[1, 2]",
           R"({"format": "something-else", "version": 1, "settings": {}})",
           R"({"version": 1, "settings": {}})",
           R"({"format": "red-smart-knob-settings", "settings": {}})",
           R"({"format": "red-smart-knob-settings", "version": "1",
               "settings": {}})",
           R"({"format": "red-smart-knob-settings", "version": 2,
               "settings": {}})",
           R"({"format": "red-smart-knob-settings", "version": 1})",
           R"({"format": "red-smart-knob-settings", "version": 1,
               "settings": [1]})",
       }) {
    const ImportResult r = import_settings(std::string(json));
    EXPECT_FALSE(r.ok) << json;
    EXPECT_FALSE(r.error.empty()) << json;
  }
  EXPECT_EQ(timeout.calls, 0);
}

TEST_F(SettingsTransferTest, ExplainsWhyItRefuses) {
  EXPECT_EQ(import_settings(std::string("{")).error, "not valid JSON");
  EXPECT_EQ(import_settings(std::string("{}")).error,
            "not a Red Smart Knob settings file");
  EXPECT_EQ(import_settings(std::string(R"({"format":
      "red-smart-knob-settings", "version": 3, "settings": {}})"))
                .error,
            "settings file from newer firmware (version 3)");
  EXPECT_EQ(import_settings(std::string(R"({"format":
      "red-smart-knob-settings", "version": 1})"))
                .error,
            "no \"settings\" object");
}

TEST_F(SettingsTransferTest, FollowsRenamedSettings) {
  // old_timeout -> older_timeout -> screen_timeout
  st::renamed_settings().push_back({"old_timeout", "older_timeout"});
  st::renamed_settings().push_back({"older_timeout", "screen_timeout"});
  EXPECT_EQ(st::current_id("old_timeout"), "screen_timeout");
  EXPECT_EQ(st::current_id("screen_timeout"), "screen_timeout");

  const ImportResult r =
      import_settings(settings_file(R"({"old_timeout": 200})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.renamed, ElementsAre("old_timeout -> screen_timeout"));
  EXPECT_THAT(r.changed, ElementsAre("screen_timeout"));
  EXPECT_EQ(timeout.state, 200);
}

TEST_F(SettingsTransferTest, CurrentNameWinsOverAnOldOne) {
  st::renamed_settings().push_back({"old_timeout", "screen_timeout"});
  const ImportResult r = import_settings(
      settings_file(R"({"old_timeout": 200, "screen_timeout": 300})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.renamed, IsEmpty());
  EXPECT_EQ(timeout.state, 300);
}

TEST_F(SettingsTransferTest, RenameLoopsEnd) {
  st::renamed_settings().push_back({"a", "b"});
  st::renamed_settings().push_back({"b", "a"});
  const std::string id = st::current_id("a");
  EXPECT_TRUE(id == "a" || id == "b");
}

TEST_F(SettingsTransferTest, FollowsRenamedOptions) {
  st::renamed_options().push_back({"screen_rotation", "upside down", "180°"});
  st::renamed_options().push_back({"other_setting", "sideways", "90°"});
  EXPECT_EQ(st::current_option("screen_rotation", "upside down"), "180°");
  EXPECT_EQ(st::current_option("screen_rotation", "sideways"), "sideways");

  const ImportResult r =
      import_settings(settings_file(R"({"screen_rotation": "upside down"})"));
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_THAT(r.changed, ElementsAre("screen_rotation"));
  EXPECT_EQ(rotation.active, "180°");
}

TEST_F(SettingsTransferTest, ResultToJson) {
  ImportResult r;
  r.error = "broken";
  JsonDocument doc;
  r.to_json(doc.to<JsonObject>());
  EXPECT_EQ(doc["ok"], false);
  EXPECT_EQ(doc["error"], "broken");

  r = import_settings(settings_file(R"({"screen_timeout": 300, "x": 1})"));
  doc.clear();
  r.to_json(doc.to<JsonObject>());
  EXPECT_EQ(doc["ok"], true);
  EXPECT_FALSE(doc["error"].is<const char*>());
  EXPECT_EQ(doc["changed"].as<std::string>(), R"(["screen_timeout"])");
  EXPECT_EQ(doc["unknown"].as<std::string>(), R"(["x"])");
  EXPECT_EQ(doc["missing"].size(), 4u);
}

}  // namespace
