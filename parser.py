"""
Parses Zycus S2P project plan Excel files into structured data.
Handles both known formats (S2P Project and Project Plan B) and adapts
to column variations by matching on header names.
"""

import openpyxl
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Task:
    name: str = ""
    status: str = ""
    percent_complete: float | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None
    baseline_start: datetime | None = None
    baseline_finish: datetime | None = None
    variance: str | None = None
    schedule_health: str = ""
    level: int | None = None
    phase_milestone: str = ""
    at_risk: bool = False
    on_hold: bool = False
    not_applicable: bool = False
    owner: str = ""
    assigned_to: str = ""
    duration: str = ""
    predecessors: str = ""
    status_comment: str = ""
    area: str = ""


@dataclass
class Comment:
    row_ref: str = ""
    text: str = ""
    author: str = ""
    timestamp: str = ""


@dataclass
class ProjectSummary:
    project_name: str = ""
    project_manager: str = ""
    start_date: datetime | None = None
    end_date: datetime | None = None
    not_started: int = 0
    in_progress: int = 0
    completed: int = 0
    on_hold: int = 0
    at_risk: str = ""
    project_stage: str = ""
    percent_complete: float = 0.0
    schedule_health: str = ""
    today_date: datetime | None = None
    duration: str = ""
    project_status: str = ""


@dataclass
class ProjectData:
    file_path: str = ""
    summary: ProjectSummary = field(default_factory=ProjectSummary)
    tasks: list[Task] = field(default_factory=list)
    comments: list[Comment] = field(default_factory=list)
    parse_warnings: list[str] = field(default_factory=list)


HEADER_ALIASES = {
    "task name": "task_name",
    "task_name": "task_name",
    "status": "status",
    "% complete": "percent_complete",
    "start date": "start_date",
    "end date": "end_date",
    "baseline start": "baseline_start",
    "baseline finish": "baseline_finish",
    "baseline start2": "baseline_start",
    "baseline finish2": "baseline_finish",
    "variance": "variance",
    "variance2": "variance",
    "schedule health": "schedule_health",
    "level": "level",
    "phase/milestone": "phase_milestone",
    "at risk?": "at_risk",
    "on hold?": "on_hold",
    "not applicable?": "not_applicable",
    "owner": "owner",
    "ownership": "owner",
    "assigned to": "assigned_to",
    "duration": "duration",
    "predecessors": "predecessors",
    "status comment": "status_comment",
    "area": "area",
    "project manager": "project_manager",
    "ancestors": "level",
}


def _safe_date(val) -> datetime | None:
    if isinstance(val, datetime):
        return val
    if isinstance(val, str):
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(val.strip(), fmt)
            except ValueError:
                continue
    return None


def _safe_float(val) -> float | None:
    if val is None:
        return None
    try:
        v = float(val)
        return v if 0 <= v <= 1 else v / 100 if 0 <= v <= 100 else None
    except (ValueError, TypeError):
        return None


def _safe_bool(val) -> bool:
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("true", "yes", "1", "high")


def _safe_int(val) -> int | None:
    if val is None:
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _detect_columns(header_row: list) -> dict[str, int]:
    mapping = {}
    for idx, cell_val in enumerate(header_row):
        if cell_val is None:
            continue
        key = str(cell_val).strip().lower()
        if key in HEADER_ALIASES:
            field_name = HEADER_ALIASES[key]
            if field_name not in mapping:
                mapping[field_name] = idx
    return mapping


