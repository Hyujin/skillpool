"""Pure deterministic dataset. No database or environment access."""

from datetime import date, datetime, time, timedelta, timezone
from random import Random

NAMESPACE = "teyvatcore-demo-v1"
MARKER = "[DEMO:v1]"
REFERENCE_DATE = date(2026, 11, 17)
MANILA = timezone(timedelta(hours=8))
HOLIDAY = date(2026, 11, 2)  # Simulation calendar, not an official holiday policy.
MANAGERS = (1, 43, 91, 92, 93, 94, 95, 96)
ON_LEAVE = {20, 40, 60, 80, 89, 90}
SUSPENDED = {23, 55}
SEPARATED = {24, 42, 56, 88}
UNAVAILABLE = ON_LEAVE | SUSPENDED | SEPARATED
OFFICES = {"TAGUIG": ("Taguig Office", "Taguig", "Metro Manila", "NCR"),
           "CEBU": ("Cebu Office", "Cebu", "Cebu", "Central Visayas"),
           "DAVAO": ("Davao Office", "Davao", "Davao del Sur", "Davao Region")}
NAMES = """Adrian Mercado|Bianca Navarro|Carlo Villanueva|Denise Ramos|Elias Mendoza|Faith Castillo|Gabriel Santos|Hannah Bautista|Isaac Flores|Julia Reyes|
Kevin Torres|Lara Cruz|Mateo Garcia|Nina Aquino|Oliver Dela Vega|Patricia Lim|Rafael Tan|Sofia Ong|Tristan Chua|Yvonne Diaz|
Aaron Salazar|Beatrice Velasco|Cedric Romero|Danielle Soriano|Emilio Gonzales|Frances Alonzo|Gideon Pascual|Hazel Domingo|Ivan Santiago|Jasmine Rivera|
Kenneth Valdez|Louise Manalo|Marco De Leon|Nicole Fernandez|Oscar Agustin|Pauline Cabrera|Quentin Rosales|Regina Padilla|Samuel Estrada|Teresa Mariano|
Uriel Benitez|Vanessa David|Warren Fajardo|Xandra Pineda|Yosef Tolentino|Zara Francisco|Anton Ilagan|Camille Serrano|Diego Ventura|Erika Samson|
Felix Del Rosario|Giselle Trinidad|Hugo Medina|Ingrid Palma|Joaquin Ledesma|Kristine Angeles|Lucas Bernardo|Mira Robles|Nathan Jacinto|Olivia Sison|
Paolo Andrada|Rina Salvador|Simon Alcantara|Talia Cordero|Victor Arce|Wendy Solis|Xavier Nolasco|Ysabel Macaraeg|Zachary Ocampo|Aileen Espinosa|
Brent Vergara|Chloe Natividad|Darius Estrella|Elaine Montoya|Franco Abad|Gemma Cortez|Hector Malabanan|Iris Peralta|Jonas Regalado|Kaye Balagtas|
Leon Acosta|Monica Guevara|Noel Villamor|Andrea Molina|Philip Laureano|Renee Galang|Stefan Aragon|Thea Bustamante|Vincent Lozano|Audrey Tiongson|Bernard Lucero|Clarisse Amador|Dominic Laurel|Elena Magbanua|Francis Arellano|Grace Monteverde|Henry Bonifacio|Isabel Evangelista|Jerome Casimiro|Katrina Pangan""".replace("\n", "").split("|")

