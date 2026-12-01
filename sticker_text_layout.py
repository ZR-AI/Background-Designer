"""Fit editable side-card wording inside a fixed area."""

from functools import cache, partial
import unicodedata

from PIL import Image, ImageDraw

import sticker_fonts


_CURRENCY_PREFIX = set("¥￥$€£฿₫₽₱₩")
_WORD_CONNECTOR = set(".,:/_+’'-")
_TRAILING_MARK = set("%％")
_OPENING = tuple("（(［[【「『《〈“‘")
_CLOSING = "，。！？：；、…）)］]】」』》〉”’"
_JOINER = "\u200d"
_LEADING_VOWELS = frozenset("\u0e40\u0e41\u0e42\u0e43\u0e44\u0ec0\u0ec1\u0ec2\u0ec3\u0ec4")


def _is_space_word_char(char):
    """Letters from space-delimited scripts (Latin/Vietnamese/Malay/Filipino/Russian) + digits."""
    code = ord(char)
    if char.isdigit():
        return True
    if not char.isalpha():
        return False
    # Exclude CJK, Hangul, Kana, Thai, Lao, Khmer, Myanmar (which wrap without spaces)
    if (
        0x0E00 <= code <= 0x0EFF
        or 0x1000 <= code <= 0x109F
        or 0x1780 <= code <= 0x17FF
        or 0x3040 <= code <= 0x30FF
        or 0x3400 <= code <= 0x9FFF
        or 0xAC00 <= code <= 0xD7AF
        or 0xF900 <= code <= 0xFAFF
    ):
        return False
    return True


def _clusters(text):
    """Keep combining marks, ZWJ sequences, and Thai/Lao leading vowels with their base glyph."""
    cluster = ""
    attach_next = False
    for char in text:
        joint = (
            unicodedata.category(char).startswith("M")
            or char == _JOINER or cluster.endswith(_JOINER)
            or "\U0001f3fb" <= char <= "\U0001f3ff"
            or attach_next
        )
        attach_next = False
        if cluster and not joint:
            yield cluster
            cluster = ""
        cluster += char
        if char in _LEADING_VOWELS:
            attach_next = True
    if cluster:
        yield cluster


def _match_word(line, offset):
    n = len(line)
    pos = offset
    if pos < n and line[pos] in _CURRENCY_PREFIX:
        pos += 1
    start_body = pos
    while pos < n:
        ch = line[pos]
        if _is_space_word_char(ch) or unicodedata.category(ch).startswith("M"):
            pos += 1
            continue
        if ch in _WORD_CONNECTOR and pos > start_body and pos + 1 < n and _is_space_word_char(line[pos + 1]):
            pos += 1
            continue
        break
    if pos == start_body:
        return None
    if pos < n and line[pos] in _TRAILING_MARK:
        pos += 1
    return pos


def _tokens(line):
    clusters = {}
    end = 0
    for cluster in _clusters(line):
        clusters[end] = cluster
        end += len(cluster)
    units = []
    offset = 0
    while offset < len(line):
        word_end = _match_word(line, offset)
        next_offset = word_end if word_end else offset + len(clusters[offset])
        while next_offset < len(line) and next_offset not in clusters:
            next_offset += 1
        unit = line[offset:next_offset]
        offset = next_offset
        if units and (unit in _CLOSING or units[-1].endswith(_OPENING)):
            units[-1] += unit
        else:
            units.append(unit)
    return units


def _wrap(line, width, bbox):
    def fits(value):
        left, _, right, _ = bbox(value.rstrip())
        return right - left <= width

    lines = []
    current = ""
    for token in _tokens(line):
        if token.isspace():
            if current:
                current += token
            continue
        if not fits(current + token):
            if current:
                lines.append(current.rstrip())
                current = ""
            if not fits(token):
                for char in _clusters(token):
                    if not fits(char):
                        return None
                    if not fits(current + char):
                        lines.append(current)
                        current = ""
                    current += char
                continue
        current += token
    lines.append(current.rstrip())
    return lines


