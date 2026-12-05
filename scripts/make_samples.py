"""Generate the fictional demo dataset in samples/.

All people, emails, phone numbers and colleges here are invented. No real candidate data is used.
Run:  python scripts/make_samples.py      (needs: pip install reportlab)
"""
from pathlib import Path

from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples"
RES = OUT / "resumes"
RES.mkdir(parents=True, exist_ok=True)

JD = """Job Description: Full-Stack Software Engineer (Graduate)

About the role
Join a small product team building an internal operations platform. You will own features end to end:
clarify the requirement, model the data, build the API and the UI, write tests and document the release.

Responsibilities
- Ship features across database, backend and frontend.
- Build responsive, mobile-first interfaces for non-technical users.
- Implement authentication, role-based access and data-security controls.
- Integrate third-party APIs (Google Workspace, real-time messaging, LLM services).
- Write automated tests and keep CI green; fix root causes.
- Keep the codebase healthy: refactoring, dependency updates, documentation.

Skills
- TypeScript, React, Next.js (App Router, server components)
- SQL databases, Prisma ORM, schema migrations
- REST and real-time APIs (WebSockets), PWA, web push
- Jest, ESLint, GitHub Actions CI
- Working with LLM APIs and AI coding assistants
- Git in a small team with trunk-based development
"""

# name, branch, cgpa, headline, skills, projects, experience
PEOPLE = [
    ("Aarav Mehta", "CMPN", 8.6, "Full-stack developer focused on Next.js and TypeScript",
     "TypeScript, React, Next.js 14 (App Router), Node.js, PostgreSQL, Prisma, Jest, GitHub Actions, Tailwind",
     ["FieldOps - PWA for field technicians: Next.js App Router, server actions, Prisma + PostgreSQL, "
      "web push notifications, offline mode. 60+ Jest tests, CI on GitHub Actions.",
      "ChatDesk - real-time support chat with WebSockets, role-based auth (NextAuth) and an OpenAI-powered reply suggester."],
     "Software intern, 6 months: built admin dashboards in React + TypeScript, wrote Prisma migrations, "
     "raised test coverage from 40% to 75%."),
    ("Diya Kulkarni", "INFT", 8.9, "Frontend-leaning engineer with strong testing habits",
     "TypeScript, React, Next.js, Redux, Jest, React Testing Library, Cypress, REST APIs, MySQL",
     ["ShopLite - responsive e-commerce storefront in Next.js with SSR, Stripe test mode, Cypress E2E tests.",
      "A11y Checker - Chrome extension auditing accessibility issues, published with 300+ users."],
     "Frontend intern, 3 months: built reusable component library, set up ESLint + Prettier + CI."),
    ("Kabir Shah", "CMPN", 7.4, "Backend developer, APIs and databases",
     "Node.js, Express, TypeScript, PostgreSQL, Prisma, Redis, Docker, Jest, Socket.IO",
     ["RideShare API - REST + Socket.IO backend for live driver tracking, Prisma migrations, Docker Compose, Jest integration tests.",
      "Rate limiter library - token bucket middleware for Express, published on npm."],
     "Backend intern, 4 months: designed schema for invoicing module, added background jobs with BullMQ."),
    ("Ishita Rao", "AI", 9.2, "ML enthusiast exploring LLM applications",
     "Python, PyTorch, LangChain, FastAPI, React (basic), SQL, Gemini API, OpenAI API",
     ["DocQA - RAG chatbot over college PDFs using FastAPI, embeddings and a small React frontend.",
      "Sentiment tracker - fine-tuned BERT on product reviews, 91% F1."],
     "Research intern: built evaluation scripts for LLM prompts."),
    ("Rohan Desai", "INFT", 8.1, "MERN stack developer",
     "JavaScript, React, Node.js, Express, MongoDB, REST APIs, Git, Bootstrap",
     ["Hostel Manager - MERN app for room allocation and complaints with JWT auth.",
      "Blog platform - Markdown editor, comments, image upload to Cloudinary."],
     "Freelance: built 3 small business websites."),
    ("Meera Iyer", "CMPN", 8.4, "Product-minded full-stack engineer",
     "TypeScript, Next.js, React, tRPC, Prisma, PlanetScale (MySQL), Vitest, Playwright, GitHub Actions, Vercel",
     ["TeamPulse - Next.js + tRPC + Prisma app for weekly team check-ins with Google Workspace login and Slack webhooks.",
      "Expense splitter PWA - installable, offline-first, push reminders."],
     "Open-source: 12 merged PRs to a popular React form library (docs, tests, bug fixes)."),
    ("Arjun Nair", "MECH", 7.9, "Mechanical engineer moving into software",
     "Python, C++, MATLAB, SolidWorks, basic HTML/CSS",
     ["Gearbox simulator - MATLAB model of gear wear.",
      "Personal website - static HTML/CSS portfolio."],
     "Design intern at an automotive supplier."),
    ("Sneha Patil", "ECS", 8.0, "Embedded and IoT developer",
     "C, Embedded C, Arduino, ESP32, MQTT, Python, Node-RED, basic React",
     ["Smart energy meter - ESP32 + MQTT with a Node-RED dashboard.",
      "Home automation - voice-controlled relays via Google Assistant."],
     "IoT intern: firmware for sensor nodes."),
    ("Vivaan Joshi", "CMPN", 7.1, "Full-stack developer and hackathon regular",
     "TypeScript, React, Next.js, Supabase (Postgres), Prisma, WebSockets, OpenAI API, Tailwind, Git",
     ["StudyBuddy - Next.js app with Supabase auth and real-time collaborative notes; won 2 hackathons.",
      "Resume Roaster - LLM-powered resume feedback app, 1k users in first week."],
     "Hackathons: 5 participations, 2 wins. Teaching assistant for web development lab."),
    ("Ananya Gupta", "INFT", 8.7, "Java backend developer",
     "Java, Spring Boot, MySQL, Hibernate, JUnit, REST APIs, Docker, Angular (basic)",
     ["Library system - Spring Boot REST API with JWT and JUnit tests.",
      "Bank ledger - transactional service with optimistic locking."],
     "Backend intern: wrote REST endpoints and JUnit tests for a fintech startup."),
    ("Yash Thakur", "AIDS", 8.3, "Data analyst",
     "Python, Pandas, SQL, Power BI, Excel, Tableau, scikit-learn",
     ["Sales dashboard - Power BI report for a retail chain.",
      "Churn prediction - logistic regression model with 84% accuracy."],
     "Data intern: automated weekly Excel reports with Python."),
    ("Nisha Fernandes", "CMPN", 8.2, "Full-stack developer with DevOps interest",
     "TypeScript, React, Node.js, NestJS, PostgreSQL, TypeORM, Jest, Docker, GitHub Actions, AWS",
     ["TaskFlow - Kanban app with NestJS + React, role-based access, Jest unit tests, CI/CD to AWS.",
      "Uptime bot - monitors URLs and sends alerts over Telegram."],
     "DevOps intern: migrated CI from Jenkins to GitHub Actions, cut build time by 40%."),
]


