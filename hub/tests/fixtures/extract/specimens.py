"""Draws made-up documents and spoils them the way a phone photo would."""
import io
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

OCRB = Path(__file__).with_name("ocrb10.otf")
SANS = ("DejaVuSans.ttf", "arial.ttf", "LiberationSans-Regular.ttf")


def sans(size: int) -> ImageFont.FreeTypeFont:
    for name in SANS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    raise OSError("No font with French accents found")


def digit(text: str) -> str:
    """Check digit, written apart from the code under test."""
    values = [0 if c == "<" else int(c, 36) for c in text]
    return str(sum(v * w for v, w in zip(values, [7, 3, 1] * 20)) % 10)


def td3(surname, given, number, dob, sex, expiry, country="DZA", optional=""):
    one = f"P<{country}{surname}<<{given}".ljust(44, "<")[:44]
    number, optional = number.ljust(9, "<"), optional.ljust(14, "<")
    a, b, c, d = number + digit(number), dob + digit(dob), expiry + digit(expiry), optional + digit(optional)
    return [one, a + country + b + sex + c + d + digit(a + b + c + d)]


def td1(surname, given, number, dob, sex, expiry, country="DZA", optional1="", optional2=""):
    number = number.ljust(9, "<")
    one = f"ID{country}{number}{digit(number)}{optional1.ljust(15, '<')}"
    b, c, optional2 = dob + digit(dob), expiry + digit(expiry), optional2.ljust(11, "<")
    two = f"{b}{sex}{c}{country}{optional2}"
    return [one, two + digit(one[5:] + b + c + optional2), f"{surname}<<{given}".ljust(30, "<")[:30]]


def td2(surname, given, number, dob, sex, expiry, country="DZA", optional=""):
    number, optional = number.ljust(9, "<"), optional.ljust(7, "<")
    a, b, c = number + digit(number), dob + digit(dob), expiry + digit(expiry)
    return [f"I<{country}{surname}<<{given}".ljust(36, "<")[:36],
            a + country + b + sex + c + optional + digit(a + b + c + optional)]


def paper(width, height, tint=(238, 243, 236)):
    """A page with a faint wavy pattern, as on security paper."""
    page = Image.new("RGB", (width, height), tint)
    draw = ImageDraw.Draw(page)
    darker = tuple(c - 14 for c in tint)
    for offset in range(-height, height, 26):
        draw.line([(x, offset + x * 0.3 + 14 * math.sin(x / 60)) for x in range(0, width, 12)], fill=darker, width=2)
    return page


def draw_mrz(page, lines, left, top, width, gap=1.75):
    size = 10
    while ImageFont.truetype(OCRB, size + 1).getlength(lines[0]) < width:
        size += 1
    font, draw = ImageFont.truetype(OCRB, size), ImageDraw.Draw(page)
    for i, line in enumerate(lines):
        draw.text((left, top + i * size * gap), line, font=font, fill=(25, 25, 30))


def draw_text(page, items, small=19, large=27, ink=(20, 20, 40)):
    """items: (x, y, label, value) with the value under its label, or label=None for a plain line."""
    draw = ImageDraw.Draw(page)
    for x, y, label, value in items:
        if label is None:
            draw.text((x, y), value, font=sans(large), fill=ink)
            continue
        draw.text((x, y), label, font=sans(small), fill=(70, 80, 110))
        if value:
            draw.text((x, y + small + 7), value, font=sans(large), fill=ink)


ARABIC = ("اللقب", "الاسم", "الجنسية", "تاريخ الميلاد", "مكان الميلاد", "تاريخ الإصدار", "تاريخ الانتهاء")


def add_arabic(page, x, tops, value="مثال خيالي"):
    """Arabic labels and values beside the Latin ones, as on real bilingual documents."""
    draw = ImageDraw.Draw(page)
    for label, y in zip(ARABIC, tops):
        draw.text((x, y), label, font=sans(19), fill=(70, 80, 110))
        draw.text((x, y + 25), value, font=sans(27), fill=(20, 20, 40))


