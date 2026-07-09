"""
Project Health Reporting Agent.
Reads project plans, computes RAG status using deterministic scoring,
and uses Gemini to generate plain-English reasoning.
"""

import os
import sys
import json
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv
from google import genai

from parser import parse_project_file, ProjectData
from rag_engine import compute_rag, RAGResult

load_dotenv()

MODEL = "gemini-2.5-flash"


def _init_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY not set. Copy .env.example to .env and add your key.")
        sys.exit(1)
    return genai.Client(api_key=api_key)


def _build_context(data: ProjectData, rag: RAGResult) -> str:
    lines = []
    lines.append(f"PROJECT: {data.summary.project_name or 'Unknown'}")
    lines.append(f"Manager: {data.summary.project_manager}")
    lines.append(f"Timeline: {data.summary.start_date} → {data.summary.end_date}")
    lines.append(f"Stage: {data.summary.project_stage}")
    lines.append(f"Overall Completion: {data.summary.percent_complete:.0%}")
    lines.append(f"Schedule Health (from plan): {data.summary.schedule_health}")
    lines.append(f"Report Date: {rag.summary_stats.get('ref_date', 'N/A')}")
    lines.append("")

    lines.append("--- TASK DISTRIBUTION ---")
    lines.append(f"Completed: {rag.summary_stats['completed']}")
    lines.append(f"In Progress: {rag.summary_stats['in_progress']}")
    lines.append(f"Not Started: {rag.summary_stats['not_started']}")
    lines.append(f"On Hold: {rag.summary_stats['on_hold']}")
    lines.append(f"At Risk: {rag.summary_stats['at_risk']}")
    lines.append("")

    lines.append("--- RAG SIGNAL SCORES ---")
    for s in rag.signals:
        lines.append(f"  {s.name}: {s.value} (score {s.numeric}/3, weight {s.weight:.0%})")
        lines.append(f"    → {s.detail}")
    lines.append(f"  Composite Score: {rag.composite_score}/3.0")
    lines.append(f"  Computed Status: {rag.status}")
    lines.append("")

    if rag.overrides_applied:
        lines.append("--- OVERRIDES ---")
        for o in rag.overrides_applied:
            lines.append(f"  {o}")
        lines.append("")

    if rag.data_gaps:
        lines.append("--- DATA GAPS ---")
        for g in rag.data_gaps:
            lines.append(f"  {g}")
        lines.append("")

    at_risk_tasks = [t for t in data.tasks
                     if t.status in ("In Progress", "Not Started")
                     and (t.schedule_health.lower() == "red" or t.at_risk or t.on_hold)]
    if at_risk_tasks:
        lines.append("--- KEY RISK TASKS (sample) ---")
        for t in at_risk_tasks[:15]:
            lines.append(
                f"  [{t.schedule_health}] {t.name} | {t.status} | "
                f"{t.percent_complete or 0:.0%} | var={t.variance}"
                + (" | AT RISK" if t.at_risk else "")
                + (" | ON HOLD" if t.on_hold else "")
            )
        if len(at_risk_tasks) > 15:
            lines.append(f"  ... and {len(at_risk_tasks) - 15} more")
        lines.append("")

    if data.comments:
        lines.append("--- STAKEHOLDER COMMENTS ---")
        for c in data.comments[:10]:
            lines.append(f"  [{c.author}] {c.text}")
        lines.append("")

    return "\n".join(lines)


WEEKLY_PROMPT = """You are a project health analyst for an S2P (Source-to-Pay) implementation.
Based on the project data below, write a concise weekly health report.

Structure your response exactly as:

## Weekly Project Health Report
**Project:** [name]
**Report Date:** [date]
**RAG Status:** [RED/AMBER/GREEN]

### Executive Summary
[2-3 sentences: overall health, key concern, and trajectory]

### Schedule Analysis
[What's on track, what's slipping, and by how much]

### Key Risks and Blockers
[Bullet list of top 3-5 active risks with impact]

### Recommendations
[2-3 specific, actionable next steps for the project manager]

### Data Quality Notes
[Any missing data or assumptions made]

Rules:
- Be specific: name tasks, cite numbers, reference dates
- Plain English: a VP should understand this without S2P expertise
- Don't repeat raw data — interpret it
- If data is missing or messy, say what you couldn't assess and why

PROJECT DATA:
{context}
"""


