// Unit tests for RedSmartKnob/include/media_label_text.h.

#include "media_label_text.h"

#include <string>

#include "gtest/gtest.h"

namespace {

using redsmartknob::media_label_text;

TEST(MediaLabelText, KeepsShortText) {
  EXPECT_EQ(media_label_text(""), "");
  EXPECT_EQ(media_label_text("Blue in Green"), "Blue in Green");
}

TEST(MediaLabelText, CollapsesWhitespace) {
  EXPECT_EQ(media_label_text("a  b\tc\r\nd"), "a b c d");
  EXPECT_EQ(media_label_text("  \n leading"), "leading");
  EXPECT_EQ(media_label_text("trailing \n\t "), "trailing");
  EXPECT_EQ(media_label_text(" \t\r\n "), "");
}

TEST(MediaLabelText, CapsAt80Bytes) {
  EXPECT_EQ(media_label_text(std::string(80, 'x')), std::string(80, 'x'));
  EXPECT_EQ(media_label_text(std::string(81, 'x')), std::string(80, 'x'));
  EXPECT_EQ(media_label_text(std::string(5000, 'x')), std::string(80, 'x'));
}

TEST(MediaLabelText, CountsBytesAfterCollapsing) {
  // 80 letters with runs of spaces between them still fit.
  std::string in;
  for (int i = 0; i < 40; i++) in += "a     ";
  const std::string out = media_label_text(in);
  EXPECT_EQ(out.size(), 79u);  // "a a a ... a": 40 letters, 39 spaces
  EXPECT_EQ(out.back(), 'a');
}

TEST(MediaLabelText, DoesNotCutInsideUtf8) {
  // 79 ASCII bytes, then "é" (2 bytes): it would end at byte 81.
  EXPECT_EQ(media_label_text(std::string(79, 'x') + "\xC3\xA9"),
            std::string(79, 'x'));
  // "é" ending exactly at byte 80 stays.
  EXPECT_EQ(media_label_text(std::string(78, 'x') + "\xC3\xA9" + "yz"),
            std::string(78, 'x') + "\xC3\xA9");
  // A 4-byte character (🎵) across the cap goes whole.
  EXPECT_EQ(media_label_text(std::string(78, 'x') + "\xF0\x9F\x8E\xB5"),
            std::string(78, 'x'));
  // All 3-byte characters: 26 of them make 78 bytes; the 27th would cross.
  std::string kana;
  for (int i = 0; i < 40; i++) kana += "\xE3\x81\x82";  // あ
  EXPECT_EQ(media_label_text(kana).size(), 78u);
}

}  // namespace
