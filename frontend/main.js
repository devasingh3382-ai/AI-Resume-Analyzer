"use strict";

const app = document.querySelector("#app");
const toastRegion = document.querySelector("#toast-region");
const apiBase = document.documentElement.dataset.apiBase || "";
let renderVersion = 0;

const paths = {
  home: "/",
  about: "/about",
  login: "/login",
  register: "/register",
  verify: "/verify-otp",
  dashboard: "/dashboard",
  upload: "/upload",
  analysis: "/analysis",
  match: "/job-match",
  history: "/history",
  profile: "/profile",
};

const iconPaths = {
  spark: '<path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z"/><path d="m19 14 .9 2.1L22 17l-2.1.9L19 20l-.9-2.1L16 17l2.1-.9L19 14Z"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/>',
  upload: '<path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M20 16.5v2A2.5 2.5 0 0 1 17.5 21h-11A2.5 2.5 0 0 1 4 18.5v-2"/>',
  match: '<path d="M12 3 4.5 7v5c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V7L12 3Z"/><path d="m8.5 12 2.2 2.2 4.8-4.8"/>',
  history: '<path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  arrow: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
  chevron: '<path d="m9 18 6-6-6-6"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h8"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  lock: '<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
};

const resumeExtensions = [
  "pdf", "docx", "doc", "odt", "rtf", "txt",
  "png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp",
];

function icon(name, className = "") {
  return `<svg class="icon ${className}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${iconPaths[name] || ""}</svg>`;
}

