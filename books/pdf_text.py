import re
from bisect import bisect_left
from dataclasses import dataclass


LINE_BREAK = re.compile(r"\r\n|[\r\n\x85\u2028\u2029]")
LIST_ITEM = re.compile(r"(?:[•◦▪‣*–—-]|\d{1,3}[.)])\s+")


@dataclass
class PdfText:
    source: str
    text: str
    offsets: list[int]

    def rendered_offset(self, source_offset):
        return bisect_left(self.offsets, source_offset)


def reflow_pdf_text(source):
    """Join visual wraps while retaining the PDF positions used by saved highlights."""
    parts = []
    offsets = []
    previous = None
    indent = 0
    for word in re.finditer(r"\S+", source):
        if previous:
            gap = source[previous.end():word.start()]
            breaks = list(LINE_BREAK.finditer(gap))
            separator = " "
            if breaks:
                next_line_start = previous.end() + breaks[-1].end()
                next_indent = len(source[next_line_start:word.start()].expandtabs(4))
                if len(breaks) > 1 or "\u2029" in gap:
                    separator = "\n\n"
                elif "\u2028" in gap or LIST_ITEM.match(source, word.start()):
                    separator = "\n"
                elif (previous.group().endswith(("-", "\u00ad", "\u058a", "\u2010"))
                      and len(previous.group()) > 1 and previous.group()[-2].isalpha()
                      and word.group()[0].isalpha()):
                    parts[-1] = parts[-1][:-1]
                    offsets.pop()
                    separator = ""
                elif next_indent >= indent + 2:
                    separator = "\n\n"
                indent = next_indent
            if separator:
                parts.append(separator)
                offsets.extend([previous.end()] * len(separator))
        else:
            breaks = list(LINE_BREAK.finditer(source, 0, word.start()))
            line_start = breaks[-1].end() if breaks else 0
            indent = len(source[line_start:word.start()].expandtabs(4))

        parts.append(word.group())
        offsets.extend(range(word.start(), word.end()))
        previous = word

    return PdfText(source, "".join(parts), offsets)
