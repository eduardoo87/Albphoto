"""'Album information' PDF that travels with the print files to the lab: who, what, how many, which sizes."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import sizes as sizes_mod
from .profile import LANGUAGES

FONT_DIR = Path(__file__).parent / "models" / "fonts"
INK, MUTED, RULE, ACCENT = colors.HexColor("#1b1f27"), colors.HexColor("#6b7280"), colors.HexColor("#d9dde3"), colors.HexColor("#3d6df0")

# every field the user can tick in the export dialog, in display order
FIELDS = ["created", "album", "customer", "sizes", "count", "files", "specs",
          "photographer", "logo", "phone", "email", "website", "facebook", "instagram", "notes"]

T = {
    "en": dict(title="Album information", created="Created", album="Album", customer="Customer", photographer="Photographer",
               summary="Print summary", size="Print size", prints="Prints", pages="Album pages", total="Total prints",
               files="Files", specs="Print specifications", resolution="Resolution", colour="Colour", format="File format",
               bleed="Bleed", cropmarks="Crop marks", notes="Notes", contact="Contact", phone="Phone", email="Email",
               website="Website", facebook="Facebook", instagram="Instagram", made="Prepared with Albphoto", yes="yes", no="no",
               included="included", excluded="not included", none="none", spread="Spread", page="page", trim="trim size",
               months="January February March April May June July August September October November December".split()),
    "ro": dict(title="Informații album", created="Data creării", album="Album", customer="Client", photographer="Fotograf",
               summary="Sumar tipărire", size="Format", prints="Bucăți", pages="Pagini album", total="Total printuri",
               files="Fișiere", specs="Specificații de tipar", resolution="Rezoluție", colour="Culoare", format="Format fișier",
               bleed="Bleed (surplus)", cropmarks="Semne de tăiere", notes="Observații", contact="Contact", phone="Telefon", email="E-mail",
               website="Site web", facebook="Facebook", instagram="Instagram", made="Realizat cu Albphoto", yes="da", no="nu",
               included="inclus", excluded="neinclus", none="fără", spread="Pagină dublă", page="pagină", trim="format finit",
               months="ianuarie februarie martie aprilie mai iunie iulie august septembrie octombrie noiembrie decembrie".split()),
    "de": dict(title="Albuminformationen", created="Erstellt am", album="Album", customer="Kunde", photographer="Fotograf",
               summary="Druckübersicht", size="Druckformat", prints="Anzahl", pages="Albumseiten", total="Drucke gesamt",
               files="Dateien", specs="Druckspezifikationen", resolution="Auflösung", colour="Farbe", format="Dateiformat",
               bleed="Beschnitt", cropmarks="Schnittmarken", notes="Hinweise", contact="Kontakt", phone="Telefon", email="E-Mail",
               website="Webseite", facebook="Facebook", instagram="Instagram", made="Erstellt mit Albphoto", yes="ja", no="nein",
               included="enthalten", excluded="nicht enthalten", none="keiner", spread="Doppelseite", page="Seite", trim="Endformat",
               months="Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()),
    "fr": dict(title="Informations sur l'album", created="Créé le", album="Album", customer="Client", photographer="Photographe",
               summary="Récapitulatif d'impression", size="Format", prints="Quantité", pages="Pages de l'album", total="Total des tirages",
               files="Fichiers", specs="Spécifications d'impression", resolution="Résolution", colour="Couleur", format="Format de fichier",
               bleed="Fond perdu", cropmarks="Traits de coupe", notes="Remarques", contact="Contact", phone="Téléphone", email="E-mail",
               website="Site web", facebook="Facebook", instagram="Instagram", made="Préparé avec Albphoto", yes="oui", no="non",
               included="inclus", excluded="non inclus", none="aucun", spread="Double page", page="page", trim="format fini",
               months="janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()),
    "es": dict(title="Información del álbum", created="Creado el", album="Álbum", customer="Cliente", photographer="Fotógrafo/a",
               summary="Resumen de impresión", size="Tamaño", prints="Cantidad", pages="Páginas del álbum", total="Total de copias",
               files="Archivos", specs="Especificaciones de impresión", resolution="Resolución", colour="Color", format="Formato de archivo",
               bleed="Sangrado", cropmarks="Marcas de corte", notes="Notas", contact="Contacto", phone="Teléfono", email="Correo electrónico",
               website="Sitio web", facebook="Facebook", instagram="Instagram", made="Preparado con Albphoto", yes="sí", no="no",
               included="incluido", excluded="no incluido", none="ninguno", spread="Doble página", page="página", trim="tamaño final",
               months="enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()),
    "it": dict(title="Informazioni sull'album", created="Creato il", album="Album", customer="Cliente", photographer="Fotografo/a",
               summary="Riepilogo di stampa", size="Formato", prints="Quantità", pages="Pagine dell'album", total="Totale stampe",
               files="File", specs="Specifiche di stampa", resolution="Risoluzione", colour="Colore", format="Formato file",
               bleed="Abbondanza", cropmarks="Crocini di taglio", notes="Note", contact="Contatti", phone="Telefono", email="E-mail",
               website="Sito web", facebook="Facebook", instagram="Instagram", made="Preparato con Albphoto", yes="sì", no="no",
               included="inclusa", excluded="non inclusa", none="nessuno", spread="Doppia pagina", page="pagina", trim="formato finito",
               months="gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()),
    "pt": dict(title="Informações do álbum", created="Criado em", album="Álbum", customer="Cliente", photographer="Fotógrafo/a",
               summary="Resumo de impressão", size="Formato", prints="Quantidade", pages="Páginas do álbum", total="Total de cópias",
               files="Ficheiros", specs="Especificações de impressão", resolution="Resolução", colour="Cor", format="Formato do ficheiro",
               bleed="Sangria", cropmarks="Marcas de corte", notes="Notas", contact="Contacto", phone="Telefone", email="E-mail",
               website="Website", facebook="Facebook", instagram="Instagram", made="Preparado com Albphoto", yes="sim", no="não",
               included="incluída", excluded="não incluída", none="nenhuma", spread="Página dupla", page="página", trim="formato final",
               months="janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()),
    "nl": dict(title="Albuminformatie", created="Aangemaakt op", album="Album", customer="Klant", photographer="Fotograaf",
               summary="Afdrukoverzicht", size="Afdrukformaat", prints="Aantal", pages="Albumpagina's", total="Totaal afdrukken",
               files="Bestanden", specs="Afdrukspecificaties", resolution="Resolutie", colour="Kleur", format="Bestandsformaat",
               bleed="Afloop", cropmarks="Snijtekens", notes="Opmerkingen", contact="Contact", phone="Telefoon", email="E-mail",
               website="Website", facebook="Facebook", instagram="Instagram", made="Gemaakt met Albphoto", yes="ja", no="nee",
               included="inbegrepen", excluded="niet inbegrepen", none="geen", spread="Dubbele pagina", page="pagina", trim="eindformaat",
               months="januari februari maart april mei juni juli augustus september oktober november december".split()),
}
assert set(T) == set(LANGUAGES), "every profile language needs a translation"

_fonts_ready = False


def _register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    pdfmetrics.registerFont(TTFont("Alb", str(FONT_DIR / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("Alb-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("Alb", normal="Alb", bold="Alb-Bold", italic="Alb", boldItalic="Alb-Bold")
    _fonts_ready = True


def fmt_date(d: date, lang: str) -> str:
    return f"{d.day} {T[lang]['months'][d.month - 1]} {d.year}" if lang != "en" else f"{d.day} {T['en']['months'][d.month - 1]} {d.year}"


def _ranges(nums: list[int]) -> str:
    nums = sorted(set(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}–{nums[j]}" if j > i + 1 else f"{nums[i]}, {nums[j]}")
        i = j + 1
    return ", ".join(out)


def size_groups(pages: list[dict], numbers: list[int]) -> list[dict]:
    """Group pages by print size: [{label, w_mm, h_mm, kind, count, numbers}] in order of first appearance."""
    groups: dict[tuple, dict] = {}
    for pg, num in zip(pages, numbers):
        try:
            label = pg.get("print_label") or sizes_mod.get_size(pg["size_id"])["label"]
        except KeyError:
            label = pg.get("print_label") or pg.get("size_id") or "custom"
        kind = pg.get("kind", "page")
        w, h = round(pg["width_mm"], 1), round(pg["height_mm"], 1)
        key = (label, w, h, kind)
        g = groups.setdefault(key, {"label": label, "w_mm": w, "h_mm": h, "kind": kind, "count": 0, "numbers": []})
        g["count"] += 1
        g["numbers"].append(num)
    return list(groups.values())


def _mm(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def _link(url: str, text: str | None = None) -> str:
    href = url if "://" in url or url.startswith("mailto:") or url.startswith("tel:") else "https://" + url
    return f'<a href="{escape(href)}" color="#3d6df0">{escape(text or url)}</a>'


def build_info_pdf(out_path: str, *, album: str, customer: str = "", notes: str = "", created: date | None = None,
                   pages: list[dict], numbers: list[int], files: list[str] | None = None, specs: dict | None = None,
                   profile: dict | None = None, logo_file: str | None = None, include: dict | None = None,
                   language: str | None = None) -> str:
    """Writes the PDF. ``include`` maps FIELDS -> bool (missing = included). Empty values are skipped automatically."""
    _register_fonts()
    prof = profile or {}
    lang = language or prof.get("language") or "en"
    t = T.get(lang, T["en"])
    inc = {k: True for k in FIELDS}
    inc.update(include or {})
    created = created or date.today()

    base = ParagraphStyle("b", fontName="Alb", fontSize=9.5, leading=13.5, textColor=INK, alignment=TA_LEFT)
    small = ParagraphStyle("s", parent=base, fontSize=8, leading=11, textColor=MUTED)
    label = ParagraphStyle("l", parent=base, fontSize=8.5, textColor=MUTED)
    h1 = ParagraphStyle("h1", parent=base, fontName="Alb-Bold", fontSize=20, leading=24)
    h2 = ParagraphStyle("h2", parent=base, fontName="Alb-Bold", fontSize=10.5, leading=14, textColor=ACCENT, spaceBefore=12, spaceAfter=4)
    P = lambda txt, st=base: Paragraph(txt, st)

    story = []
    # header: logo + title, photographer name on the right
    left = []
    if inc["logo"] and logo_file and Path(logo_file).exists():
        from PIL import Image as PILImage
        with PILImage.open(logo_file) as im:
            lw, lh = im.size
        mh = 20 * mm
        k = min(mh / lh, 50 * mm / lw)
        left.append(Image(logo_file, width=lw * k, height=lh * k, hAlign="LEFT"))
    head_right = []
    if inc["photographer"] and prof.get("name"):
        head_right.append(P(f"<b>{escape(prof['name'])}</b>", ParagraphStyle("n", parent=base, fontSize=12, leading=15, alignment=2)))
        head_right.append(P(escape(t["photographer"]), ParagraphStyle("nl", parent=small, alignment=2)))
    contact = []
    if inc["phone"] and prof.get("phone"):
        contact.append((t["phone"], _link("tel:" + prof["phone"].replace(" ", ""), prof["phone"])))
    if inc["email"] and prof.get("email"):
        contact.append((t["email"], _link("mailto:" + prof["email"], prof["email"])))
    if inc["website"] and prof.get("website"):
        contact.append((t["website"], _link(prof["website"])))
    if inc["facebook"] and prof.get("facebook"):
        v = prof["facebook"]
        contact.append((t["facebook"], _link(v if "://" in v or "." in v else f"https://facebook.com/{v.lstrip('@/')}", v)))
    if inc["instagram"] and prof.get("instagram"):
        v = prof["instagram"]
        url = v if "://" in v or "." in v else f"https://instagram.com/{v.lstrip('@/')}"
        shown = v if ("://" in v or "." in v) else "@" + v.lstrip("@/")
        contact.append((t["instagram"], _link(url, shown)))
    right = ParagraphStyle("ct", parent=small, alignment=2, fontSize=8.5, leading=12.5)
    for k, v in contact:
        head_right.append(P(f"<font color='#6b7280'>{escape(k)}:</font> {v}", right))
    head = Table([[left or "", head_right or ""]], colWidths=[90 * mm, 85 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 6 * mm), P(escape(t["title"]), h1), Spacer(1, 2 * mm)]

    # key facts
    rows = []
    if inc["album"] and album:
        rows.append((t["album"], escape(album)))
    if inc["customer"] and customer.strip():
        rows.append((t["customer"], escape(customer.strip())))
    if inc["created"]:
        rows.append((t["created"], escape(fmt_date(created, lang))))
    groups = size_groups(pages, numbers)
    if inc["count"]:
        rows.append((t["total"], f"<b>{len(pages)}</b>"))
    if rows:
        tb = Table([[P(escape(a), label), P(b)] for a, b in rows], colWidths=[42 * mm, 133 * mm])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                                ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(tb)

    # print summary by size
    if inc["sizes"] or inc["count"]:
        story.append(P(escape(t["summary"]), h2))
        header = [P(f"<b>{escape(t['size'])}</b>", label)]
        widths = [62 * mm]
        if inc["count"]:
            header.append(P(f"<b>{escape(t['prints'])}</b>", label))
            widths.append(20 * mm)
        header.append(P(f"<b>{escape(t['pages'])}</b>", label))
        widths.append(175 * mm - sum(widths))
        data = [header]
        for g in groups:
            kind = f" ({t['spread'].lower()})" if g["kind"] == "spread" else ""
            if inc["sizes"]:
                dims = f"{_mm(g['w_mm'])} × {_mm(g['h_mm'])} mm · {_mm(g['w_mm'] / 25.4)} × {_mm(g['h_mm'] / 25.4)} in"
                size_cell = P(f"<b>{escape(g['label'])}</b>{escape(kind)}<br/><font size='8' color='#6b7280'>{escape(dims)}</font>")
            else:
                size_cell = P("–")
            row = [size_cell]
            if inc["count"]:
                row.append(P(f"<b>{g['count']}</b>"))
            row.append(P(escape(_ranges(g["numbers"]))))
            data.append(row)
        tb = Table(data, colWidths=widths, repeatRows=1)
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                                ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(tb)

    # technical specs
    if inc["specs"] and specs:
        story.append(P(escape(t["specs"]), h2))
        sp = []
        if specs.get("dpi"):
            sp.append((t["resolution"], f"{round(specs['dpi'])} dpi" + (f" · {specs['w_px']} × {specs['h_px']} px" if specs.get("w_px") and len(groups) == 1 else "")))
        if specs.get("color_mode"):
            c = "CMYK" if specs["color_mode"] == "cmyk" else "sRGB"
            if specs["color_mode"] == "cmyk" and specs.get("profile"):
                c += f" · {specs['profile']}"
            sp.append((t["colour"], c))
        if specs.get("format"):
            sp.append((t["format"], {"jpeg": "JPEG", "tiff": "TIFF", "png": "PNG", "pdf": "PDF"}.get(specs["format"], specs["format"].upper())))
        if "include_bleed" in specs:
            sp.append((t["bleed"], f"{_mm(specs.get('bleed_mm', 0))} mm {t['included']}" if specs["include_bleed"] and specs.get("bleed_mm") else t["excluded"]))
        if "crop_marks" in specs:
            sp.append((t["cropmarks"], t["yes"] if specs["crop_marks"] else t["no"]))
        tb = Table([[P(escape(a), label), P(escape(b))] for a, b in sp], colWidths=[42 * mm, 133 * mm])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(tb)

    if inc["files"] and files:
        story.append(P(f"{escape(t['files'])} ({len(files)})", h2))
        shown = [escape(Path(f).name) for f in files[:90]]
        if len(files) > len(shown):
            shown.append(f"… +{len(files) - len(shown)}")
        fst = ParagraphStyle("f", parent=base, fontSize=8, leading=11)
        cols = 3 if len(shown) > 6 else 2 if len(shown) > 3 else 1
        per = -(-len(shown) // cols)
        grid = [[P(shown[c * per + r], fst) if c * per + r < len(shown) else "" for c in range(cols)] for r in range(per)]
        ft = Table(grid, colWidths=[175 * mm / cols] * cols)
        ft.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5)]))
        story.append(ft)

    if inc["notes"] and notes.strip():
        story.append(P(escape(t["notes"]), h2))
        story.append(P(escape(notes.strip()).replace("\n", "<br/>")))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(RULE)
        canvas.line(15 * mm, 14 * mm, A4[0] - 15 * mm, 14 * mm)
        canvas.setFont("Alb", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(15 * mm, 9.5 * mm, t["made"])
        canvas.drawRightString(A4[0] - 15 * mm, 9.5 * mm, f"{doc.page}")
        canvas.restoreState()

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(out_path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=20 * mm,
                            title=f"{t['title']} – {album}", author=prof.get("name") or "", creator="Albphoto")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out_path