function escapeHtml(value = "") {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function currentPath() {
  return decodeURIComponent(location.hash.slice(1).split("?")[0] || "/");
}

function href(path) {
  return `#${path}`;
}

function link(path, label, className = "") {
  return `<a class="${className}" href="${href(path)}">${label}</a>`;
}

function buttonLink(path, label, className = "button button-primary", trailingIcon = "") {
  return `<a class="${className}" href="${href(path)}">${label}${trailingIcon ? icon(trailingIcon) : ""}</a>`;
}

function header(route) {
  const active = (path) => route === path ? "active" : "";
  const isWorkspace = [
    paths.dashboard,
    paths.upload,
    paths.match,
    paths.history,
    paths.profile,
  ].includes(route) || route === paths.analysis || route.startsWith(`${paths.analysis}/`);
  return `
    <header class="topbar">
      <a class="brand" href="${href(paths.home)}" aria-label="Clarity home">
        <span class="brand-mark">${icon("spark")}</span><span>clarity<span class="brand-dot">.</span></span>
      </a>
      <button class="mobile-menu" type="button" aria-label="Toggle navigation" aria-expanded="false">${icon("menu")}</button>
      <nav class="nav-links" aria-label="Main navigation">
        ${link(paths.home, "Home", active(paths.home))}
        ${link(paths.about, "About", active(paths.about))}
        ${link(paths.dashboard, "Dashboard", active(paths.dashboard))}
      </nav>
      <div class="topbar-actions">
        ${isWorkspace
          ? `<span class="logout-status" id="logout-status" role="status" aria-live="polite"></span><button class="button button-secondary button-small" id="logout-button" type="button">Log out</button>`
          : `${link(paths.login, "Log in", "button button-quiet button-small")}
            ${link(paths.register, "Get started", "button button-primary button-small")}`}
      </div>
    </header>`;
}

function workspace(active, content) {
  const items = [
    ["dashboard", paths.dashboard, "Overview", "grid"],
    ["upload", paths.upload, "Analyze resume", "upload"],
    ["match", paths.match, "Job matching", "match"],
    ["history", paths.history, "History", "history"],
    ["profile", paths.profile, "Profile", "user"],
  ];
  return `
    <div class="workspace">
      <aside class="sidebar" aria-label="Workspace navigation">
        <div class="sidebar-label">WORKSPACE</div>
        ${items.map(([id, path, label, symbol]) => link(path, `${icon(symbol)}<span>${label}</span>`, `side-link ${active === id ? "active" : ""}`)).join("")}
        <div class="sidebar-note">
          <div class="note-icon">${icon("lock")}</div>
          <strong>Your documents stay yours.</strong>
          <p>Resume files are handled securely by your workspace.</p>
        </div>
      </aside>
      <section class="workspace-content">${content}</section>
    </div>`;
}

function pageShell(route, content) {
  app.innerHTML = `${header(route)}<main>${content}</main><footer class="site-footer"><a class="brand brand-small" href="${href(paths.home)}"><span class="brand-mark">${icon("spark")}</span><span>clarity<span class="brand-dot">.</span></span></a><span>Make your next move with clarity.</span>${link(paths.about, "About us")}</footer>`;
  const menuButton = app.querySelector(".mobile-menu");
  menuButton.addEventListener("click", () => {
    const nav = app.querySelector(".nav-links");
    const open = nav.classList.toggle("is-open");
    menuButton.setAttribute("aria-expanded", String(open));
    menuButton.innerHTML = icon(open ? "close" : "menu");
  });
  const logoutButton = app.querySelector("#logout-button");
  if (logoutButton) {
    logoutButton.addEventListener("click", async () => {
      const status = app.querySelector("#logout-status");
      setLoading(logoutButton, true, "Signing out…");
      if (status) status.textContent = "";
      try {
        await request("/api/auth/logout", { method: "POST" });
        location.hash = paths.home;
      } catch (error) {
        if (status) status.textContent = error.message;
      } finally {
        setLoading(logoutButton, false);
      }
    });
  }
}

function publicPage(content, extraClass = "") {
  return `<div class="public-page ${extraClass}">${content}</div>`;
}

function workspacePage(active, content) {
  return `<div class="workspace-wrap">${workspace(active, content)}</div>`;
}

function homePage() {
  return publicPage(`
    <section class="hero">
      <div class="hero-copy">
        <div class="eyebrow"><span class="eyebrow-dot"></span> A clearer path to your next role</div>
        <h1>Your experience.<br /><span>Your next opportunity.</span></h1>
        <p class="hero-lead">Understand what your resume is saying, find the strengths worth highlighting, and take your next career step with confidence.</p>
        <div class="hero-actions">
          ${buttonLink(paths.register, "Analyze my resume", "button button-primary button-large", "arrow")}
          ${link(paths.about, "See how it works", "text-link")}
        </div>
        <div class="hero-proof"><span class="avatar-stack"><i>R</i><i>A</i><i>M</i></span><span>Built for thoughtful career moves</span><span class="proof-divider"></span><span>Private by design</span></div>
      </div>
      <div class="hero-visual" aria-label="Resume review illustration">
        <div class="orbit orbit-one"></div><div class="orbit orbit-two"></div>
        <div class="resume-card">
          <div class="resume-top"><div class="resume-avatar">JD</div><div><b>YOUR RESUME</b><span>Ready for a fresh perspective</span></div><span class="resume-spark">${icon("spark")}</span></div>
          <div class="resume-rule"></div>
          <div class="resume-section-label">CAREER SNAPSHOT</div>
          <div class="resume-line line-long"></div><div class="resume-line line-medium"></div>
          <div class="resume-section-label resume-section-space">EXPERIENCE & SKILLS</div>
          <div class="resume-row"><span class="resume-check">${icon("check")}</span><div class="resume-line line-long"></div></div>
          <div class="resume-row"><span class="resume-check">${icon("check")}</span><div class="resume-line line-medium"></div></div>
          <div class="resume-row"><span class="resume-check muted-check">${icon("spark")}</span><div class="resume-line line-short"></div></div>
          <div class="resume-insight"><span class="insight-mark">${icon("spark")}</span><span><b>A clearer picture starts here</b><small>Explore your resume with guided insights</small></span>${icon("arrow")}</div>
        </div>
        <div class="floating-tag tag-top">${icon("spark")} Thoughtful feedback</div>
        <div class="floating-tag tag-bottom"><span class="status-pulse"></span> Your next step, at your pace</div>
      </div>
      <div class="hero-glow"></div>
    </section>
    <section class="trust-strip"><span>MADE TO HELP YOU</span><b>See your strengths</b><i></i><b>Spot what’s missing</b><i></i><b>Move forward confidently</b></section>
    <section class="section-block" id="features">
      <div class="section-heading"><span class="eyebrow">YOUR CAREER TOOLKIT</span><h2>More than a quick score.</h2><p>Get practical, understandable guidance for the parts of your job search that matter.</p></div>
      <div class="feature-grid">
        <article class="feature-card"><span class="feature-icon purple">${icon("spark")}</span><span class="card-kicker">01 / RESUME INSIGHTS</span><h3>See the whole picture</h3><p>Review strengths, skill signals, missing keywords, and opportunities to make your experience clearer.</p>${link(paths.upload, `Explore resume analysis ${icon("arrow")}`, "card-link")}</article>
        <article class="feature-card"><span class="feature-icon blue">${icon("match")}</span><span class="card-kicker">02 / ROLE ALIGNMENT</span><h3>Connect to the right role</h3><p>Compare your resume with a job description and see where your experience lines up.</p>${link(paths.match, `Explore job matching ${icon("arrow")}`, "card-link")}</article>
        <article class="feature-card"><span class="feature-icon green">${icon("history")}</span><span class="card-kicker">03 / YOUR PROGRESS</span><h3>Keep your momentum</h3><p>Return to previous reviews and keep your next application moving forward.</p>${link(paths.history, `View your history ${icon("arrow")}`, "card-link")}</article>
      </div>
    </section>
    <section class="how-section">
      <div class="section-heading"><span class="eyebrow">A SIMPLE START</span><h2>Three steps. More clarity.</h2><p>No complicated setup. Just useful direction when you need it.</p></div>
      <div class="steps-grid">
        <article class="step"><span class="step-number">01</span><div class="step-icon">${icon("upload")}</div><h3>Bring your resume</h3><p>Upload a common document or image resume when you’re ready to take a closer look.</p></article>
        <article class="step"><span class="step-number">02</span><div class="step-icon">${icon("spark")}</div><h3>Get grounded insights</h3><p>Review an analysis generated from your document—not a generic template.</p></article>
        <article class="step"><span class="step-number">03</span><div class="step-icon">${icon("arrow")}</div><h3>Choose your next move</h3><p>Use the guidance to prepare for a role that fits your experience.</p></article>
      </div>
    </section>
    <section class="cta-band"><div><span class="eyebrow">YOUR NEXT CHAPTER STARTS WITH CLARITY</span><h2>Ready to see your resume differently?</h2></div>${buttonLink(paths.register, "Get started for free", "button button-primary button-large", "arrow")}</section>`);
}

function aboutPage() {
  return publicPage(`
    <section class="page-intro"><span class="eyebrow">ABOUT CLARITY</span><h1>A more human way to<br /><span>work on your next move.</span></h1><p>Clarity helps you understand how your experience comes across—so you can make informed, confident decisions about what comes next.</p>${buttonLink(paths.register, "Start with your resume", "button button-primary button-large", "arrow")}</section>
    <section class="about-values">
      <article><span class="feature-icon purple">${icon("spark")}</span><h2>Useful, not overwhelming</h2><p>Clear feedback is easier to act on. We organize resume insights into practical next steps instead of asking you to decode a wall of jargon.</p></article>
      <article><span class="feature-icon blue">${icon("match")}</span><h2>Grounded in your goals</h2><p>Compare your experience with the roles you care about and focus on the skills and language that are relevant to that opportunity.</p></article>
      <article><span class="feature-icon green">${icon("lock")}</span><h2>Your experience is personal</h2><p>Career documents contain personal information. Review our privacy practices and only upload documents you are comfortable sharing.</p></article>
    </section>
    <section class="about-bottom"><div><span class="eyebrow">THE PROCESS</span><h2>Built around your choices.</h2><p>Start when it feels right, review the insights that are useful to you, and decide what to do next. Clarity is here to support your judgment—not make career decisions for you.</p></div>${buttonLink(paths.dashboard, "Visit your dashboard", "button button-secondary", "arrow")}</section>`);
}

function authPage(mode) {
  const register = mode === "register";
  const title = register ? "Create your account" : mode === "verify" ? "Check your inbox" : "Welcome back";
  const intro = register ? "A little clarity can go a long way." : mode === "verify" ? "Enter the 6-digit code we sent to your email." : "Pick up where your next career move begins.";
  let fields;
  if (mode === "verify") {
    fields = `<label class="field-label" for="otp">Verification code</label><input id="otp" name="otp" class="input otp-input" type="text" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" minlength="6" placeholder="000000" required /><p class="field-hint">Codes are valid for a limited time.</p>`;
  } else {
    fields = `${register ? `<div class="form-row"><div class="field"><label class="field-label" for="name">Full name</label><input class="input" id="name" name="name" autocomplete="name" placeholder="Your name" minlength="2" maxlength="80" required /></div></div>` : ""}
      <div class="field"><label class="field-label" for="email">Email address</label><input class="input" id="email" name="email" type="email" autocomplete="email" placeholder="you@example.com" maxlength="254" required /></div>
      <div class="field"><label class="field-label" for="password">Password</label><input class="input" id="password" name="password" type="password" autocomplete="${register ? "new-password" : "current-password"}" placeholder="${register ? "At least 8 characters" : "Your password"}" minlength="${register ? "8" : "1"}" maxlength="128" required /></div>
      ${register ? `<label class="check-field"><input type="checkbox" name="terms" required /><span>I agree to the <a href="${href(paths.about)}">terms and privacy policy</a>.</span></label>` : ""}`;
  }
  const submitLabel = register ? "Create account" : mode === "verify" ? "Verify email" : "Log in";
  return publicPage(`
    <section class="auth-layout">
      <div class="auth-aside"><div class="auth-aside-copy"><span class="brand-mark">${icon("spark")}</span><span class="eyebrow">YOUR NEXT MOVE, MADE CLEARER</span><h2>Understand your experience.<br /><span>Own what comes next.</span></h2><p>A calm, practical space to make your resume work harder for your goals.</p></div><div class="auth-aside-footer">Thoughtful career tools, built around you.</div></div>
      <div class="auth-main"><div class="auth-card"><span class="eyebrow">${register ? "GET STARTED" : mode === "verify" ? "EMAIL VERIFICATION" : "WELCOME BACK"}</span><h1>${title}</h1><p class="auth-subtitle">${intro}</p>
        <form class="stack-form" id="auth-form" data-mode="${mode}" novalidate>
          ${fields}
          <p class="form-message" role="status" aria-live="polite"></p>
          <button class="button button-primary button-full" type="submit">${submitLabel}${icon("arrow")}</button>
        </form>
        ${mode === "verify" ? `<button class="text-button resend-code" type="button">Resend code</button>` : ""}
        <p class="auth-switch">${register ? "Already have an account?" : "New to Clarity?"} ${link(register ? paths.login : paths.register, register ? "Log in" : "Create an account")}</p>
        <p class="auth-security">${icon("lock")} Your information is protected and never shared publicly.</p>
      </div></div>
    </section>`, "auth-page");
}

function pageHeading(eyebrow, title, description, actions = "") {
  return `<div class="page-heading"><div><span class="eyebrow">${eyebrow}</span><h1>${title}</h1><p>${description}</p></div>${actions ? `<div class="heading-actions">${actions}</div>` : ""}</div>`;
}

function dashboardPage() {
  return workspacePage("dashboard", `
    <div id="dashboard-data">
      ${pageHeading("YOUR WORKSPACE", "Loading your dashboard…", "Fetching your account and saved analysis records.", buttonLink(paths.upload, `${icon("upload")} Analyze a resume`, "button button-primary"))}
      <div class="dashboard-stats" id="dashboard-stats">
        <article class="panel stat-card"><span>Total resume analyses</span><strong>—</strong></article>
        <article class="panel stat-card"><span>Average resume score</span><strong>—</strong></article>
        <article class="panel stat-card"><span>Job matches</span><strong>—</strong></article>
      </div>
      <div class="dashboard-grid">
        <article class="panel score-panel"><div class="panel-title"><span>Latest resume analysis</span>${icon("spark")}</div><div class="score-empty"><div class="loading-state"><span class="spinner"></span>Loading latest analysis</div></div></article>
        <article class="panel next-panel"><span class="eyebrow">NEXT STEP</span><h2>Match your resume to a role</h2><p>Bring a job description to see how your experience aligns.</p>${buttonLink(paths.match, "Explore job matching", "button button-secondary", "arrow")}<div class="panel-decoration">${icon("match")}</div></article>
        <article class="panel recent-panel"><div class="panel-title"><span>Recent analyses</span>${link(paths.history, "View history", "inline-link")}</div><div class="empty-state compact-empty"><div class="loading-state"><span class="spinner"></span>Loading analyses</div></div><div class="dashboard-score-chart" id="dashboard-score-chart"></div></article>
      </div>
    </div>`);
}

function uploadPage() {
  return workspacePage("upload", `
    ${pageHeading("RESUME ANALYSIS", "Start with your resume.", "Get a detailed view of what is working and where you can make your experience clearer.")}
    <div class="upload-layout">
      <section class="panel upload-panel">
        <form id="upload-form" class="stack-form">
          <label class="dropzone" for="resume-file" id="dropzone">
            <span class="drop-icon">${icon("upload")}</span><strong>Choose a resume to upload</strong><span>or drag and drop it here</span><small>PDF, DOCX, DOC, ODT, RTF, TXT, PNG/JPG/TIFF/BMP/GIF/WEBP · Up to 10 MB. Scans need OCR; DOC needs LibreOffice.</small>
            <input id="resume-file" name="resume" type="file" accept=".pdf,.docx,.doc,.odt,.rtf,.txt,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.gif,.webp,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.oasis.opendocument.text,application/rtf,text/rtf,text/plain,image/png,image/jpeg,image/tiff,image/bmp,image/gif,image/webp" required />
          </label>
          <div class="selected-file" id="selected-file" hidden></div>
          <p class="form-message" role="status" aria-live="polite"></p>
          <button class="button button-primary button-full" type="submit">${icon("spark")} Analyze resume</button>
        </form>
      </section>
      <aside class="upload-aside"><h2>What you’ll get</h2><ul class="benefit-list"><li>${icon("check")} An overall resume score</li><li>${icon("check")} Strengths and improvement areas</li><li>${icon("check")} Skills and relevant keywords</li><li>${icon("check")} Practical suggestions to consider</li></ul><div class="privacy-note">${icon("lock")}<span><b>Your document stays yours</b><small>Only upload a resume you have permission to share. Your document is sent to the analysis service when you submit.</small></span></div></aside>
    </div>`);
}

function resultPage(data) {
  const score = Number(data.score);
  const scoreValid = Number.isFinite(score) && score >= 0 && score <= 100;
  const sectionScores = Array.isArray(data.sectionScores) ? data.sectionScores : [];
  const scoreDetails = sectionScores.map((item) => {
    const earned = Number(item.score);
    const maximum = Number(item.maxScore);
    const valid = Number.isFinite(earned) && Number.isFinite(maximum) && maximum > 0;
    const percentage = valid ? Math.max(0, Math.min(100, earned / maximum * 100)) : 0;
    const status = ["strong", "partial", "missing"].includes(item.status) ? item.status : "partial";
    return `<article class="rubric-item">
      <div class="rubric-item-heading"><strong>${escapeHtml(item.label || "Resume criterion")}</strong><span>${valid ? `${escapeHtml(earned)} / ${escapeHtml(maximum)}` : "—"}</span></div>
      <div class="rubric-meter"><span class="${status}" style="width:${percentage}%"></span></div>
      <p>${escapeHtml(item.feedback || "No details available.")}</p>
    </article>`;
  }).join("");
  const arrays = [
    ["Strengths", data.strengths, "green"],
    ["Areas to improve", data.weaknesses, "amber"],
    ["Detected skills", data.skills, "blue"],
    ["Missing sections", data.missingSections, "purple"],
    ["Missing keywords", data.missingKeywords, "purple"],
  ];
  const emptyMessages = {
    Strengths: "No strengths were identified by the current analysis rules.",
    "Areas to improve": "No rule-based improvement areas were identified.",
    "Detected skills": "No supported technical skills were detected in the extracted text.",
    "Missing sections": "No missing section headings were detected.",
    "Missing keywords": "No missing-keyword analysis is stored for this resume.",
  };
  const reportHref = data.id
    ? escapeHtml(`${apiBase}/api/analyses/${encodeURIComponent(data.id)}/report.pdf`)
    : "";
  return `
    <div class="result-topline">${link(paths.history, `${icon("chevron")} Analysis history`, "back-link")}<span class="result-date">${escapeHtml(data.createdAt || "Completed analysis")}</span></div>
    <div class="result-title"><div><span class="eyebrow">RESUME ANALYSIS</span><h1>Your resume, reviewed.</h1><p>${escapeHtml(data.fileName || "Analysis insights based on your uploaded resume.")}</p></div><div class="heading-actions result-actions">${data.id ? `<a class="button button-secondary" href="${reportHref}">${icon("file")} Download PDF report</a>` : ""}${buttonLink(paths.match, "Match to a job", "button button-secondary", "arrow")}</div></div>
    <section class="panel result-score-panel"><div class="score-ring" style="--score:${scoreValid ? score : 0}"><span>${scoreValid ? escapeHtml(score) : "—"}<small>/ 100</small></span></div><div><span class="eyebrow">OVERALL RESUME SCORE</span><h2>${scoreValid ? "A useful snapshot of your resume" : "Score not available"}</h2><p>${scoreValid ? "This deterministic score is calculated from the sections and evidence detected in your resume. It is guidance, not a hiring decision." : "The analysis did not include a valid score. You can still review the insights provided."}</p></div></section>
    <section class="panel rubric-panel"><div class="rubric-heading"><span class="eyebrow">TRANSPARENT SCORE</span><h2>Section-by-section review</h2></div>
      ${scoreDetails ? `<div class="rubric-grid">${scoreDetails}</div>` : `<p class="muted-copy">Detailed scoring breakdown is unavailable for this saved analysis.</p>`}
      ${data.scoreMethodology ? `<details class="score-methodology"><summary>How the score is calculated</summary><p>${escapeHtml(data.scoreMethodology)}</p></details>` : ""}
    </section>
    <div class="result-grid">${arrays.map(([title, values, tone]) => `<section class="panel insight-panel"><div class="insight-title"><span class="feature-icon ${tone}">${icon(title === "Strengths" ? "check" : title === "Detected skills" ? "spark" : title === "Missing keywords" ? "file" : "arrow")}</span><h2>${title}</h2></div>${Array.isArray(values) && values.length ? `<ul class="insight-list">${values.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : `<p class="muted-copy">${emptyMessages[title]}</p>`}</section>`).join("")}</div>
    <section class="panel suggestions-panel"><div><span class="eyebrow">A FEW IDEAS TO CONSIDER</span><h2>Improvement suggestions</h2></div>${Array.isArray(data.suggestions) && data.suggestions.length ? `<ol class="suggestion-list">${data.suggestions.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ol>` : `<p class="muted-copy">No suggestions were included in this analysis.</p>`}</section>`;
}

function analysisPage(id) {
  if (!id) {
    return workspacePage("upload", `<div class="analysis-empty">${icon("spark")}<span class="eyebrow">NO ANALYSIS SELECTED</span><h1>Your analysis will appear here.</h1><p>Upload a resume to generate real, personalized insights. We won’t show sample results as if they were yours.</p>${buttonLink(paths.upload, "Upload a resume", "button button-primary", "arrow")}</div>`);
  }
  return workspacePage("history", `<div id="analysis-data">${pageHeading("RESUME ANALYSIS", "Loading your analysis…", "Fetching the results for this resume.")}<div class="loading-state"><span class="spinner"></span>Loading analysis</div></div>`);
}

function matchPage() {
  return workspacePage("match", `
    ${pageHeading("ROLE ALIGNMENT", "Find your fit.", "Compare a resume you’ve analyzed with the language and requirements of a job description.")}
    <div class="match-layout">
      <section class="panel match-form-panel"><form id="match-form" class="stack-form">
        <div class="field"><label class="field-label" for="resume-id">Resume</label><select class="input" id="resume-id" name="resumeId" required><option value="">Loading your resumes…</option></select><p class="field-hint" id="resume-select-hint">Your previously analyzed resumes will appear here.</p></div>
        <div class="field"><label class="field-label" for="job-description">Job description</label><textarea class="input textarea" id="job-description" name="jobDescription" rows="10" minlength="80" maxlength="20000" placeholder="Paste the job description here (at least 80 characters)." required></textarea><div class="textarea-footer"><span>Include responsibilities and qualifications for more useful context.</span><span id="jd-count">0 / 20,000</span></div></div>
        <p class="form-message" role="status" aria-live="polite"></p><button class="button button-primary button-full" type="submit">${icon("match")} Compare resume to role</button>
      </form></section>
      <aside class="match-aside"><span class="feature-icon blue">${icon("match")}</span><h2>See your experience in context.</h2><p>Compare your extracted resume text with the role. The percentage is an estimated text similarity, not a hiring decision.</p><div id="match-result"></div></aside>
    </div>`);
}

function historyPage() {
  return workspacePage("history", `
    ${pageHeading("YOUR WORKSPACE", "Analysis history.", "Pick up where you left off or start a fresh review.", buttonLink(paths.upload, `${icon("upload")} New analysis`, "button button-primary"))}
    <section class="panel history-panel" id="history-data">${historyLoadingMarkup()}</section>`);
}

function historyLoadingMarkup() {
  return `<div class="history-block" id="analysis-history"><div class="loading-state"><span class="spinner"></span>Loading resume analyses</div></div>
    <div class="history-block" id="job-match-history"><div class="loading-state"><span class="spinner"></span>Loading job matches</div></div>`;
}

function profilePage() {
  return workspacePage("profile", `
    ${pageHeading("ACCOUNT", "Your profile.", "Manage your account details and preferences.")}
    <section class="panel profile-panel" id="profile-data"><div class="loading-state"><span class="spinner"></span>Loading your profile</div></section>`);
}

function notFoundPage() {
  return publicPage(`<div class="not-found"><span class="eyebrow">NOT FOUND</span><h1>That page isn’t here.</h1><p>The page may have moved or the link may be incorrect.</p>${buttonLink(paths.home, "Back to home", "button button-primary", "arrow")}</div>`);
}

function render() {
  const version = ++renderVersion;
  const route = currentPath();
  if (route === paths.home) pageShell(route, homePage());
  else if (route === paths.about) pageShell(route, aboutPage());
  else if (route === paths.login) pageShell(route, authPage("login"));
  else if (route === paths.register) pageShell(route, authPage("register"));
  else if (route === paths.verify) pageShell(route, authPage("verify"));
  else if (route === paths.dashboard) {
    pageShell(route, dashboardPage());
    loadDashboard(version);
  } else if (route === paths.upload) {
    pageShell(route, uploadPage());
    bindUpload();
  } else if (route === paths.analysis || route.startsWith(`${paths.analysis}/`)) {
    const id = route.slice(paths.analysis.length + 1);
    pageShell(route, analysisPage(id));
    if (id) loadAnalysis(id, version);
  } else if (route === paths.match) {
    pageShell(route, matchPage());
    bindMatch();
  } else if (route === paths.history) {
    pageShell(route, historyPage());
    loadHistory(version);
  } else if (route === paths.profile) {
    pageShell(route, profilePage());
    loadProfile(version);
  } else pageShell(route, notFoundPage());

  const authForm = app.querySelector("#auth-form");
  if (authForm) bindAuth(authForm);
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const requestOptions = { ...options, headers, credentials: "include" };
  if (options.body && !(options.body instanceof FormData) && typeof options.body !== "string") {
    headers.set("Content-Type", "application/json");
    requestOptions.body = JSON.stringify(options.body);
  }
  let response;
  try {
    response = await fetch(`${apiBase}${path}`, requestOptions);
  } catch (error) {
    throw new Error("Could not reach the service. Check that the backend is running and the API URL is configured.");
  }
  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const message = body && typeof body === "object" ? body.message || body.error : "";
    throw new Error(message || `The service returned an error (${response.status}).`);
  }
  return body;
}

function showMessage(element, message, type = "error") {
  element.textContent = message;
  element.className = `form-message ${type}`;
}

function setLoading(button, loading, text) {
  if (!button.dataset.defaultLabel) button.dataset.defaultLabel = button.textContent.trim();
  button.disabled = loading;
  button.classList.toggle("is-loading", loading);
  button.innerHTML = loading ? `<span class="spinner spinner-small"></span>${text}` : button.dataset.defaultLabel;
}

function bindAuth(form) {
  const mode = form.dataset.mode;
  const message = form.querySelector(".form-message");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const button = form.querySelector('button[type="submit"]');
    setLoading(button, true, mode === "verify" ? "Verifying…" : "Please wait…");
    showMessage(message, "");
    const values = Object.fromEntries(new FormData(form).entries());
    if (mode === "verify") {
      values.email = new URLSearchParams(location.hash.split("?")[1] || "").get("email") || "";
    }
    const endpoints = { login: "/api/auth/login", register: "/api/auth/register", verify: "/api/auth/verify-otp" };
    try {
      const result = await request(endpoints[mode], { method: "POST", body: values });
      location.hash = paths.dashboard;
    } catch (error) {
      showMessage(message, error.message);
    } finally {
      setLoading(button, false);
    }
  });
  const resend = form.parentElement.querySelector(".resend-code");
  if (resend) resend.addEventListener("click", async () => {
    const email = new URLSearchParams(location.hash.split("?")[1] || "").get("email");
    const buttonLabel = resend.textContent;
    resend.disabled = true;
    resend.textContent = "Sending…";
    try {
      await request("/api/auth/resend-otp", { method: "POST", body: { email } });
      showMessage(message, "A new code has been requested.", "success");
    } catch (error) {
      showMessage(message, error.message);
    } finally {
      resend.disabled = false;
      resend.textContent = buttonLabel;
    }
  });
}

function bindUpload() {
  const form = app.querySelector("#upload-form");
  const input = form.querySelector("#resume-file");
  const dropzone = form.querySelector("#dropzone");
  const selectedFile = form.querySelector("#selected-file");
  const message = form.querySelector(".form-message");
  const showFile = (file) => {
    selectedFile.hidden = !file;
    selectedFile.textContent = file ? `${file.name} · ${(file.size / (1024 * 1024)).toFixed(2)} MB` : "";
    showMessage(message, "");
  };
  input.addEventListener("change", () => showFile(input.files[0]));
  for (const eventName of ["dragenter", "dragover"]) {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.add("dragging");
    });
  }
  for (const eventName of ["dragleave", "drop"]) {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.remove("dragging");
    });
  }
  dropzone.addEventListener("drop", (event) => {
    const file = event.dataTransfer.files[0];
    if (file) {
      const transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      showFile(file);
    }
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const file = input.files[0];
    if (!file) return;
    const extension = file.name.split(".").pop().toLowerCase();
    if (!resumeExtensions.includes(extension)) {
      showMessage(message, "Choose a supported document or image resume.");
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      showMessage(message, "This file is larger than 10 MB. Choose a smaller resume.");
      return;
    }
    const button = form.querySelector('button[type="submit"]');
    setLoading(button, true, "Analyzing resume…");
    const payload = new FormData();
    payload.append("resume", file);
    showMessage(message, "Uploading your resume for analysis…", "info");
    try {
      const result = await request("/api/resumes/analyze", { method: "POST", body: payload });
      if (!result || !result.id) throw new Error("The service completed without returning an analysis ID.");
      location.hash = `${paths.analysis}/${encodeURIComponent(result.id)}`;
    } catch (error) {
      showMessage(message, error.message);
    } finally {
      setLoading(button, false);
    }
  });
}

function bindMatch() {
  const form = app.querySelector("#match-form");
  const select = form.querySelector("#resume-id");
  const hint = app.querySelector("#resume-select-hint");
  const count = app.querySelector("#jd-count");
  const textarea = form.querySelector("#job-description");
  const message = form.querySelector(".form-message");
  textarea.addEventListener("input", () => {
    count.textContent = `${textarea.value.length.toLocaleString()} / 20,000`;
  });
  request("/api/resumes")
    .then((response) => {
      const resumes = Array.isArray(response) ? response : response.resumes;
      if (!Array.isArray(resumes)) throw new Error("The service returned an invalid resume list.");
      select.innerHTML = `<option value="">Choose a resume</option>${resumes.map((resume) => `<option value="${escapeHtml(resume.id)}">${escapeHtml(resume.fileName || resume.name || "Untitled resume")}</option>`).join("")}`;
      if (!resumes.length) hint.textContent = "No analyzed resumes yet. Analyze a resume before matching it to a role.";
    })
    .catch((error) => {
      select.innerHTML = `<option value="">Resumes unavailable</option>`;
      hint.textContent = error.message;
    });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const button = form.querySelector('button[type="submit"]');
    setLoading(button, true, "Comparing…");
    showMessage(message, "");
    app.querySelector("#match-result").innerHTML = "";
    try {
      const result = await request("/api/job-matches", {
        method: "POST",
        body: { resumeId: select.value, jobDescription: textarea.value.trim() },
      });
      app.querySelector("#match-result").innerHTML = matchResult(result);
    } catch (error) {
      showMessage(message, error.message);
    } finally {
      setLoading(button, false);
    }
  });
}

function matchResult(data) {
  const fields = [
    ["Matching keywords", data.matchingKeywords],
    ["Matching skills", data.matchingSkills],
    ["Missing relevant skills", data.missingSkills],
    ["Suggestions", data.suggestions],
  ];
  const score = Number(data.matchScore);
  return `<div class="match-result">${Number.isFinite(score) ? `<div class="match-result-score"><b>${escapeHtml(score)}%</b><span>estimated text match</span></div>` : ""}
    ${fields.map(([title, values]) => Array.isArray(values) && values.length ? `<div class="match-result-group"><strong>${escapeHtml(title)}</strong><ul>${values.map((value) => `<li>${escapeHtml(value)}</li>`).join("")}</ul></div>` : "").join("")}
    ${data.summary ? `<p>${escapeHtml(data.summary)}</p>` : ""}
    ${data.matchingMethodology ? `<p class="match-methodology">${escapeHtml(data.matchingMethodology)}</p>` : ""}</div>`;
}

function errorPanel(message, retry) {
  return `<div class="error-state"><span class="error-mark">!</span><p>${escapeHtml(message)}</p><button class="button button-secondary button-small" type="button" data-retry="${retry}">Try again</button></div>`;
}

function scoreChartMarkup(analyses) {
  const rows = analyses.filter((item) => {
    const score = Number(item.score);
    return Number.isFinite(score) && score >= 1 && score <= 100;
  }).slice(0, 5).reverse();
  if (rows.length < 2) return "";
  return `<div class="score-chart-title">Recent score trend</div><div class="score-chart-bars">${rows.map((item) => {
    const score = Number(item.score);
    return `<div class="score-chart-row" title="${escapeHtml(item.fileName || "Resume analysis")}">
      <span>${escapeHtml(item.fileName || "Resume analysis")}</span>
      <div class="score-chart-track"><i style="width:${score}%"></i></div>
      <b>${score}</b>
    </div>`;
  }).join("")}</div>`;
}

async function loadDashboard(version) {
  try {
    const data = await request("/api/dashboard");
    if (version !== renderVersion) return;
    const root = app.querySelector("#dashboard-data");
    if (!root) return;
    const userName = data.user && typeof data.user.name === "string" ? data.user.name : "";
    const heading = root.querySelector(".page-heading");
    heading.querySelector("h1").textContent = userName ? `Welcome back, ${userName}.` : "Your dashboard.";
    heading.querySelector("p").textContent = userName
      ? "Here is your saved resume and job-matching activity."
      : "Your saved resume and job-matching activity.";

    const stats = data.stats || {};
    const analysisCount = Number.isFinite(Number(stats.analysisCount)) ? Number(stats.analysisCount) : 0;
    const matchCount = Number.isFinite(Number(stats.jobMatchCount)) ? Number(stats.jobMatchCount) : 0;
    const averageScore = stats.averageScore !== null && Number.isFinite(Number(stats.averageScore))
      ? `${escapeHtml(stats.averageScore)}/100`
      : "—";
    root.querySelector("#dashboard-stats").innerHTML = `
      <article class="panel stat-card"><span>Total resume analyses</span><strong>${analysisCount}</strong></article>
      <article class="panel stat-card"><span>Average resume score</span><strong>${averageScore}</strong></article>
      <article class="panel stat-card"><span>Job matches</span><strong>${matchCount}</strong></article>`;

    const latest = data.latestAnalysis;
    if (latest) {
      const score = Number(latest.score);
      const scoreValid = Number.isFinite(score) && score >= 1 && score <= 100;
      root.querySelector(".score-empty").innerHTML = `<div class="score-ring ${scoreValid ? "" : "empty-ring"}" style="--score:${scoreValid ? score : 0}"><span>${scoreValid ? `${escapeHtml(score)}<small>/ 100</small>` : "—"}</span></div><div><h2>${escapeHtml(scoreValid ? "Your latest resume review" : "Score unavailable")}</h2><p>${escapeHtml(latest.fileName || "Resume analysis")}</p>${link(`${paths.analysis}/${encodeURIComponent(latest.id)}`, `View analysis ${icon("arrow")}`, "inline-link")}</div>`;
    } else {
      root.querySelector(".score-empty").innerHTML = `<div class="score-ring empty-ring"><span>—</span></div><div><h2>No resume analysis yet</h2><p>Upload a resume to get your first score and personalized feedback.</p>${link(paths.upload, `Analyze a resume ${icon("arrow")}`, "inline-link")}</div>`;
    }
    const recent = Array.isArray(data.recentAnalyses) ? data.recentAnalyses : [];
    const recentPanel = root.querySelector(".compact-empty");
    if (recent.length) {
      recentPanel.innerHTML = `<ul class="recent-list">${recent.slice(0, 4).map((item) => `<li>${link(`${paths.analysis}/${encodeURIComponent(item.id)}`, `<span class="recent-file">${icon("file")} ${escapeHtml(item.fileName || "Resume analysis")}</span><span class="recent-score">${Number.isFinite(Number(item.score)) ? `${escapeHtml(item.score)}/100` : "View"} ${icon("chevron")}</span>`, "recent-item")}</li>`).join("")}</ul>`;
    } else {
      recentPanel.innerHTML = `<p>Your analysis history will appear here when you review a resume.</p>${link(paths.upload, "Analyze a resume", "inline-link")}`;
    }
    root.querySelector("#dashboard-score-chart").innerHTML = scoreChartMarkup(recent);
  } catch (error) {
    if (version !== renderVersion) return;
    const root = app.querySelector("#dashboard-data");
    if (root) root.insertAdjacentHTML("beforeend", errorPanel(error.message, "dashboard"));
  }
}

async function loadAnalysis(id, version) {
  try {
    const data = await request(`/api/analyses/${encodeURIComponent(id)}`);
    if (version !== renderVersion) return;
    const root = app.querySelector("#analysis-data");
    if (root) root.innerHTML = resultPage(data.analysis || data);
  } catch (error) {
    if (version !== renderVersion) return;
    const root = app.querySelector("#analysis-data");
    if (root) root.innerHTML = `${pageHeading("RESUME ANALYSIS", "We couldn’t load this analysis.", "Your analysis results aren’t available right now.")}${errorPanel(error.message, `analysis:${id}`)}`;
  }
}

async function loadHistory(version) {
  try {
    const [analysisResponse, matchResponse] = await Promise.all([
      request("/api/analyses"),
      request("/api/job-matches"),
    ]);
    if (version !== renderVersion) return;
    const analyses = analysisResponse && analysisResponse.analyses;
    const matches = matchResponse && matchResponse.jobMatches;
    if (!Array.isArray(analyses) || !Array.isArray(matches)) {
      throw new Error("The service returned invalid dashboard history.");
    }
    const root = app.querySelector("#history-data");
    if (!root) return;
    const analysisHistory = root.querySelector("#analysis-history");
    const matchHistory = root.querySelector("#job-match-history");
    if (!analysisHistory || !matchHistory) return;
    analysisHistory.innerHTML = analysisHistoryMarkup(analyses);
    matchHistory.innerHTML = jobMatchHistoryMarkup(matches);
  } catch (error) {
    if (version !== renderVersion) return;
    const root = app.querySelector("#history-data");
    if (root) root.innerHTML = errorPanel(error.message, "history");
  }
}

function formatHistoryDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleString();
}

function analysisHistoryMarkup(analyses) {
  return analyses.length
    ? `<div class="history-header"><h2>Previous analyses</h2><span>${analyses.length} ${analyses.length === 1 ? "review" : "reviews"}</span></div><div class="history-list">${analyses.map((item) => `<a class="history-row" href="${href(`${paths.analysis}/${encodeURIComponent(item.id)}`)}"><span class="history-file-icon">${icon("file")}</span><span class="history-name"><strong>${escapeHtml(item.fileName || "Resume analysis")}</strong><small>${escapeHtml(formatHistoryDate(item.createdAt))}</small></span><span class="history-score">${Number.isFinite(Number(item.score)) ? `${escapeHtml(item.score)}<small>/100</small>` : "View"} ${icon("chevron")}</span></a>`).join("")}</div>`
    : `<div class="empty-state"><span class="empty-icon">${icon("history")}</span><h2>No analyses yet</h2><p>When you review a resume, your results will be saved here.</p>${buttonLink(paths.upload, "Analyze a resume", "button button-secondary", "arrow")}</div>`;
}

function jobMatchHistoryMarkup(matches) {
  return matches.length
    ? `<div class="history-header"><h2>Job matching history</h2><span>${matches.length} ${matches.length === 1 ? "match" : "matches"}</span></div><div class="history-list">${matches.map((item) => {
      const score = Number(item.matchScore);
      const matchingSkills = Array.isArray(item.matchingSkills) ? item.matchingSkills : [];
      const missingSkills = Array.isArray(item.missingSkills) ? item.missingSkills : [];
      const details = [
        matchingSkills.length ? `Matched: ${matchingSkills.join(", ")}` : "",
        missingSkills.length ? `To highlight if accurate: ${missingSkills.join(", ")}` : "",
      ].filter(Boolean).join(" · ");
      return `<div class="history-row match-history-row"><span class="history-file-icon">${icon("match")}</span><span class="history-name"><strong>${escapeHtml(item.fileName || "Resume match")}</strong><small>${escapeHtml(formatHistoryDate(item.createdAt))} · ${escapeHtml(item.summary || "Estimated job-description similarity")}</small>${details ? `<small class="history-detail">${escapeHtml(details)}</small>` : ""}</span><span class="history-score">${Number.isFinite(score) ? `${escapeHtml(score)}<small>% estimated</small>` : "—"}</span></div>`;
    }).join("")}</div>`
    : `<div class="empty-state"><span class="empty-icon">${icon("match")}</span><h2>No job matches yet</h2><p>Saved comparisons with job descriptions will appear here.</p>${buttonLink(paths.match, "Compare a resume", "button button-secondary", "arrow")}</div>`;
}

async function loadProfile(version) {
  try {
    const response = await request("/api/profile");
    if (version !== renderVersion) return;
    const profile = response.profile || response;
    const root = app.querySelector("#profile-data");
    if (root) root.innerHTML = `<form id="profile-form" class="profile-form"><div class="profile-avatar">${escapeHtml((profile.name || "U").slice(0, 1).toUpperCase())}</div><div class="profile-form-grid"><div class="field"><label class="field-label" for="profile-name">Full name</label><input class="input" id="profile-name" name="name" value="${escapeHtml(profile.name || "")}" minlength="2" maxlength="80" required /></div><div class="field"><label class="field-label" for="profile-email">Email address</label><input class="input" id="profile-email" name="email" type="email" value="${escapeHtml(profile.email || "")}" maxlength="254" required /></div></div><p class="form-message" role="status" aria-live="polite"></p><button class="button button-primary" type="submit">Save changes ${icon("arrow")}</button></form>`;
    root.querySelector("#profile-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      if (!form.reportValidity()) return;
      const button = form.querySelector('button[type="submit"]');
      setLoading(button, true, "Saving…");
      try {
        await request("/api/profile", { method: "PUT", body: Object.fromEntries(new FormData(form).entries()) });
        showMessage(form.querySelector(".form-message"), "Your profile has been updated.", "success");
      } catch (error) {
        showMessage(form.querySelector(".form-message"), error.message);
      } finally {
        setLoading(button, false);
      }
    });
  } catch (error) {
    if (version !== renderVersion) return;
    const root = app.querySelector("#profile-data");
    if (root) root.innerHTML = errorPanel(error.message, "profile");
  }
}

app.addEventListener("click", (event) => {
  const button = event.target.closest("[data-retry]");
  if (!button) return;
  const action = button.dataset.retry;
  const version = ++renderVersion;
  if (action === "dashboard") loadDashboard(version);
  else if (action === "history") {
    const root = app.querySelector("#history-data");
    if (root) root.innerHTML = historyLoadingMarkup();
    loadHistory(version);
  } else if (action === "profile") {
    const root = app.querySelector("#profile-data");
    if (root) root.innerHTML = `<div class="loading-state"><span class="spinner"></span>Loading your profile</div>`;
    loadProfile(version);
  } else if (action.startsWith("analysis:")) {
    const id = action.slice("analysis:".length);
    const root = app.querySelector("#analysis-data");
    if (root) root.innerHTML = `<div class="loading-state"><span class="spinner"></span>Loading analysis</div>`;
    loadAnalysis(id, version);
  }
});

window.addEventListener("hashchange", render);
render();