def make_resume(path, person):
    name, branch, cgpa, headline, skills, projects, exp = person
    st = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(path), pagesize=A4, topMargin=40, bottomMargin=40)
    email = name.lower().replace(" ", ".") + "@example.com"
    parts = [
        Paragraph(name, st["Title"]),
        Paragraph(f"{headline}<br/>{email} | +91 90000 0{sum(map(ord, name)) % 10000:04d} | github.com/{name.split()[0].lower()}-dev", st["Normal"]),
        Spacer(1, 10),
        Paragraph("Education", st["Heading2"]),
        Paragraph(f"B.E. ({branch}), Example Institute of Technology, 2026. CGPA {cgpa}/10", st["Normal"]),
        Paragraph("Skills", st["Heading2"]),
        Paragraph(skills, st["Normal"]),
        Paragraph("Projects", st["Heading2"]),
        *[Paragraph("• " + p, st["Normal"]) for p in projects],
        Paragraph("Experience", st["Heading2"]),
        Paragraph(exp, st["Normal"]),
    ]
    doc.build(parts)
    return email


def main():
    (OUT / "job_description.txt").write_text(JD, encoding="utf-8")
    wb = Workbook()
    ws = wb.active
    ws.title = "Form Responses 1"
    ws.append(["Sr No", "Name", "Contact No", "Email id", "Branch", "BE CGPA", "Resume"])
    for i, p in enumerate(PEOPLE, 1):
        fname = p[0].lower().replace(" ", "_") + ".pdf"
        email = make_resume(RES / fname, p)
        ws.append([i, p[0], f"900000{i:04d}", email, p[1], p[2], f"resumes/{fname}"])
    wb.save(OUT / "sample_candidates.xlsx")
    print(f"Wrote {len(PEOPLE)} resumes to {RES}")


if __name__ == "__main__":
    main()
