import datetime
import json
import math
import os
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "K4Tonn")
TOKEN = os.environ["GITHUB_TOKEN"]
UTC_OFFSET_HOURS = 7

TEMPLATE_DIR = Path("assets/templates")
OUT_DIR = Path("assets/generated/summary")
OUT_DIR.mkdir(parents=True, exist_ok=True)


def gh_graphql(query: str, variables: dict) -> dict:
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "k4tonn-profile-updater",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode())
        if "errors" in data:
            raise RuntimeError(data["errors"])
        return data["data"]


def gh_rest(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"token {TOKEN}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "k4tonn-profile-updater",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def fetch_profile_data():
    query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
          totalCount
          nodes {
            stargazerCount
          }
        }
        repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) {
          totalCount
        }
        pullRequests(first: 1) {
          totalCount
        }
        issues(first: 1) {
          totalCount
        }
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    return gh_graphql(query, {"login": USERNAME})["user"]


def fetch_hourly_commits():
    hours = [0] * 24
    try:
        events = gh_rest(f"https://api.github.com/users/{USERNAME}/events/public?per_page=100")
        for ev in events:
            if ev.get("type") == "PushEvent":
                created = datetime.datetime.fromisoformat(ev["created_at"].replace("Z", "+00:00"))
                local_hour = (created + datetime.timedelta(hours=UTC_OFFSET_HOURS)).hour
                count = len(ev.get("payload", {}).get("commits", [])) or 1
                hours[local_hour] += count
    except Exception:
        pass
    return hours


def build_productive_time(hours):
    max_val = max(hours) if max(hours) > 0 else 5
    step = max(1, math.ceil(max_val / 5))
    scale_max = step * 5
    peak_idx = hours.index(max(hours)) if max(hours) > 0 else -1

    y_labels = []
    for i in range(6):
        val = i * step
        y_pos = 151 - i * 16
        y_labels.append(f'<text x="36" y="{y_pos}">{val}</text>')

    bars = []
    for h in range(24):
        x = round(44.2 + h * 11.25, 2)
        bar_h = round((hours[h] / scale_max) * 80, 2) if scale_max > 0 else 0
        y = round(148 - bar_h, 2)
        fill = "url(#peak)" if h == peak_idx and hours[h] > 0 else "url(#bar)"
        bars.append(f'<rect x="{x}" y="{y}" width="7.5" height="{bar_h}" rx="3" fill="{fill}"/>')

    tpl = (TEMPLATE_DIR / "productive-time.template.svg").read_text(encoding="utf-8")
    out = tpl.replace("{{Y_AXIS_LABELS}}", "\n    ".join(y_labels))
    out = out.replace("{{HOURLY_BARS}}", "\n    ".join(bars))
    (OUT_DIR / "productive-time.svg").write_text(out, encoding="utf-8")