def passport(p, mrz=True, printed=None, arabic=False) -> Image.Image:
    """p: dict with surname, given, number, dob, dob_print, ... ; printed overrides what the page shows."""
    v = {**p, **(printed or {})}
    page = paper(1400, 980)
    draw = ImageDraw.Draw(page)
    draw.rectangle((40, 170, 390, 640), fill=(190, 180, 170))
    draw.ellipse((120, 240, 310, 480), fill=(150, 120, 100))
    draw_text(page, [
        (40, 30, None, v.get("title", "République Algérienne Démocratique et Populaire")),
        (440, 110, "Type / Type", "P"), (640, 110, "Code du pays / Country code", v["country"]),
        (1000, 110, "N° du passeport / Passport No", v["number"]),
        (440, 190, "Nom / Surname", v["surname"]),
        (440, 270, "Prénoms / Given names", v["given"]),
        (440, 350, "Nationalité / Nationality", v["nationality"]),
        (440, 430, "Date de naissance / Date of birth", v["dob_print"]),
        (980, 430, "Sexe / Sex", v["sex"]),
        (440, 510, "Lieu de naissance / Place of birth", v["place"]),
        (440, 590, "Date de délivrance / Date of issue", v["issue_print"]),
        (980, 590, "Autorité / Authority", v["authority"]),
        (440, 670, "Date d'expiration / Date of expiry", v["expiry_print"])])
    if arabic:
        add_arabic(page, 780, range(190, 700, 80))
    if mrz:
        draw_mrz(page, p["mrz"], 45, 800, 1300)
    return page


def id_card_front(p) -> Image.Image:
    page = paper(1300, 820, (232, 240, 246))
    draw = ImageDraw.Draw(page)
    draw.rectangle((40, 210, 360, 620), fill=(185, 180, 175))
    draw_text(page, [
        (300, 30, None, "RÉPUBLIQUE ALGÉRIENNE DÉMOCRATIQUE ET POPULAIRE"),
        (430, 90, None, "CARTE NATIONALE D'IDENTITÉ"),
        (420, 190, "N° de la carte", p["number"]),
        (420, 290, "Nom", p["surname"]), (420, 390, "Prénom(s)", p["given"]),
        (420, 490, "Date de naissance", p["dob_print"]), (900, 490, "Sexe", p["sex"]),
        (420, 590, "Lieu de naissance", p["place"]),
        (420, 690, "Date de délivrance", p["issue_print"]), (900, 690, "Date d'expiration", p["expiry_print"])])
    return page


def id_card_back(p) -> Image.Image:
    page = paper(1300, 820, (232, 240, 246))
    draw_text(page, [(60, 60, "Numéro d'identification national", p["nin"]),
                     (60, 180, "Autorité", p["authority"])])
    draw_mrz(page, p["mrz"], 50, 530, 1200)
    return page


def birth_certificate(p, arabic=False) -> Image.Image:
    page = paper(1240, 1700, (247, 246, 240))
    lines = [
        (300, 60, "RÉPUBLIQUE ALGÉRIENNE DÉMOCRATIQUE ET POPULAIRE"),
        (80, 140, f"Wilaya de : {p['wilaya']}"), (80, 190, f"Commune de : {p['commune']}"),
        (430, 280, "EXTRAIT D'ACTE DE NAISSANCE"),
        (80, 380, f"Acte N° : {p['act']}"), (720, 380, f"Année : {p['year']}"),
        (80, 460, f"N° d'identification national : {p['nin']}"),
        (80, 580, f"Nom : {p['surname']}"), (80, 650, f"Prénom(s) : {p['given']}"),
        (80, 720, f"Né(e) le : {p['dob_print']}"), (720, 720, f"à : {p['place']}"),
        (80, 790, f"Sexe : {p['sex_print']}"),
        (80, 860, f"Fils / Fille de : {p['father']}"), (80, 930, f"Et de : {p['mother']}"),
        (80, 1100, "Mentions marginales : néant"),
        (80, 1300, f"Délivré le : {p['issue_print']}"), (720, 1400, "L'officier de l'état civil")]
    draw_text(page, [(x, y, None, text) for x, y, text in lines], large=28)
    if arabic:
        add_arabic(page, 1010, range(560, 1000, 70))
    return page


