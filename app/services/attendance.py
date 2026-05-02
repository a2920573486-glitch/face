from __future__ import annotations

from datetime import datetime, time
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import EXPORTS_DIR
from app.models import Person, RecognitionLog

SIGNED_STATUSES = {"signed", "already_signed"}


def start_of_today() -> datetime:
    now = datetime.now()
    return datetime.combine(now.date(), time.min)


def has_signed_today(db: Session, student_id: str) -> bool:
    return (
        db.query(RecognitionLog)
        .filter(
            RecognitionLog.student_id == student_id,
            RecognitionLog.status.in_(SIGNED_STATUSES),
            RecognitionLog.created_at >= start_of_today(),
        )
        .first()
        is not None
    )


def resolve_attendance_status(db: Session, student_id: str | None, matched: bool) -> str:
    if not matched or not student_id:
        return "unknown"
    if has_signed_today(db, student_id):
        return "already_signed"
    return "signed"


def signed_today_count(db: Session) -> int:
    value = (
        db.query(func.count(func.distinct(RecognitionLog.student_id)))
        .filter(
            RecognitionLog.student_id.is_not(None),
            RecognitionLog.status.in_(SIGNED_STATUSES),
            RecognitionLog.created_at >= start_of_today(),
        )
        .scalar()
    )
    return int(value or 0)


def _roster_people(db: Session, class_name: str | None):
    query = db.query(Person)
    if class_name and class_name != "全部班级":
        query = query.filter(Person.class_name == class_name)
    return query.order_by(Person.student_id.asc()).all()


def _roster_logs(db: Session, target_date: datetime, class_name: str | None):
    query = (
        db.query(RecognitionLog)
        .join(Person, Person.student_id == RecognitionLog.student_id)
        .filter(
            RecognitionLog.student_id.is_not(None),
            RecognitionLog.status.in_(SIGNED_STATUSES),
            RecognitionLog.created_at >= datetime.combine(target_date.date(), time.min),
            RecognitionLog.created_at <= datetime.combine(target_date.date(), time.max),
        )
    )
    if class_name and class_name != "全部班级":
        query = query.filter(Person.class_name == class_name)
    return query.order_by(RecognitionLog.created_at.desc()).all()


def build_attendance_roster(db: Session, target_date: str | None = None, class_name: str | None = None) -> dict:
    resolved_date = datetime.strptime(target_date, "%Y-%m-%d") if target_date else datetime.now()
    people = _roster_people(db, class_name)
    day_logs = _roster_logs(db, resolved_date, class_name)

    signed_map: dict[str, RecognitionLog] = {}
    for log in day_logs:
        if log.student_id and log.student_id not in signed_map:
            signed_map[log.student_id] = log

    signed = [
        {
            "student_id": person.student_id,
            "name": person.name,
            "class_name": person.class_name,
            "signed_at": signed_map[person.student_id].created_at.strftime("%H:%M:%S"),
            "status": signed_map[person.student_id].status,
        }
        for person in people
        if person.student_id in signed_map
    ]
    unsigned = [
        {
            "student_id": person.student_id,
            "name": person.name,
            "class_name": person.class_name,
        }
        for person in people
        if person.student_id not in signed_map
    ]

    return {
        "date": resolved_date.strftime("%Y-%m-%d"),
        "class_name": class_name or "全部班级",
        "total": len(people),
        "signed_count": len(signed),
        "unsigned_count": len(unsigned),
        "signed": signed,
        "unsigned": unsigned,
    }


def list_classes(db: Session) -> list[str]:
    rows = db.query(Person.class_name).filter(Person.class_name.is_not(None)).distinct().order_by(Person.class_name.asc()).all()
    return [row[0] for row in rows if row[0]]


def search_manual_attendance_candidates(db: Session, keyword: str) -> list[dict]:
    value = keyword.strip()
    if not value:
        return []

    query = (
        db.query(Person)
        .filter(or_(Person.student_id.contains(value), Person.name.contains(value)))
        .order_by(Person.student_id.asc(), Person.name.asc())
        .limit(8)
    )
    return [
        {
            "student_id": person.student_id,
            "name": person.name,
            "class_name": person.class_name,
        }
        for person in query.all()
    ]


