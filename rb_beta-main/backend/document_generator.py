# backend/document_generator.py
import io, base64, re, os
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader
from weasyprint import HTML

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_ALIGN_VERTICAL

# ------------------------------------------------------------
# Helpers (sanitization, minimal HTML -> DOCX runs, safe images)
# ------------------------------------------------------------

# Remove control chars that can crash python-docx
CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')

def _clean(s):
    if s is None:
        return ""
    return CONTROL.sub("", str(s)).strip()

def _add_b64_image(paragraph, b64, width_inches=1.3, name="image.png"):
    """Add a base64 image to a paragraph; skip silently if corrupted."""
    if not b64:
        return
    try:
        if b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        bio = io.BytesIO(base64.b64decode(b64, validate=True))
        bio.name = name  # lets python-docx infer image type
        paragraph.add_run().add_picture(bio, width=Inches(width_inches))
    except Exception:
        # Skip bad/corrupt images instead of crashing generation
        pass

def _inline_html(p, html):
    """Very small subset of inline HTML -> DOCX runs."""
    if not html:
        return
    soup = BeautifulSoup(html, "html.parser")
    for n in soup.contents:
        tag = getattr(n, "name", None)
        if tag == "strong":
            r = p.add_run(n.get_text()); r.bold = True
        elif tag == "em":
            r = p.add_run(n.get_text()); r.italic = True
        elif tag == "br":
            p.add_run().add_break()
        elif tag == "a":
            r = p.add_run(n.get_text()); r.font.underline = True; r.font.color.rgb = RGBColor(0,0,255)
        elif isinstance(n, str):
            p.add_run(n)
        elif getattr(n, "contents", None):
            _inline_html(p, str(n))

