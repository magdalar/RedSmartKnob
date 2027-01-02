// Unit tests for RedSmartKnob/include/media_browser.h: the letters items
// sort under, and stepping between them.

#include "media_browser.h"

#include <string>
#include <vector>

#include "gtest/gtest.h"

namespace {

using redsmartknob::media_browser::Browser;
using redsmartknob::media_browser::clean_letters;
using redsmartknob::media_browser::Letter;
using redsmartknob::media_browser::letter_of;

std::string letters_of(const std::vector<Letter>& letters) {
  std::string out;
  for (const Letter& entry : letters)
    out += entry.letter + std::to_string(entry.start) + " ";
  return out;
}

TEST(MediaBrowserCleanLetters, DropsRunsInsideAnotherLetter) {
  // As found in a real library: MA sorts a few by their own sort names.
  const std::vector<Letter> found = {
      {"#", 0},    {"A", 12},   {"B", 140},  {"Β", 267},  {"B", 268},
      {"C", 282},  {"#", 404},  {"C", 405},  {"D", 414},  {"S", 523},
      {"D", 524},  {"E", 555},  {"T", 1916}, {"C", 1942}, {"T", 1943},
      {"M", 1944}, {"T", 1945}, {"U", 2015}};
  EXPECT_EQ(letters_of(clean_letters(found, 2136)),
            "#0 A12 B140 C282 D414 E555 T1916 U2015 ");
}

TEST(MediaBrowserCleanLetters, KeepsTheAlphabetGoingForward) {
  // Of C (4 items) and B (3), the bigger.
  EXPECT_EQ(
      letters_of(clean_letters({{"A", 0}, {"C", 5}, {"B", 9}, {"D", 12}}, 20)),
      "A0 C5 D12 ");
  EXPECT_EQ(
      letters_of(clean_letters({{"A", 0}, {"C", 5}, {"B", 6}, {"D", 12}}, 20)),
      "A0 B6 D12 ");
  // A wrong first letter doesn't take the rest with it.
  EXPECT_EQ(letters_of(clean_letters(
                {{"W", 0}, {"#", 1}, {"A", 2}, {"B", 3}, {"K", 5}}, 40)),
            "#1 A2 B3 K5 ");
  // Other scripts come after Z.
  EXPECT_EQ(
      letters_of(clean_letters({{"Y", 0}, {"Z", 3}, {"К", 5}, {"М", 8}}, 10)),
      "Y0 Z3 К5 М8 ");
  EXPECT_EQ(letters_of(clean_letters({}, 0)), "");
}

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
  EXPECT_EQ(letter_of("+44"), "#");
  EXPECT_EQ(letter_of(""), "#");
}

TEST(MediaBrowserLetter, LeadingPunctuationDropped) {
  // As MA's sort names: then an article goes too.
  EXPECT_EQ(letter_of("(What's the Story)"), "W");
  EXPECT_EQ(letter_of("\"The Wall\""), "W");
  EXPECT_EQ(letter_of("...And You Will Know Us"), "A");
}

TEST(MediaBrowserLetter, AccentsDropped) {
  EXPECT_EQ(letter_of("Émilie Simon"), "E");
  EXPECT_EQ(letter_of("öhm"), "O");
  EXPECT_EQ(letter_of("Ñu"), "N");
}

TEST(MediaBrowserLetter, OtherScriptsWhole) {
  EXPECT_EQ(letter_of("Кино"), "К");
  EXPECT_EQ(letter_of("ßeta"), "ß");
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
  Browser b = library_of(
      {"2Pac", "Abba", "Air", "The Beatles", "Bjork", "Cher", "Queen"});
  EXPECT_EQ(b.item(3)->letter, "B");
  EXPECT_EQ(b.letter_step(0, 1), 1u);  // # -> A
  EXPECT_EQ(b.letter_step(1, 1), 3u);  // A -> B
  EXPECT_EQ(b.letter_step(2, 1), 3u);  // from inside A
  EXPECT_EQ(b.letter_step(3, 1), 5u);
  EXPECT_EQ(b.letter_step(5, 1), 6u);
  EXPECT_EQ(b.letter_step(6, 1), 6u);  // nothing after Q loaded
}

TEST(MediaBrowserLetterStep, Back) {
  Browser b = library_of(
      {"2Pac", "Abba", "Air", "The Beatles", "Bjork", "Cher", "Queen"});
  EXPECT_EQ(b.letter_step(4, -1), 3u);  // inside B: to B's start
  EXPECT_EQ(b.letter_step(3, -1), 1u);  // at B's start: to A's
  EXPECT_EQ(b.letter_step(1, -1), 0u);
  EXPECT_EQ(b.letter_step(0, -1), 0u);
  EXPECT_EQ(b.letter_step(99, -1), 99u);
}

