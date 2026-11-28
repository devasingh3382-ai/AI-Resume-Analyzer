import json
import re
import uuid
from datetime import datetime, timezone
from io import BytesIO
from xml.sax.saxutils import escape

from flask import Blueprint, jsonify, send_file
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from werkzeug.utils import secure_filename

from .auth import api_error, current_user, json_payload, login_required
from .database import get_db


analysis_api = Blueprint("analysis", __name__)

TECHNICAL_SKILLS = (
    "Python", "JavaScript", "TypeScript", "Java", "C#", "C++", "SQL",
    "PostgreSQL", "MySQL", "SQLite", "Flask", "Django", "FastAPI", "React",
    "Vue", "Angular", "Node.js", "AWS", "Azure", "Google Cloud", "Docker",
    "Kubernetes", "Git", "REST API", "HTML", "CSS", "Pandas", "NumPy",
    "scikit-learn", "TensorFlow", "PyTorch", "Excel", "Tableau", "Power BI",
    "Linux", "Redis", "MongoDB", "GraphQL", "CI/CD",
)
JOB_KEYWORDS = (
    "communication", "leadership", "project management", "problem solving",
    "data analysis", "teamwork", "stakeholder management", "agile", "scrum",
    "customer service", "research", "strategic planning", "product management",
    "budgeting", "mentoring", "presentation",
)
ALL_MATCH_KEYWORDS = TECHNICAL_SKILLS + JOB_KEYWORDS
SECTION_PATTERNS = {
    "summary": re.compile(
        r"(?:professional\s+)?summary|(?:professional\s+)?profile|"
        r"career\s+objective|objective",
        re.IGNORECASE,
    ),
    "education": re.compile(
        r"education|academic\s+(?:background|history)|qualifications",
        re.IGNORECASE,
    ),
    "skills": re.compile(
        r"(?:technical\s+)?skills|core\s+competencies|competencies|"
        r"technical\s+competencies|technologies|tools",
        re.IGNORECASE,
    ),
    "projects": re.compile(
        r"(?:personal|academic|selected)?\s*projects|project\s+experience",
        re.IGNORECASE,
    ),
    "experience": re.compile(
        r"(?:work|professional)\s+experience|experience|employment\s+history|"
        r"work\s+history|internships?|internship\s+experience",
        re.IGNORECASE,
    ),
    "certifications": re.compile(
        r"certifications?|certificates|licenses|licences",
        re.IGNORECASE,
    ),
}
SECTION_LABELS = {
    "summary": "Summary / objective",
    "education": "Education",
    "skills": "Technical skills",
    "projects": "Projects",
    "experience": "Experience / internships",
    "certifications": "Certifications",
}
SCORE_MAXIMA = {
    "contact": 10,
    "summary": 10,
    "education": 10,
    "skills": 20,
    "projects": 15,
    "experience": 15,
    "certifications": 5,
    "readability": 15,
}
ACTION_VERBS = re.compile(
    r"\b(achieved|automated|built|created|delivered|designed|developed|"
    r"improved|implemented|increased|launched|led|managed|optimized|reduced|"
    r"resolved|streamlined)\b",
    re.IGNORECASE,
)
QUANTIFIED = re.compile(
    r"(?<!\w)(?:\d+(?:\.\d+)?%|\$\s?\d[\d,]*(?:\.\d+)?|\d+\+?\s*(?:"
    r"users|customers|clients|projects|teams|hours|days|weeks|months|years|"
    r"employees|transactions|requests|reports|products))\b",
    re.IGNORECASE,
)
EMAIL = re.compile(r"\b[^@\s]+@[^@\s]+\.[^@\s]+\b")
PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)(?!\w)")


def _contains_term(text, term):
    pattern = r"(?<![A-Za-z0-9])" + re.escape(term.lower()) + r"(?![A-Za-z0-9])"
    return re.search(pattern, text.lower()) is not None


def extract_terms(text, catalog):
    return [term for term in catalog if _contains_term(text, term)]