def marriage_certificate(p) -> Image.Image:
    page = paper(1240, 1700, (247, 246, 240))
    lines = [
        (300, 60, "RÉPUBLIQUE ALGÉRIENNE DÉMOCRATIQUE ET POPULAIRE"),
        (80, 140, f"Wilaya de : {p['wilaya']}"), (80, 190, f"Commune de : {p['commune']}"),
        (430, 280, "EXTRAIT D'ACTE DE MARIAGE"), (80, 380, f"Acte N° : {p['act']}"),
        (80, 480, f"Date du mariage : {p['date_print']}"), (80, 550, f"Lieu du mariage : {p['place']}"),
        (80, 680, f"Nom et prénoms de l'époux : {p['husband']}"), (80, 750, "Né le : 02/02/1980"),
        (80, 880, f"Nom et prénoms de l'épouse : {p['wife']}"), (80, 950, "Née le : 07/11/1984"),
        (80, 1300, f"Délivré le : {p['issue_print']}")]
    draw_text(page, [(x, y, None, text) for x, y, text in lines], large=28)
    return page


def family_book(p) -> Image.Image:
    page = paper(1500, 1050, (240, 236, 226))
    lines = [
        (520, 40, "LIVRET DE FAMILLE"), (80, 110, f"Livret N° : {p['booklet']}"),
        (80, 210, "ÉPOUX"), (80, 280, f"Nom : {p['husband_surname']}"), (80, 350, f"Prénoms : {p['husband_given']}"),
        (80, 420, "Né le : 02/02/1980"),
        (800, 210, "ÉPOUSE"), (800, 280, f"Nom : {p['wife_surname']}"), (800, 350, f"Prénoms : {p['wife_given']}"),
        (800, 420, "Née le : 07/11/1984"),
        (80, 600, f"Mariage célébré le : {p['date_print']}")]
    draw_text(page, [(x, y, None, text) for x, y, text in lines], large=28)
    return page


# --- what a phone does to it -------------------------------------------------

def jpeg(image: Image.Image, quality=85, **options) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=quality, **options)
    return out.getvalue()


def on_table(page: Image.Image, angle=0.0, margin=0.08) -> Image.Image:
    turned = page.convert("RGBA").rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
    border = int(max(turned.size) * margin)
    size = (turned.width + 2 * border, turned.height + 2 * border)
    noise = np.random.default_rng(1).normal(0, 6, (size[1], size[0], 1))
    table = Image.fromarray(np.clip(np.array([112, 84, 60]) + noise, 0, 255).astype("uint8"), "RGB")
    table.paste(turned, (border, border), turned)
    return table


def perspective(image: Image.Image, strength=0.06) -> Image.Image:
    w, h = image.size
    d = strength
    corners = [(w * d, h * d * 0.6), (w * (1 - d * 0.3), 0), (w, h), (0, h * (1 - d * 0.5))]
    a, b = [], []
    for (x, y), (u, v) in zip(corners, [(0, 0), (w, 0), (w, h), (0, h)]):
        a += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        b += [u, v]
    return image.transform((w, h), Image.Transform.PERSPECTIVE, np.linalg.solve(a, b),
                           Image.Resampling.BICUBIC, fillcolor=(112, 84, 60))


def shrink(image: Image.Image, long_side: int) -> Image.Image:
    scale = long_side / max(image.size)
    return image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)


VARIANTS = {
    "clean": on_table,
    "turned 3": lambda p: on_table(p, 3),
    "turned -7": lambda p: on_table(p, -7),
    "turned 90": lambda p: on_table(p).transpose(Image.Transpose.ROTATE_90),
    "turned 180": lambda p: on_table(p).transpose(Image.Transpose.ROTATE_180),
    "turned 270": lambda p: on_table(p).transpose(Image.Transpose.ROTATE_270),
    "blurred": lambda p: on_table(p).filter(ImageFilter.GaussianBlur(2.2)),
    "very blurred": lambda p: on_table(p).filter(ImageFilter.GaussianBlur(4)),
    "dark": lambda p: ImageEnhance.Brightness(on_table(p)).enhance(0.25),
    "low resolution": lambda p: shrink(on_table(p), 900),
    "very low resolution": lambda p: shrink(on_table(p), 640),
    "perspective": lambda p: perspective(on_table(p, 2)),
}


