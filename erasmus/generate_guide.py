#!/usr/bin/env python3
"""Generate the Markdown course guide for incoming CS/DS exchange students.

    python3 generate_guide.py 2027-2028

Course data (titles, ECTS, semester, level, prerequisites, corequisites, odd/even
years) is read from the ULiege programme pages of that academic year. The prose
comes from guide-template.md. The result, ERASMUS-CS-courses-<year>.md, is
overwritten on each run: edit the template or the settings below, not the output.
It is a Jekyll page, published at /erasmus/<year>/.

Only the Python standard library is needed (Python 3.9+).
"""
import argparse
import html
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from string import Template

# --------------------------------------------------------------------------
# Settings to review each year
# --------------------------------------------------------------------------
BACHELOR = "A1INFO01_B"
MASTERS = ["A2SSYS01_C", "A2SCSS01_C", "A2SDAT01_C"]

# English-taught courses that should not appear in the guide.
EXCLUDE = {
    "INFO0027-3",  # 2-ECTS variant of INFO0027-2
    "LANG0085-1",  # Basic English for Computing
    "LANG6011-1",  # Remedial English for Computer Science
}
# Courses to list although the site does not mark them as English-taught.
INCLUDE = {"ASTG9009-1"}

# Everything not listed here is open to exchange students.
NOT_AVAILABLE = {"ASTG0021-1", "ASTG9005-1", "ASTG9009-1",
                 "PROJ0010-1", "PROJ0011-1", "PROJ0021-1"}
SPECIFIC_CASES = {"ATFE0002-1", "ATFE9009-1"}

# The site does not state the faculty. The first matching code prefix wins.
# "FSA†" (cross-faculty) courses are listed under Non-FSA.
FACULTIES = [
    ("LANG", "ISLV"), ("DROI", "FDSPC"),
    ("FINA", "HEC"), ("GEST", "HEC"), ("MQGE", "HEC"),
    ("MATH2", "FS"), ("OCEA", "FS"), ("SPAT", "FS"),
    ("GBIO", "FSA†"),
    ("ASTG", "FSA"), ("ATFE", "FSA"), ("DATS", "FSA"), ("ELEN", "FSA"),
    ("INFO", "FSA"), ("MATH0", "FSA"), ("PROJ", "FSA"), ("SYST", "FSA"),
]

# Titles that replace the ones on the site.
TITLES = {
    "ASTG0021-1": "Technical company internship (MSc in Computer Science)",
    "ASTG9005-1": "Research Internship (MSc in Computer Science)",
    "ASTG9009-1": "Internship (independent of Master thesis) (MSc in Data Science)",
    "ATFE0002-1": "Master thesis (MSc in Computer Science)",
    "ATFE9009-1": "Master thesis (MSc in Data Science)",
    "DROI1357-1": "European law, (big) data and AI applications seminar",
    "GBIO0030-1": "Computational approaches to statistical genetics",  # site: "generics"
    "INFO0009-2": "Introduction to Databases",
    "MATH0500-1": "Introduction to numerical algorithmic",  # only in French on the site
}

# --------------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
SITE = "https://www.programmes.uliege.be/cocoon"
CODE = r"[A-Z]{4}\d{4}-\d+"


warned = set()


def warn(message):
    if message not in warned:
        warned.add(message)
        print(f"WARNING: {message}", file=sys.stderr)


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "course-guide-generator"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            sys.exit(f"Not found: {url}\nThe programme may not be published yet for "
                     "that year, or its code has changed (see BACHELOR/MASTERS).")
        sys.exit(f"HTTP {error.code} for {url}")
    except urllib.error.URLError as error:
        sys.exit(f"Could not reach {url}: {error.reason}")


def text(fragment):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def search(pattern, row, what):
    match = re.search(pattern, row, re.S)
    if not match:
        sys.exit(f"Could not read the {what} of a course; the site's HTML has "
                 f"probably changed. Row: {text(row)[:120]}")
    return match[1]


