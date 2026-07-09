"""
Deterministic RAG scoring engine.
Computes a composite Red/Amber/Green status from parsed project data
using the weighted signal framework defined in rag_methodology.md.
"""

import re
from datetime import datetime
from dataclasses import dataclass, field
from parser import ProjectData, Task


@dataclass
class SignalScore:
    name: str
    value: str  # "Green", "Amber", "Red"
    numeric: float  # 3, 2, 1
    weight: float
    detail: str = ""


@dataclass
class RAGResult:
    status: str  # "Green", "Amber", "Red"
    composite_score: float
    signals: list[SignalScore] = field(default_factory=list)
    overrides_applied: list[str] = field(default_factory=list)
    data_gaps: list[str] = field(default_factory=list)
    summary_stats: dict = field(default_factory=dict)


def _parse_variance_days(var_str: str) -> float | None:
    if not var_str or var_str.strip() in ("", "None"):
        return None
    match = re.search(r"(-?\d+\.?\d*)\s*d", var_str)
    if match:
        return float(match.group(1))
    try:
        return float(var_str)
    except ValueError:
        return None


def _color_to_score(color: str) -> float:
    c = color.strip().lower()
    if c == "green":
        return 3.0
    if c in ("yellow", "amber"):
        return 2.0
    if c == "red":
        return 1.0
    return 2.0


def _score_to_color(score: float) -> str:
    if score >= 2.5:
        return "Green"
    if score >= 1.8:
        return "Amber"
    return "Red"


def _active_tasks(tasks: list[Task]) -> list[Task]:
    return [t for t in tasks if t.status in ("In Progress", "Not Started")
            and not t.not_applicable]


def _compute_schedule_variance(tasks: list[Task], summary_health: str = "") -> SignalScore:
    variances = []
    for t in tasks:
        if t.status in ("In Progress", "Completed"):
            v = _parse_variance_days(t.variance)
            if v is not None:
                variances.append(v)

    if len(variances) < 3:
        if summary_health.lower() == "red":
            return SignalScore(
                name="Schedule Variance",
                value="Red", numeric=1.0, weight=0.30,
                detail=f"Only {len(variances)} variance data point(s); "
                       f"summary sheet reports Red schedule health"
            )
        if not variances:
            return SignalScore(
                name="Schedule Variance",
                value="Amber", numeric=2.0, weight=0.30,
                detail="No variance data available — defaulting to Amber"
            )

    avg = sum(variances) / len(variances)
    neg_count = sum(1 for v in variances if v < -5)

    if avg >= -5:
        color, score = "Green", 3.0
    elif avg >= -15:
        color, score = "Amber", 2.0
    else:
        color, score = "Red", 1.0

    return SignalScore(
        name="Schedule Variance",
        value=color, numeric=score, weight=0.30,
        detail=f"Avg variance: {avg:.1f}d across {len(variances)} tasks "
               f"({neg_count} tasks > 5d behind)"
    )


def _compute_completion_rate(data: ProjectData, ref_date: datetime) -> SignalScore:
    s = data.summary
    start = s.start_date
    end = s.end_date
    actual_pct = s.percent_complete

    if not start or not end or not actual_pct:
        return SignalScore(
            name="Completion Rate",
            value="Amber", numeric=2.0, weight=0.25,
            detail="Insufficient summary data — defaulting to Amber"
        )

    total_days = (end - start).days or 1
    elapsed_days = (ref_date - start).days
    expected_pct = min(1.0, max(0.0, elapsed_days / total_days))
    gap = expected_pct - actual_pct

    if gap <= 0.05:
        color, score = "Green", 3.0
    elif gap <= 0.15:
        color, score = "Amber", 2.0
    else:
        color, score = "Red", 1.0

    return SignalScore(
        name="Completion Rate",
        value=color, numeric=score, weight=0.25,
        detail=f"Expected: {expected_pct:.0%}, Actual: {actual_pct:.0%}, "
               f"Gap: {gap:.0%}"
    )


def _compute_milestone_health(tasks: list[Task]) -> SignalScore:
    milestones = [t for t in tasks if t.level is not None and t.level <= 1
                  and t.status in ("In Progress", "Not Started")]

    if not milestones:
        milestones = [t for t in tasks if t.phase_milestone
                      and t.status in ("In Progress", "Not Started")]

    if not milestones:
        red_active = [t for t in tasks
                      if t.schedule_health.lower() == "red"
                      and t.status in ("In Progress", "Not Started")]
        if red_active:
            names = [t.name for t in red_active if t.name][:3]
            return SignalScore(
                name="Milestone Health",
                value="Red", numeric=1.0, weight=0.20,
                detail=f"{len(red_active)} active tasks with Red health: {', '.join(names)}"
            )
        return SignalScore(
            name="Milestone Health",
            value="Green", numeric=3.0, weight=0.20,
            detail="No active milestones found"
        )

    has_red = any(t.schedule_health.lower() == "red" for t in milestones)
    has_amber = any(t.schedule_health.lower() in ("yellow", "amber") for t in milestones)

    red_names = [t.name for t in milestones if t.schedule_health.lower() == "red"]

    if has_red:
        color, score = "Red", 1.0
        detail = f"Red milestones: {', '.join(red_names[:3])}"
    elif has_amber:
        color, score = "Amber", 2.0
        detail = "Active milestones have Amber health"
    else:
        color, score = "Green", 3.0
        detail = "All active milestones are Green"

    return SignalScore(
        name="Milestone Health",
        value=color, numeric=score, weight=0.20,
        detail=detail
    )