def manual_attendance(db: Session, keyword: str) -> dict:
    value = keyword.strip()
    if not value:
        raise ValueError("请输入学号或姓名")

    person = (
        db.query(Person)
        .filter(or_(Person.student_id == value, Person.name == value))
        .order_by(Person.id.asc())
        .first()
    )
    if not person:
        candidates = search_manual_attendance_candidates(db, value)
        if len(candidates) == 1:
            only = candidates[0]
            person = db.query(Person).filter(Person.student_id == only["student_id"]).first()
        else:
            raise ValueError("未找到唯一匹配人员，请从候选列表中选择")

    if person is None:
        raise ValueError("未找到该人员，请检查学号或姓名")

    status = resolve_attendance_status(db, person.student_id, True)
    log = RecognitionLog(
        person_id=person.id,
        student_id=person.student_id,
        name=person.name,
        similarity=None,
        liveness_passed=True,
        status=status,
        snapshot_path=None,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return {
        "name": person.name,
        "student_id": person.student_id,
        "class_name": person.class_name,
        "status": status,
        "signed_at": log.created_at.strftime("%H:%M:%S"),
    }


def _style_sheet(sheet, widths: dict[str, float]) -> None:
    header_fill = PatternFill("solid", fgColor="0A5A8F")
    title_fill = PatternFill("solid", fgColor="D7F5FF")
    border = Border(
        left=Side(style="thin", color="8CB4D9"),
        right=Side(style="thin", color="8CB4D9"),
        top=Side(style="thin", color="8CB4D9"),
        bottom=Side(style="thin", color="8CB4D9"),
    )

    for column, width in widths.items():
        sheet.column_dimensions[column].width = width

    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(vertical="center", horizontal="center")
            cell.border = border

    for cell in sheet[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    sheet.freeze_panes = "A2"

    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if cell.column == 1:
                cell.fill = title_fill
                cell.font = Font(bold=True)


def export_attendance_roster_excel(db: Session, target_date: str | None = None, class_name: str | None = None) -> Path:
    roster = build_attendance_roster(db, target_date=target_date, class_name=class_name)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    class_part = (class_name or "全部班级").replace("/", "-").replace("\\", "-")
    target = EXPORTS_DIR / f"attendance_{roster['date']}_{class_part}_{datetime.now().strftime('%H%M%S')}.xlsx"

    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "签到概览"
    summary_sheet.append(["项目", "内容"])
    summary_sheet.append(["日期", roster["date"]])
    summary_sheet.append(["班级", roster["class_name"]])
    summary_sheet.append(["总人数", roster["total"]])
    summary_sheet.append(["已签到", roster["signed_count"]])
    summary_sheet.append(["未签到", roster["unsigned_count"]])
    summary_sheet.append(["签到率", f"{(roster['signed_count'] / roster['total'] * 100):.1f}%" if roster["total"] else "0.0%"])
    _style_sheet(summary_sheet, {"A": 18, "B": 28})

    signed_sheet = workbook.create_sheet("已签到名单")
    signed_sheet.append(["学号", "姓名", "班级", "签到时间", "状态"])
    for row in roster["signed"]:
        signed_sheet.append([
            row["student_id"],
            row["name"],
            row["class_name"] or "--",
            row["signed_at"],
            "今日已签到" if row["status"] == "already_signed" else "签到成功",
        ])
    _style_sheet(signed_sheet, {"A": 16, "B": 14, "C": 18, "D": 14, "E": 14})

    unsigned_sheet = workbook.create_sheet("未签到名单")
    unsigned_sheet.append(["学号", "姓名", "班级"])
    for row in roster["unsigned"]:
        unsigned_sheet.append([row["student_id"], row["name"], row["class_name"] or "--"])
    _style_sheet(unsigned_sheet, {"A": 16, "B": 14, "C": 18})

    workbook.save(target)
    return target
