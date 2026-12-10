// Unit tests for RedSmartKnob/include/dev/test_run.h, against the stand-in
// API server, preferences and entities in esphome_stubs/.
// tests/test_dev_tools.py covers the same code in the host firmware.

#include "dev/test_run.h"

#include <memory>
#include <string>
#include <vector>

#include "gmock/gmock.h"
#include "gtest/gtest.h"

namespace {

using esphome::App;
using esphome::api::APIConnection;
using ::testing::ElementsAre;
using ::testing::IsEmpty;

namespace tr = redsmartknob::test_run;

constexpr const char* HA = "192.168.20.3";
constexpr const char* TESTS = "192.168.20.50";

class TestRunTest : public ::testing::Test {
 protected:
  void SetUp() override {
    App.reset();
    esphome::global_preferences->stored.clear();
    esphome::api::global_api_server->clients.clear();
    tr::state() = tr::State{};
    tr::settings().fill(0);

    timeout.object_id = "screen_timeout";
    timeout.traits.max = 600;
    timeout.state = 120;
    App.numbers.push_back(&timeout);
  }

  // Connects a client; the server keeps a pointer to it.
  APIConnection* connect(const char* peer, const char* name) {
    clients.emplace_back(new APIConnection(peer, name));
    esphome::api::global_api_server->clients.push_back(clients.back().get());
    return clients.back().get();
  }

  // As after a restart: the state comes back from the preferences.
  void restart() {
    tr::state() = tr::State{};
    tr::settings().fill(0);
    tr::load();
  }

  std::vector<std::string> blocked() {
    JsonDocument doc;
    tr::to_json(doc.to<JsonObject>());
    std::vector<std::string> out;
    for (JsonVariant v : doc["blocked"].as<JsonArray>())
      out.push_back(v.as<std::string>());
    return out;
  }