def _horizontal(paragraphs, bbox, size, width, height):
    rows = []
    for paragraph in paragraphs:
        wrapped = _wrap(paragraph, width, bbox)
        if wrapped is None:
            return None
        rows.extend(wrapped)

    bounds = [bbox(row) for row in rows]
    glyph_top = min(top for row, (_, top, _, _) in zip(rows, bounds) if row)
    glyph_bottom = max(bottom for row, (_, _, _, bottom) in zip(rows, bounds) if row)
    glyph_height = glyph_bottom - glyph_top
    line_height = max(size, glyph_height)
    gap = max(1, round(size * .12))
    block_height = len(rows) * line_height + (len(rows) - 1) * gap
    if block_height > height:
        return None

    row_origin = (height - block_height + line_height - glyph_height) // 2 - glyph_top
    return [
        (row, (width - right - left) // 2, row_origin + index * (line_height + gap))
        for index, (row, (left, _, right, _)) in enumerate(zip(rows, bounds)) if row
    ]


def _vertical(paragraphs, bbox, size, width, height, *, min_rows=2):
    letters = [list(_clusters(paragraph.strip())) for paragraph in paragraphs]
    bounds = [bbox(char) for line in letters for char in line if not char.isspace()]
    cell_width = max(size, max(right - left for left, _, right, _ in bounds))
    cell_height = max(size, max(bottom - top for _, top, _, bottom in bounds))
    row_gap = max(1, round(size * .08))
    column_gap = max(1, round(size * .14))
    rows = (height + row_gap) // (cell_height + row_gap)
    longest_line = max(map(len, letters))
    if rows < min(min_rows, longest_line):
        return None
    columns = [
        line[index:index + rows]
        for line in letters
        for index in range(0, max(1, len(line)), rows)
    ]
    block_width = len(columns) * cell_width + (len(columns) - 1) * column_gap
    if block_width > width:
        return None

    longest_column = max(map(len, columns))
    block_height = longest_column * cell_height + (longest_column - 1) * row_gap
    top = (height - block_height) // 2
    right = (width + block_width) // 2
    placed = []
    for index, column in enumerate(columns):
        x = right - cell_width - index * (cell_width + column_gap)
        for row, char in enumerate(column):
            left, char_top, char_right, bottom = bbox(char)
            y = top + row * (cell_height + row_gap)
            placed.append((char, x + (cell_width - left - char_right) // 2,
                           y + (cell_height - char_top - bottom) // 2))
    return placed


def fit_mask(text, font_spec, size, *, direction, max_size, padding):
    """Return a fitted grayscale glyph mask and its font size, if text fits."""
    text = text.strip()
    if not text:
        return None
    paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    layout = {"horizontal": _horizontal, "vertical": _vertical}[direction]
    path, index = font_spec
    width, height = size
    lower, upper = 1, min(int(max_size), width, height * 2)
    if direction == "vertical" and len(paragraphs) == 1:
        count = len(list(_clusters(text)))
        # Keep short phrases in one column when the area can give each glyph
        # a legible cell. Longer text may still run into additional columns.
        if 2 <= count <= 4 and height >= count * 14:
            layout = partial(_vertical, min_rows=count)
    best = None
    while lower <= upper:
        candidate = (lower + upper) // 2
        margin = max(0, int(padding(candidate)))
        inner_width, inner_height = width - margin * 2, height - margin * 2
        if min(inner_width, inner_height) <= 0:
            upper = candidate - 1
            continue
        bbox = cache(lambda s, _size=candidate: sticker_fonts.measure_bbox(s, font_spec, _size))
        result = layout(paragraphs, bbox, candidate, inner_width, inner_height)
        if result is None:
            upper = candidate - 1
        else:
            best = candidate, margin, result
            lower = candidate + 1

    if best is None:
        return None
    font_size, margin, placed = best
    mask = Image.new("L", size)
    draw = ImageDraw.Draw(mask)
    for fragment, x, y in placed:
        sticker_fonts.draw_runs(draw, (x + margin, y + margin), fragment, font_spec, font_size, fill=255)
    return (mask, font_size) if mask.getbbox() else None