def _section_content(text):
    lines = text.splitlines()
    headings = []
    for index, line in enumerate(lines):
        heading = re.sub(r"^\s*(?:#{1,6}\s*|\d+[.)]\s*|[-*]\s*)", "", line).strip()
        heading = re.sub(r"[\s:|]+$", "", heading).strip()
        for key, pattern in SECTION_PATTERNS.items():
            if pattern.fullmatch(heading):
                headings.append((index, key))
                break

    content = {key: [] for key in SECTION_PATTERNS}
    for position, (line_index, key) in enumerate(headings):
        end_index = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        body = "\n".join(lines[line_index + 1:end_index]).strip()
        if body:
            content[key].append(body)
    return {
        key: "\n".join(parts)
        for key, parts in content.items()
    }, {key for _, key in headings}


def _score_item(key, score, feedback):
    maximum = SCORE_MAXIMA[key]
    ratio = score / maximum if maximum else 0
    status = "strong" if ratio >= 0.7 else "partial" if score else "missing"
    return {
        "key": key,
        "label": {
            "contact": "Contact information",
            "readability": "Structure & readability",
        }.get(key, SECTION_LABELS.get(key, key.title())),
        "score": score,
        "maxScore": maximum,
        "status": status,
        "feedback": feedback,
    }


def analyze_resume(text, file_name):
    words = re.findall(r"\b[\w+#.-]+\b", text)
    word_count = len(words)
    section_text, present_sections = _section_content(text)
    skills = extract_terms(text, TECHNICAL_SKILLS)
    experience_text = section_text["experience"]
    project_text = section_text["projects"]
    experience_actions = len(ACTION_VERBS.findall(experience_text))
    experience_outcomes = len(QUANTIFIED.findall(experience_text))
    project_actions = len(ACTION_VERBS.findall(project_text))
    project_outcomes = len(QUANTIFIED.findall(project_text))
    has_email = EMAIL.search(text) is not None
    has_phone = PHONE.search(text) is not None
    summary_words = len(re.findall(r"\b[\w+#.-]+\b", section_text["summary"]))
    education_words = len(re.findall(r"\b[\w+#.-]+\b", section_text["education"]))
    project_words = len(re.findall(r"\b[\w+#.-]+\b", project_text))
    experience_words = len(re.findall(r"\b[\w+#.-]+\b", experience_text))
    certification_words = len(
        re.findall(r"\b[\w+#.-]+\b", section_text["certifications"])
    )

    if "summary" not in present_sections:
        summary_score = 0
        summary_feedback = "No summary or objective heading was detected."
    elif summary_words >= 20:
        summary_score = 10
        summary_feedback = f"A summary/objective section with {summary_words} words was detected."
    elif summary_words >= 8:
        summary_score = 6
        summary_feedback = f"The summary/objective has {summary_words} words; add more role-specific detail."
    elif summary_words:
        summary_score = 3
        summary_feedback = f"The summary/objective is brief ({summary_words} words)."
    else:
        summary_score = 0
        summary_feedback = "The summary/objective heading has no readable content."

    education_score = (
        10 if "education" in present_sections and education_words >= 3
        else 5 if "education" in present_sections and education_words
        else 0
    )
    education_feedback = (
        f"Education heading and {education_words} words detected."
        if education_score
        else "No complete education section was detected."
    )

    skills_score = (
        min(20, len(skills) * 4)
        if "skills" in present_sections
        else 0
    )
    skills_feedback = (
        f"Skills heading detected; {len(skills)} catalog skills found: "
        + (", ".join(skills) if skills else "none recognized")
        + "."
        if "skills" in present_sections
        else "No technical skills heading was detected."
    )

    project_score = (
        (8 if project_words >= 8 else 3 if project_words else 0)
        + (4 if project_actions else 0)
        + (3 if project_outcomes else 0)
        if "projects" in present_sections
        else 0
    )
    project_feedback = (
        f"Projects section has {project_words} words, {project_actions} action verbs, "
        f"and {project_outcomes} measurable outcomes."
        if "projects" in present_sections
        else "No projects heading was detected."
    )

    experience_score = (
        (5 if experience_words >= 5 else 3 if experience_words else 0)
        + (5 if experience_actions else 0)
        + (5 if experience_outcomes else 0)
        if "experience" in present_sections
        else 0
    )
    experience_feedback = (
        f"Experience/internship section has {experience_words} words, "
        f"{experience_actions} action verbs, and {experience_outcomes} measurable outcomes."
        if "experience" in present_sections
        else "No experience, employment, or internship heading was detected."
    )

    certification_score = (
        5 if certification_words >= 2
        else 2 if certification_words
        else 0
    )
    certification_feedback = (
        f"Certification heading has {certification_words} words of content."
        if "certifications" in present_sections
        else "No certifications, certificates, or licenses heading was detected."
    )

    if 100 <= word_count <= 1200:
        length_points = 5
    elif 50 <= word_count < 100 or 1200 < word_count <= 1600:
        length_points = 3
    elif 25 <= word_count < 50 or 1600 < word_count <= 2000:
        length_points = 1
    else:
        length_points = 0
    section_count = len(present_sections)
    organization_points = (
        5 if section_count >= 6
        else 4 if section_count >= 4
        else 2 if section_count >= 2
        else 0
    )
    nonempty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    readable_lines = sum(1 for line in nonempty_lines if len(line) <= 240)
    readable_ratio = readable_lines / len(nonempty_lines) if nonempty_lines else 0
    line_points = (
        5 if len(nonempty_lines) >= 4 and readable_ratio >= 0.8
        else 3 if len(nonempty_lines) >= 3 and readable_ratio >= 0.5
        else 0
    )
    readability_score = length_points + organization_points + line_points
    readability_feedback = (
        f"{word_count} words, {section_count} recognized section headings, "
        f"and {readable_lines} readable lines out of {len(nonempty_lines)}."
    )

    section_scores = [
        _score_item(
            "contact",
            (5 if has_email else 0) + (5 if has_phone else 0),
            "Email and phone detected."
            if has_email and has_phone
            else "Email detected; phone number not found."
            if has_email
            else "Phone number detected; email address not found."
            if has_phone
            else "No email address or phone number detected.",
        ),
        _score_item("summary", summary_score, summary_feedback),
        _score_item("education", education_score, education_feedback),
        _score_item("skills", skills_score, skills_feedback),
        _score_item("projects", project_score, project_feedback),
        _score_item("experience", experience_score, experience_feedback),
        _score_item("certifications", certification_score, certification_feedback),
        _score_item("readability", readability_score, readability_feedback),
    ]
    score = max(1, min(100, sum(item["score"] for item in section_scores)))

    missing_sections = [
        SECTION_LABELS[key]
        for key in SECTION_PATTERNS
        if key not in present_sections
    ]
    strengths = [
        f"{item['label']}: {item['feedback']}"
        for item in section_scores
        if item["score"] >= item["maxScore"] * 0.7
    ]
    weaknesses = [
        f"{item['label']}: {item['feedback']}"
        for item in section_scores
        if item["score"] < item["maxScore"] * 0.7
    ]
    if missing_sections:
        weaknesses.append("Missing sections: " + ", ".join(missing_sections) + ".")

    suggestions = []
    if not has_email or not has_phone:
        missing_contact = []
        if not has_email:
            missing_contact.append("a professional email address")
        if not has_phone:
            missing_contact.append("a phone number")
        suggestions.append("Add " + " and ".join(missing_contact) + " to the contact header.")
    if summary_score < SCORE_MAXIMA["summary"]:
        suggestions.append(
            "Add a concise 2-4 sentence summary or objective naming your target role, "
            "relevant strengths, and one concrete achievement."
        )
    if education_score < SCORE_MAXIMA["education"]:
        suggestions.append(
            "Add an Education section with your qualification, institution, and "
            "graduation year where relevant."
        )
    if skills_score < SCORE_MAXIMA["skills"]:
        suggestions.append(
            "Add a clearly labeled Technical Skills section and list role-relevant "
            "tools you can support with experience."
        )
    if project_score < SCORE_MAXIMA["projects"]:
        suggestions.append(
            "Add selected projects with your contribution, technologies used, and "
            "the outcome; quantify results when accurate."
        )
    if experience_score < SCORE_MAXIMA["experience"]:
        suggestions.append(
            "Describe employment or internships with action-led bullets and specific "
            "results, using numbers only when they are accurate."
        )
    if certification_score < SCORE_MAXIMA["certifications"]:
        suggestions.append(
            "If you hold role-relevant certifications or licenses, list their names "
            "and issuing organizations."
        )
    if word_count < 100:
        suggestions.append(
            "The extracted resume is short; check that all relevant details were "
            "included and that the document text was extracted correctly."
        )
    elif word_count > 1600:
        suggestions.append(
            "Prioritize the most relevant experience and remove repeated or outdated details."
        )
    if readable_ratio < 0.8:
        suggestions.append(
            "Use concise bullets and clear line breaks so experience is easy to scan."
        )
    if not suggestions:
        suggestions.append(
            "Tailor the strongest evidence and skills to each role while keeping every claim accurate."
        )

    return {
        "fileName": file_name,
        "score": score,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "skills": skills,
        "technicalSkills": skills,
        "missingSkills": [],
        "missingKeywords": [],
        "missingSections": missing_sections,
        "sectionScores": section_scores,
        "suggestions": suggestions,
        "wordCount": word_count,
        "scoreMethodology": (
            "Deterministic rule-based score (no randomization or AI), calculated by "
            "adding these components: contact 10 (email 5, phone 5); summary/objective "
            "10 (20+ words 10, 8-19 words 6, 1-7 words 3); education 10 (3+ section "
            "words 10, 1-2 words 5); technical skills 20 (4 per recognized catalog "
            "skill, capped at 20, when a skills heading exists); projects 15 (content "
            "1-7 words 3 or 8+ words 8, action verbs 4, measurable outcomes 3); "
            "experience or internships 15 (content 1-4 words 3 or 5+ words 5, action "
            "verbs 5, measurable outcomes 5); certifications 5 (2+ content words 5, "
            "one word 2); structure and readability 15 (resume length: 100-1200 words "
            "5, 50-99 or 1201-1600 words 3, 25-49 or 1601-2000 words 1; recognized "
            "headings: 6+ gives 5, 4-5 gives 4, 2-3 gives 2; readable lines: at least "
            "4 lines with 80% at 240 characters or fewer gives 5, at least 3 lines "
            "with 50% gives 3). Missing evidence earns 0 for that component. Final "
            "score is the sum clamped to 1-100. This is guidance, not a hiring decision."
        ),
    }