FAMILIES = [
    (24, "Backend Engineer", "Engineering", 1, ["Python", "FastAPI", "PostgreSQL", "SQL", "Git", "Java", "Spring Boot", "MySQL", "Docker"]),
    (42, "Frontend Engineer", "Engineering", 92, ["React", "TypeScript", "JavaScript", "HTML", "CSS", "Vue", "Accessibility"]),
    (56, "QA Engineer", "Quality Engineering", 43, ["QA automation", "Playwright", "pytest", "API testing", "SQL", "Test design"]),
    (66, "Platform Engineer", "Platform Operations", 93, ["AWS", "Docker", "Linux", "CI/CD", "Terraform", "Monitoring"]),
    (76, "Data Engineer", "Data and Analytics", 94, ["Python", "SQL", "Data engineering", "Data analytics", "ETL", "PostgreSQL"]),
    (84, "Business Analyst", "Business Solutions", 95, ["Business analysis", "Requirements analysis", "Process modeling", "SQL", "Stakeholder communication"]),
    (90, "UI/UX Designer", "Product Design", 92, ["UI/UX design", "Figma", "Accessibility", "Usability testing", "Interaction design"]),
    (96, "Delivery Manager", "Delivery Management", 91, ["Project management", "Agile delivery", "Risk management", "Stakeholder communication", "Project planning"]),
    (99, "HR Specialist", "People Operations", 96, ["HR operations", "Onboarding", "Leave administration", "Reporting", "Stakeholder communication"]),
    (100, "Systems Administrator", "IT Administration", 91, ["IT administration", "Linux", "Networking", "Access management", "Monitoring"]),
]
PROJECT_NAMES = ["Harbor Claims Portal", "Cedar Retail Inventory", "Lighthouse Analytics", "Orchard Booking Platform",
                 "Meridian Data Pipeline", "Atlas Support Hub", "Aurora Customer Experience", "Summit Identity Upgrade",
                 "Bamboo Partner Portal", "Coral Operations Dashboard", "River Onboarding Hub", "Vista Service Platform"]


def stamp(day: date, hour: int = 9) -> datetime:
    return datetime.combine(day, time(hour), MANILA)


def workdays(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)
            if (start + timedelta(days=i)).weekday() < 5 and start + timedelta(days=i) != HOLIDAY]


