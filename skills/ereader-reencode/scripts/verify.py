#!/usr/bin/env python3
"""Check a re-encoded book against its source, page by page.

    python verify.py SOURCE OUTPUT.epub --device era-color [--sheet DIR]
    python verify.py --copied DIR_ON_DISK DIR_ON_READER

Written separately from reencode.py on purpose, and it must stay that way: a
checker that shares the converter's code repeats the converter's mistakes. PDF
references are rendered by poppler or pdfium when present, not by the PyMuPDF
the converter uses. Each check below stands for a defect that really shipped.

Exit code: 0 when every check passes (warnings allowed), 1 otherwise.
"""
import argparse, filecmp, glob, io, os, posixpath, re, shutil, subprocess
import sys, tempfile, unicodedata, zipfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat
except ImportError:
    sys.exit("Pillow is required: pip install pillow")

PANELS = {"era-color": (1264, 1680), "inkpad-color-3": (1404, 1872),
          "era": (1072, 1448)}
GREY_PANELS = {"era"}
MAX_DIFF = 12       # mean grey-level gap, 0-255. Same page: under 7. Wrong page: 40+
DARK = 95           # median page brightness under which text is hard on E Ink
MIN_SHARP = 1.10    # edge strength, output over source at the same size. Plain resize:
                    # 0.95-1.07 on 9 books (p'tits docs, Garfield); with the local
                    # contrast: 1.14-2.04 on 16 (p'tits docs, C'est pas sorcier,
                    # Pomelo, Garfield). Flat cartoon colour gains least.
IMG = re.compile(r"\.(jpe?g|png|gif)$", re.I)