SYNTHESIS_PROMPT = """You are a senior project portfolio analyst preparing a monthly executive synthesis.
You have weekly health reports from multiple S2P implementation projects.
Write a cross-project synthesis that identifies trends, emerging risks, and recommendations.

Structure your response as JSON with this schema:
{{
  "title": "Monthly Project Portfolio Health — [Month Year]",
  "overall_status": "RED/AMBER/GREEN",
  "executive_summary": "2-3 sentences",
  "slides": [
    {{
      "title": "slide title",
      "bullets": ["point 1", "point 2", ...],
      "speaker_notes": "what the presenter should say"
    }}
  ]
}}

Generate 5-7 slides covering:
1. Portfolio overview (project count, overall health distribution)
2. Cross-project trends (common patterns, recurring issues)
3. Individual project snapshots (1 slide per project, key metrics)
4. Emerging risks (what could go wrong next month)
5. Recommendations (executive-level, actionable)

Rules:
- Think like a VP presenting to a client — insights over data dumps
- Identify TRENDS across projects, don't just summarize each one
- Each bullet should be a complete thought, not a fragment
- Speaker notes should guide the presenter on what to emphasize

PROJECT REPORTS:
{reports}
"""


def generate_weekly_report(data: ProjectData, rag: RAGResult, client: genai.Client) -> str:
    context = _build_context(data, rag)
    prompt = WEEKLY_PROMPT.format(context=context)

    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
    )
    return response.text


def generate_monthly_synthesis(reports: list[str], client: genai.Client) -> dict:
    combined = "\n\n---\n\n".join(reports)
    prompt = SYNTHESIS_PROMPT.format(reports=combined)

    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
    )

    text = response.text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1]
        if text.endswith("```"):
            text = text[:-3]

    return json.loads(text)


def run_weekly(file_paths: list[str], output_dir: str = "outputs/weekly") -> list[str]:
    client = _init_client()
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    reports = []

    for fp in file_paths:
        print(f"\nProcessing: {fp}")
        data = parse_project_file(fp)

        if data.parse_warnings:
            print(f"  Warnings: {data.parse_warnings}")

        rag = compute_rag(data)
        print(f"  RAG Status: {rag.status} (score: {rag.composite_score})")

        report = generate_weekly_report(data, rag, client)
        reports.append(report)

        project_slug = Path(fp).stem.replace(" ", "_").lower()
        date_str = datetime.now().strftime("%Y-%m-%d")
        out_path = Path(output_dir) / f"{project_slug}_{date_str}.md"
        out_path.write_text(report, encoding="utf-8")
        print(f"  Report saved: {out_path}")

    return reports


def run_monthly(file_paths: list[str],
                weekly_dir: str = "outputs/weekly",
                monthly_dir: str = "outputs/monthly") -> dict:
    reports = run_weekly(file_paths, weekly_dir)

    print("\nGenerating monthly synthesis...")
    client = _init_client()
    synthesis = generate_monthly_synthesis(reports, client)

    Path(monthly_dir).mkdir(parents=True, exist_ok=True)
    date_str = datetime.now().strftime("%Y-%m-%d")
    json_path = Path(monthly_dir) / f"synthesis_{date_str}.json"
    json_path.write_text(json.dumps(synthesis, indent=2), encoding="utf-8")
    print(f"  Synthesis saved: {json_path}")

    return synthesis


if __name__ == "__main__":
    data_dir = Path("data")
    plans = sorted(data_dir.glob("*.xlsx"))

    if not plans:
        print("No .xlsx files found in data/ directory")
        sys.exit(1)

    print(f"Found {len(plans)} project plan(s): {[p.name for p in plans]}")
    file_paths = [str(p) for p in plans]

    mode = sys.argv[1] if len(sys.argv) > 1 else "monthly"

    if mode == "weekly":
        run_weekly(file_paths)
    elif mode == "monthly":
        synthesis = run_monthly(file_paths)
        from presentation import generate_presentation
        generate_presentation(synthesis)
    else:
        print(f"Usage: python agent.py [weekly|monthly]")
        sys.exit(1)