def plan() -> dict:
    rng = Random(20261117)
    ordinary = [i for i in range(1, 101) if i not in MANAGERS]
    rng.shuffle(ordinary)
    seniority = {i: ("SENIOR" if j < 22 else "MID" if j < 62 else "JUNIOR") for j, i in enumerate(ordinary)}
    seniority.update({i: "PRINCIPAL" if i in (1, 43) else "LEAD" for i in MANAGERS})
    junior = [i for i in ordinary if seniority[i] == "JUNIOR" and i < 97]
    type_ids = [i for i in ordinary if i < 97]
    intern = junior[0]
    probationary = set(junior[1:16])
    contractors = [i for i in type_ids if i != intern and i not in probationary][:14]
    active_order = list(MANAGERS) + [97, 98, 99, 100] + [i for i in range(1, 101) if i not in MANAGERS and i < 97 and i not in UNAVAILABLE]
    full, partial = set(active_order[:45]), set(active_order[45:70])
    people = []
    for i, name in enumerate(NAMES, 1):
        _, title, department, manager, pool = next(f for f in FAMILIES if i <= f[0])
        role = "manager" if i in MANAGERS else "hr" if 97 <= i <= 99 else "admin" if i == 100 else "employee"
        title = "Engineering Lead" if i == 1 else "QA Lead" if i == 43 else title
        manager = None if i == 91 else 91 if i in MANAGERS else manager
        status = "ON_LEAVE" if i in ON_LEAVE else "SUSPENDED" if i in SUSPENDED else "SEPARATED" if i in SEPARATED else "ACTIVE"
        office = "TAGUIG" if 1 <= i % 10 <= 5 else "CEBU" if 6 <= i % 10 <= 8 else "DAVAO"
        availability = "UNAVAILABLE" if i in UNAVAILABLE else "FULLY_ALLOCATED" if i in full else "PARTIALLY_ALLOCATED" if i in partial else "BENCH"
        capacity = {"UNAVAILABLE": 0, "FULLY_ALLOCATED": 0, "PARTIALLY_ALLOCATED": 50, "BENCH": 100}[availability]
        employment_type = "INTERN" if i == intern else "PROBATIONARY" if i in probationary else "CONTRACTUAL" if i in contractors[:10] else "PROJECT_BASED" if i in contractors[10:] else "REGULAR"
        if i <= 24:
            skills = ["Python", "FastAPI", "PostgreSQL", "SQL", "Git"] if i % 2 else ["Java", "Spring Boot", "MySQL", "SQL", "Docker"]
        else:
            skills = rng.sample(pool, 5)
        levels = {"JUNIOR": ["Beginner", "Intermediate", "Intermediate"], "MID": ["Intermediate", "Advanced", "Advanced"],
                  "SENIOR": ["Intermediate", "Advanced", "Expert"], "LEAD": ["Advanced", "Advanced", "Expert"], "PRINCIPAL": ["Advanced", "Expert", "Expert"]}[seniority[i]]
        skill_rows = []
        for skill in skills:
            level = rng.choice(levels)
            bounds = {"Beginner": (0.2, 1.0), "Intermediate": (1.0, 3.0), "Advanced": (3.0, 6.0), "Expert": (6.0, 12.0)}[level]
            skill_rows.append({"name": skill, "proficiency": level, "years_experience": round(rng.uniform(*bounds), 1)})
        people.append({"number": i, "name": name, "email": f"demo.employee{i:03}@example.com", "employee_number": f"DEMO-{i:03}",
                       "title": title, "department": department, "manager": manager, "role": role, "status": status,
                       "seniority": seniority[i], "office": office, "employment_type": employment_type,
                       "hire_date": date(2026, 8, 1) if employment_type in ("INTERN", "PROBATIONARY") else date(2020 + i % 5, 1, 6),
                       "separation_date": date(2026, 11, 16) if i in SEPARATED else None,
                       "work_arrangement": "HYBRID" if i % 20 < 9 else "REMOTE" if i % 20 < 16 else "ONSITE",
                       "availability": availability, "capacity": capacity, "skills": skill_rows,
                       "allocation": 100 if i in full else 50 if i in partial else 0,
                       "project": (i - 1) % 8 if i in full | partial else None})
    candidates = [i for i in range(1, 101) if i not in UNAVAILABLE and i != 91]
    rng.shuffle(candidates)
    leave_people = sorted(ON_LEAVE) + candidates[:54]
    leaves = []
    for q, i in enumerate(leave_people):
        state = "APPROVED" if q < 30 else "PENDING_MANAGER" if q < 42 else "PENDING_HR" if q < 50 else "REJECTED" if q < 58 else "CANCELED"
        code = "LWOP" if q in (9, 19, 29, 59) else ("VL", "SL", "EL")[q % 3]
        start = date(2026, 11, 16) if q < 6 else date(2026, 11, 4) if q < 30 else date(2026, 11, 23)
        end = start + timedelta(days=1 if q % 2 == 0 or q < 6 else 0)
        leaves.append({"number": q + 1, "employee": i, "type": code, "status": state, "start_date": start,
                       "end_date": end, "days": len(workdays(start, end)), "planning_status": "UNPLANNED" if state == "APPROVED" and code in ("SL", "EL") and q % 2 else "PLANNED"})
    projects = []
    for j, name in enumerate(PROJECT_NAMES):
        start, end = (date(2026, 10, 1), date(2027, 3, 31)) if j < 8 else (date(2027, 1, 4), date(2027, 6, 30))
        assigned = [p for p in people if p["project"] == j]
        staffing = []
        for title in sorted({p["title"] for p in assigned}):
            staffing.append({"role": title, "seniority": "Any", "headcount": sum(p["title"] == title for p in assigned)})
        if not staffing:
            staffing = [{"role": "Backend Engineer", "seniority": "Mid-level", "headcount": 2}, {"role": "QA Engineer", "seniority": "Any", "headcount": 1}]
        projects.append({"number": j, "name": f"{MARKER} {name}", "owner": MANAGERS[j % 8], "start_date": start, "end_date": end,
                         "status": "Active" if j < 8 else "Planning", "office": ("TAGUIG", "CEBU", "DAVAO")[j % 3],
                         "work_arrangement": ("Hybrid", "Remote", "Onsite")[j % 3], "staffing": staffing,
                         "skills": [{"name": name, "priority": "mandatory" if k == 0 else "secondary", "proficiency": "Intermediate"}
                                    for k, name in enumerate(("Python", "PostgreSQL", "QA automation") if j % 2 == 0 else ("React", "TypeScript", "Playwright"))]})
    return {"people": people, "leaves": leaves, "projects": projects}


def attendance_days(person: dict) -> list[date]:
    end = person["separation_date"] or REFERENCE_DATE
    days = []
    while len(days) < 20:
        if end.weekday() < 5:
            days.append(end)
        end -= timedelta(days=1)
    if person["number"] % 5 == 0:
        days = sorted(days)[2:] + [date(2026, 11, 14), date(2026, 11, 15)]
    return sorted(days)
