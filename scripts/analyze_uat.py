"""Analyze the UAT Google Forms export.   python scripts/analyze_uat.py responses.csv
Expected columns (same order as the survey): Timestamp, Role, Q2..Q12 (1-5 ratings), Q13..Q15 (open text)."""
import csv
import statistics as st
import sys

SECTIONS = {"Usability & UI (Q2-Q5)": range(2, 6), "Integration & Functionality (Q6-Q9)": range(6, 10), "Performance & Scalability (Q10-Q12)": range(10, 13)}

rows = list(csv.reader(open(sys.argv[1], encoding="utf-8-sig")))
head, data = rows[0], [r for r in rows[1:] if any(r)]
print(f"Respondents: {len(data)}" + ("  (need at least 15!)" if len(data) < 15 else ""))
roles = {}
for r in data:
    roles[r[1]] = roles.get(r[1], 0) + 1
print("Roles:", roles, "\n")
col = lambda q: [float(r[q]) for r in data if r[q].strip()]   # Q2 is column index 2
overall = []
for name, qs in SECTIONS.items():
    vals = [v for q in qs for v in col(q)]
    overall += vals
    print(f"{name}: mean {st.mean(vals):.2f} / 5")
    for q in qs:
        print(f"   Q{q}: {st.mean(col(q)):.2f}   (low scores 1-2: {sum(v <= 2 for v in col(q))})  {head[q][:60]}")
print(f"\nOVERALL MEAN: {st.mean(overall):.2f} / 5")
for q, t in ((13, "Most useful feature"), (14, "Bugs / confusing parts"), (15, "Recommendations")):
    print(f"\n{t} (Q{q}):")
    for r in data:
        if r[q].strip():
            print("  -", r[q].strip())
