"""
Generates a 5-7 slide executive PowerPoint presentation from the
monthly synthesis JSON produced by the agent.
"""

from pathlib import Path
from datetime import datetime
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.enum.text import PP_ALIGN
from pptx.dml.color import RGBColor


DARK_BG = RGBColor(0x1B, 0x1B, 0x2F)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_GRAY = RGBColor(0xCC, 0xCC, 0xCC)
ACCENT_GREEN = RGBColor(0x2E, 0xCC, 0x71)
ACCENT_AMBER = RGBColor(0xF3, 0x9C, 0x12)
ACCENT_RED = RGBColor(0xE7, 0x4C, 0x3C)
MUTED_BLUE = RGBColor(0x3A, 0x86, 0xD4)

STATUS_COLORS = {
    "GREEN": ACCENT_GREEN,
    "AMBER": ACCENT_AMBER,
    "RED": ACCENT_RED,
}


def _set_slide_bg(slide, color: RGBColor):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_text_box(slide, left, top, width, height, text,
                  font_size=14, bold=False, color=WHITE, alignment=PP_ALIGN.LEFT):
    txBox = slide.shapes.add_textbox(Inches(left), Inches(top),
                                     Inches(width), Inches(height))
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(font_size)
    p.font.bold = bold
    p.font.color.rgb = color
    p.alignment = alignment
    return tf


def _add_bullet_list(slide, left, top, width, height, bullets,
                     font_size=13, color=LIGHT_GRAY):
    txBox = slide.shapes.add_textbox(Inches(left), Inches(top),
                                     Inches(width), Inches(height))
    tf = txBox.text_frame
    tf.word_wrap = True

    for i, bullet in enumerate(bullets):
        if i == 0:
            p = tf.paragraphs[0]
        else:
            p = tf.add_paragraph()
        p.text = bullet
        p.font.size = Pt(font_size)
        p.font.color.rgb = color
        p.space_after = Pt(6)
        p.level = 0


def _add_title_slide(prs, title: str, subtitle: str, status: str):
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    _set_slide_bg(slide, DARK_BG)

    _add_text_box(slide, 0.8, 1.0, 8.4, 1.0, title,
                  font_size=28, bold=True, color=WHITE, alignment=PP_ALIGN.LEFT)

    _add_text_box(slide, 0.8, 2.2, 8.4, 0.6, subtitle,
                  font_size=16, color=LIGHT_GRAY)

    status_color = STATUS_COLORS.get(status.upper(), MUTED_BLUE)
    _add_text_box(slide, 0.8, 3.2, 3.0, 0.6, f"Portfolio Status: {status.upper()}",
                  font_size=18, bold=True, color=status_color)

    date_str = datetime.now().strftime("%B %d, %Y")
    _add_text_box(slide, 0.8, 4.2, 4.0, 0.4, f"Prepared: {date_str}",
                  font_size=11, color=LIGHT_GRAY)


def _add_content_slide(prs, title: str, bullets: list[str],
                       speaker_notes: str = ""):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(slide, DARK_BG)

    _add_text_box(slide, 0.6, 0.3, 8.8, 0.7, title,
                  font_size=22, bold=True, color=WHITE)

    left_line = slide.shapes.add_shape(
        1, Inches(0.6), Inches(1.0), Inches(8.0), Emu(28000)
    )
    left_line.fill.solid()
    left_line.fill.fore_color.rgb = MUTED_BLUE
    left_line.line.fill.background()

    _add_bullet_list(slide, 0.6, 1.2, 8.8, 5.0, bullets,
                     font_size=14, color=LIGHT_GRAY)

    if speaker_notes:
        notes_slide = slide.notes_slide
        notes_slide.notes_text_frame.text = speaker_notes


def generate_presentation(synthesis: dict,
                          output_dir: str = "outputs/monthly") -> str:
    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(5.625)

    title = synthesis.get("title", "Monthly Project Portfolio Health")
    status = synthesis.get("overall_status", "AMBER")
    summary = synthesis.get("executive_summary", "")

    _add_title_slide(prs, title, summary, status)

    slides = synthesis.get("slides", [])
    for slide_data in slides:
        _add_content_slide(
            prs,
            title=slide_data.get("title", ""),
            bullets=slide_data.get("bullets", []),
            speaker_notes=slide_data.get("speaker_notes", ""),
        )

    Path(output_dir).mkdir(parents=True, exist_ok=True)
    date_str = datetime.now().strftime("%Y-%m-%d")
    out_path = Path(output_dir) / f"executive_report_{date_str}.pptx"
    prs.save(str(out_path))
    print(f"  Presentation saved: {out_path}")
    return str(out_path)
