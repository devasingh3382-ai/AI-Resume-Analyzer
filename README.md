# AI Resume Analyzer

Plain HTML/CSS/JavaScript frontend with a Python/Flask backend and SQLite
storage. Resume analysis and job matching use documented local rules; no paid
AI API or external analysis service is used. Resume text extraction stays local.

## Requirements

- Python 3.10 or newer
- A modern web browser
- Tesseract OCR for scanned PDFs and image resumes
- LibreOffice for legacy Word `.doc` resumes

## Setup

From the project root, create a virtual environment and install the backend
dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

For scanned PDFs and image resumes, install the free local Tesseract OCR engine.
For legacy `.doc` files, install LibreOffice; it converts the document locally.
On Windows with winget:

```powershell
winget install --id UB-Mannheim.TesseractOCR --exact --source winget
winget install --id TheDocumentFoundation.LibreOffice --exact --source winget
```

Restart the terminal after installation so PATH changes are applied. If
Tesseract or LibreOffice is not on PATH, set `TESSERACT_CMD` or
`LIBREOFFICE_PATH` to the executable path shown in `.env.example`.

Set a stable secret for sessions before starting the server. Registration and
login use a direct local account flow and do not require a paid email or OTP
service.

```powershell
$env:SECRET_KEY = "use-a-long-random-secret"
$env:DATABASE = "instance\resume_analyzer.sqlite3"
$env:RESUME_STORAGE = "instance\uploads"
```

The `.env.example` file lists supported settings. Flask does not automatically
load `.env`; set variables in the process environment as shown above. Keep
secrets out of source control. Uploaded originals are stored in the private
backend instance directory under generated filenames, not served as frontend
static files. Keep that directory access restricted and include it in backups
only if you intend to retain uploaded resumes.
Normal registration and login are local and do not send email or require SMTP.
SMTP settings are optional and only used by the email-verification endpoints.

Run Flask from the backend directory:

```powershell
Set-Location backend
python -m flask --app app run --debug
```

Open `http://127.0.0.1:5000`. Flask serves the existing frontend and its
hash-based pages from the same origin as the APIs; no frontend design changes
or CORS package are required. The SQLite schema is initialized automatically
in the configured database.

## API

- `GET /health`
- `POST /api/auth/register`, `/api/auth/login`, `/api/auth/logout`
- `GET /api/profile`, `PUT /api/profile`
- `GET /api/dashboard`, `GET /api/resumes`
- `POST /api/resumes/analyze` (multipart field `resume`, PDF, DOCX, DOC, ODT,
  RTF, TXT, PNG, JPG, TIFF, BMP, GIF, or WEBP; max 10 MB)
- `GET /api/analyses`, `GET /api/analyses/<id>`
- `GET /api/analyses/<id>/report.pdf` (download a saved analysis report)
- `GET /api/job-matches` (current user's saved matching history)
- `POST /api/job-matches` (`resumeId`, `jobDescription`)

All resume endpoints require a session-authenticated user. Text PDFs use
pypdf; scanned PDF pages and image files use local Tesseract OCR, rendered with
PyMuPDF and Pillow. DOCX uses python-docx, ODT uses its local XML content, RTF
uses striprtf, and TXT is decoded locally. Legacy DOC files are converted to
text with the local LibreOffice command-line converter. Scans fail with an
actionable message if Tesseract is missing; DOC uploads do the same if
LibreOffice is missing. Both extracted text and original files are associated
with the logged-in user; originals use generated names in `RESUME_STORAGE`,
outside the frontend static directory.
The resume score is a deterministic rule-based 1–100 score, with visible
component scores for contact (10), summary/objective (10), education (10),
technical skills (20), projects (15), experience/internships (15),
certifications (5), and structure/readability (15). Missing evidence earns no
points for that component; the result includes a written explanation of each
rule. Job match percentage is an estimate based on cosine similarity between
local scikit-learn TF-IDF vectors for the resume and job description (unigrams
and bigrams, with common English stop words removed). The estimate measures text
similarity, not qualifications or hiring likelihood; matched terms and
recognized/missing skills are shown separately.

## Tests

From the `backend` directory:

```powershell
python -m unittest discover -s tests -v
```