# ------------------------------------------------------------
# DOCX GENERATION (returns BytesIO buffer, not a Document)
# ------------------------------------------------------------
def generate_docx_from_data(data: dict) -> io.BytesIO:
    data = data or {}
    doc = Document()

    # -----------------------------
    # Styles
    # -----------------------------
    style = data.get("styleOptions", {}) or {}
    font_name = (style.get("fontFamily", "Calibri").split(",")[0]).strip()
    font_size = style.get("fontSize", 11)
    accent = RGBColor.from_string(style.get("accentColor", "#34495e").lstrip("#"))

    normal = doc.styles["Normal"]
    normal.font.name = font_name
    normal.font.size = Pt(font_size)

    # -----------------------------
    # Header (logo | name+contact | profile) — matches preview
    # -----------------------------
 # ----- Header (logo | name+contact | profile) -----
    sec = doc.sections[0]
    sec.top = sec.bottom = Inches(0.5)
    sec.left = sec.right = Inches(0.5)

    def normalize_cell_para(cell):
        """Use the existing first paragraph (don't remove it), zero out spacing."""
        if not cell.paragraphs:
            cell.add_paragraph()
        p = cell.paragraphs[0]
        pf = p.paragraph_format
        pf.space_before = Pt(0)
        pf.space_after  = Pt(0)
        return p

    table = doc.add_table(rows=1, cols=3)
    table.autofit = False

    usable_width = sec.page_width - sec.left_margin - sec.right_margin
    left_w  = Inches(1.6)
    right_w = Inches(1.6)
    mid_w   = usable_width - left_w - right_w

    table.columns[0].width = left_w
    table.columns[1].width = mid_w
    table.columns[2].width = right_w

    row = table.rows[0]
    left, mid, right = row.cells
    row.height = Inches(1.2)  # give row some height so images have room

    # vertical centering
    for cell in (left, mid, right):
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        normalize_cell_para(cell)

    # Left: PamTen logo
    if data.get("pamtenLogoBase64"):
        lp = normalize_cell_para(left)
        lp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _add_b64_image(lp, data["pamtenLogoBase64"], width_inches=1.0, name="logo.png")

    # Center: name + contacts (centered)
    person = data.get("personal", {}) or {}
    cp_name = normalize_cell_para(mid)
    cp_name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = cp_name.add_run(_clean(person.get("name")))
    r.bold = True
    r.font.size = Pt(28)
    r.font.color.rgb = accent

    # add a second paragraph for contacts
    cp_contacts = mid.add_paragraph()
    cpf = cp_contacts.paragraph_format
    cpf.space_before = Pt(0)
    cpf.space_after  = Pt(0)
    cp_contacts.alignment = WD_ALIGN_PARAGRAPH.CENTER

    parts = []
    if _clean(person.get("email")):    parts.append(_clean(person.get("email")))
    if _clean(person.get("phone")):    parts.append(_clean(person.get("phone")))
    if _clean(person.get("location")): parts.append(_clean(person.get("location")))
    ln = _clean(person.get("linkedin"))
    if ln:
        if "://" not in ln: ln = "https://" + ln
        parts.append(ln)
    legal = _clean(person.get("legalStatus"))
    if legal and legal.lower() != "prefer not to say":
        parts.append(f"Visa Status: {legal}")

    cr = cp_contacts.add_run(" | ".join([p for p in parts if p]))
    cr.font.size = Pt(font_size)
    cr.font.color.rgb = RGBColor(0x4b, 0x55, 0x63)


    # Right: profile picture
    if data.get("profilePicBase64"):
        rp = normalize_cell_para(right)
        rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _add_b64_image(rp, data["profilePicBase64"], width_inches=1.0, name="profile.png")


    # spacer under header
    doc.add_paragraph()

    # -----------------------------
    # Summary
    # -----------------------------
    if data.get("summary"):
        doc.add_heading("Summary", level=2)
        p = doc.add_paragraph()
        _inline_html(p, data.get("summary"))

    # -----------------------------
    # Sections
    # -----------------------------
    for section, hdr in [
        ("experience", "Experience"),
        ("education", "Education"),
        ("skills", "Skills"),
        ("projects", "Projects"),
        ("publications", "Publications"),
        ("certifications", "Certifications"),
    ]:
        items = data.get(section) or []
        if not any(isinstance(x, dict) for x in items) and section != "skills":
            continue

        doc.add_heading(hdr, level=2)

        if section == "skills":
            for s in items:
                p = doc.add_paragraph()
                p.add_run(_clean(s.get("category")) + ": ").bold = True
                p.add_run(_clean(s.get("skills_list")))
            continue

        for it in items:
            if not isinstance(it, dict):
                continue

            p = doc.add_paragraph()

            if section == "experience":
                p.add_run(_clean(it.get("jobTitle"))).bold = True
                p.add_run(
                    f"\n{_clean(it.get('company'))} | {_clean(it.get('dates'))}\n"
                ).italic = True
                _inline_html(p, it.get("description"))

            elif section == "education":
                # Degree (bold)
                p.add_run(_clean(it.get("degree"))).bold = True

                # Institution (italic, same line)
                inst = _clean(it.get("institution"))
                if inst:
                    run_inst = p.add_run(f", {inst}")
                    run_inst.italic = True

                # Date/Graduation year inline after '|'
                grad = _clean(it.get("graduationYear"))
                if grad:
                    p.add_run(" | ").italic = True
                    run_grad = p.add_run(grad)
                    run_grad.italic = True

                # GPA on next line
                gpa = _clean(it.get("gpa"))
                if gpa:
                    p.add_run().add_break()
                    p.add_run(f"GPA: {gpa}").italic = True

                # Achievements (HTML) if any (optional—uncomment to include)
                # ach = _clean(it.get("achievements"))
                # if ach:
                #     p.add_run().add_break()
                #     _inline_html(p, ach)


            elif section == "projects":
                p.add_run(_clean(it.get("title"))).bold = True
                date = _clean(it.get("date"))
                if date:  # only add parentheses if date exists
                    p.add_run(f" ({date})").italic = True
                p.add_run("\n")
                _inline_html(p, it.get("description"))

            elif section == "publications":
                p.add_run(_clean(it.get("title"))).bold = True
                date = _clean(it.get("date"))
                if date:  # only add parentheses if date exists
                    p.add_run(f" ({date})").italic = True
                p.add_run("\n")
                authors = _clean(it.get("authors"))
                journal = _clean(it.get("journal"))
                if authors or journal:
                    p.add_run(f"{authors} - {journal}")


            elif section == "certifications":
                p.add_run(_clean(it.get("name"))).bold = True
                issuer = _clean(it.get("issuer"))
                if it.get("date"):
                    issuer += f" | {_clean(it.get('date'))}"
                p.add_run(f"\n{issuer}").italic = True

    # -----------------------------
    # Serialize to BytesIO
    # -----------------------------
    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    out.name = "resume.docx"
    return out

# ------------------------------------------------------------
# PDF GENERATION (unchanged pipeline you already use)
# ------------------------------------------------------------
def clean_text(text: str) -> str:
    if not text:
        return ""
    cleaned_text = re.sub(r"[ \t]+", " ", text)
    cleaned_text = re.sub(r"\n{2,}", "\n", cleaned_text)
    cleaned_text = "\n".join(line.strip() for line in cleaned_text.split("\n"))
    return cleaned_text.strip()

def generate_pdf_from_data(data):
    data = data or {}
    data["pamtenLogoSrc"] = data.get("pamtenLogoBase64") or None
    data["profilePicSrc"] = data.get("profilePicBase64") or None

    if data.get("skills"):
        for skill in data["skills"]:
            skill["skills_list"] = clean_text(skill.get("skills_list", ""))

    env = Environment(loader=FileSystemLoader(os.path.join(os.path.dirname(__file__), "assets")))
    template = env.get_template("resume_template.html")
    rendered_html = template.render(**data)
    return HTML(string=rendered_html).write_pdf()
