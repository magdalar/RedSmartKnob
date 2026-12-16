// Unit tests for RedSmartKnob/include/media_browser.h: the letters items
// sort under, and stepping between them.

#include "media_browser.h"

#include <string>
#include <vector>

#include "gtest/gtest.h"

namespace {

using redsmartknob::media_browser::Browser;
using redsmartknob::media_browser::letter_of;

TEST(MediaBrowserLetter, FirstLetterUpperCase) {
  EXPECT_EQ(letter_of("abba"), "A");
  EXPECT_EQ(letter_of("Queen"), "Q");
  EXPECT_EQ(letter_of("  leading spaces"), "L");
}

TEST(MediaBrowserLetter, DropsArticles) {
  EXPECT_EQ(letter_of("The Beatles"), "B");
  EXPECT_EQ(letter_of("the who"), "W");
  EXPECT_EQ(letter_of("A Tribe Called Quest"), "T");
  EXPECT_EQ(letter_of("An Horse"), "H");
  EXPECT_EQ(letter_of("Les Négresses Vertes"), "N");
  // Only a whole word, and not the whole title.
  EXPECT_EQ(letter_of("Theory of a Deadman"), "T");
  EXPECT_EQ(letter_of("Aerosmith"), "A");
  EXPECT_EQ(letter_of("The "), "T");
}

TEST(MediaBrowserLetter, DigitsAndSignsUnderHash) {
  EXPECT_EQ(letter_of("2Pac"), "#");
  EXPECT_EQ(letter_of("(What's the Story)"), "#");
  EXPECT_EQ(letter_of(""), "#");
}

TEST(MediaBrowserLetter, OtherScriptsWhole) {
  EXPECT_EQ(letter_of("Émilie Simon"), "É");
  EXPECT_EQ(letter_of("Кино"), "К");
}

// A library folder holding items with these titles.
Browser library_of(const std::vector<std::string>& titles) {
  Browser browser;
  browser.open_root();
  const auto* request = browser.start_next();
  JsonDocument root;
  root["response"]["title"] = "Library";
  root["response"]["total"] = 1;
  JsonObject folder = root["response"]["items"].add<JsonObject>();
  folder["t"] = "Artists";
  folder["id"] = "artists";
  folder["e"] = true;
  browser.on_response(request->seq, root.as<JsonObjectConst>());
  browser.open(0);
  request = browser.start_next();
  JsonDocument page;
  for (const std::string& title : titles) {
    JsonObject item = page["response"]["items"].add<JsonObject>();
    item["t"] = title;
    item["ty"] = "artist";
  }
  browser.on_response(request->seq, page.as<JsonObjectConst>());
  return browser;
}

TEST(MediaBrowserLetterStep, Forward) {
  Browser b = library_of({"2Pac", "Abba", "Air", "The Beatles", "Bjork",
                          "Cher", "Queen"});
  EXPECT_EQ(b.item(3)->letter, "B");
  EXPECT_EQ(b.letter_step(0, 1), 1u);  // # -> A
  EXPECT_EQ(b.letter_step(1, 1), 3u);  // A -> B
  EXPECT_EQ(b.letter_step(2, 1), 3u);  // from inside A
  EXPECT_EQ(b.letter_step(3, 1), 5u);
  EXPECT_EQ(b.letter_step(5, 1), 6u);
  EXPECT_EQ(b.letter_step(6, 1), 6u);  // nothing after Q loaded
}

TEST(MediaBrowserLetterStep, Back) {
  Browser b = library_of({"2Pac", "Abba", "Air", "The Beatles", "Bjork",
                          "Cher", "Queen"});
  EXPECT_EQ(b.letter_step(4, -1), 3u);  // inside B: to B's start
  EXPECT_EQ(b.letter_step(3, -1), 1u);  // at B's start: to A's
  EXPECT_EQ(b.letter_step(1, -1), 0u);
  EXPECT_EQ(b.letter_step(0, -1), 0u);
  EXPECT_EQ(b.letter_step(99, -1), 99u);
}

}  // namespace