def rough(page: Image.Image, seed: int) -> Image.Image:
    """A random mix of tilt, blur, size, light, glare and noise."""
    rng = np.random.default_rng(seed)
    image = on_table(page, rng.uniform(-6, 6))
    image = perspective(image, rng.uniform(0.01, 0.07))
    image = shrink(image, int(rng.integers(800, 1700)))
    image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.2, 1.9)))
    image = ImageEnhance.Brightness(image).enhance(rng.uniform(0.35, 1.25))
    image = ImageEnhance.Contrast(image).enhance(rng.uniform(0.5, 1.2))
    pixels = np.asarray(image).astype(np.float32)
    y, x = np.mgrid[0:pixels.shape[0], 0:pixels.shape[1]]
    centre = rng.uniform(0.2, 0.8, 2) * pixels.shape[:2]
    glare = 170 * np.exp(-((y - centre[0]) ** 2 + (x - centre[1]) ** 2) / (2 * (0.09 * pixels.shape[1]) ** 2))
    pixels += glare[..., None] * rng.uniform(0, 1) + rng.normal(0, rng.uniform(1, 9), pixels.shape)
    return Image.fromarray(pixels.clip(0, 255).astype("uint8"))


def photo(page: Image.Image, variant="clean", quality=85) -> bytes:
    return jpeg(VARIANTS[variant](page), quality)


# --- invented people ---------------------------------------------------------

ICAO = dict(surname="ERIKSSON", given="ANNA MARIA", number="L898902C3", country="UTO", nationality="UTOPIAN",
            dob_print="12 AUG/AOÛT 1974", sex="F", place="ZENITH", issue_print="16 APR/AVR 2007",
            authority="PASSPORT OFFICE", expiry_print="15 APR/AVR 2012", title="UTOPIA",
            mrz=["P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<",
                 "L898902C36UTO7408122F1204159ZE184226B<<<<<10"])

YACINE = dict(surname="BENSPECIMEN", given="YACINE TESTI", number="209876543", country="DZA",
              nationality="ALGÉRIENNE", dob_print="15/03/1985", sex="M", place="EXEMPLEVILLE",
              issue_print="02/06/2021", authority="DAIRA D'ESSAI", expiry_print="01/06/2031",
              mrz=td3("BENSPECIMEN", "YACINE<TESTI", "209876543", "850315", "M", "310601"))

LINA = dict(surname="OULD-EXEMPLE", given="LINA", number="K14G68E0L", country="DZA", nationality="ALGÉRIENNE",
            dob_print="09/11/2016", sex="F", place="SAINT-FICTIF", issue_print="20/01/2025",
            authority="WILAYA TEST", expiry_print="19/01/2030",
            mrz=td3("OULD<EXEMPLE", "LINA", "K14G68E0L", "161109", "F", "300119"))

CARD = dict(surname="D'ESSAI", given="NOUR IMAGINE", number="112233445", country="DZA", dob_print="27.08.1991",
            sex="F", place="EXEMPLEVILLE", issue_print="14.02.2020", expiry_print="13.02.2030",
            nin="119910123004560712", authority="APC EXEMPLEVILLE",
            mrz=td1("DESSAI", "NOUR<IMAGINE", "112233445", "910827", "F", "300213"))

BIRTH = dict(wilaya="EXEMPLE", commune="SAINT-FICTIF", act="00456", year="1991", nin="119910123004560712",
             surname="D'ESSAI", given="Nour Imagine", dob_print="27 août 1991", place="SAINT-FICTIF",
             sex_print="Féminin", father="Papa Imaginaire", mother="FICTIVE Maman", issue_print="03/02/2025")

MARRIAGE = dict(wilaya="EXEMPLE", commune="SAINT-FICTIF", act="00078", date_print="1er juillet 2009",
                place="SAINT-FICTIF", husband="BENSPECIMEN Yacine Testi", wife="D'ESSAI Nour Imagine",
                issue_print="03/02/2025")

BOOKLET = dict(booklet="004512", husband_surname="BENSPECIMEN", husband_given="Yacine Testi",
               wife_surname="D'ESSAI", wife_given="Nour Imagine", date_print="01/07/2009")