// A library folder of `count` items titled "<letter><n>", in runs of
// `run` per letter from A, answered as get_library would: pages and letter
// index chunks.
class Library {
 public:
  // How the fake answers MA's letter index (mass_queue.send_command).
  enum class Ma { LETTERS, FAIL, EMPTY, BACKWARDS };

  Library(int count, int run, const char* folder_id = "albums",
          bool ma_index = false)
      : count_(count), run_(run) {
    browser.set_ma_index(ma_index);
    open_folder(folder_id);
  }

  // From MA's root, open the folder.
  void open_folder(const char* folder_id) {
    browser.open_root();
    const auto* request = browser.start_next();
    JsonDocument root;
    root["response"]["title"] = "Library";
    root["response"]["total"] = 1;
    JsonObject folder = root["response"]["items"].add<JsonObject>();
    folder["t"] = "Folder";
    folder["id"] = folder_id;
    folder["e"] = true;
    browser.on_response(request->seq, root.as<JsonObjectConst>());
    browser.open(0);
  }

  std::string title(int i) const {
    return std::string(1, (char)('A' + i / run_)) + std::to_string(i);
  }

  // Answers the call the browser wants next; false if there is none.
  bool answer() {
    const auto* request = browser.start_next();
    if (request == nullptr) return false;
    calls.push_back(*request);
    const int end = std::min(count_, request->offset + request->limit);
    JsonDocument doc;
    if (request->from_ma) {
      if (ma == Ma::FAIL) {
        browser.on_error(request->seq,
                         "Action mass_queue.send_command not found");
        return true;
      }
      JsonArray letters = doc["response"]["m"].to<JsonArray>();
      for (int i = 0; i < count_ && ma != Ma::EMPTY; i += run_) {
        JsonArray entry = letters.add<JsonArray>();
        entry.add(title(i).substr(0, 1));
        entry.add(ma == Ma::BACKWARDS ? count_ - i : i);
      }
    } else if (request->kind == redsmartknob::media_browser::Request::INDEX) {
      std::string last;
      JsonArray letters = doc["response"]["l"].to<JsonArray>();
      for (int i = request->offset; i < end; i++) {
        const std::string letter = title(i).substr(0, 1);
        if (letter == last) continue;
        last = letter;
        JsonArray entry = letters.add<JsonArray>();
        entry.add(letter);
        entry.add(i - request->offset);
      }
      doc["response"]["n"] = std::max(0, end - request->offset);
    } else {
      JsonArray items = doc["response"]["items"].to<JsonArray>();
      for (int i = request->offset; i < end; i++) {
        JsonObject item = items.add<JsonObject>();
        item["t"] = title(i);
        item["id"] = "library://album/" + std::to_string(i);
        item["ty"] = "album";
      }
    }
    browser.on_response(request->seq, doc.as<JsonObjectConst>());
    return true;
  }

  void answer_all() {
    while (answer()) {
    }
  }

  Browser browser;
  std::vector<redsmartknob::media_browser::Request> calls;
  Ma ma = Ma::LETTERS;

 private:
  int count_, run_;
};

TEST(MediaBrowserIndex, LoadsInChunksAfterTheFirstPage) {
  Library lib(2500, 100);  // A0..A99, B100.., up to Y2499
  lib.answer_all();
  const auto* level = lib.browser.top();
  ASSERT_EQ(lib.calls.size(), 4u);  // a page, then 3 index chunks
  EXPECT_EQ(lib.calls[1].kind, redsmartknob::media_browser::Request::INDEX);
  EXPECT_EQ(lib.calls[2].offset, 1000);
  EXPECT_EQ(lib.calls[3].offset, 2000);
  EXPECT_EQ(level->total, 2500);
  ASSERT_EQ(level->letters.size(), 25u);
  EXPECT_EQ(level->letters[1].letter, "B");
  EXPECT_EQ(level->letters[1].start, 100);
  EXPECT_EQ(level->letters[10].start, 1000);  // a chunk's first letter
  EXPECT_EQ(level->letters[24].letter, "Y");
  EXPECT_EQ(level->items.size(), 30u);
}

TEST(MediaBrowserIndex, NoneForOnePage) {
  Library lib(20, 5);
  lib.answer_all();
  EXPECT_EQ(lib.calls.size(), 1u);
  EXPECT_TRUE(lib.browser.top()->letters.empty());
  // Letters come from the loaded items.
  EXPECT_EQ(lib.browser.letter_step(0, 1), 5u);
  EXPECT_EQ(lib.browser.letter_at(7), "B");
}

