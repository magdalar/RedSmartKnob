// Unit tests for RedSmartKnob/include/list_scroll.h.

#include "list_scroll.h"

#include <cstdint>

#include "gtest/gtest.h"

namespace {

using redsmartknob::list_scroll::Config;
using redsmartknob::list_scroll::Mode;
using redsmartknob::list_scroll::Scroller;

// Drags from y0 to y1 in `ms`, a read every 30 ms as LVGL does, starting at
// `now`; returns the time of the last read.
uint32_t drag(Scroller& s, int y0, int y1, uint32_t ms, uint32_t now = 1000) {
  s.press(180, y0, now);
  const int reads = ms / 30;
  for (int i = 1; i <= reads; i++)
    s.move(180, y0 + (y1 - y0) * i / reads, now + i * 30);
  return now + reads * 30;
}

// Holds the finger still at y for `ms`, read every 30 ms as LVGL does;
// returns the time of the last read.
uint32_t hold(Scroller& s, int y, uint32_t ms, uint32_t now) {
  for (uint32_t t = 30; t <= ms; t += 30) s.move(180, y, now + t);
  return now + ms / 30 * 30;
}

// Ticks a coasting scroller every 16 ms until it stops; returns its steps.
int coast(Scroller& s, uint32_t now) {
  int steps = 0;
  for (int i = 0; i < 1000 && s.tick(now += 16); i++) steps += s.take_steps();
  return steps + s.take_steps();
}

TEST(ListScroll, SmallMovesAreATap) {
  Scroller s;
  s.press(180, 180, 0);
  s.move(185, 172, 30);
  EXPECT_EQ(s.mode(), Mode::PRESSED);
  EXPECT_EQ(s.take_steps(), 0);
  EXPECT_FALSE(s.release(60));
  EXPECT_FALSE(s.moved());
}

TEST(ListScroll, FollowsTheFingerARowAtATime) {
  Scroller s;
  s.press(180, 250, 0);
  s.move(180, 236, 30);  // past the slop: dragging, under half a row
  EXPECT_EQ(s.mode(), Mode::DRAGGING);
  EXPECT_TRUE(s.moved());
  EXPECT_EQ(s.take_steps(), 0);
  s.move(180, 250 - 46, 60);  // a row up: one down the list
  EXPECT_EQ(s.take_steps(), 1);
  s.move(180, 250 - 3 * 46, 90);
  EXPECT_EQ(s.take_steps(), 2);
  s.move(180, 250 - 46, 120);  // back down
  EXPECT_EQ(s.take_steps(), -2);
  s.move(180, 250 + 2 * 46, 150);  // past where it started
  EXPECT_EQ(s.take_steps(), -3);
}

TEST(ListScroll, SidewaysIsNotADrag) {
  Scroller s;
  s.press(90, 180, 0);
  s.move(130, 190, 30);
  s.move(270, 230, 60);  // later vertical movement doesn't start one either
  EXPECT_EQ(s.mode(), Mode::PRESSED);
  EXPECT_TRUE(s.moved());
  EXPECT_EQ(s.take_steps(), 0);
}

TEST(ListScroll, HeldStillBeforeLiftingStops) {
  Scroller s;
  uint32_t end = drag(s, 270, 270 - 3 * 46, 150);
  EXPECT_EQ(s.take_steps(), 3);
  end = hold(s, 270 - 3 * 46, 200, end);
  EXPECT_FALSE(s.release(end + 10));
  EXPECT_EQ(s.mode(), Mode::IDLE);
  EXPECT_TRUE(s.moved());
}

TEST(ListScroll, NoRecentReadingDoesNotCoast) {
  Scroller s;
  const uint32_t end = drag(s, 270, 90, 300);
  EXPECT_FALSE(s.release(end + 400));
}

TEST(ListScroll, SeldomReadingsStillCoast) {
  // A slow loop: the finger read every 120 ms.
  Scroller s;
  s.press(180, 300, 0);
  s.move(180, 230, 120);
  s.move(180, 160, 240);
  s.take_steps();
  EXPECT_TRUE(s.release(300));
}

TEST(ListScroll, SlowDragDoesNotCoast) {
  Scroller s;
  const uint32_t end = drag(s, 270, 270 - 92, 1500);  // 0.06 px/ms
  EXPECT_FALSE(s.release(end + 10));
}

TEST(ListScroll, FlickCoastsOnAndStops) {
  Scroller s;
  const uint32_t end = drag(s, 270, 90, 300);  // 0.6 px/ms
  const int dragged = s.take_steps();
  EXPECT_EQ(dragged, 4);
  ASSERT_TRUE(s.release(end + 10));
  EXPECT_EQ(s.mode(), Mode::COASTING);
  EXPECT_FALSE(s.by_letter());
  // About speed x tau: 0.6 / 46 x 350 = 4.6 rows.
  const int coasted = coast(s, end + 10);
  EXPECT_GE(coasted, 4);
  EXPECT_LE(coasted, 6);
  EXPECT_EQ(s.mode(), Mode::IDLE);
}

TEST(ListScroll, FlickDownGoesUpTheList) {
  Scroller s;
  const uint32_t end = drag(s, 90, 270, 300);
  EXPECT_EQ(s.take_steps(), -4);
  ASSERT_TRUE(s.release(end + 10));
  EXPECT_LT(coast(s, end + 10), -3);
}

TEST(ListScroll, FasterFlicksGoFurther) {
  Scroller slow, fast;
  uint32_t end = drag(slow, 270, 150, 300);
  ASSERT_TRUE(slow.release(end));
  const int slow_steps = coast(slow, end);
  end = drag(fast, 270, 150, 120);
  ASSERT_TRUE(fast.release(end));
  EXPECT_GT(coast(fast, end), slow_steps);
}

TEST(ListScroll, FastFlickCoastsByLetter) {
  Scroller s;
  const uint32_t end = drag(s, 300, 60, 90);  // 2.7 px/ms
  s.take_steps();
  ASSERT_TRUE(s.release(end));
  EXPECT_TRUE(s.by_letter());
  const int letters = coast(s, end);
  EXPECT_GE(letters, 3);
  EXPECT_LE(letters, 12);
}

TEST(ListScroll, PressCatchesACoastingList) {
  Scroller s;
  const uint32_t end = drag(s, 270, 90, 300);
  s.take_steps();
  ASSERT_TRUE(s.release(end));
  s.tick(end + 16);
  s.take_steps();
  s.press(180, 180, end + 40);
  EXPECT_EQ(s.mode(), Mode::DRAGGING);
  EXPECT_TRUE(s.moved());  // not a tap
  EXPECT_FALSE(s.tick(end + 56));
  EXPECT_EQ(s.take_steps(), 0);
  // It drags on from where it was caught.
  s.move(180, 180 - 46, end + 70);
  EXPECT_EQ(s.take_steps(), 1);
  const uint32_t still = hold(s, 180 - 46, 200, end + 70);
  EXPECT_FALSE(s.release(still + 10));
}

TEST(ListScroll, StopEndsCoasting) {
  Scroller s;
  const uint32_t end = drag(s, 270, 90, 300);
  s.take_steps();
  ASSERT_TRUE(s.release(end));
  s.stop();
  EXPECT_EQ(s.mode(), Mode::IDLE);
  EXPECT_FALSE(s.tick(end + 16));
  EXPECT_EQ(s.take_steps(), 0);
}

TEST(ListScroll, ConfigChangesRowHeight) {
  Config config;
  config.row_height = 20;
  Scroller s(config);
  s.press(180, 200, 0);
  s.move(180, 140, 30);
  EXPECT_EQ(s.take_steps(), 3);
}

TEST(ListScroll, FlickingAgainGoesFasterIntoLetters) {
  // Each flick alone coasts by row; a second while it coasts adds up.
  Scroller s;
  uint32_t end = drag(s, 270, 90, 300);  // 0.6 px/ms: 13 rows/s
  s.take_steps();
  ASSERT_TRUE(s.release(end));
  EXPECT_FALSE(s.by_letter());
  s.tick(end + 16);
  end = drag(s, 270, 60, 210, end + 40);  // 1 px/ms: 22 rows/s
  s.take_steps();
  ASSERT_TRUE(s.release(end));
  EXPECT_TRUE(s.by_letter());
  EXPECT_GT(s.release_speed(), 0.028f);
  // Once by letter, a further flick stays by letter.
  s.tick(end + 16);
  end = drag(s, 270, 180, 300, end + 40);
  ASSERT_TRUE(s.release(end));
  EXPECT_TRUE(s.by_letter());
}

TEST(ListScroll, FlickingBackDoesNotAdd) {
  Scroller s;
  uint32_t end = drag(s, 270, 90, 300);
  s.take_steps();
  ASSERT_TRUE(s.release(end));
  s.tick(end + 16);
  end = drag(s, 60, 270, 210, end + 40);  // the other way, 1 px/ms
  ASSERT_TRUE(s.release(end));
  EXPECT_FALSE(s.by_letter());
  EXPECT_LT(s.release_speed(), 0);
  EXPECT_GT(s.release_speed(), -0.028f);
}

TEST(ListScroll, ScalesWithTheRowHeight) {
  // A screen with rows twice as tall: twice the drag per row, twice the
  // slop, and twice the speed in px for the same flick in rows.
  Scroller s;
  s.set_row_height(92);
  s.press(180, 300, 0);
  s.move(180, 285, 30);  // 15 px: within a quarter row of 92
  EXPECT_EQ(s.mode(), Mode::PRESSED);
  s.move(180, 300 - 92, 60);
  EXPECT_EQ(s.take_steps(), 1);
  Scroller small, big;
  big.set_row_height(92);
  uint32_t end = drag(small, 270, 270 - 138, 300);
  ASSERT_TRUE(small.release(end));
  end = drag(big, 300, 300 - 276, 300);
  ASSERT_TRUE(big.release(end));
  EXPECT_FLOAT_EQ(small.release_speed(), big.release_speed());
  EXPECT_EQ(small.by_letter(), big.by_letter());
}

}  // namespace
