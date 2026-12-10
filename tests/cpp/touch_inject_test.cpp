// Unit tests for RedSmartKnob/include/dev/touch_inject.h, against the
// stand-in Touchscreen in esphome_stubs/.

#include "dev/touch_inject.h"

#include <string>
#include <vector>

#include "gmock/gmock.h"
#include "gtest/gtest.h"

namespace {

using esphome::touchscreen::Event;
using esphome::touchscreen::STATE_PRESSED;
using esphome::touchscreen::STATE_UPDATED;
using esphome::touchscreen::TouchListener;
using esphome::touchscreen::TouchPoint;
using esphome::touchscreen::TouchPoints_t;
using esphome::touchscreen::Touchscreen;
using ::testing::ElementsAre;
using ::testing::IsEmpty;

namespace ti = redsmartknob::touch_inject;

// Records what LVGL's listener would get, into the touchscreen's events.
class Listener : public TouchListener {
 public:
  explicit Listener(std::vector<Event>* events) : events_(events) {}
  void touch(TouchPoint p) override { events_->push_back({"touch", {p}}); }
  void update(const TouchPoints_t& p) override {
    events_->push_back({"update", p});
  }
  void release() override { events_->push_back({"release", {}}); }

 private:
  std::vector<Event>* events_;
};

std::vector<std::string> names(const std::vector<Event>& events) {
  std::vector<std::string> out;
  for (const auto& e : events) out.push_back(e.what);
  return out;
}

class TouchInjectTest : public ::testing::Test {
 protected:
  void SetUp() override {
    ti::state() = ti::State{};
    ts.register_listener(&listener);
  }

  Touchscreen ts;
  Listener listener{&ts.events};
};

TEST_F(TouchInjectTest, PressDeliversATouch) {
  ti::press(&ts, 100, 200);
  EXPECT_THAT(names(ts.events),
              ElementsAre("on_update", "update", "on_touch", "touch"));
  const TouchPoint& p = ts.events.back().points.at(0);
  EXPECT_EQ(p.x, 100);
  EXPECT_EQ(p.y, 200);
  EXPECT_EQ(p.x_raw, 100);
  EXPECT_EQ(p.x_org, 100);
  EXPECT_EQ(p.y_org, 200);
  EXPECT_EQ(p.state, STATE_PRESSED);
}

TEST_F(TouchInjectTest, MoveUpdatesWithoutANewTouch) {
  ti::press(&ts, 100, 200);
  ts.events.clear();
  ti::move(&ts, 110, 190);
  EXPECT_THAT(names(ts.events), ElementsAre("on_update", "update"));
  const TouchPoint& p = ts.events.back().points.at(0);
  EXPECT_EQ(p.x, 110);
  EXPECT_EQ(p.y, 190);
  EXPECT_EQ(p.x_prev, 100);
  EXPECT_EQ(p.y_prev, 200);
  EXPECT_EQ(p.x_org, 100);  // where the touch began
  EXPECT_EQ(p.state, STATE_UPDATED);
}

TEST_F(TouchInjectTest, PressWhilePressedMoves) {
  ti::press(&ts, 100, 200);
  ts.events.clear();
  ti::press(&ts, 120, 200);
  EXPECT_THAT(names(ts.events), ElementsAre("on_update", "update"));
  EXPECT_EQ(ts.events.back().points.at(0).state, STATE_UPDATED);
  EXPECT_EQ(ts.events.back().points.at(0).x_org, 100);
}

TEST_F(TouchInjectTest, MoveWithoutPressPresses) {
  ti::move(&ts, 50, 60);
  EXPECT_THAT(names(ts.events),
              ElementsAre("on_update", "update", "on_touch", "touch"));
  EXPECT_EQ(ts.events.back().points.at(0).state, STATE_PRESSED);
}

TEST_F(TouchInjectTest, ReleaseEndsTheTouch) {
  ti::press(&ts, 100, 200);
  ts.events.clear();
  ti::release(&ts);
  EXPECT_THAT(names(ts.events),
              ElementsAre("on_update", "update", "on_release", "release"));
  EXPECT_THAT(ts.events[0].points, IsEmpty());  // no points: nothing touched
  EXPECT_FALSE(ti::state().pressed);
}

TEST_F(TouchInjectTest, ReleaseWithoutPressDoesNothing) {
  ti::release(&ts);
  EXPECT_THAT(ts.events, IsEmpty());
}

TEST_F(TouchInjectTest, NextPressStartsAFreshTouch) {
  ti::press(&ts, 100, 200);
  ti::move(&ts, 150, 200);
  ti::release(&ts);
  ts.events.clear();
  ti::press(&ts, 10, 20);
  const TouchPoint& p = ts.events.back().points.at(0);
  EXPECT_EQ(p.state, STATE_PRESSED);
  EXPECT_EQ(p.x_org, 10);
  EXPECT_EQ(p.x_prev, 0);  // nothing left over from the last touch
}

}  // namespace
