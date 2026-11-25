"""Deterministic spec for the 50-person staffing demo."""
from datetime import date

from dev_seed.dataset import NAMES

MARKER = "[DEMO:staffing50]"
NAMESPACE = "skillpool-staffing50-v1"
REFERENCE_DATE = date(2026, 11, 24)
FAMILIES = (
    ("Frontend", 9, "Frontend Engineer", "Product Engineering", ("Vue.js", "CSS", "React", "TypeScript", "Accessibility"), "Frontend accessibility"),
    ("Backend", 10, "Backend Engineer", "Product Engineering", ("Java", "Spring Boot", "Python", "PostgreSQL", "API testing"), "Secure API development"),
    ("Full-stack", 9, "Full-stack Engineer", "Product Engineering", ("React", "TypeScript", "Python", "PostgreSQL", "Docker"), "Full-stack delivery"),
    ("QA / Testing", 6, "QA Engineer", "Quality Engineering", ("Playwright", "QA automation", "API testing", "SQL", "Test design"), "Test automation"),
    ("DevOps / Cloud", 6, "Platform Engineer", "Platform Operations", ("AWS", "Terraform", "Docker", "Linux", "Monitoring"), "Cloud operations"),
    ("Data / AI", 5, "Data Engineer", "Data and Analytics", ("Python", "SQL", "ETL", "Data engineering", "PostgreSQL"), "Data pipeline engineering"),
    ("UI/UX / Business Analysis", 5, "Product Designer / Business Analyst", "Product Design", ("Figma", "Business analysis", "Accessibility", "Usability testing", "Requirements analysis"), "Product discovery"),
)
LEVELS = {
    "JUNIOR": (2, "Beginner", "Intermediate", 8, 32000),
    "MID": (4, "Intermediate", "Advanced", 9, 52000),
    "SENIOR": (7, "Intermediate", "Advanced", 12, 88000),
    "LEAD": (10, "Advanced", "Expert", 14, 122000),
}
# Reserve full-capacity Java and Vue specialists for the two existing projects that have saved role-level skills.
PARTIAL = {6, 7, 18, 25, 26, 31, 32, 37, 42, 47}
FULL = {8, 14, 24, 30, 35, 40, 44, 49}
ON_LEAVE = {9, 19, 28, 34, 39, 45, 50}


def workforce():
    people = []
    for family, count, title, department, stack, credential in FAMILIES:
        for offset in range(count):
            number = len(people) + 1
            status = "ON_LEAVE" if number in ON_LEAVE else "ACTIVE"
            seniority = ("LEAD" if offset == 0 else "SENIOR" if offset < 5 else "MID") if family == "Backend" else (
                "LEAD" if offset == 0 else "SENIOR" if offset == 1 else "JUNIOR" if offset >= count - 2 else "MID")
            # A fifth Cebu Java practitioner is a mid-level full-stack engineer.
            office = "TAGUIG" if family == "Frontend" and offset < 7 or family == "Backend" and offset < 5 else (
                "CEBU" if family == "Backend" or number == 22 else ("TAGUIG", "CEBU", "DAVAO")[offset % 3])
            years, lower, upper, grade, salary = LEVELS[seniority]
            skills = {name: (upper if index < 2 else lower, years - .5 * (index % 3)) for index, name in enumerate(stack)}
            if family == "Backend" or number == 22:
                skills["Agile delivery"] = ("Intermediate", 2)
                skills.setdefault("Java", ("Intermediate", 2))
            if number == 7:
                skills.pop("Vue.js")
            if number == 18:
                skills["Java"] = ("Intermediate", .5)
            if number == 8:
                skills["CSS"] = ("Beginner", .5)
            name = f"{NAMES[number + 49].split()[0]} {NAMES[(number * 7) % 50].split()[-1]}"
            people.append(dict(number=number, name=name, family=family, title=title,
                               department=department, office=office, seniority=seniority, skills=skills,
                               credential=credential, status=status, grade=grade, salary=salary + offset * 500,
                               hire=date(2025 - years, 7, 1), birth=date(2002 - years, 3 + offset % 8, 5 + offset),
                               allocation=100 if number in FULL else 50 if number in PARTIAL else 0,
                               capacity=0 if status == "ON_LEAVE" or number in FULL else 50 if number in PARTIAL else 100))
    return people
