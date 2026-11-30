"""Text contrast in a screenshot, as WCAG measures it.

`text_contrast(image, box)` estimates the contrast ratio between a label's
text and what's behind it, from the pixels inside `box` (left, top, right,
bottom), which should fit the label snugly. The background is taken as the
median pixel (text covers a minority of a snug box), and the text as the pixel
furthest from it among the darkest and lightest 1% (at least 3 pixels), which
skips stray pixels and the anti-aliased edges of the glyphs.

WCAG asks for at least 4.5:1 for normal text and 3:1 for large text (about
18pt, or 14pt bold, and up).
"""

from __future__ import annotations

from PIL import Image

AA_NORMAL = 4.5
AA_LARGE = 3.0


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def text_colours(image: Image.Image, box: tuple[int, int, int, int],
                 extreme: float = 0.01) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """(text, background) colours estimated from the pixels in `box`."""
    pixels = list(image.convert("RGB").crop(box).get_flattened_data())
    if not pixels:
        raise ValueError(f"empty box {box}")
    ranked = sorted(pixels, key=relative_luminance)
    background = ranked[len(ranked) // 2]
    n = max(3, int(len(ranked) * extreme))
    darkest, lightest = ranked[n - 1], ranked[-n]
    text = max((darkest, lightest), key=lambda c: contrast_ratio(c, background))
    return text, background


def text_contrast(image: Image.Image, box: tuple[int, int, int, int]) -> float:
    """Estimated contrast ratio of the text in `box` against its background."""
    text, background = text_colours(image, box)
    return contrast_ratio(text, background)


# The controls popup's volume slider at 50%: a point on the filled part, one on
# the empty track, and the page just above it.
SLIDER_FILLED = (110, 270)
SLIDER_TRACK = (250, 270)
SLIDER_PAGE = (110, 256)


def slider_contrast(image: Image.Image) -> tuple[float, float]:
    """(filled part vs page, filled part vs empty track) for the volume slider.

    WCAG asks 3:1 for the parts of a control needed to read it: here, the
    filled part against both what's around it.
    """
    image = image.convert("RGB")
    filled = image.getpixel(SLIDER_FILLED)
    return (contrast_ratio(filled, image.getpixel(SLIDER_PAGE)),
            contrast_ratio(filled, image.getpixel(SLIDER_TRACK)))
