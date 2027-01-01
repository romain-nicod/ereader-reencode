# ereader-reencode

*[Version française](README.fr.md)*

A Claude skill, and the standalone script behind it, that re-encodes
illustrated books so an E Ink reader turns pages without stalling. Comics,
manga, children's albums, illustrated documentaries: the books that make a
reader think for four seconds before showing you anything.

## The thing that is counter-intuitive

**The bottleneck is not file size, it is decode cost per page.** These two pull
in opposite directions, and getting it backwards undoes the whole job.

A source file is small on disk *because it pushes the work onto the reader*. An
Internet Archive scan fits five megapixels into 17 KB, as JPEG 2000, decoded by
wavelet transform, with a separate JBIG2 mask to decode and compose on top. The
compression is spectacular. The price is paid on every page turn, on a device
with a slow processor and no hurry.

So the output of this tool is **often larger on disk and three to ten times
cheaper to display**: baseline JPEG, sized to the panel, one greyscale channel
where the book is actually monochrome, no mask.

Which is why the one thing never to do is re-compress the output to make it
smaller. That puts the problem back.

## Three kinds of book, three treatments

The script decides which is which and prints its verdict before converting,
because confusing them breaks books.

| Verdict | What it is | What happens to it |
|---|---|---|
| `OK` | A page-image book: album, comic, manga | Rebuilt as a fixed-layout EPUB, one image per page |
| `REFLOW` | A reflowable EPUB carrying several images per document | Structure preserved, oversized images shrunk only |
| `TEXTE` | A novel, images under half the file | **Copied verbatim, never re-encoded** |

A novel turned into images loses its text, its search, its dictionary and its
font size control, and gains fifty times its weight. If someone insists their
novel is slow, the cause is somewhere else: text EPUBs are not what stalls an E
Ink reader.

## Two things the panel needs

- **Words set in colour.** Picture documentaries print their keywords in white
  on a pastel ground or in orange on pale yellow: they stand out by hue alone,
  and a Kaleido panel washes hue out. The converter adds local contrast to the
  luminance only, which rims light letters and deepens coloured ones without
  changing the colours (`--contrast 150` by default, `0` to switch it off).
- **Pages centred.** A page whose shape differs from the panel's, such as a
  square documentary on a 3:4 screen, is framed to the panel's proportions with
  the image in the middle, instead of being pinned to the top with the whole
  empty band below.

## Using the script on its own

It needs Pillow, plus PyMuPDF for PDFs. No ImageMagick. poppler is optional:
when it is installed, the check described below uses it to render the source PDF
independently of the converter.

```bash
pip install pillow pymupdf
python skills/ereader-reencode/scripts/reencode.py --list-devices
python skills/ereader-reencode/scripts/reencode.py "book.pdf" --device era-color --out reencoded
```

With metadata, so the device library is readable:

```bash
python skills/ereader-reencode/scripts/reencode.py "book.pdf" \
    --device inkpad-color-3 \
    --title "Mon ballon" --author "Mario Ramos"
```

## Every book is checked against its source

After each conversion, `reencode.py` runs `verify.py`, a separate script that
shares no code with the converter. It compares the output with the source page
by page: page count and order, content, colour, framing, dimensions, JPEG type,
and the local contrast that keeps words set in colour readable.
A novel must come out identical. Each check stands for a defect that really
happened, such as an album cut to 4 pages out of 43.

If a book fails, the command says so and exits with 1. The check cannot be
switched off.

```bash
# also write a contact sheet, source above and output below
python skills/ereader-reencode/scripts/reencode.py "book.pdf" --device era-color --sheet qa
# check a book converted earlier
python skills/ereader-reencode/scripts/verify.py "book.pdf" "reencoded/book.epub" --device era-color
# after copying to the reader, compare the two folders
python skills/ereader-reencode/scripts/verify.py --copied "/library/folder" "/Volumes/READER/folder"
```

It proves the file, not how the page looks on the device.

## Device profiles

Three are built in: the PocketBook Era Color, the Vivlio and PocketBook InkPad
Color 3, and the monochrome PocketBook Era. Any other panel works through
`--width` and `--height`.

The profiles carry the panel's **native black-and-white resolution**, and
[`references/devices.md`](skills/ereader-reencode/references/devices.md)
explains why that figure rather than the colour one, and which specific bug
comes from getting it wrong. A page laid out at 1264 × 1430 once displayed a
quarter of itself, because the reader was working against the colour surface at
half the resolution.

## Installing it as a skill

```bash
cp -R skills/ereader-reencode ~/.claude/skills/
```

Then ask Claude to re-encode a book, or say that a book is slow on your reader,
and it will work out the rest.

## What it cannot do

It cannot fix a bad scan. Crooked pages, missing pages and unreadable text stay
exactly as they were.

## Licence

[CC BY 4.0](LICENSE). Reuse it, adapt it, sell what you build with it. Keep
the credit visible, as [`NOTICE`](NOTICE) explains.