def parse(page, bachelor):
    """Yield one dict per course row of a programme page."""
    block = None
    for match in re.finditer(r"<h3[^>]*>\s*Block (\d)\s*</h3>"
                             r"|<tr [^>]*schema\.org/Course.*?</tr>", page, re.S):
        if match[1]:
            block = match[1]
            continue
        row = match[0]
        details = text(search(r'u-courses-cell__title">(.*?)</i>', row, "title"))
        parity = re.search(r"\((even|odd) years, (not )?organi[sz]ed", details, re.I)
        requisites = {}
        for kind, body in re.findall(
                r'__target">\s*(Prerequisite|Corequisite)\s*<dl>(.*?)</dl>', row, re.S):
            for code, title in re.findall(
                    r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", body, re.S):
                requisites[text(code)] = (kind, text(title))
        yield {
            "code": search(rf'itemprop="courseCode">\s*({CODE})', row, "code"),
            "title": text(search(r'itemprop="name">(.*?)</span>', row, "name")),
            "english": "(english language)" in details.lower(),
            "parity": parity[1].lower() if parity else None,
            "offered": not (parity and parity[2]),
            "semester": text(search(r'cell--data--orga"[^>]*>(.*?)</td>', row, "semester")),
            "ects": text(search(r'cell--data--credits"[^>]*>(.*?)</td>', row, "credits")),
            "level": f"B{block}" if bachelor else "M",
            "requisites": requisites,
        }


def load_courses(base):
    """Merge all programmes; the bachelor comes first, so its level wins."""
    courses = {}
    for programme in [BACHELOR] + MASTERS:
        rows = list(parse(fetch(f"{base}/en/programmes/{programme}.html"),
                          programme == BACHELOR))
        if not rows:
            sys.exit(f"No courses found in {programme}; the site's HTML has probably changed.")
        for row in rows:
            known = courses.setdefault(row["code"], row)
            for field in ("ects", "semester"):
                if row["english"] and known[field] != row[field]:
                    warn(f"{row['code']}: {field} is {known[field]} in one programme and "
                         f"{row[field]} in {programme}; using {known[field]}")
            for code, requisite in row["requisites"].items():
                # A prerequisite is stricter than a corequisite, so it wins.
                if code not in known["requisites"] or requisite[0] == "Prerequisite":
                    known["requisites"][code] = requisite
    return courses


def faculty(code):
    for prefix, name in FACULTIES:
        if code.startswith(prefix):
            return name
    warn(f"{code}: unknown faculty; add its prefix to FACULTIES")
    return "?"


def title_of(code, courses, fallback=""):
    if code in TITLES:
        return TITLES[code]
    return courses[code]["title"] if code in courses else fallback


def link(code, base):
    return f"[{code}]({base}/en/cours/{code}.html)"


def table(selection, courses, base, year):
    if not selection:
        return "*None this year.*"
    lines = ["| | Course | Title | ECTS | Faculty | Level |",
             "|:-:|:--|:--|:-:|:-:|:-:|"]
    for course in sorted(selection, key=lambda c: (c["level"], c["code"])):
        code = course["code"]
        title = title_of(code, courses).replace("|", "\\|")
        icon = "🟢"
        if code in NOT_AVAILABLE:
            icon, title = "🔴", f"~~{title}~~"
        elif code in SPECIFIC_CASES:
            icon = "🟡"
        if course["parity"]:
            note = "" if course["offered"] else f"; **not offered in {year}**"
            title += f" *({course['parity']} years{note})*"
        lines.append(f"| {icon} | {link(code, base)} | {title} | {course['ects']} "
                     f"| {faculty(code)} | {course['level']} |")
    return "\n".join(lines)


def graph(selection, courses):
    """Return a Mermaid graph and the codes that have no requisites."""
    guide = {c["code"] for c in selection}
    edges = sorted((kind != "Prerequisite", source, c["code"])
                   for c in selection for source, (kind, _) in c["requisites"].items())
    used = {code for _, a, b in edges for code in (a, b)}
    fallback = {code: title for c in selection
                for code, (_, title) in c["requisites"].items()}
    node = lambda code: code.replace("-", "_")
    lines = ["```mermaid", "flowchart LR"]
    for code in sorted(used):
        if code in guide:
            lines.append(f'  {node(code)}["{code}"]:::guide')
        else:
            title = title_of(code, courses, fallback[code]).replace('"', "'")
            lines.append(f'  {node(code)}["{code}<br/>{title}"]:::earlier')
    for corequisite, a, b in edges:
        lines.append(f"  {node(a)} {'-.->' if corequisite else '-->'} {node(b)}")
    dashed = [str(i) for i, edge in enumerate(edges) if edge[0]]
    if dashed:
        lines.append(f"  linkStyle {','.join(dashed)} stroke:#1a4fc9")
    lines += ["  classDef guide fill:#d9f2d9,stroke:#3a8a3a,color:#000",
              "  classDef earlier fill:#fce4c4,stroke:#c97a1a,color:#000,stroke-dasharray:4 3",
              "```"]
    return "\n".join(lines), sorted(guide - used)


def compare(previous, codes):
    if not previous.exists():
        return
    old = set(re.findall(rf"^\| \S+ \| \[({CODE})\]", previous.read_text("utf-8"), re.M))
    print(f"Compared with {previous.name}:")
    print("  added:  ", ", ".join(sorted(codes - old)) or "none")
    print("  removed:", ", ".join(sorted(old - codes)) or "none")


def main():
    parser = argparse.ArgumentParser(description="Generate the exchange course guide.")
    parser.add_argument("year", help="academic year, e.g. 2027-2028")
    year = parser.parse_args().year
    match = re.fullmatch(r"(\d{4})-(\d{4})", year)
    if not match or int(match[2]) != int(match[1]) + 1:
        parser.error("the year must look like 2027-2028")
    start, end = int(match[1]), int(match[2])
    base = f"{SITE}/{start}{end}"

    courses = load_courses(base)
    for code in sorted((EXCLUDE | INCLUDE | NOT_AVAILABLE | SPECIFIC_CASES) - set(courses)):
        warn(f"{code} is in the settings but no longer in any programme")
    listed = [c for code, c in courses.items()
              if (c["english"] or code in INCLUDE) and code not in EXCLUDE]

    sections = {}
    for semester in ("Q1", "Q2", "TA"):
        here = [c for c in listed if c["semester"] == semester]
        fsa = [c for c in here if faculty(c["code"]) == "FSA"]
        sections[f"{semester}_FSA"] = table(fsa, courses, base, year)
        sections[f"{semester}_OTHER"] = table(
            [c for c in here if c not in fsa], courses, base, year)
    for c in listed:
        if c["semester"] not in ("Q1", "Q2", "TA"):
            warn(f"{c['code']}: unknown semester {c['semester']!r}; left out of the guide")

    diagram, isolated = graph(
        [c for c in listed if faculty(c["code"]) == "FSA" and c["semester"] != "TA"
         and c["code"] not in NOT_AVAILABLE], courses)

    template = Template((HERE / "guide-template.md").read_text("utf-8"))
    output = HERE / f"ERASMUS-CS-courses-{year}.md"
    output.write_text(template.substitute(
        sections, YEAR=year, NEXT_YEAR=f"{start + 1}-{end + 1}", SPRING=end, BASE=base,
        GRAPH=diagram, NO_REQUISITES=", ".join(link(c, base) for c in isolated),
    ), "utf-8")
    print(f"Wrote {output.name} ({len(listed)} courses)")
    compare(HERE / f"ERASMUS-CS-courses-{start - 1}-{start}.md", {c["code"] for c in listed})


if __name__ == "__main__":
    main()