def save_analysis(db, user_id, resume_id, file_name, text):
    analysis_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    result = analyze_resume(text, file_name)
    result.update({"id": analysis_id, "createdAt": created_at})
    db.execute(
        """
        INSERT INTO analysis_results(
            id, user_id, resume_id, score, strengths_json, weaknesses_json,
            technical_skills_json, missing_skills_json, missing_keywords_json,
            suggestions_json, result_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            analysis_id,
            user_id,
            resume_id,
            result["score"],
            json.dumps(result["strengths"]),
            json.dumps(result["weaknesses"]),
            json.dumps(result["technicalSkills"]),
            json.dumps(result["missingSkills"]),
            json.dumps(result["missingKeywords"]),
            json.dumps(result["suggestions"]),
            json.dumps(result),
            created_at,
        ),
    )
    return result


def list_analyses(db, user_id, limit=None):
    query = """
        SELECT a.id, a.score, a.created_at, r.file_name
        FROM analysis_results AS a
        JOIN resumes AS r ON r.id = a.resume_id AND r.user_id = a.user_id
        WHERE a.user_id = ?
        ORDER BY a.created_at DESC, a.rowid DESC
    """
    parameters = [user_id]
    if limit is not None:
        query += " LIMIT ?"
        parameters.append(limit)
    rows = db.execute(query, parameters).fetchall()
    return [
        {
            "id": row["id"],
            "score": row["score"],
            "createdAt": row["created_at"],
            "fileName": row["file_name"],
        }
        for row in rows
    ]


def list_job_matches(db, user_id):
    rows = db.execute(
        """
        SELECT m.id, m.resume_id, m.match_score, m.matching_keywords_json,
               m.missing_keywords_json, m.matching_skills_json,
               m.missing_skills_json, m.suggestions_json, m.summary,
               m.methodology, m.created_at, r.file_name
        FROM job_matches AS m
        JOIN resumes AS r ON r.id = m.resume_id AND r.user_id = m.user_id
        WHERE m.user_id = ?
        ORDER BY m.created_at DESC, m.rowid DESC
        """,
        (user_id,),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "resumeId": row["resume_id"],
            "fileName": row["file_name"],
            "matchScore": row["match_score"],
            "matchingKeywords": json.loads(row["matching_keywords_json"]),
            "missingKeywords": json.loads(row["missing_keywords_json"]),
            "matchingSkills": json.loads(row["matching_skills_json"]),
            "missingSkills": json.loads(row["missing_skills_json"]),
            "suggestions": json.loads(row["suggestions_json"]),
            "summary": row["summary"],
            "matchingMethodology": row["methodology"],
            "createdAt": row["created_at"],
        }
        for row in rows
    ]


@analysis_api.get("/api/dashboard")
@login_required
def dashboard():
    user = current_user()
    db = get_db()
    recent = list_analyses(db, user["id"], limit=5)
    analysis_stats = db.execute(
        """
        SELECT COUNT(*) AS analysis_count,
               CAST(ROUND(AVG(score)) AS INTEGER) AS average_score
        FROM analysis_results
        WHERE user_id = ?
        """,
        (user["id"],),
    ).fetchone()
    job_match_count = db.execute(
        "SELECT COUNT(*) FROM job_matches WHERE user_id = ?",
        (user["id"],),
    ).fetchone()[0]
    return jsonify({
        "user": {"name": user["name"]},
        "stats": {
            "analysisCount": analysis_stats["analysis_count"],
            "averageScore": analysis_stats["average_score"],
            "jobMatchCount": job_match_count,
        },
        "latestAnalysis": recent[0] if recent else None,
        "recentAnalyses": recent,
    })


@analysis_api.get("/api/analyses")
@login_required
def analysis_history():
    user = current_user()
    return jsonify({"analyses": list_analyses(get_db(), user["id"])})


@analysis_api.get("/api/job-matches")
@login_required
def job_match_history():
    user = current_user()
    return jsonify({"jobMatches": list_job_matches(get_db(), user["id"])})


@analysis_api.get("/api/analyses/<analysis_id>")
@login_required
def get_analysis(analysis_id):
    user = current_user()
    row = get_db().execute(
        "SELECT result_json FROM analysis_results WHERE id = ? AND user_id = ?",
        (analysis_id, user["id"]),
    ).fetchone()
    if row is None:
        return api_error("Analysis not found.", 404)
    return jsonify({"analysis": json.loads(row["result_json"])})


def _report_section(story, title, values, heading_style, body_style):
    story.append(Paragraph(escape(title), heading_style))
    if not isinstance(values, list) or not values:
        story.append(Paragraph("None recorded.", body_style))
        story.append(Spacer(1, 3 * mm))
        return
    for value in values:
        story.append(Paragraph(f"- {escape(str(value))}", body_style))
        story.append(Spacer(1, 1.5 * mm))
    story.append(Spacer(1, 2 * mm))


def _build_analysis_report(analysis, score, file_name, job_matches):
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=20,
        leading=25,
        textColor=colors.HexColor("#28365a"),
        alignment=TA_CENTER,
        spaceAfter=8 * mm,
    ))
    styles.add(ParagraphStyle(
        name="ReportHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=17,
        textColor=colors.HexColor("#4c3e8b"),
        spaceBefore=5 * mm,
        spaceAfter=2 * mm,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="ReportBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#263247"),
        splitLongWords=True,
    ))
    styles.add(ParagraphStyle(
        name="ReportSmall",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#596579"),
        splitLongWords=True,
    ))
    styles.add(ParagraphStyle(
        name="ReportScore",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=24,
        leading=30,
        textColor=colors.HexColor("#4c3e8b"),
        alignment=TA_CENTER,
    ))
    body_style = styles["ReportBody"]
    small_style = styles["ReportSmall"]
    story = [
        Paragraph("Resume Analysis Report", styles["ReportTitle"]),
        Paragraph(f"Resume: {escape(file_name)}", body_style),
        Paragraph(
            f"Analysis date: {escape(str(analysis.get('createdAt', 'Unavailable')))}",
            small_style,
        ),
        Spacer(1, 5 * mm),
        Paragraph(f"{int(score)} / 100", styles["ReportScore"]),
        Paragraph("Rule-based resume score", small_style),
        Spacer(1, 2 * mm),
    ]

    section_scores = analysis.get("sectionScores")
    if isinstance(section_scores, list) and section_scores:
        table_rows = [[
            Paragraph("<b>Criterion</b>", small_style),
            Paragraph("<b>Points</b>", small_style),
            Paragraph("<b>Evidence detected</b>", small_style),
        ]]
        for item in section_scores:
            if not isinstance(item, dict):
                continue
            table_rows.append([
                Paragraph(escape(str(item.get("label", "Criterion"))), small_style),
                Paragraph(
                    f"{escape(str(item.get('score', 0)))}/"
                    f"{escape(str(item.get('maxScore', 0)))}",
                    small_style,
                ),
                Paragraph(escape(str(item.get("feedback", ""))), small_style),
            ])
        table = Table(table_rows, colWidths=(40 * mm, 18 * mm, 116 * mm), repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9e7f5")),
            ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#263247")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d7dce5")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.extend([
            Paragraph("Score breakdown", styles["ReportHeading"]),
            table,
        ])

    methodology = analysis.get("scoreMethodology")
    if methodology:
        story.extend([
            Spacer(1, 3 * mm),
            Paragraph(escape(str(methodology)), small_style),
        ])

    _report_section(story, "Strengths", analysis.get("strengths"), styles["ReportHeading"], body_style)
    _report_section(story, "Weaknesses", analysis.get("weaknesses"), styles["ReportHeading"], body_style)
    _report_section(story, "Missing sections", analysis.get("missingSections"), styles["ReportHeading"], body_style)
    _report_section(story, "Improvement suggestions", analysis.get("suggestions"), styles["ReportHeading"], body_style)

    story.append(Paragraph("Job matching results", styles["ReportHeading"]))
    if not job_matches:
        story.append(Paragraph("No saved job matches are available for this resume.", body_style))
    else:
        for match in job_matches:
            story.extend([
                Paragraph(
                    f"Estimated match: {int(match['match_score'])}% - "
                    f"{escape(str(match['created_at']))}",
                    body_style,
                ),
                Paragraph(escape(str(match["summary"])), small_style),
            ])
            for label, column in (
                ("Matching keywords", "matching_keywords_json"),
                ("Matching skills", "matching_skills_json"),
                ("Missing relevant skills", "missing_skills_json"),
                ("Suggestions", "suggestions_json"),
            ):
                values = json.loads(match[column] or "[]")
                if isinstance(values, list) and values:
                    rendered_values = ", ".join(str(value) for value in values)
                    story.append(Paragraph(
                        f"<b>{escape(label)}:</b> {escape(rendered_values)}",
                        small_style,
                    ))
            story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(
            "Job match percentages are text-similarity estimates, not hiring decisions.",
            small_style,
        ))

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=17 * mm,
        bottomMargin=18 * mm,
        title="Resume Analysis Report",
        author="AI Resume Analyzer",
    )
    document.build(story)
    output.seek(0)
    return output


@analysis_api.get("/api/analyses/<analysis_id>/report.pdf")
@login_required
def download_analysis_report(analysis_id):
    user = current_user()
    db = get_db()
    row = db.execute(
        """
        SELECT a.result_json, a.score, a.resume_id, a.created_at, r.file_name
        FROM analysis_results AS a
        JOIN resumes AS r ON r.id = a.resume_id AND r.user_id = a.user_id
        WHERE a.id = ? AND a.user_id = ?
        """,
        (analysis_id, user["id"]),
    ).fetchone()
    if row is None:
        return api_error("Analysis not found.", 404)

    job_matches = db.execute(
        """
        SELECT match_score, matching_keywords_json, matching_skills_json,
               missing_skills_json, suggestions_json, summary, created_at
        FROM job_matches
        WHERE resume_id = ? AND user_id = ?
        ORDER BY created_at DESC, rowid DESC
        """,
        (row["resume_id"], user["id"]),
    ).fetchall()
    analysis = json.loads(row["result_json"])
    pdf = _build_analysis_report(analysis, row["score"], row["file_name"], job_matches)
    resume_name = secure_filename(row["file_name"].rsplit(".", 1)[0]) or "resume"
    return send_file(
        pdf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{resume_name}-analysis-report.pdf",
    )


@analysis_api.post("/api/job-matches")
@login_required
def job_match():
    data = json_payload()
    resume_id = data.get("resumeId")
    description = data.get("jobDescription")
    if not isinstance(resume_id, str) or not resume_id:
        return api_error("Choose a resume to compare.", 400)
    if not isinstance(description, str):
        return api_error("Enter a job description.", 400)
    description = description.strip()
    if not 80 <= len(description) <= 20_000:
        return api_error("Job description must contain between 80 and 20,000 characters.", 400)

    user = current_user()
    resume = get_db().execute(
        "SELECT file_name, extracted_text FROM resumes WHERE id = ? AND user_id = ?",
        (resume_id, user["id"]),
    ).fetchone()
    if resume is None:
        return api_error("Resume not found.", 404)

    resume_text = resume["extracted_text"]
    vectorizer = TfidfVectorizer(
        stop_words="english",
        ngram_range=(1, 2),
        max_features=20_000,
    )
    analyzer = vectorizer.build_analyzer()
    if not analyzer(resume_text) or not analyzer(description):
        return api_error(
            "The resume and job description do not contain enough readable terms to compare.",
            422,
        )
    try:
        tfidf = vectorizer.fit_transform([resume_text, description])
    except ValueError:
        return api_error(
            "The resume and job description do not contain enough readable terms to compare.",
            422,
        )

    similarity = float(cosine_similarity(tfidf[0:1], tfidf[1:2])[0, 0])
    score = round(similarity * 100)
    resume_terms = set(analyzer(resume_text))
    job_terms = set(analyzer(description))
    shared_terms = []
    for term in resume_terms & job_terms:
        feature_index = vectorizer.vocabulary_[term]
        contribution = float(tfidf[0, feature_index] * tfidf[1, feature_index])
        shared_terms.append((contribution, term))
    matching_keywords = [
        term
        for _, term in sorted(shared_terms, key=lambda item: (-item[0], item[1]))[:20]
    ]

    job_skills = extract_terms(description, ALL_MATCH_KEYWORDS)
    matching_skills = [
        skill for skill in job_skills if _contains_term(resume_text, skill)
    ]
    missing_skills = [
        skill for skill in job_skills if skill not in matching_skills
    ]
    suggestions = []
    if missing_skills:
        suggestions.append(
            "The description includes these recognized skills not detected in your resume: "
            + ", ".join(missing_skills[:8])
            + ". If they reflect your real experience, add specific examples; do not claim skills you do not have."
        )
    if score < 30:
        suggestions.append(
            "The estimated text overlap is low. If relevant, tailor your summary, "
            "project descriptions, and experience bullets to the role's terminology."
        )
    elif not missing_skills:
        suggestions.append(
            "Recognized skills from the description appear in your resume. Strengthen "
            "the comparison with concise examples and outcomes tied to the role."
        )
    if not matching_keywords:
        suggestions.append(
            "No meaningful terms are shared after common stop words are removed. "
            "Check that the selected resume and pasted job description are correct."
        )
    match_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    summary = (
        f"Estimated TF-IDF cosine similarity is {score}%, with "
        f"{len(shared_terms)} shared terms ({len(matching_skills)} recognized matching "
        "skills). The response lists up to 20 top shared terms. This is a text "
        "similarity estimate, not a hiring decision."
    )
    methodology = (
        "Estimated match = rounded cosine similarity between L2-normalized TF-IDF "
        "vectors for the extracted resume text and job description, multiplied by 100. "
        "TF-IDF uses unigrams and bigrams with common English stop words removed. "
        "The percentage measures textual similarity, not qualification or hiring "
        "likelihood. Matching and missing skills use the built-in skills/keyword catalog."
    )
    db = get_db()
    db.execute(
        """
        INSERT INTO job_matches(
            id, user_id, resume_id, job_description, match_score,
            matching_keywords_json, missing_keywords_json, matching_skills_json,
            missing_skills_json, suggestions_json, summary, methodology, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            match_id,
            user["id"],
            resume_id,
            description,
            score,
            json.dumps(matching_keywords),
            json.dumps(missing_skills),
            json.dumps(matching_skills),
            json.dumps(missing_skills),
            json.dumps(suggestions),
            summary,
            methodology,
            created_at,
        ),
    )
    db.commit()
    return jsonify({
        "id": match_id,
        "resumeId": resume_id,
        "fileName": resume["file_name"],
        "matchScore": score,
        "matchingKeywords": matching_keywords,
        "matchingSkills": matching_skills,
        "missingSkills": missing_skills,
        "missingKeywords": missing_skills,
        "suggestions": suggestions,
        "summary": summary,
        "matchingMethodology": methodology,
        "createdAt": created_at,
    })