  esphome::number::Number timeout;
  std::vector<std::unique_ptr<APIConnection>> clients;
};

TEST_F(TestRunTest, NamesTheTestClient) {
  EXPECT_TRUE(tr::is_test_client("red-smart-knob tests"));
  EXPECT_TRUE(tr::is_test_client("red-smart-knob tests (aioesphomeapi)"));
  EXPECT_FALSE(tr::is_test_client("Home Assistant 2026.10.4"));
  EXPECT_FALSE(tr::is_test_client(""));
  EXPECT_FALSE(tr::is_test_client(nullptr));
}

TEST_F(TestRunTest, BlockKeepsTheLatestFourAddresses) {
  for (const char* a :
       {"10.0.0.1", "10.0.0.2", "10.0.0.3", "10.0.0.4", "10.0.0.5", "10.0.0.3"})
    tr::block(a);
  // Most recent first; blocking one already there doesn't move it.
  EXPECT_THAT(blocked(),
              ElementsAre("10.0.0.5", "10.0.0.4", "10.0.0.3", "10.0.0.2"));
  EXPECT_FALSE(tr::is_blocked("10.0.0.1"));
  EXPECT_TRUE(tr::is_blocked("10.0.0.2"));
}

TEST_F(TestRunTest, BlockCutsALongAddress) {
  const std::string longest(60, 'a');
  tr::block(longest.c_str());
  EXPECT_EQ(blocked().at(0), std::string(47, 'a'));
}

TEST_F(TestRunTest, LetsEveryoneInWhenNotHeld) {
  APIConnection* ha = connect(HA, "Home Assistant 2026.10.4");
  tr::keep_ha_out();
  EXPECT_FALSE(ha->removed);
  EXPECT_THAT(blocked(), IsEmpty());
}

TEST_F(TestRunTest, HoldSavesTheSettingsAndSurvivesARestart) {
  ASSERT_TRUE(tr::hold());
  EXPECT_TRUE(tr::state().holding);
  EXPECT_THAT(tr::settings().data(),
              ::testing::HasSubstr(R"("screen_timeout":120)"));
  restart();
  EXPECT_TRUE(tr::state().holding);
  EXPECT_THAT(tr::settings().data(),
              ::testing::HasSubstr(R"("screen_timeout":120)"));
}

TEST_F(TestRunTest, HoldingAgainKeepsTheFirstSettings) {
  ASSERT_TRUE(tr::hold());
  timeout.state = 300;  // a test changed it, then the run died
  ASSERT_TRUE(tr::hold());
  EXPECT_THAT(tr::settings().data(),
              ::testing::HasSubstr(R"("screen_timeout":120)"));
}

TEST_F(TestRunTest, RefusesSettingsTooLargeToSave) {
  std::vector<std::unique_ptr<esphome::text::Text>> texts;
  for (int i = 0; i < 40; i++) {
    texts.emplace_back(new esphome::text::Text());
    texts.back()->object_id = "text_" + std::to_string(i);
    texts.back()->state = std::string(200, 'x');
    App.texts.push_back(texts.back().get());
  }
  EXPECT_FALSE(tr::hold());
  EXPECT_FALSE(tr::state().holding);
}

TEST_F(TestRunTest, ClosesHaAndRemembersItsAddress) {
  ASSERT_TRUE(tr::hold());
  APIConnection* ha = connect(HA, "Home Assistant 2026.10.4");
  APIConnection* tests = connect(TESTS, "red-smart-knob tests");
  APIConnection* logs = connect("192.168.20.60", "esphome logs");
  tr::keep_ha_out();
  EXPECT_TRUE(ha->removed);
  EXPECT_FALSE(tests->removed);
  EXPECT_FALSE(logs->removed);
  EXPECT_THAT(blocked(), ElementsAre(HA));
  EXPECT_STREQ(tr::state().tests.data(), TESTS);

  // Back from HA's address, before its hello (the name is the address).
  APIConnection* again = connect(HA, HA);
  tr::keep_ha_out();
  EXPECT_TRUE(again->removed);
}

TEST_F(TestRunTest, WaitsForTheHelloWhenTestsShareHasAddress) {
  ASSERT_TRUE(tr::hold());
  connect(HA, "red-smart-knob tests");
  connect(HA, "Home Assistant 2026.10.4");
  tr::keep_ha_out();
  EXPECT_THAT(blocked(), ElementsAre(HA));
  // A new connection from the shared address, before its hello: left open.
  APIConnection* unknown = connect(HA, HA);
  tr::keep_ha_out();
  EXPECT_FALSE(unknown->removed);
}

TEST_F(TestRunTest, RecoverPutsTheSettingsBack) {
  ASSERT_TRUE(tr::hold());
  tr::block(HA);
  timeout.state = 300;
  restart();
  const auto result = tr::recover();
  ASSERT_TRUE(result.ok) << result.error;
  EXPECT_THAT(result.changed, ElementsAre("screen_timeout"));
  EXPECT_EQ(timeout.state, 120);
  EXPECT_FALSE(tr::state().holding);
  EXPECT_THAT(blocked(), IsEmpty());
  restart();
  EXPECT_FALSE(tr::state().holding);
}

TEST_F(TestRunTest, RecoverWithoutHoldFails) {
  const auto result = tr::recover();
  EXPECT_FALSE(result.ok);
  EXPECT_EQ(result.error, "no test run holds the knob");
}

TEST_F(TestRunTest, StaysHeldIfTheSettingsDontImport) {
  ASSERT_TRUE(tr::hold());
  tr::settings().fill(0);  // the saved settings are lost
  const auto result = tr::recover();
  EXPECT_FALSE(result.ok);
  EXPECT_TRUE(tr::state().holding);
}

TEST_F(TestRunTest, ToJsonShowsTheSavedSettingsWhileHeld) {
  JsonDocument doc;
  tr::to_json(doc.to<JsonObject>());
  EXPECT_EQ(doc["holding"], false);
  EXPECT_TRUE(doc["saved_settings"].isNull());

  ASSERT_TRUE(tr::hold());
  doc.clear();
  tr::to_json(doc.to<JsonObject>());
  EXPECT_EQ(doc["holding"], true);
  EXPECT_EQ(doc["saved_settings"]["settings"]["screen_timeout"], 120);
}

}  // namespace
