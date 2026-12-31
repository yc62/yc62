"""Generate GitHub stats, top-languages and streak SVG cards for the profile README.

Runs in GitHub Actions with GITHUB_TOKEN; standard library only.
Usage: python scripts/gen_stats.py <username> <output_dir>
"""
import datetime as dt
import json
import os
import sys
import urllib.request
from html import escape

API = "https://api.github.com/graphql"
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")

BG, BORDER = "#0b1230", "#1e293b"
TITLE, TEXT, MUTED = "#38bdf8", "#e2e8f0", "#94a3b8"
ACCENT, ACCENT2 = "#818cf8", "#e879f9"
FONT = "'Segoe UI', Ubuntu, 'Helvetica Neue', Helvetica, Arial, sans-serif"


def gql(query, **variables):
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {TOKEN}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    if body.get("errors"):
        raise RuntimeError(body["errors"])
    return body["data"]


USER_Q = """
query($login: String!, $after: String) {
  user(login: $login) {
    name
    createdAt
    pullRequests { totalCount }
    issues { totalCount }
    repositoriesContributedTo(contributionTypes: [COMMIT, PULL_REQUEST, ISSUE, REPOSITORY]) { totalCount }
    repositories(first: 100, after: $after, ownerAffiliations: OWNER, isFork: false) {
      pageInfo { hasNextPage endCursor }
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}"""