def _parse_task_sheet(ws) -> tuple[list[Task], list[str], dict[str, int] | None]:
    tasks = []
    warnings = []

    all_rows = list(ws.iter_rows(values_only=True))
    if not all_rows:
        warnings.append("Task sheet is empty")
        return tasks, warnings, None

    col_map = _detect_columns(list(all_rows[0]))

    if "task_name" not in col_map and "status" not in col_map:
        for i, row in enumerate(all_rows[:5]):
            candidate = _detect_columns(list(row))
            if "task_name" in candidate or "status" in candidate:
                col_map = candidate
                all_rows = all_rows[i + 1:]
                break

    if "task_name" not in col_map:
        warnings.append("Could not locate 'Task Name' column — using positional fallback")

    for row_vals in all_rows[1:] if col_map else all_rows:
        vals = list(row_vals)
        if all(v is None for v in vals):
            continue

        t = Task()

        def _get(field_name, default=None):
            idx = col_map.get(field_name)
            if idx is not None and idx < len(vals):
                return vals[idx]
            return default

        t.name = str(_get("task_name", "") or "")
        t.status = str(_get("status", "") or "")
        t.percent_complete = _safe_float(_get("percent_complete"))
        t.start_date = _safe_date(_get("start_date"))
        t.end_date = _safe_date(_get("end_date"))
        t.baseline_start = _safe_date(_get("baseline_start"))
        t.baseline_finish = _safe_date(_get("baseline_finish"))
        t.variance = str(_get("variance", "") or "")
        t.schedule_health = str(_get("schedule_health", "") or "")
        t.level = _safe_int(_get("level"))
        t.phase_milestone = str(_get("phase_milestone", "") or "")
        t.at_risk = _safe_bool(_get("at_risk"))
        t.on_hold = _safe_bool(_get("on_hold"))
        t.not_applicable = _safe_bool(_get("not_applicable"))
        t.owner = str(_get("owner", "") or "")
        t.assigned_to = str(_get("assigned_to", "") or "")
        t.duration = str(_get("duration", "") or "")
        t.predecessors = str(_get("predecessors", "") or "")
        t.status_comment = str(_get("status_comment", "") or "")
        t.area = str(_get("area", "") or "")

        if t.name or t.status:
            tasks.append(t)

    if not tasks:
        warnings.append("No tasks parsed from task sheet")

    return tasks, warnings, col_map


def _parse_comments_sheet(ws) -> list[Comment]:
    comments = []
    for row in ws.iter_rows(values_only=True):
        vals = [str(v) if v is not None else "" for v in row]
        text_parts = [v for v in vals if v.strip()]
        if not text_parts:
            continue

        c = Comment()
        if len(vals) >= 4:
            c.row_ref = vals[0]
            c.text = vals[1]
            c.author = vals[2]
            c.timestamp = vals[3]
        else:
            c.text = " | ".join(text_parts)
        if c.text.strip():
            comments.append(c)
    return comments


def _parse_summary_sheet(ws) -> ProjectSummary:
    s = ProjectSummary()
    kv = {}
    for row in ws.iter_rows(values_only=True):
        vals = list(row)
        if len(vals) >= 2 and vals[0] is not None:
            kv[str(vals[0]).strip().lower()] = vals[1]

    s.project_name = str(kv.get("project name", "") or "")
    s.project_manager = str(kv.get("project manager", "") or "")
    s.start_date = _safe_date(kv.get("project start date"))
    s.end_date = _safe_date(kv.get("project end date"))
    s.not_started = _safe_int(kv.get("not started")) or 0
    s.in_progress = _safe_int(kv.get("in progress")) or 0
    s.completed = _safe_int(kv.get("completed")) or 0
    s.on_hold = _safe_int(kv.get("on hold")) or 0
    s.at_risk = str(kv.get("at risk", "") or "")
    s.project_stage = str(kv.get("project stage", "") or "")
    s.percent_complete = _safe_float(kv.get("% complete")) or 0.0
    s.schedule_health = str(kv.get("schedule health", "") or "")
    s.today_date = _safe_date(kv.get("today's date"))
    s.duration = str(kv.get("duration", "") or "")
    s.project_status = str(kv.get("project status", "") or "")
    return s


def parse_project_file(file_path: str) -> ProjectData:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Project file not found: {file_path}")

    wb = openpyxl.load_workbook(str(path), data_only=True)
    data = ProjectData(file_path=str(path))

    task_sheet = None
    comment_sheet = None
    summary_sheet = None

    for name in wb.sheetnames:
        lower = name.lower()
        if "comment" in lower:
            comment_sheet = wb[name]
        elif "summary" in lower:
            summary_sheet = wb[name]
        else:
            task_sheet = wb[name]

    if summary_sheet:
        data.summary = _parse_summary_sheet(summary_sheet)

    if task_sheet:
        data.tasks, warnings, _ = _parse_task_sheet(task_sheet)
        data.parse_warnings.extend(warnings)
    else:
        data.parse_warnings.append("No task sheet found in workbook")

    if comment_sheet:
        data.comments = _parse_comments_sheet(comment_sheet)

    if not data.summary.project_name and data.tasks:
        for t in data.tasks:
            if t.name and "implementation" in t.name.lower():
                data.summary.project_name = t.name
                break

    return data
