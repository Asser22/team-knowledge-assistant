"""Builds the synthetic fixture set described in Appendix F.5.

About 20 tasks with chat, containing two known user identities with no overlap in
their tasks, at least one task with many assignees, at least one very long
description, at least one thread with a long time gap, and content in Arabic,
English, and mixed.

Fixtures are synthetic so they can live in source control alongside the tests,
which real data never can. Run this to regenerate:

    python -m tests.fixtures.build_fixtures
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent

# Two identities with no overlap in their tasks, used by every privacy test.
USER_A = "user_alice"
USER_B = "user_bassem"
USER_C = "user_carla"  # third party, appears as an extra assignee
ADMIN = "user_admin"

BASE = datetime(2026, 3, 2, 9, 0)


def _task(
    task_id: str,
    title: str,
    description: str,
    status: str,
    creator_id: str,
    assignee_ids: list[str],
    created_offset_days: int,
    client: str | None = None,
    closed_offset_days: int | None = None,
    due_offset_days: int | None = None,
    attachments: list[dict] | None = None,
) -> dict:
    created = BASE + timedelta(days=created_offset_days)
    return {
        "task_id": task_id,
        "title": title,
        "description": description,
        "status": status,
        "created_at": created.isoformat(),
        "updated_at": (created + timedelta(days=1)).isoformat(),
        "closed_at": (
            (created + timedelta(days=closed_offset_days)).isoformat()
            if closed_offset_days is not None
            else None
        ),
        "due_date": (
            (created + timedelta(days=due_offset_days)).isoformat()
            if due_offset_days is not None
            else None
        ),
        "creator_id": creator_id,
        "assignee_ids": assignee_ids,
        "client": client,
        "attachments": attachments or [],
        "source": "task_db",
    }


LONG_DESCRIPTION = "\n\n".join(
    [
        "المرحلة الأولى من المشروع بتشمل تجهيز البيانات ومراجعتها مع العميل قبل أي حاجة تانية.",
        "Phase two covers the migration itself. We agreed with the client that the migration "
        "window is a weekend, and that we keep the old system available in read only mode for "
        "two weeks afterwards in case something is missing.",
        "المرحلة التالتة هي التدريب. لازم نعمل سيشن مع كل فريق عندهم، وده محتاج تنسيق مع الـ HR بتاعهم.",
        "Phase four is the handover. Documentation must be in both Arabic and English because "
        "their operations team works in Arabic and their technical team works in English.",
        "ملاحظة مهمة: العميل طلب إن كل التقارير تكون بالعربي، بس الـ dashboards تفضل بالإنجليزي "
        "زي ما هي، عشان الفريق التقني متعود عليها.",
        "Risk: their internal approval process takes two weeks, so any change request raised "
        "after the migration window will land after the contract end date. This was flagged to "
        "them in writing on 12 March.",
    ]
)


TASKS: list[dict] = [
    # Alice's tasks
    _task(
        "T-1001",
        "Cairo client onboarding",
        "Onboarding the Cairo office for ClientNile. "
        "الاجتماع الأول كان يوم الاتنين واتفقنا على الخطة.",
        "closed",
        USER_A,
        [USER_A],
        0,
        client="ClientNile",
        closed_offset_days=20,
        due_offset_days=25,
    ),
    _task(
        "T-1002",
        "تجهيز تقرير الأداء الشهري",
        "لازم نجمع أرقام الشهر ونعملها report للإدارة. الديدلاين آخر الشهر.",
        "closed",
        USER_A,
        [USER_A, USER_C],
        3,
        closed_offset_days=12,
        due_offset_days=14,
    ),
    _task(
        "T-1003",
        "Migration project for ClientNile",
        LONG_DESCRIPTION,
        "in_progress",
        USER_A,
        [USER_A, USER_C, ADMIN],
        5,
        client="ClientNile",
        due_offset_days=60,
        attachments=[{"name": "migration-plan.xlsx", "type": "spreadsheet", "ref": "att-1"}],
    ),
    _task(
        "T-1004",
        "Fix the login bug reported by support",
        "Users on the Android app get logged out after 5 minutes. "
        "المشكلة بتحصل بس على الأندروید، الويب تمام.",
        "closed",
        USER_A,
        [USER_A],
        8,
        closed_offset_days=4,
        due_offset_days=7,
    ),
    _task(
        "T-1005",
        "مراجعة عقد العميل الجديد",
        "العقد محتاج مراجعة قانونية قبل التوقيع. في بند بخصوص الدفع محتاج توضيح.",
        "blocked",
        USER_A,
        [USER_A],
        12,
        client="ClientDelta",
        due_offset_days=20,
    ),
    _task(
        "T-1006",
        "Quarterly planning session",
        "Plan Q2 deliverables with the team. احنا محتاجين نحدد الأولويات الأول.",
        "closed",
        USER_A,
        [USER_A, USER_C],
        15,
        closed_offset_days=6,
    ),
    _task(
        "T-1007",
        "Update the API documentation",
        "The /orders endpoint changed and the docs are out of date.",
        "open",
        USER_A,
        [USER_A],
        20,
        due_offset_days=30,
    ),
    _task(
        "T-1008",
        "تحليل شكاوى العملاء",
        "نجمع الشكاوى من آخر تلات شهور ونشوف الـ patterns.",
        "in_progress",
        USER_A,
        [USER_A, USER_C],
        22,
    ),
    _task(
        "T-1009",
        "Vendor invoice reconciliation",
        "Reconcile the March invoices against purchase orders. في فرق في فاتورتين محتاج مراجعة.",
        "closed",
        USER_A,
        [USER_A],
        25,
        closed_offset_days=8,
    ),
    _task(
        "T-1010",
        "Set up the staging environment",
        "Staging must mirror production including the database version.",
        "cancelled",
        USER_A,
        [USER_A],
        28,
    ),
    # Bassem's tasks. No overlap with Alice: she is neither creator nor assignee.
    _task(
        "T-2001",
        "ClientDelta delivery delay investigation",
        "Delivery slipped by three weeks. We need the reasons documented. "
        "العميل زعلان وعايز تفسير مكتوب.",
        "closed",
        USER_B,
        [USER_B],
        1,
        client="ClientDelta",
        closed_offset_days=15,
        due_offset_days=10,
    ),
    _task(
        "T-2002",
        "تطوير شاشة الدفع",
        "الشاشة محتاجة redesign كامل. الـ conversion rate واطي جداً.",
        "in_progress",
        USER_B,
        [USER_B, USER_C],
        4,
        due_offset_days=45,
    ),
    _task(
        "T-2003",
        "Security audit follow up",
        "Three findings from the audit need closing before the next review.",
        "open",
        USER_B,
        [USER_B],
        7,
        due_offset_days=21,
    ),
    _task(
        "T-2004",
        "ترحيل بيانات العميل القديم",
        "البيانات في نظام قديم ومحتاجة تنضيف قبل الترحيل. "
        "There are about 40,000 records with inconsistent date formats.",
        "closed",
        USER_B,
        [USER_B, ADMIN],
        10,
        closed_offset_days=18,
    ),
    _task(
        "T-2005",
        "Recruitment for the backend team",
        "We need two backend engineers. الـ budget معتمد.",
        "in_progress",
        USER_B,
        [USER_B],
        14,
    ),
    _task(
        "T-2006",
        "إعداد ورشة العمل للفريق",
        "ورشة عن الـ testing. محتاجين نحدد التاريخ.",
        "closed",
        USER_B,
        [USER_B, USER_C],
        17,
        closed_offset_days=5,
    ),
    _task(
        "T-2007",
        "Renew the hosting contract",
        "Contract expires in June. Compare prices with two other providers.",
        "open",
        USER_B,
        [USER_B],
        21,
        due_offset_days=40,
        client="ClientDelta",
    ),
    _task(
        "T-2008",
        "متابعة مشكلة الـ performance",
        "الـ API بطيء في وقت الضغط. لازم نعمل profiling.",
        "blocked",
        USER_B,
        [USER_B],
        24,
    ),
    _task(
        "T-2009",
        "Client training material in Arabic",
        "Translate the operations guide to Arabic. المصطلحات التقنية تفضل بالإنجليزي.",
        "closed",
        USER_B,
        [USER_B, USER_C],
        26,
        closed_offset_days=9,
    ),
    _task(
        "T-2010",
        "Budget review for Q2",
        "Review spend against plan. في تجاوز في بند السفر.",
        "in_progress",
        USER_B,
        [USER_B, ADMIN],
        29,
    ),
]


def _message(message_id: str, task_id: str, author_id: str, text: str, offset_hours: float) -> dict:
    return {
        "message_id": message_id,
        "task_id": task_id,
        "author_id": author_id,
        "text": text,
        "sent_at": (BASE + timedelta(hours=offset_hours)).isoformat(),
        "source": "firebase_chat",
    }


def _thread(
    task_id: str,
    participants: list[str],
    texts: list[str],
    start_hours: float,
    gap_hours: float = 0.5,
    long_gap_after: int | None = None,
    long_gap_hours: float = 72.0,
) -> list[dict]:
    messages = []
    hours = start_hours
    for index, text in enumerate(texts):
        author = participants[index % len(participants)]
        messages.append(_message(f"{task_id}-m{index + 1}", task_id, author, text, hours))
        hours += gap_hours
        if long_gap_after is not None and index == long_gap_after:
            hours += long_gap_hours
    return messages


CHAT: list[dict] = []

# T-1001: Arabic dialect thread about the onboarding meeting and the agreed date.
CHAT += _thread(
    "T-1001",
    [USER_A, USER_C],
    [
        "صباح الخير، الاجتماع مع العميل اتحدد يوم الاتنين الساعة 11.",
        "تمام، هي الأجندة جاهزة؟",
        "أيوه جاهزة. الحاجة المهمة إننا نتفق على تاريخ التسليم النهائي.",
        "العميل قال إنه محتاج التسليم قبل آخر الشهر.",
        "اتفقنا معاه على 25 مارس كتاريخ تسليم نهائي، وكتبناها في الميل.",
        "طيب، أنا هبعت الـ minutes للكل.",
        "شكراً. وكمان لازم نبلغ فريق الـ delivery بالتاريخ ده.",
        "عملت كده خلاص.",
    ],
    start_hours=2,
)

# T-1003: mixed language thread with a long time gap in the middle.
CHAT += _thread(
    "T-1003",
    [USER_A, ADMIN, USER_C],
    [
        "The migration window is confirmed for the weekend of the 20th.",
        "تمام. إحنا محتاجين backup كامل قبلها بيوم.",
        "Agreed. I will schedule the backup job for Friday evening.",
        "وبالنسبة للـ read only mode، هي هتفضل شغالة كام أسبوع؟",
        "Two weeks, as agreed with the client in writing.",
        # long gap here: the conversation resumes days later
        "Update: the client asked to move the window one week later.",
        "ليه؟ في مشكلة عندهم؟",
        "Their approval process is slower than expected. Two weeks minimum.",
        "طيب ده معناه إن أي change request بعد كده هيخرج بره التاريخ بتاع العقد.",
        "Correct, and that risk was flagged to them in writing on 12 March.",
    ],
    start_hours=120,
    long_gap_after=4,
    long_gap_hours=96,
)

# T-1004: English thread with automatic messages that cleaning must drop.
CHAT += _thread(
    "T-1004",
    [USER_A],
    [
        "Reproduced the logout issue on Android 13.",
        "task updated",
        "Root cause: the refresh token is not being persisted after app backgrounding.",
        "",
        "Fix deployed to staging, testing now.",
        "status changed to closed",
        "Confirmed fixed on both Android 13 and 14.",
    ],
    start_hours=200,
)

# T-2001: the delay investigation, Bassem's side. Alice must never see this.
CHAT += _thread(
    "T-2001",
    [USER_B, USER_C],
    [
        "العميل بيسأل عن سبب التأخير في التسليم.",
        "التأخير سببه إن الـ third party API غير الـ contract بتاعه من غير ما يبلغنا.",
        "ده اتحصل امتى بالظبط؟",
        "في أول مارس. اكتشفناها بعد أسبوع لما الـ integration tests فشلت.",
        "طيب واحنا عملنا إيه؟",
        "اضطرينا نعيد كتابة الـ integration layer، وده خد تلات أسابيع.",
        "The delay was three weeks in total, entirely caused by the API change.",
        "هكتب ده في التقرير للعميل.",
    ],
    start_hours=30,
)

# T-2004: mixed thread with numbers, for keyword search testing.
CHAT += _thread(
    "T-2004",
    [USER_B, ADMIN],
    [
        "البيانات القديمة فيها 40,000 record تقريباً.",
        "How many have broken date formats?",
        "حوالي 6,200 record. معظمها بصيغة DD/MM/YYYY والباقي MM/DD/YYYY.",
        "We need a deterministic rule, not a guess. What does the source system use?",
        "النظام القديم بيستخدم DD/MM/YYYY، فأي حاجة تانية دي data entry error.",
        "Then we normalise everything to ISO 8601 and log the exceptions.",
    ],
    start_hours=250,
)

# A few shorter threads so most tasks have some chat.
CHAT += _thread(
    "T-1002",
    [USER_A, USER_C],
    ["الأرقام جاهزة؟", "أيوه، بس ناقص رقم المبيعات.", "هجيبه النهاردة."],
    start_hours=80,
)
CHAT += _thread(
    "T-1005", [USER_A], ["القانوني قال إن بند الدفع محتاج تعديل.", "مستني ردهم."], start_hours=300
)
CHAT += _thread(
    "T-2002",
    [USER_B, USER_C],
    [
        "الـ mockups جاهزة للمراجعة.",
        "شفتها، حلوة. بس الزرار محتاج يكون أوضح.",
        "Agreed, I will make the primary action more prominent.",
    ],
    start_hours=110,
)
CHAT += _thread(
    "T-2005", [USER_B], ["وصلنا 12 CV لحد الآن.", "اتنين منهم promising."], start_hours=350
)


def write_fixtures(directory: Path | None = None) -> tuple[Path, Path]:
    target = directory or FIXTURE_DIR
    target.mkdir(parents=True, exist_ok=True)

    tasks_path = target / "tasks.json"
    chat_path = target / "chat.json"

    tasks_path.write_text(json.dumps(TASKS, ensure_ascii=False, indent=2), encoding="utf-8")
    chat_path.write_text(json.dumps(CHAT, ensure_ascii=False, indent=2), encoding="utf-8")
    return tasks_path, chat_path


if __name__ == "__main__":
    tasks_path, chat_path = write_fixtures()
    print(f"wrote {len(TASKS)} tasks to {tasks_path}")
    print(f"wrote {len(CHAT)} chat messages to {chat_path}")