def build_profile_details(user):
    cal = user["contributionsCollection"]["contributionCalendar"]
    total_contrib = cal["totalContributions"]
    public_repos = user["repositories"]["totalCount"]

    created_at = datetime.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))
    now = datetime.datetime.now(datetime.timezone.utc)
    years = max(1, round((now - created_at).days / 365.25))
    age_text = f"{years} year" if years == 1 else f"{years} years"

    # Bucket contribution calendar into 12 monthly points
    monthly = {}
    for week in cal["weeks"]:
        for day in week["contributionDays"]:
            ym = day["date"][:7]
            monthly[ym] = monthly.get(ym, 0) + day["contributionCount"]
    sorted_months = sorted(monthly.items())[-12:]
    vals = [v for _, v in sorted_months] if sorted_months else [0] * 12
    labels = [datetime.datetime.strptime(k + "-01", "%Y-%m-%d").strftime("%b").upper() for k, _ in sorted_months]

    max_m = max(vals) if max(vals) > 0 else 12
    m_step = max(1, math.ceil(max_m / 3))
    m_max = m_step * 3

    x0, x1 = 382.0, 672.0
    y_bot, y_top = 131.0, 62.0
    n = len(vals)
    pts = []
    for i, v in enumerate(vals):
        x = x0 + (x1 - x0) * (i / max(1, n - 1))
        y = y_bot - (v / m_max) * (y_bot - y_top)
        pts.append((round(x, 1), round(y, 1)))

    # Smooth cubic bezier line
    line_parts = [f"M{pts[0][0]} {pts[0][1]}"]
    for i in range(1, len(pts)):
        x_prev, y_prev = pts[i - 1]
        x_curr, y_curr = pts[i]
        cx = round((x_prev + x_curr) / 2, 1)
        line_parts.append(f"C{cx} {y_prev} {cx} {y_curr} {x_curr} {y_curr}")
    line_path = " ".join(line_parts)
    area_path = f"{line_path} L{x1} {y_bot + 1} L{x0} {y_bot + 1} Z"

    points_svg = "\n      ".join(f'<circle cx="{px}" cy="{py}" r="3"/>' for px, py in pts[::2] + [pts[-1]])

    y_axis = "\n      ".join(
        f'<text class="axis-label" x="369" y="{y}" text-anchor="end">{i * m_step}</text>'
        for i, y in zip([3, 2, 1, 0], [65, 88, 111, 134])
    )

    x_axis_indices = [0, 3, 6, 9, n - 1] if n >= 12 else list(range(0, n, max(1, n // 4)))
    x_axis = "\n    ".join(
        f'<text class="axis-label" x="{pts[i][0]}" y="151" text-anchor="middle">{labels[i]}</text>'
        for i in dict.fromkeys(x_axis_indices)
        if i < len(labels)
    )

    contrib_str = str(total_contrib)
    repos_str = str(public_repos)
    contrib_label_x = 56 + len(contrib_str) * 8 + 6
    repos_label_x = 56 + len(repos_str) * 8 + 6
    age_label_x = 56 + len(age_text) * 7 + 4

    badge_text = f"{contrib_str} TOTAL"
    badge_w = max(66, 28 + len(badge_text) * 5.8)
    badge_x = round(673 - badge_w, 1)
    badge_dot_x = round(badge_x + 12, 1)
    badge_text_x = round(badge_x + 20, 1)

    tpl = (TEMPLATE_DIR / "profile-details.template.svg").read_text(encoding="utf-8")
    replacements = {
        "{{TOTAL_CONTRIBUTIONS}}": contrib_str,
        "{{PUBLIC_REPOS}}": repos_str,
        "{{ACCOUNT_AGE}}": age_text,
        "{{CONTRIB_LABEL_X}}": str(contrib_label_x),
        "{{REPOS_LABEL_X}}": str(repos_label_x),
        "{{AGE_LABEL_X}}": str(age_label_x),
        "{{BADGE_X}}": str(badge_x),
        "{{BADGE_W}}": str(round(badge_w, 1)),
        "{{BADGE_DOT_X}}": str(badge_dot_x),
        "{{BADGE_TEXT_X}}": str(badge_text_x),
        "{{CHART_Y_LABELS}}": y_axis,
        "{{CHART_X_LABELS}}": x_axis,
        "{{ACTIVITY_AREA_PATH}}": area_path,
        "{{ACTIVITY_LINE_PATH}}": line_path,
        "{{ACTIVITY_POINTS}}": points_svg,
    }
    for k, v in replacements.items():
        tpl = tpl.replace(k, v)
    (OUT_DIR / "profile-details.svg").write_text(tpl, encoding="utf-8")


def build_stats(user):
    stars = sum(repo["stargazerCount"] for repo in user["repositories"]["nodes"])
    commits = user["contributionsCollection"]["totalCommitContributions"] + user["contributionsCollection"]["restrictedContributionsCount"]
    prs = user["pullRequests"]["totalCount"]
    issues = user["issues"]["totalCount"]
    contributed = user["repositoriesContributedTo"]["totalCount"]

    tpl = (TEMPLATE_DIR / "stats.template.svg").read_text(encoding="utf-8")
    replacements = {
        "{{TOTAL_STARS}}": str(stars),
        "{{TOTAL_COMMITS}}": str(commits),
        "{{TOTAL_PRS}}": str(prs),
        "{{TOTAL_ISSUES}}": str(issues),
        "{{CONTRIBUTED_TO}}": str(contributed),
    }
    for k, v in replacements.items():
        tpl = tpl.replace(k, v)
    (OUT_DIR / "stats.svg").write_text(tpl, encoding="utf-8")


def main():
    user = fetch_profile_data()
    hours = fetch_hourly_commits()
    build_profile_details(user)
    build_stats(user)
    build_productive_time(hours)


if __name__ == "__main__":
    main()