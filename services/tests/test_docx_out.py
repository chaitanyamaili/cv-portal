import io

import docx

from cvtool.common.docx_out import Degree, Role, StructuredCV, cv_to_docx, letter_to_docx

CV = StructuredCV(
    name="Jane Doe",
    contact="jane@example.com | 555-0100",
    summary="Engineer.",
    experience=[Role("Dev", "Acme", "2020-2024", ["Built x", "Ran y"])],
    education=[Degree("BSc", "Uni", "2016-2020")],
    skills=["Python", "SQL"],
)


def _doc():
    return docx.Document(io.BytesIO(cv_to_docx(CV)))


def test_headings_in_order():
    heads = [p.text for p in _doc().paragraphs if p.style.name == "Heading 1"]
    assert heads == ["Summary", "Experience", "Education", "Skills"]


def test_ats_safe():
    d = _doc()
    assert not d.tables
    assert not d.inline_shapes
    for s in d.sections:
        for part in (s.header, s.footer, s.first_page_header, s.first_page_footer):
            assert not any(p.text.strip() for p in part.paragraphs)


def test_bullets_present():
    d = _doc()
    bullets = [p.text for p in d.paragraphs if p.style.name == "List Bullet"]
    for b in CV.experience[0].bullets:
        assert b in bullets


def test_letter_paragraphs():
    d = docx.Document(io.BytesIO(letter_to_docx("a\n\nb")))
    assert [p.text for p in d.paragraphs if p.text.strip()] == ["a", "b"]