TEST(MediaBrowserIndex, LetterStepsReachUnloadedItems) {
  Library lib(2500, 100);
  lib.answer_all();
  Browser& b = lib.browser;
  EXPECT_EQ(b.letter_step(0, 1), 100u);
  EXPECT_EQ(b.letter_step(150, 1), 200u);
  EXPECT_EQ(b.letter_step(150, -1), 100u);
  EXPECT_EQ(b.letter_step(100, -1), 0u);
  EXPECT_EQ(b.letter_step(2450, 1), 2450u);  // Y is the last
  EXPECT_EQ(b.letter_at(1234), "M");
}

TEST(MediaBrowserWindow, GoToStartsOverThereAndFillsAbove) {
  Library lib(2500, 100);
  lib.answer_all();
  Browser& b = lib.browser;
  lib.calls.clear();
  EXPECT_TRUE(b.go_to(1200));
  EXPECT_EQ(b.selected(), 1200u);
  EXPECT_EQ(b.item(1200), nullptr);
  EXPECT_TRUE(b.loading());
  lib.answer_all();
  // The page from there, then the one before, for the rows above.
  ASSERT_EQ(lib.calls.size(), 2u);
  EXPECT_EQ(lib.calls[0].offset, 1200);
  EXPECT_TRUE(lib.calls[1].before);
  EXPECT_EQ(lib.calls[1].offset, 1170);
  EXPECT_EQ(lib.calls[1].limit, 30);
  const auto* level = b.top();
  EXPECT_EQ(level->base, 1170);
  EXPECT_EQ(level->end(), 1230);
  EXPECT_EQ(b.item(1200)->title, "M1200");
  EXPECT_EQ(b.item(1169), nullptr);
  EXPECT_EQ(b.selected(), 1200u);
  // Rows stop at the window's edges, until fill loads more.
  EXPECT_EQ(b.select(1100), 1170u);
  EXPECT_TRUE(b.fill());
  lib.answer_all();
  EXPECT_EQ(b.top()->base, 1140);
  EXPECT_EQ(b.select(1229), 1229u);
  EXPECT_TRUE(b.fill());
  lib.answer_all();
  EXPECT_EQ(b.top()->end(), 1260);
  // A loaded item just selects.
  EXPECT_FALSE(b.go_to(1150));
  EXPECT_EQ(b.selected(), 1150u);
}

TEST(MediaBrowserWindow, BeforePageStopsAtTheStart) {
  Library lib(2500, 100);
  lib.answer_all();
  Browser& b = lib.browser;
  b.go_to(10 + 30);  // past the first page: a new window
  lib.calls.clear();
  lib.answer_all();
  EXPECT_EQ(b.top()->base, 10);
  b.select(10);
  EXPECT_TRUE(b.fill());
  lib.answer_all();
  EXPECT_EQ(lib.calls.back().offset, 0);
  EXPECT_EQ(lib.calls.back().limit, 10);
  EXPECT_EQ(b.top()->base, 0);
  EXPECT_FALSE(b.fill(2));  // nothing before 0
}

TEST(MediaBrowserWindow, ReplyForAWindowLeftIsDropped) {
  Library lib(2500, 100);
  lib.answer_all();
  Browser& b = lib.browser;
  b.go_to(1000);
  const auto* request = b.start_next();
  ASSERT_NE(request, nullptr);
  const uint32_t seq = request->seq;
  b.go_to(2000);  // jumped on before the reply came
  JsonDocument doc;
  JsonObject item = doc["response"]["items"].to<JsonArray>().add<JsonObject>();
  item["t"] = "K1000";
  b.on_response(seq, doc.as<JsonObjectConst>());
  EXPECT_TRUE(b.top()->items.empty());
  lib.answer_all();
  EXPECT_EQ(b.item(2000)->title, "U2000");
  EXPECT_TRUE(b.top()->complete == false);
  EXPECT_FALSE(b.go_to(2500));  // past the end
}

TEST(MediaBrowserWindow, EndIsCompleteWithTheTotal) {
  Library lib(2500, 100);
  lib.answer_all();
  Browser& b = lib.browser;
  b.go_to(2470);
  lib.answer_all();
  EXPECT_TRUE(b.top()->complete);
  EXPECT_EQ(b.top()->end(), 2500);
}

namespace mb = redsmartknob::media_browser;

