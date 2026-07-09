# RAG Status Methodology — Project Health Reporting

## Overview

This framework assigns a **Red / Amber / Green** status to S2P implementation projects by evaluating five weighted signals extracted from project plan data. The approach combines deterministic rule-based scoring with LLM-driven interpretation to handle incomplete or ambiguous data gracefully.

## Health Signals and Weights

| Signal | Weight | Data Source |
|---|---|---|
| **Schedule Variance** | 30% | Baseline vs. actual dates, variance field |
| **Task Completion Rate** | 25% | % complete relative to elapsed timeline |
| **Milestone Health** | 20% | Status of phase-level milestones |
| **Blocker Density** | 15% | On-hold tasks, at-risk flags, unresolved dependencies |
| **Scope & Integration Risk** | 10% | Not-started tasks past due, integration readiness |

## Signal Definitions

**Schedule Variance** — Measures drift between planned and actual timelines. Computed as the average variance (in days) across in-progress and recently completed tasks. Negative variance = behind schedule.

**Task Completion Rate** — Compares actual completion percentage against expected completion based on elapsed project duration. A project 60% through its timeline should be roughly 60% complete; significant gaps signal trouble.

**Milestone Health** — Evaluates the RAG status of phase-level milestones (Level 0–1 tasks). A single Red milestone in an active phase dominates the signal.

**Blocker Density** — Counts tasks flagged as On Hold, At Risk, or with unresolved predecessor dependencies, normalized against total active tasks.

**Scope & Integration Risk** — Flags tasks with past-due start dates that haven't begun, and tracks integration-related tasks (SSO, data migration, API connections) that are prerequisites for downstream phases.

## Scoring Rules

Each signal produces a score: **Green (3)**, **Amber (2)**, or **Red (1)**.

| Signal | Green | Amber | Red |
|---|---|---|---|
| Schedule Variance | avg ≥ −5 days | −5 to −15 days | < −15 days |
| Completion Rate | gap ≤ 5% | 5–15% behind | >15% behind |
| Milestone Health | All active milestones Green | Any Amber milestone | Any Red milestone |
| Blocker Density | < 3% of tasks blocked | 3–8% blocked | > 8% blocked |
| Scope Risk | No overdue not-started tasks | 1–3 overdue | > 3 overdue |

**Composite Score** = Σ (signal_score × weight)

- **Green**: composite ≥ 2.5
- **Amber**: 1.8 ≤ composite < 2.5
- **Red**: composite < 1.8

## Override Rules

Certain conditions force a status regardless of composite score:
- Any task flagged `At Risk = True` → floor at **Amber**
- More than 3 tasks On Hold → floor at **Amber**
- Active phase milestone is Red with variance > 20 days → force **Red**

## Handling Incomplete Data

Real project plans often have missing fields (blank variance, unparseable dates, missing completion percentages). The agent handles this by:

1. **Skipping unparseable fields** rather than assuming defaults — missing data is flagged in the report rather than silently zeroed.
2. **Weighting signals proportionally** — if a signal cannot be computed, its weight is redistributed across computable signals.
3. **LLM interpretation** — the Gemini model reads raw task data and comments to surface qualitative risks that structured scoring misses (e.g., stakeholder sentiment from comment threads, recurring delays in a specific module).

## Assumptions

- The "today" reference date is read from the Summary sheet or defaults to the current date.
- Baseline dates, when present, represent the originally agreed schedule.
- Phase/Milestone tasks (Level 0–1) carry more weight than leaf-level tasks for milestone health.
- The Comments sheet, when populated, provides qualitative context the LLM uses for reasoning.
