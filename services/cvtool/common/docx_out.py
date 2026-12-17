"""ATS-safe DOCX builders: plain paragraphs and headings only."""
import io
from dataclasses import dataclass, field

import docx


@dataclass
class Role:
    title: str
    company: str
    dates: str
    bullets: list[str] = field(default_factory=list)


@dataclass
class Degree:
    name: str
    school: str
    dates: str


@dataclass
class StructuredCV:
    name: str
    contact: str
    summary: str
    experience: list[Role]
    education: list[Degree]
    skills: list[str]

    @classmethod
    def from_dict(cls, d: dict) -> "StructuredCV":
        return cls(
            name=d["name"],
            contact=d["contact"],
            summary=d["summary"],
            experience=[Role(**r) for r in d["experience"]],
            education=[Degree(**e) for e in d["education"]],
            skills=list(d["skills"]),
        )


def _to_bytes(document) -> bytes:
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def cv_to_docx(cv: StructuredCV) -> bytes:
    d = docx.Document()
    d.add_paragraph(cv.name, style="Title")
    d.add_paragraph(cv.contact)
    d.add_heading("Summary", level=1)
    d.add_paragraph(cv.summary)
    d.add_heading("Experience", level=1)
    for r in cv.experience:
        d.add_paragraph(f"{r.title}, {r.company} ({r.dates})")
        for b in r.bullets:
            d.add_paragraph(b, style="List Bullet")
    d.add_heading("Education", level=1)
    for e in cv.education:
        d.add_paragraph(f"{e.name}, {e.school} ({e.dates})")
    d.add_heading("Skills", level=1)
    d.add_paragraph(", ".join(cv.skills))
    return _to_bytes(d)


def letter_to_docx(text: str) -> bytes:
    d = docx.Document()
    for block in text.split("\n\n"):
        if block.strip():
            d.add_paragraph(block.strip())
    return _to_bytes(d)
