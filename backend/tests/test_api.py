import json
import io
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from unittest.mock import patch
from xml.sax.saxutils import escape

from docx import Document
from PIL import Image, ImageDraw
from pypdf import PdfReader
import pytesseract
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app import create_app
from app.analysis import analyze_resume


class ResumeAnalyzerApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.outbox = []
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "DATABASE": str(Path(self.temporary_directory.name) / "test.sqlite3"),
            "RESUME_STORAGE": str(Path(self.temporary_directory.name) / "uploads"),
            "SMTP_HOST": "smtp.example.test",
            "SMTP_FROM": "resume@example.test",
            "SMTP_USE_TLS": False,
        })
        self.client = self.app.test_client()
        sender = patch("app.auth.send_otp_email", side_effect=self.capture_email)
        sender.start()
        self.addCleanup(sender.stop)

    def capture_email(self, email, code):
        self.outbox.append((email, code))

    def register_verified_user(self, email="alex@example.com"):
        response = self.client.post("/api/auth/register", json={
            "name": "Alex Candidate",
            "email": email,
            "password": "secure-password-123",
        })
        self.assertEqual(response.status_code, 201)
        return email

    @staticmethod
    def docx_bytes(text):
        document = Document()
        for line in text.splitlines():
            document.add_paragraph(line)
        output = io.BytesIO()
        document.save(output)
        return output.getvalue()

    def resume_bytes(self):
        return self.docx_bytes(
            "Alex Candidate\n"
            "alex@example.com | +1 555 123 4567\n"
            "Summary\n"
            "Software developer focused on Python, Flask, SQL, and teamwork.\n"
            "Experience\n"
            "Developed Python services and improved processing time by 30 percent.\n"
            "Managed SQL reports for 12 projects and delivered REST API integrations.\n"
            "Education\n"
            "Bachelor of Science\n"
            "Skills\n"
            "Python, Flask, SQL, Git, Docker, communication, project management\n"
            + ("Built and improved reliable software for customer teams. " * 25)
        )

    @staticmethod
    def rtf_bytes(text):
        body = r"\par ".join(text.splitlines())
        return ("{\\rtf1\\ansi\\deff0 " + body + "}").encode("cp1252")

    @staticmethod
    def odt_bytes(text):
        paragraphs = "".join(
            f"<text:p>{escape(line)}</text:p>"
            for line in text.splitlines()
        )
        xml_content = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content '
            'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "<office:body><office:text>"
            f"{paragraphs}"
            "</office:text></office:body></office:document-content>"
        )
        output = io.BytesIO()
        with ZipFile(output, "w") as archive:
            archive.writestr(
                "mimetype",
                "application/vnd.oasis.opendocument.text",
                compress_type=ZIP_STORED,
            )
            archive.writestr(
                "content.xml",
                xml_content,
                compress_type=ZIP_DEFLATED,
            )
        return output.getvalue()

    @staticmethod
    def image_bytes():
        image = Image.new("RGB", (800, 200), "white")
        ImageDraw.Draw(image).text((20, 20), "Python Flask Resume", fill="black")
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    @classmethod
    def scanned_pdf_bytes(cls):
        output = io.BytesIO()
        document = canvas.Canvas(output, pagesize=(600, 800))
        document.drawImage(
            ImageReader(io.BytesIO(cls.image_bytes())),
            40,
            600,
            width=520,
            height=130,
        )
        document.save()
        return output.getvalue()

    def test_resume_scoring_is_deterministic_and_scores_all_requested_sections(self):
        complete_resume = (
            "Taylor Candidate\n"
            "taylor@example.com | +1 555 123 4567\n"
            "Summary\n"
            "Software engineer with six years of experience building reliable web applications. "
            "Focused on Python services, clear communication, and measurable improvements "
            "for product teams serving global customers.\n"
            "Education\n"
            "Bachelor of Science in Computer Science, North University, 2022\n"
            "Technical Skills\n"
            "Python, JavaScript, SQL, Flask, React, Docker\n"
            "Projects\n"
            "Built a customer reporting dashboard with Python and Flask, reduced generation "
            "time by 30%, and improved access for 40 users.\n"
            "Experience\n"
            "Developed REST API services, automated weekly reports for 12 teams, and "
            "improved delivery time by 20%.\n"
            "Internships\n"
            "Managed a data analysis internship project and delivered useful reports.\n"
            "Certifications\n"
            "AWS Certified Developer\n"
        )
        result = analyze_resume(complete_resume, "taylor.docx")
        repeated_result = analyze_resume(complete_resume, "taylor.docx")

        self.assertEqual(result["score"], 100)
        self.assertEqual(result["score"], repeated_result["score"])
        self.assertEqual(result["sectionScores"], repeated_result["sectionScores"])
        self.assertEqual(sum(item["score"] for item in result["sectionScores"]), 100)
        self.assertEqual(result["missingSections"], [])
        self.assertEqual(
            {item["key"] for item in result["sectionScores"]},
            {
                "contact", "summary", "education", "skills", "projects",
                "experience", "certifications", "readability",
            },
        )
        self.assertTrue(result["scoreMethodology"])

        without_certifications = analyze_resume(
            complete_resume.replace("Certifications\nAWS Certified Developer\n", ""),
            "taylor.docx",
        )
        self.assertEqual(without_certifications["score"], 94)
        self.assertIn("Certifications", without_certifications["missingSections"])
        self.assertTrue(any("certifications" in suggestion.lower() for suggestion in without_certifications["suggestions"]))

    @staticmethod
    def pdf_bytes(text):
        escaped_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped_text}) Tj ET".encode("ascii")
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
            + stream + b"\nendstream",
        ]
        pdf = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for index, obj in enumerate(objects, start=1):
            offsets.append(len(pdf))
            pdf.extend(f"{index} 0 obj\n".encode("ascii") + obj + b"\nendobj\n")
        xref_offset = len(pdf)
        pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
        pdf.extend(b"0000000000 65535 f \n")
        for offset in offsets[1:]:
            pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
        pdf.extend(
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
        )
        return bytes(pdf)

    def test_frontend_and_health_are_served(self):
        with self.client.get("/") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"AI Resume Analyzer", response.data)
        with self.client.get("/main.js") as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/health").json, {"status": "ok"})

    def test_database_schema_and_legacy_analysis_migration_preserve_data(self):
        legacy_path = Path(self.temporary_directory.name) / "legacy.sqlite3"
        result_json = json.dumps({
            "strengths": ["Measured outcomes"],
            "weaknesses": ["No summary"],
            "skills": ["Python"],
            "technicalSkills": ["Python"],
            "missingSkills": [],
            "missingKeywords": [],
            "suggestions": ["Add a summary"],
        })
        with sqlite3.connect(legacy_path) as connection:
            connection.executescript(
                """
                CREATE TABLE users (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL,
                    password_hash TEXT NOT NULL, is_verified INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE resumes (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, file_name TEXT NOT NULL,
                    extracted_text TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE analyses (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, resume_id TEXT NOT NULL,
                    score INTEGER NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE job_matches (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, resume_id TEXT NOT NULL,
                    job_description TEXT NOT NULL, match_score INTEGER NOT NULL,
                    matching_keywords_json TEXT NOT NULL, missing_keywords_json TEXT NOT NULL,
                    suggestions_json TEXT NOT NULL, summary TEXT NOT NULL,
                    methodology TEXT NOT NULL, created_at TEXT NOT NULL
                );
                """
            )
            connection.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
                ("legacy-user", "Legacy User", "legacy@example.com", "hash", 1, "2026-01-01"),
            )
            connection.execute(
                "INSERT INTO resumes VALUES (?, ?, ?, ?, ?)",
                ("legacy-resume", "legacy-user", "legacy.docx", "Python experience", "2026-01-01"),
            )
            connection.execute(
                """
                INSERT INTO job_matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "legacy-match", "legacy-user", "legacy-resume",
                    "A legacy job description.", 60, '["Python"]', '["SQL"]',
                    '["Add SQL evidence."]', "Legacy match", "Legacy method", "2026-01-01",
                ),
            )
            connection.execute(
                "INSERT INTO analyses VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "legacy-analysis", "legacy-user", "legacy-resume", 70,
                    result_json, "2026-01-01",
                ),
            )
        connection.close()

        migrated_app = create_app({
            "TESTING": True,
            "SECRET_KEY": "migration-test-secret",
            "DATABASE": str(legacy_path),
        })
        with migrated_app.app_context():
            from app.database import get_db

            db = get_db()
            tables = {
                row["name"]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertIn("analysis_results", tables)
            self.assertIn("job_matches", tables)
            job_match_columns = {
                row["name"] for row in db.execute("PRAGMA table_info(job_matches)")
            }
            self.assertIn("matching_skills_json", job_match_columns)
            self.assertIn("missing_skills_json", job_match_columns)
            legacy_match = db.execute(
                """
                SELECT job_description, match_score, matching_keywords_json,
                       matching_skills_json, missing_skills_json
                FROM job_matches WHERE id = ?
                """,
                ("legacy-match",),
            ).fetchone()
            self.assertEqual(legacy_match["job_description"], "A legacy job description.")
            self.assertEqual(legacy_match["match_score"], 60)
            self.assertEqual(json.loads(legacy_match["matching_keywords_json"]), ["Python"])
            self.assertEqual(json.loads(legacy_match["matching_skills_json"]), [])
            self.assertEqual(json.loads(legacy_match["missing_skills_json"]), [])
            self.assertIn(
                "storage_key",
                {
                    row["name"]
                    for row in db.execute("PRAGMA table_info(resumes)")
                },
            )
            migrated = db.execute(
                """
                SELECT id, score, strengths_json, suggestions_json
                FROM analysis_results WHERE id = ?
                """,
                ("legacy-analysis",),
            ).fetchone()
            self.assertEqual(migrated["score"], 70)
            self.assertEqual(json.loads(migrated["strengths_json"]), ["Measured outcomes"])
            self.assertEqual(json.loads(migrated["suggestions_json"]), ["Add a summary"])
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                1,
            )

    def test_authentication_otp_and_profile_endpoints(self):
        invalid = self.client.post("/api/auth/register", json={
            "name": "A",
            "email": "not-an-email",
            "password": "short",
        })
        self.assertEqual(invalid.status_code, 400)

        response = self.client.post("/api/auth/register", json={
            "name": "Alex Candidate",
            "email": "alex@example.com",
            "password": "secure-password-123",
        })
        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.json["requiresOtp"])
        self.assertNotIn("otp", response.json)

        wrong_password = self.client.post("/api/auth/login", json={
            "email": "alex@example.com",
            "password": "incorrect-password",
        })
        self.assertEqual(wrong_password.status_code, 401)
        login = self.client.post("/api/auth/login", json={
            "email": "alex@example.com",
            "password": "secure-password-123",
        })
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.get("/api/profile").json["profile"]["email"], "alex@example.com")

        updated = self.client.put("/api/profile", json={
            "name": "Alex Updated",
            "email": "alex@example.com",
        })
        self.assertEqual(updated.status_code, 200)
        changed_email = self.client.put("/api/profile", json={
            "name": "Alex Updated",
            "email": "other@example.com",
        })
        self.assertEqual(changed_email.status_code, 400)

        logout = self.client.post("/api/auth/logout")
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(self.client.get("/api/profile").status_code, 401)

    def test_resume_analysis_dashboard_history_and_job_match(self):
        self.register_verified_user()
        docx_content = self.resume_bytes()
        upload = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(docx_content), "alex-resume.docx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(upload.status_code, 201)
        analysis_id = upload.json["id"]
        result = upload.json["analysis"]
        self.assertGreaterEqual(result["score"], 1)
        self.assertLessEqual(result["score"], 100)
        self.assertIn("Python", result["technicalSkills"])
        self.assertIn("scoreMethodology", result)
        self.assertIn("sectionScores", result)
        self.assertIn("missingSections", result)
        self.assertEqual(result["missingSkills"], [])
        with self.app.app_context():
            from app.database import get_db

            stored_resume = get_db().execute(
                """
                SELECT r.user_id, r.extracted_text, r.storage_key
                FROM resumes AS r
                JOIN analysis_results AS a ON a.resume_id = r.id
                WHERE a.id = ?
                """,
                (analysis_id,),
            ).fetchone()
            stored_docx = Path(self.app.config["RESUME_STORAGE"]) / stored_resume["storage_key"]
            user_id = get_db().execute(
                "SELECT id FROM users WHERE email = ?",
                ("alex@example.com",),
            ).fetchone()["id"]
            self.assertEqual(stored_resume["user_id"], user_id)
            self.assertIn("Software developer", stored_resume["extracted_text"])
            self.assertEqual(stored_docx.read_bytes(), docx_content)
            self.assertEqual(self.client.get(f"/{stored_resume['storage_key']}").status_code, 404)
        self.assertIn("analysis", self.client.get(f"/api/analyses/{analysis_id}").json)
        with self.app.app_context():
            from app.database import get_db

            stored_result = get_db().execute(
                """
                SELECT score, strengths_json, weaknesses_json, suggestions_json,
                       result_json
                FROM analysis_results WHERE id = ?
                """,
                (analysis_id,),
            ).fetchone()
            self.assertEqual(stored_result["score"], result["score"])
            self.assertEqual(json.loads(stored_result["strengths_json"]), result["strengths"])
            self.assertEqual(json.loads(stored_result["weaknesses_json"]), result["weaknesses"])
            self.assertEqual(json.loads(stored_result["suggestions_json"]), result["suggestions"])
            persisted_result = json.loads(stored_result["result_json"])
            self.assertEqual(persisted_result["sectionScores"], result["sectionScores"])
            self.assertEqual(persisted_result["missingSections"], result["missingSections"])

        other_client = self.app.test_client()
        other_client.post("/api/auth/register", json={
            "name": "Other Candidate",
            "email": "other@example.com",
            "password": "another-secure-password",
        })
        self.assertEqual(other_client.get(f"/api/analyses/{analysis_id}").status_code, 404)

        resumes = self.client.get("/api/resumes").json["resumes"]
        self.assertEqual(resumes[0]["fileName"], "alex-resume.docx")
        history = self.client.get("/api/analyses").json["analyses"]
        self.assertEqual(history[0]["id"], analysis_id)
        dashboard = self.client.get("/api/dashboard").json
        self.assertEqual(dashboard["latestAnalysis"]["id"], analysis_id)
        self.assertEqual(dashboard["recentAnalyses"][0]["fileName"], "alex-resume.docx")
        self.assertEqual(dashboard["user"]["name"], "Alex Candidate")
        self.assertEqual(dashboard["stats"]["analysisCount"], 1)
        self.assertEqual(dashboard["stats"]["averageScore"], result["score"])
        self.assertEqual(dashboard["stats"]["jobMatchCount"], 0)

        self.assertEqual(other_client.get("/api/dashboard").json["stats"]["analysisCount"], 0)
        self.assertEqual(other_client.get("/api/analyses").json["analyses"], [])
        self.assertEqual(other_client.get("/api/job-matches").json["jobMatches"], [])
        self.assertEqual(other_client.get(f"/api/analyses/{analysis_id}").status_code, 404)

        description = (
            "We need a Python and Flask developer with SQL experience, strong teamwork, "
            "communication, and project management skills to build reliable services."
        )
        match = self.client.post("/api/job-matches", json={
            "resumeId": resumes[0]["id"],
            "jobDescription": description,
        })
        self.assertEqual(match.status_code, 200)
        self.assertGreaterEqual(match.json["matchScore"], 0)
        self.assertLessEqual(match.json["matchScore"], 100)
        self.assertIn("matchingMethodology", match.json)
        self.assertIn("TF-IDF", match.json["matchingMethodology"])
        self.assertIn("estimate", match.json["summary"])
        self.assertTrue(match.json["matchingKeywords"])
        self.assertIn("Python", match.json["matchingSkills"])
        self.assertEqual(match.json["missingKeywords"], [])
        with self.app.app_context():
            from app.database import get_db

            resume_text = get_db().execute(
                "SELECT extracted_text FROM resumes WHERE id = ?",
                (resumes[0]["id"],),
            ).fetchone()["extracted_text"]
            tfidf = TfidfVectorizer(
                stop_words="english",
                ngram_range=(1, 2),
                max_features=20_000,
            ).fit_transform([resume_text, description])
            expected_score = round(float(cosine_similarity(tfidf[0:1], tfidf[1:2])[0, 0]) * 100)
            self.assertEqual(match.json["matchScore"], expected_score)

            stored_match = get_db().execute(
                """
                SELECT job_description, match_score, matching_keywords_json,
                       missing_keywords_json, matching_skills_json,
                       missing_skills_json, suggestions_json, methodology
                FROM job_matches WHERE id = ?
                """,
                (match.json["id"],),
            ).fetchone()
            self.assertEqual(stored_match["job_description"], description)
            self.assertEqual(stored_match["match_score"], expected_score)
            self.assertEqual(json.loads(stored_match["missing_keywords_json"]), [])
            self.assertEqual(
                json.loads(stored_match["matching_keywords_json"]),
                match.json["matchingKeywords"],
            )
            self.assertEqual(
                json.loads(stored_match["matching_skills_json"]),
                match.json["matchingSkills"],
            )
            self.assertEqual(json.loads(stored_match["missing_skills_json"]), [])
            self.assertEqual(stored_match["methodology"], match.json["matchingMethodology"])

        match_history = self.client.get("/api/job-matches").json["jobMatches"]
        self.assertEqual(len(match_history), 1)
        self.assertEqual(match_history[0]["id"], match.json["id"])
        self.assertEqual(match_history[0]["fileName"], "alex-resume.docx")
        self.assertEqual(other_client.get("/api/job-matches").json["jobMatches"], [])
        updated_dashboard = self.client.get("/api/dashboard").json
        self.assertEqual(updated_dashboard["stats"]["jobMatchCount"], 1)

        report_response = self.client.get(
            f"/api/analyses/{analysis_id}/report.pdf"
        )
        self.assertEqual(report_response.status_code, 200)
        self.assertEqual(report_response.mimetype, "application/pdf")
        self.assertIn("attachment;", report_response.headers["Content-Disposition"])
        self.assertTrue(report_response.data.startswith(b"%PDF-"))
        report_reader = PdfReader(io.BytesIO(report_response.data))
        report_text = "\n".join(page.extract_text() or "" for page in report_reader.pages)
        self.assertIn(f"{result['score']} / 100", report_text)
        for heading in (
            "Strengths",
            "Weaknesses",
            "Missing sections",
            "Improvement suggestions",
            "Job matching results",
        ):
            self.assertIn(heading, report_text)
        self.assertIn(f"Estimated match: {match.json['matchScore']}%", report_text)
        self.assertIn(match.json["matchingSkills"][0], report_text)
        self.assertEqual(
            other_client.get(f"/api/analyses/{analysis_id}/report.pdf").status_code,
            404,
        )

        partial_match = self.client.post("/api/job-matches", json={
            "resumeId": resumes[0]["id"],
            "jobDescription": description + " Leadership is an important qualification for this position.",
        })
        self.assertEqual(partial_match.status_code, 200)
        self.assertLess(partial_match.json["matchScore"], match.json["matchScore"])
        self.assertIn("leadership", partial_match.json["missingSkills"])
        self.assertIn("leadership", partial_match.json["missingKeywords"])

        general_description = self.client.post("/api/job-matches", json={
            "resumeId": resumes[0]["id"],
            "jobDescription": "A long description with no relevant recognized terms. " * 2,
        })
        self.assertEqual(general_description.status_code, 200)
        self.assertIsInstance(general_description.json["matchScore"], int)
        self.assertEqual(general_description.json["matchingSkills"], [])

        unreadable_description = self.client.post("/api/job-matches", json={
            "resumeId": resumes[0]["id"],
            "jobDescription": "!!!! " * 30,
        })
        self.assertEqual(unreadable_description.status_code, 422)

    def test_recent_records_use_insertion_order_when_timestamps_match(self):
        self.register_verified_user()
        content = self.resume_bytes()
        first_upload = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(content), "first-resume.docx")},
            content_type="multipart/form-data",
        )
        second_upload = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(content), "second-resume.docx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(first_upload.status_code, 201)
        self.assertEqual(second_upload.status_code, 201)

        resumes = self.client.get("/api/resumes").json["resumes"]
        resume_ids = {resume["fileName"]: resume["id"] for resume in resumes}
        description = (
            "We need a Python and Flask developer with SQL experience, teamwork, "
            "communication, and project management skills to build reliable services."
        )
        first_match = self.client.post("/api/job-matches", json={
            "resumeId": resume_ids["first-resume.docx"],
            "jobDescription": description,
        })
        second_match = self.client.post("/api/job-matches", json={
            "resumeId": resume_ids["second-resume.docx"],
            "jobDescription": description,
        })
        self.assertEqual(first_match.status_code, 200)
        self.assertEqual(second_match.status_code, 200)

        with self.app.app_context():
            from app.database import get_db

            get_db().execute(
                "UPDATE resumes SET created_at = ?",
                ("2026-01-01T00:00:00+00:00",),
            )
            get_db().execute(
                "UPDATE analysis_results SET created_at = ?",
                ("2026-01-01T00:00:00+00:00",),
            )
            get_db().execute(
                "UPDATE job_matches SET created_at = ?",
                ("2026-01-01T00:00:00+00:00",),
            )
            get_db().commit()

        self.assertEqual(
            self.client.get("/api/resumes").json["resumes"][0]["fileName"],
            "second-resume.docx",
        )
        self.assertEqual(
            self.client.get("/api/analyses").json["analyses"][0]["id"],
            second_upload.json["id"],
        )
        self.assertEqual(
            self.client.get("/api/job-matches").json["jobMatches"][0]["id"],
            second_match.json["id"],
        )
        dashboard = self.client.get("/api/dashboard").json
        self.assertEqual(dashboard["latestAnalysis"]["id"], second_upload.json["id"])
        self.assertEqual(
            dashboard["recentAnalyses"][0]["fileName"],
            "second-resume.docx",
        )

    def test_upload_file_validation_and_empty_documents(self):
        self.register_verified_user()
        unsupported = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(b"binary"), "resume.exe")},
            content_type="multipart/form-data",
        )
        self.assertEqual(unsupported.status_code, 415)

        empty_pdf = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(b""), "empty.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(empty_pdf.status_code, 400)

        corrupt_pdf = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(b"%PDF-not-a-valid-document"), "broken.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(corrupt_pdf.status_code, 400)

        corrupt_docx = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(b"not a DOCX archive"), "broken.docx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(corrupt_docx.status_code, 400)

        empty_docx = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(self.docx_bytes("")), "empty.docx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(empty_docx.status_code, 400)
        self.assertIn("no extractable text", empty_docx.json["message"])

        valid_pdf = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(self.pdf_bytes("Python Flask SQL developer")), "resume.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(valid_pdf.status_code, 201)
        self.assertIn("Python", valid_pdf.json["analysis"]["technicalSkills"])
        self.assertEqual(valid_pdf.json["analysis"]["fileName"], "resume.pdf")

        with self.app.app_context():
            from app.database import get_db

            stored = get_db().execute(
                """
                SELECT r.user_id, r.file_name, r.extracted_text, r.storage_key
                FROM resumes AS r
                JOIN analysis_results AS a ON a.resume_id = r.id
                WHERE a.id = ?
                """,
                (valid_pdf.json["id"],),
            ).fetchone()
            stored_file = Path(self.app.config["RESUME_STORAGE"]) / stored["storage_key"]
            user_id = get_db().execute(
                "SELECT id FROM users WHERE email = ?",
                ("alex@example.com",),
            ).fetchone()["id"]
            self.assertEqual(stored["user_id"], user_id)
            self.assertIn("Python", stored["extracted_text"])
            self.assertEqual(stored_file.read_bytes(), self.pdf_bytes("Python Flask SQL developer"))

        oversized = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(b"x" * (10 * 1024 * 1024 + 1)), "large.docx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(oversized.status_code, 413)

    def test_text_formats_and_legacy_doc_conversion(self):
        self.register_verified_user()
        text = (
            "Jordan Example\n"
            "Summary\n"
            "Software developer focused on Python, Flask and reliable services.\n"
            "Education\n"
            "Bachelor of Science in Computer Science\n"
            "Technical Skills\n"
            "Python, Flask, SQL, Docker, Git\n"
        )
        text_documents = (
            ("resume.TXT", text.encode("utf-8")),
            ("resume.rtf", self.rtf_bytes(text)),
            ("resume.odt", self.odt_bytes(text)),
        )
        for filename, content in text_documents:
            with self.subTest(filename=filename):
                response = self.client.post(
                    "/api/resumes/analyze",
                    data={"resume": (io.BytesIO(content), filename)},
                    content_type="multipart/form-data",
                )
                self.assertEqual(response.status_code, 201, response.json)
                self.assertIn("Python", response.json["analysis"]["technicalSkills"])
                with self.app.app_context():
                    from app.database import get_db

                    stored_text = get_db().execute(
                        """
                        SELECT r.extracted_text
                        FROM resumes AS r
                        JOIN analysis_results AS a ON a.resume_id = r.id
                        WHERE a.id = ?
                        """,
                        (response.json["id"],),
                    ).fetchone()["extracted_text"]
                    self.assertIn("Jordan Example", stored_text)

        with patch("app.resume_extraction._find_libreoffice", return_value=None):
            missing_converter = self.client.post(
                "/api/resumes/analyze",
                data={"resume": (io.BytesIO(b"legacy binary"), "resume.doc")},
                content_type="multipart/form-data",
            )
        self.assertEqual(missing_converter.status_code, 503)
        self.assertIn("LibreOffice", missing_converter.json["message"])

        def fake_libreoffice(command, **kwargs):
            output_dir = Path(command[command.index("--outdir") + 1])
            (output_dir / "resume.txt").write_text(text, encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        with (
            patch("app.resume_extraction._find_libreoffice", return_value="soffice"),
            patch("app.resume_extraction.subprocess.run", side_effect=fake_libreoffice),
        ):
            converted_doc = self.client.post(
                "/api/resumes/analyze",
                data={"resume": (io.BytesIO(b"legacy binary"), "resume.doc")},
                content_type="multipart/form-data",
            )
        self.assertEqual(converted_doc.status_code, 201, converted_doc.json)
        self.assertIn("Python", converted_doc.json["analysis"]["technicalSkills"])

    def test_odt_archive_limits_and_invalid_spacing(self):
        self.register_verified_user()
        self.app.config["MAX_ARCHIVE_BYTES"] = 1
        oversized_archive = self.client.post(
            "/api/resumes/analyze",
            data={
                "resume": (
                    io.BytesIO(self.odt_bytes("Jordan Example")),
                    "resume.odt",
                )
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(oversized_archive.status_code, 413)
        self.assertIn("expands beyond", oversized_archive.json["message"])

        self.app.config["MAX_ARCHIVE_BYTES"] = 50 * 1024 * 1024
        malformed_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content '
            'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<office:body><office:text><text:p>Jordan<text:s text:c="invalid"/>'
            '</text:p></office:text></office:body></office:document-content>'
        )
        malformed_archive = io.BytesIO()
        with ZipFile(malformed_archive, "w") as archive:
            archive.writestr(
                "mimetype",
                "application/vnd.oasis.opendocument.text",
                compress_type=ZIP_STORED,
            )
            archive.writestr("content.xml", malformed_xml, compress_type=ZIP_DEFLATED)
        invalid_spacing = self.client.post(
            "/api/resumes/analyze",
            data={"resume": (io.BytesIO(malformed_archive.getvalue()), "resume.odt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(invalid_spacing.status_code, 400)
        self.assertIn("invalid spacing", invalid_spacing.json["message"])

    def test_image_and_scanned_pdf_ocr_paths(self):
        self.register_verified_user()
        ocr_text = (
            "Jordan Example\n"
            "Summary\n"
            "Software developer working with Python and Flask.\n"
            "Education\n"
            "Bachelor of Science in Computer Science\n"
            "Technical Skills\n"
            "Python, Flask, SQL, Docker, Git\n"
        )
        with patch("app.resume_extraction._ocr_image", return_value=ocr_text) as ocr:
            image_upload = self.client.post(
                "/api/resumes/analyze",
                data={"resume": (io.BytesIO(self.image_bytes()), "resume.png")},
                content_type="multipart/form-data",
            )
            self.assertEqual(image_upload.status_code, 201, image_upload.json)
            self.assertIn("Python", image_upload.json["analysis"]["technicalSkills"])
            ocr.assert_called_once()

        with patch("app.resume_extraction._ocr_image", return_value=ocr_text) as ocr:
            scanned_pdf = self.client.post(
                "/api/resumes/analyze",
                data={
                    "resume": (
                        io.BytesIO(self.scanned_pdf_bytes()),
                        "scanned-resume.pdf",
                    )
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(scanned_pdf.status_code, 201, scanned_pdf.json)
            self.assertIn("Python", scanned_pdf.json["analysis"]["technicalSkills"])
            ocr.assert_called_once()

    def test_ocr_requires_local_tesseract_with_actionable_error(self):
        self.register_verified_user()
        with patch(
            "app.resume_extraction.pytesseract.image_to_string",
            side_effect=pytesseract.TesseractNotFoundError(),
        ):
            response = self.client.post(
                "/api/resumes/analyze",
                data={"resume": (io.BytesIO(self.image_bytes()), "resume.png")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("Install Tesseract OCR", response.json["message"])

    def test_auth_required_and_unconfigured_mail_errors(self):
        self.assertEqual(self.client.get("/api/dashboard").status_code, 401)
        self.assertEqual(self.client.get("/api/resumes").status_code, 401)
        self.assertEqual(self.client.get("/api/analyses").status_code, 401)
        self.assertEqual(self.client.post("/api/job-matches", json={}).status_code, 401)
        self.assertEqual(self.client.get("/api/job-matches").status_code, 401)
        self.assertEqual(
            self.client.get("/api/analyses/missing/report.pdf").status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/resumes/analyze",
                data={"resume": (io.BytesIO(self.docx_bytes("resume")), "resume.docx")},
                content_type="multipart/form-data",
            ).status_code,
            401,
        )

        self.app.config["SMTP_HOST"] = ""
        response = self.client.post("/api/auth/register", json={
            "name": "Alex Candidate",
            "email": "alex@example.com",
            "password": "secure-password-123",
        })
        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.json["requiresOtp"])
        self.assertNotIn("otp", response.json)


if __name__ == "__main__":
    unittest.main()