class Epub:
    def __init__(self, path):
        self.z = zipfile.ZipFile(path)
        self.names = set(self.z.namelist())
        box = ET.fromstring(self.z.read("META-INF/container.xml"))
        self.opf = next(e.get("full-path") for e in box.iter()
                        if e.tag.endswith("}rootfile"))
        root, base = ET.fromstring(self.z.read(self.opf)), posixpath.dirname(self.opf)
        self.files = {e.get("id"): self.join(base, e.get("href"))
                      for e in root.iter() if e.tag.endswith("}item")}
        self.spine = [self.files.get(e.get("idref")) for e in root.iter()
                      if e.tag.endswith("}itemref")]

    @staticmethod
    def join(base, href):
        return posixpath.normpath(posixpath.join(base, unquote(href.split("#")[0])))

    def html(self, doc):
        return self.z.read(doc).decode("utf8", "ignore")

    def images(self, doc):
        found = re.findall(r"<(?:img|image)\b[^>]*?(?:src|xlink:href)=\"([^\"]+)\"",
                           self.html(doc))
        return [self.join(posixpath.dirname(doc), h) for h in found]

    def text(self, doc):
        body = re.sub(r"(?s)<(head|style|script)\b.*?</\1>", "", self.html(doc))
        return len(re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", body)))

    def open(self, name):
        im = Image.open(io.BytesIO(self.z.read(name)))
        im.load()
        return im


def render_pdf(path):
    """Low-resolution reference pages, by a renderer the converter does not use."""
    if shutil.which("pdftoppm") and shutil.which("pdfinfo"):
        info = subprocess.run(["pdfinfo", path], check=True, capture_output=True)
        total = int(re.search(rb"Pages:\s+(\d+)", info.stdout)[1])
        tmp, step = tempfile.mkdtemp(), max(1, -(-total // 6))
        try:
            jobs = [subprocess.Popen(["pdftoppm", "-r", "72", "-png", "-f", str(n),
                                      "-l", str(min(n + step - 1, total)), path,
                                      tmp + "/p"], stderr=subprocess.DEVNULL)
                    for n in range(1, total + 1, step)]
            if any([job.wait() for job in jobs]):
                raise RuntimeError("poppler n'a pas pu lire toutes les pages")
            pages = []
            for f in sorted(glob.glob(tmp + "/p-*.png")):
                with Image.open(f) as im:
                    pages.append(im.convert("RGB"))
            return pages, "poppler"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    try:
        import pypdfium2
        doc = pypdfium2.PdfDocument(path)
        return [doc[i].render(scale=1).to_pil().convert("RGB")
                for i in range(len(doc))], "pdfium"
    except ImportError:
        pass
    try:
        import pymupdf
    except ImportError:
        sys.exit("Install poppler, pypdfium2 or pymupdf to verify a PDF")
    return [Image.open(io.BytesIO(p.get_pixmap().tobytes("png"))).convert("RGB")
            for p in pymupdf.open(path)], "pymupdf, le moteur du convertisseur"


def small(im):
    return im.convert("RGB").resize((160, 160), Image.LANCZOS)


def gap(a, b):
    return ImageStat.Stat(ImageChops.difference(a.convert("L"), b.convert("L"))).mean[0]


def chroma(im):
    return ImageStat.Stat(im.convert("HSV")).mean[1]


def check_archive(path, bad):
    with zipfile.ZipFile(path) as z:
        first = z.infolist()[0]
        if first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED:
            bad.append("mimetype absent, compresse ou pas en premiere entree")
        broken = z.testzip()
        if broken:
            bad.append(f"archive abimee : {broken}")


def check_image(im, label, panel, bad):
    if im.width > panel[0] or im.height > panel[1]:
        bad.append(f"{label} deborde de l'ecran : {im.width}x{im.height}")
    if im.format == "JPEG" and im.info.get("progressive"):
        bad.append(f"{label} en JPEG progressif, lent a decoder")


def check_frame(html, size, panel, label, bad):
    """The page the reader fits to its screen: the image itself, or the panel's
    proportions with the image centred. A page the size of a square image is
    pinned to the top of the screen and leaves its whole empty band below."""
    box = re.search(r'viewBox="0 0 (\d+) (\d+)"', html)
    port = re.search(r"width=(\d+),\s*height=(\d+)", html)
    if not box or not port or box.groups() != port.groups():
        bad.append(f"{label} : viewBox et viewport absents ou differents, page mal cadree")
        return
    fw, fh = int(box[1]), int(box[2])
    tag = re.search(r"<image\b[^>]*>", html)
    if not tag:
        bad.append(f"{label} : pas d'element <image> dans la page")
        return
    val = {}
    for k in ("x", "y", "width", "height"):
        m = re.search(rf'\s{k}="(-?\d+)"', tag[0])
        if m:
            val[k] = int(m[1])
    w, h = size
    if (val.get("width"), val.get("height")) != size:
        bad.append(f"{label} : image declaree en {val.get('width')}x{val.get('height')},"
                   f" fichier en {w}x{h}")
    if abs(val.get("x", 0) - (fw - w) / 2) > 1 or abs(val.get("y", 0) - (fh - h) / 2) > 1:
        bad.append(f"{label} : image decentree dans la page")
    if fw > panel[0] or fh > panel[1]:
        bad.append(f"{label} : page {fw}x{fh} plus grande que l'ecran")
    if (fw, fh) != size and abs(fw * panel[1] - fh * panel[0]) > max(panel):
        bad.append(f"{label} : page {fw}x{fh} ni a la taille de l'image"
                   " ni aux proportions de l'ecran")


def edges(im):
    return ImageStat.Stat(im.convert("L").filter(ImageFilter.FIND_EDGES)).mean[0]


def sharpness(pairs):
    """Edge strength of the output over the source brought to the same size by
    the same filter. About 1 for a plain resize; the local contrast that keeps
    words set in colour readable on a Kaleido panel lifts it well above."""
    return (sum(edges(out) for _, out in pairs)
            / max(sum(edges(ref.convert("RGB").resize(out.size, Image.LANCZOS))
                      for ref, out in pairs), 1e-6))


def check_pages(source, book, panel, grey_ok, bad, warn, flat_ok=False):
    """A page-image book: every source page, in order, whole and in colour."""
    if source.lower().endswith(".pdf"):
        refs, engine = render_pdf(source)
        ref_sizes = None
    else:
        src, engine = Epub(source), "images d'origine"
        docs = [d for d in src.spine if d in src.names]
        # The cover may be shown twice; every other image must come through.
        refs = [src.open(n) for d in docs for n in src.images(d) if n in src.names]
        ref_sizes = [r.size for r in refs]
        chars = sum(src.text(d) for d in docs)
        if chars > 1500 * max(len(docs), 1):
            bad.append("roman converti en images : texte perdu")
        elif chars > 500:
            warn.append(f"{chars} caracteres de texte vivant dans la source, "
                        "verifier qu'ils se voient sur les pages")
    out, sizes, full = [], [], {}
    keep = {round(i * (len(book.spine) - 1) / 7) for i in range(8)}
    for n, doc in enumerate(book.spine, 1):
        if doc not in book.names:
            bad.append(f"p. {n} : document absent")
            continue
        pics = book.images(doc)
        if len(pics) != 1 or pics[0] not in book.names:
            bad.append(f"p. {n} : {len(pics)} image(s) au lieu d'une, ou image absente")
            continue
        im, html = book.open(pics[0]), book.html(doc)
        check_image(im, f"p. {n}", panel, bad)
        check_frame(html, im.size, panel, f"p. {n}", bad)
        if len(out) in keep:
            full[len(out)] = im
        out.append(small(im))
        sizes.append(im.size)
    if len(out) != len(refs):
        bad.append(f"{len(out)} pages au lieu de {len(refs)} dans la source")
    small_refs = [small(r) for r in refs]
    gaps = []
    for i, (a, b) in enumerate(zip(out, small_refs)):
        g = gap(a, b)
        gaps.append((g, i))
        near = [gap(a, small_refs[j]) for j in (i - 1, i + 1)
                if 0 <= j < len(small_refs)]
        if near and min(near) + 3 < g:
            bad.append(f"p. {i + 1} : ressemble plus a sa voisine, ordre a verifier")
        elif g > MAX_DIFF:
            bad.append(f"p. {i + 1} : image differente de la source (ecart {g:.0f})")
        rw, rh = refs[i].size
        if abs(rw / rh / (sizes[i][0] / sizes[i][1]) - 1) > 0.02:
            bad.append(f"p. {i + 1} : proportions changees")
        if not grey_ok and chroma(b) > 25 and chroma(a) < chroma(b) / 2:
            bad.append(f"p. {i + 1} : couleur perdue")
        if ref_sizes and sizes[i][0] > ref_sizes[i][0]:
            bad.append(f"p. {i + 1} : image agrandie")
    light = sorted(ImageStat.Stat(p.convert("L")).mean[0] for p in small_refs)
    if light and light[len(light) // 2] < DARK:
        warn.append(f"scan sombre a la source (luminosite {light[len(light) // 2]:.0f}/255),"
                    " textes a verifier sur la liseuse")
    worst = max(gaps, default=(0, 0))
    detail = f"{len(out)} p comparees ({engine}), ecart max {worst[0]:.1f} p. {worst[1] + 1}"
    pairs = [(refs[i], im) for i, im in full.items()
             if i < len(refs) and refs[i].width >= im.width]
    if pairs:
        sharp = sharpness(pairs)
        detail += f", contraste x{sharp:.2f}"
        if sharp < MIN_SHARP and not flat_ok:
            bad.append(f"contraste local absent (x{sharp:.2f}) : les mots en couleur"
                       " palissent sur une dalle Kaleido")
    elif not flat_ok:
        detail += ", contraste non mesure (source plus petite que la page)"
    return detail, list(zip(small_refs, out)), worst[1]


def check_reflow(source, book, panel, bad):
    """A reflowable book: same files, same text, images only made smaller."""
    src = Epub(source)
    files = {n for n in src.names if not n.endswith("/")}
    lost = files - book.names
    if lost:
        bad.append(f"{len(lost)} fichier(s) perdu(s), ex. {sorted(lost)[0]}")
    count = 0
    for n in sorted(files & book.names):
        if not IMG.search(n):
            if src.z.read(n) != book.z.read(n):
                bad.append(f"{n} : contenu modifie")
            continue
        if src.z.read(n) == book.z.read(n):
            continue
        a, b = book.open(n), src.open(n)
        check_image(a, n, panel, bad)
        if gap(small(a), small(b)) > MAX_DIFF:
            bad.append(f"{n} : image differente de la source")
        if a.width > b.width:
            bad.append(f"{n} : image agrandie")
        count += 1
    return f"structure et texte compares, {count} image(s) allegee(s)"


def write_sheet(pairs, worst, title, folder):
    """Source above output for every page, worst page framed, for a human look."""
    os.makedirs(folder, exist_ok=True)
    cols, cell, high = 8, 168, 336
    sheet = Image.new("RGB", (cols * cell, -(-len(pairs) // cols) * high), "white")
    for i, (a, b) in enumerate(pairs):
        x, y = i % cols * cell + 4, i // cols * high + 4
        sheet.paste(a, (x, y))
        sheet.paste(b, (x, y + 163))
        if i == worst:
            ImageDraw.Draw(sheet).rectangle((x - 3, y - 3, x + 162, y + 325),
                                            outline="red", width=3)
    path = os.path.join(folder, f"{title}.png")
    sheet.save(path)
    return path


def verify(source, output, panel, grey_ok, sheet=None, flat_ok=False):
    bad, warn, detail = [], [], ""
    title = os.path.splitext(os.path.basename(output))[0]
    try:
        if filecmp.cmp(source, output, shallow=False):
            detail = "copie identique a la source"
        else:
            check_archive(output, bad)
            book = Epub(output)
            missing = [f for f in book.files.values() if f not in book.names]
            if missing:
                bad.append(f"manifeste : {len(missing)} fichier(s) absent(s)")
            fixed = b"pre-paginated" in book.z.read(book.opf)
            same = (source.lower().endswith(".epub")
                    and Epub(source).opf == book.opf
                    and set(Epub(source).spine) == set(book.spine))
            if fixed and not same:
                detail, pairs, worst = check_pages(source, book, panel, grey_ok, bad,
                                                   warn, flat_ok)
                if sheet and pairs:
                    detail += f", planche {write_sheet(pairs, worst, title, sheet)}"
            elif source.lower().endswith(".pdf"):
                bad.append("un PDF doit donner un EPUB page par page")
            else:
                detail = check_reflow(source, book, panel, bad)
    except Exception as e:          # an unreadable book is a failed book
        bad.append(f"illisible : {type(e).__name__} {str(e)[:80]}")
    print(f"  {'QA KO' if bad else 'QA OK':10s} {title[:44]:46s} {detail}")
    for line in bad[:12]:
        print(f"             ✗ {line}")
    if len(bad) > 12:
        print(f"             ✗ et {len(bad) - 12} autre(s) defaut(s)")
    for line in warn:
        print(f"             ! {line}")
    return not bad


def check_copy(here, there):
    """After copying: every book must be on the reader, byte for byte."""
    for folder in (here, there):
        if not os.path.isdir(folder):
            print(f"  ABSENT     dossier introuvable, liseuse branchee ? {folder}")
            return False
    nfc = lambda s: unicodedata.normalize("NFC", s)
    there_files = {nfc(f): f for f in os.listdir(there)}
    ok, ghosts = True, sum(f.startswith("._") for f in there_files)
    for f in sorted(os.listdir(here)):
        if f.startswith(".") or not f.lower().endswith((".epub", ".pdf")):
            continue
        twin = there_files.get(nfc(f))
        same = twin and filecmp.cmp(os.path.join(here, f),
                                    os.path.join(there, twin), shallow=False)
        ok &= bool(same)
        print(f"  {'identique' if same else 'DIFFERENT' if twin else 'ABSENT':10s} {f}")
    if ghosts:
        print(f"  ! {ghosts} fichier(s) fantome(s) ._* crees par macOS sur la liseuse")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("output")
    ap.add_argument("--device", choices=sorted(PANELS), default="era-color")
    ap.add_argument("--width", type=int)
    ap.add_argument("--height", type=int)
    ap.add_argument("--grey-ok", action="store_true", help="greyscale was asked for")
    ap.add_argument("--flat-ok", action="store_true",
                    help="local contrast was switched off on purpose (--contrast 0)")
    ap.add_argument("--sheet", metavar="DIR", help="write a source/output contact sheet")
    ap.add_argument("--copied", action="store_true",
                    help="compare two folders: the library and the reader")
    a = ap.parse_args()
    if a.copied:
        sys.exit(0 if check_copy(a.source, a.output) else 1)
    w, h = PANELS[a.device]
    ok = verify(a.source, a.output, (a.width or w, a.height or h),
                a.grey_ok or a.device in GREY_PANELS, a.sheet, a.flat_ok)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