def _compute_blocker_density(tasks: list[Task]) -> SignalScore:
    active = _active_tasks(tasks)
    total = len(active) or 1

    blocked = [t for t in active if t.on_hold or t.at_risk]
    density = len(blocked) / total

    if density < 0.03:
        color, score = "Green", 3.0
    elif density <= 0.08:
        color, score = "Amber", 2.0
    else:
        color, score = "Red", 1.0

    blocker_names = [t.name for t in blocked if t.name][:5]

    return SignalScore(
        name="Blocker Density",
        value=color, numeric=score, weight=0.15,
        detail=f"{len(blocked)}/{total} tasks blocked ({density:.1%})"
               + (f" — {', '.join(blocker_names)}" if blocker_names else "")
    )


def _compute_scope_risk(tasks: list[Task], ref_date: datetime) -> SignalScore:
    overdue_not_started = []
    for t in tasks:
        if t.status == "Not Started" and t.start_date and t.start_date < ref_date:
            overdue_not_started.append(t)

    count = len(overdue_not_started)

    if count == 0:
        color, score = "Green", 3.0
    elif count <= 3:
        color, score = "Amber", 2.0
    else:
        color, score = "Red", 1.0

    names = [t.name for t in overdue_not_started if t.name][:5]

    return SignalScore(
        name="Scope & Integration Risk",
        value=color, numeric=score, weight=0.10,
        detail=f"{count} tasks past start date but not begun"
               + (f" — {', '.join(names)}" if names else "")
    )


def compute_rag(data: ProjectData, ref_date: datetime | None = None) -> RAGResult:
    if ref_date is None:
        ref_date = data.summary.today_date or datetime.now()

    signals = [
        _compute_schedule_variance(data.tasks, data.summary.schedule_health),
        _compute_completion_rate(data, ref_date),
        _compute_milestone_health(data.tasks),
        _compute_blocker_density(data.tasks),
        _compute_scope_risk(data.tasks, ref_date),
    ]

    data_gaps = [s.detail for s in signals if "defaulting" in s.detail.lower()
                 or "insufficient" in s.detail.lower()
                 or "no variance" in s.detail.lower()]

    total_weight = sum(s.weight for s in signals)
    composite = sum(s.numeric * s.weight for s in signals) / (total_weight or 1)

    status = _score_to_color(composite)
    overrides = []

    at_risk_tasks = [t for t in data.tasks if t.at_risk]
    if at_risk_tasks and status == "Green":
        status = "Amber"
        overrides.append(
            f"Override: {len(at_risk_tasks)} at-risk task(s) force minimum Amber"
        )

    on_hold_tasks = [t for t in data.tasks if t.on_hold]
    if len(on_hold_tasks) > 3 and status == "Green":
        status = "Amber"
        overrides.append(
            f"Override: {len(on_hold_tasks)} on-hold tasks force minimum Amber"
        )

    red_milestones = [t for t in data.tasks
                      if t.level is not None and t.level <= 1
                      and t.schedule_health.lower() == "red"
                      and t.status == "In Progress"]
    for m in red_milestones:
        v = _parse_variance_days(m.variance)
        if v is not None and v < -20:
            status = "Red"
            overrides.append(
                f"Override: Milestone '{m.name}' is Red with {v:.0f}d variance → forced Red"
            )
            break

    total_tasks = len(data.tasks)
    summary_stats = {
        "total_tasks": total_tasks,
        "completed": sum(1 for t in data.tasks if t.status == "Completed"),
        "in_progress": sum(1 for t in data.tasks if t.status == "In Progress"),
        "not_started": sum(1 for t in data.tasks if t.status == "Not Started"),
        "on_hold": sum(1 for t in data.tasks if t.on_hold),
        "at_risk": sum(1 for t in data.tasks if t.at_risk),
        "percent_complete": data.summary.percent_complete,
        "project_manager": data.summary.project_manager,
        "project_stage": data.summary.project_stage,
        "ref_date": ref_date.strftime("%Y-%m-%d"),
    }

    return RAGResult(
        status=status,
        composite_score=round(composite, 2),
        signals=signals,
        overrides_applied=overrides,
        data_gaps=data_gaps,
        summary_stats=summary_stats,
    )