TEST(MediaBrowserMaIndex, OneCallToMusicAssistant) {
  Library lib(2500, 100, "albums", /*ma_index=*/true);
  lib.answer_all();
  const auto* level = lib.browser.top();
  ASSERT_EQ(lib.calls.size(), 2u);  // a page, then MA's letter index
  EXPECT_EQ(lib.calls[1].kind, mb::Request::INDEX);
  EXPECT_TRUE(lib.calls[1].from_ma);
  EXPECT_EQ(mb::ma_index_command(lib.calls[1].id), "music/albums/letter_index");
  ASSERT_EQ(level->letters.size(), 25u);
  EXPECT_EQ(level->letters[1].letter, "B");
  EXPECT_EQ(level->letters[1].start, 100);
  EXPECT_EQ(level->total, -1);  // MA's index has no count
  EXPECT_EQ(lib.browser.letter_step(150, 1), 200u);
  EXPECT_EQ(lib.browser.letter_at(1234), "M");
}

TEST(MediaBrowserMaIndex, FailureFallsBackToNames) {
  Library lib(2500, 100, "tracks", /*ma_index=*/true);
  lib.ma = Library::Ma::FAIL;
  lib.answer_all();
  const auto* level = lib.browser.top();
  // A page, MA's index (failed), then the chunks from the start.
  ASSERT_EQ(lib.calls.size(), 5u);
  EXPECT_TRUE(lib.calls[1].from_ma);
  EXPECT_FALSE(lib.calls[2].from_ma);
  EXPECT_EQ(lib.calls[2].kind, mb::Request::INDEX);
  EXPECT_EQ(lib.calls[2].offset, 0);
  EXPECT_EQ(lib.calls[4].offset, 2000);
  EXPECT_EQ(level->total, 2500);
  EXPECT_EQ(level->letters.size(), 25u);
}

TEST(MediaBrowserMaIndex, UnusableRepliesFallBackToNames) {
  for (Library::Ma ma : {Library::Ma::EMPTY, Library::Ma::BACKWARDS}) {
    Library lib(2500, 100, "artists", /*ma_index=*/true);
    lib.ma = ma;
    lib.answer_all();
    ASSERT_EQ(lib.calls.size(), 5u);
    EXPECT_FALSE(lib.calls[2].from_ma);
    EXPECT_EQ(lib.browser.top()->total, 2500);
    EXPECT_EQ(lib.browser.top()->letters[1].start, 100);
  }
}

TEST(MediaBrowserMaIndex, AfterAFailureNotAgainUntilTheRoot) {
  Library lib(2500, 100, "albums", /*ma_index=*/true);
  lib.ma = Library::Ma::FAIL;
  lib.answer_all();
  lib.calls.clear();
  lib.ma = Library::Ma::LETTERS;
  // Back, and into the folder again: names, MA having failed.
  lib.browser.back();
  lib.browser.open(0);
  lib.answer_all();
  ASSERT_GE(lib.calls.size(), 2u);
  EXPECT_FALSE(lib.calls[1].from_ma);
  // From the root again, MA is asked again.
  lib.calls.clear();
  lib.open_folder("albums");
  lib.answer_all();
  ASSERT_EQ(lib.calls.size(), 2u);  // a page, MA's index
  EXPECT_TRUE(lib.calls[1].from_ma);
}

TEST(MediaBrowserMaIndex, OffOrNoneForTheTypeUsesNames) {
  Library off(2500, 100, "albums", /*ma_index=*/false);
  off.answer_all();
  ASSERT_EQ(off.calls.size(), 4u);
  EXPECT_FALSE(off.calls[1].from_ma);
  // MA has no letter index for playlists.
  Library playlists(2500, 100, "playlists", /*ma_index=*/true);
  playlists.answer_all();
  ASSERT_EQ(playlists.calls.size(), 4u);
  EXPECT_FALSE(playlists.calls[1].from_ma);
  EXPECT_EQ(mb::ma_index_command("playlist"), "");
  EXPECT_EQ(mb::ma_index_command("audiobook"), "");
  EXPECT_EQ(mb::ma_index_command("artist"), "music/artists/letter_index");
  EXPECT_EQ(mb::ma_index_command("track"), "music/tracks/letter_index");
}

TEST(MediaBrowserMaIndex, DataHasTheSortAndTheUser) {
  EXPECT_EQ(mb::ma_index_data(""), "{{ {'sort_field': 'sort_name'} }}");
  EXPECT_EQ(mb::ma_index_data("aidan"),
            "{{ {'sort_field': 'sort_name', 'user': 'aidan'} }}");
  // Quotes and backslashes can't end the string early.
  EXPECT_EQ(mb::ma_index_data("o'neil\\"),
            "{{ {'sort_field': 'sort_name', 'user': 'o\\'neil\\\\'} }}");
}

}  // namespace