YEAR_Q = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}"""


def collect(login):
    repos, after = [], None
    while True:
        u = gql(USER_Q, login=login, after=after)["user"]
        repos += u["repositories"]["nodes"]
        page = u["repositories"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        after = page["endCursor"]

    now = dt.datetime.now(dt.timezone.utc)
    start = dt.datetime.fromisoformat(u["createdAt"].replace("Z", "+00:00"))
    days, commits_this_year = {}, 0
    year_from = start
    while year_from < now:
        year_to = min(year_from + dt.timedelta(days=365), now)
        c = gql(YEAR_Q, login=login, **{"from": year_from.isoformat(), "to": year_to.isoformat()})
        cc = c["user"]["contributionsCollection"]
        for w in cc["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                days[d["date"]] = d["contributionCount"]
        if year_to == now:
            commits_this_year = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
        year_from = year_to

    langs = {}
    for r in repos:
        for e in r["languages"]["edges"]:
            name = e["node"]["name"]
            size, color = langs.get(name, (0, e["node"]["color"] or MUTED))
            langs[name] = (size + e["size"], color)

    return {
        "name": u["name"] or login,
        "stars": sum(r["stargazerCount"] for r in repos),
        "commits": commits_this_year,
        "prs": u["pullRequests"]["totalCount"],
        "issues": u["issues"]["totalCount"],
        "contributed": u["repositoriesContributedTo"]["totalCount"],
        "langs": langs,
        "days": days,
        "today": now.date(),
    }


def streaks(days, today):
    ordered = sorted(days.items())
    total = sum(c for _, c in ordered)
    longest = run = 0
    longest_range = run_start = None
    for date, count in ordered:
        if count:
            if run == 0:
                run_start = date
            run += 1
            if run > longest:
                longest, longest_range = run, (run_start, date)
        else:
            run = 0
    # current streak: count back from today; a quiet today doesn't break it yet
    current, cur_range = 0, None
    d = today
    if days.get(d.isoformat(), 0) == 0:
        d -= dt.timedelta(days=1)
    end = d
    while days.get(d.isoformat(), 0) > 0:
        current += 1
        d -= dt.timedelta(days=1)
    if current:
        cur_range = ((d + dt.timedelta(days=1)).isoformat(), end.isoformat())
    first = ordered[0][0] if ordered else today.isoformat()
    return total, first, current, cur_range, longest, longest_range


def fmt_date(s):
    d = dt.date.fromisoformat(s)
    return f"{d:%b} {d.day}, {d.year}"


def fmt_range(r):
    return f"{fmt_date(r[0])} – {fmt_date(r[1])}" if r else "No streak yet"


def card(width, height, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="{FONT}">'
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" '
        f'fill="{BG}" stroke="{BORDER}"/>{body}</svg>\n'
    )


def stats_svg(s):
    rows = [
        ("Total stars earned", s["stars"]),
        (f"Commits ({s['today'].year})", s["commits"]),
        ("Pull requests", s["prs"]),
        ("Issues", s["issues"]),
        ("Contributed to", s["contributed"]),
    ]
    body = (f'<text x="25" y="38" font-size="18" font-weight="600" fill="{TITLE}">'
            f'{escape(s["name"])}\'s GitHub Stats</text>')
    for i, (label, value) in enumerate(rows):
        y = 75 + i * 25
        body += (f'<circle cx="31" cy="{y - 5}" r="4" fill="{ACCENT}"/>'
                 f'<text x="45" y="{y}" font-size="14" fill="{MUTED}">{label}:</text>'
                 f'<text x="300" y="{y}" font-size="14" font-weight="700" fill="{TEXT}">{value:,}</text>')
    return card(400, 195, body)


def langs_svg(s, count=8):
    top = sorted(s["langs"].items(), key=lambda kv: kv[1][0], reverse=True)[:count]
    total = sum(size for _, (size, _) in top) or 1
    body = f'<text x="25" y="38" font-size="18" font-weight="600" fill="{TITLE}">Most Used Languages</text>'
    if not top:
        body += f'<text x="25" y="80" font-size="14" fill="{MUTED}">No language data yet</text>'
        return card(350, 195, body)
    x, bar_w = 25.0, 300
    body += '<clipPath id="bar"><rect x="25" y="55" width="300" height="8" rx="4"/></clipPath><g clip-path="url(#bar)">'
    for name, (size, color) in top:
        w = bar_w * size / total
        body += f'<rect x="{x:.2f}" y="55" width="{w + 0.5:.2f}" height="8" fill="{color}"/>'
        x += w
    body += "</g>"
    for i, (name, (size, color)) in enumerate(top):
        col, row = i % 2, i // 2
        cx, cy = 30 + col * 150, 92 + row * 25
        body += (f'<circle cx="{cx}" cy="{cy - 4}" r="5" fill="{color}"/>'
                 f'<text x="{cx + 12}" y="{cy}" font-size="12" fill="{TEXT}">{escape(name)} '
                 f'<tspan fill="{MUTED}">{100 * size / total:.1f}%</tspan></text>')
    return card(350, 195, body)


def streak_svg(s):
    total, first, current, cur_range, longest, longest_range = streaks(s["days"], s["today"])
    cols = [
        (f"{total:,}", "Total Contributions", f"{fmt_date(first)} – Present", TEXT),
        (f"{current:,}", "Current Streak", fmt_range(cur_range), ACCENT2),
        (f"{longest:,}", "Longest Streak", fmt_range(longest_range), TEXT),
    ]
    body = ""
    for i, (num, label, sub, color) in enumerate(cols):
        cx = 82.5 + i * 165
        body += (f'<text x="{cx}" y="70" text-anchor="middle" font-size="28" font-weight="700" fill="{color}">{num}</text>'
                 f'<text x="{cx}" y="102" text-anchor="middle" font-size="14" fill="{TITLE}">{label}</text>'
                 f'<text x="{cx}" y="128" text-anchor="middle" font-size="11" fill="{MUTED}">{sub}</text>')
    for x in (165, 330):
        body += f'<line x1="{x}" y1="35" x2="{x}" y2="140" stroke="{BORDER}"/>'
    return card(495, 170, body)


def main():
    login, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    s = collect(login)
    for name, svg in (("stats.svg", stats_svg(s)), ("top-langs.svg", langs_svg(s)), ("streak.svg", streak_svg(s))):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write(svg)
    print(f"Wrote cards for {login} to {out}")


if __name__ == "__main__":
    main()
