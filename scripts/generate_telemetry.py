"""Generate clean light & dark GitHub telemetry SVGs (zero external dependencies)."""

import html
import json
import os
import urllib.request

USERNAME = os.environ.get("GH_USERNAME", "sujal-b")
TOKEN = os.environ.get("GH_TOKEN", "")
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "card": "#161b22",
        "border": "#30363d",
        "fg": "#e6edf3",
        "muted": "#8b949e",
        "accent": "#58a6ff",
        "lang_colors": ["#3572A5", "#3178c6", "#f1e05a", "#DA5B0B", "#8b949e"],
    },
    "light": {
        "bg": "#ffffff",
        "card": "#f6f8fa",
        "border": "#d0d7de",
        "fg": "#1f2328",
        "muted": "#656d76",
        "accent": "#0969da",
        "lang_colors": ["#3572A5", "#3178c6", "#d4a72c", "#DA5B0B", "#656d76"],
    },
}


def _gh_request(url: str, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", f"{USERNAME}-readme-telemetry")
    if data:
        req.add_header("Content-Type", "application/json")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_telemetry():
    # Fetch repos (fallback to public endpoint if GITHUB_TOKEN is repo-scoped)
    public_repos_url = f"https://api.github.com/users/{USERNAME}/repos?sort=pushed&direction=desc&per_page=100&type=owner"
    if TOKEN:
        try:
            repos = _gh_request("https://api.github.com/user/repos?sort=pushed&direction=desc&per_page=100&affiliation=owner")
        except Exception:
            repos = _gh_request(public_repos_url)
    else:
        repos = _gh_request(public_repos_url)

    owned = [r for r in repos if r["name"].lower() != USERNAME.lower()]
    non_fork = [r for r in owned if not r.get("fork")]

    repo_count = len(owned)
    stars = sum(int(r.get("stargazers_count", 0)) for r in owned)
    latest_repo = non_fork[0]["name"] if non_fork else (owned[0]["name"] if owned else USERNAME)

    # Aggregate language bytes across non-fork owned repos
    lang_bytes: dict[str, int] = {}
    for r in non_fork[:25]:
        try:
            langs = _gh_request(r["languages_url"])
            for k, v in langs.items():
                lang_bytes[k] = lang_bytes.get(k, 0) + int(v)
        except Exception:
            continue

    total_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)
    top_langs = sorted_langs[:4]
    other_bytes = sum(v for _, v in sorted_langs[4:])
    if other_bytes > 0:
        top_langs.append(("Other", other_bytes))

    # Fetch 1-year contributions & active days via GraphQL if token allows
    contributions_1y = None
    active_days_1y = None
    if TOKEN:
        try:
            gql = {
                "query": """
                query($login: String!) {
                  user(login: $login) {
                    contributionsCollection {
                      contributionCalendar {
                        totalContributions
                        weeks {
                          contributionDays {
                            contributionCount
                          }
                        }
                      }
                    }
                  }
                }
                """,
                "variables": {"login": USERNAME},
            }
            res = _gh_request("https://api.github.com/graphql", gql)
            cal = res["data"]["user"]["contributionsCollection"]["contributionCalendar"]
            contributions_1y = cal["totalContributions"]
            active_days_1y = sum(
                1
                for w in cal.get("weeks", [])
                for d in w.get("contributionDays", [])
                if d.get("contributionCount", 0) > 0
            )
        except Exception:
            contributions_1y = None
            active_days_1y = None

    if contributions_1y is None:
        try:
            search = _gh_request(f"https://api.github.com/search/commits?q=author:{USERNAME}&per_page=1")
            contributions_1y = int(search.get("total_count", 0))
        except Exception:
            contributions_1y = 0

    return {
        "contributions": contributions_1y,
        "active_days": active_days_1y,
        "repos": repo_count,
        "latest": latest_repo,
        "langs": [(name, round(val * 100.0 / total_bytes, 1)) for name, val in top_langs],
    }


def render_svg(data: dict, theme_name: str, out_path: str):
    t = THEMES[theme_name]
    w, h = 880, 152

    active_val = f"{data['active_days']}d" if data.get("active_days") is not None else "—"
    kpis = [
        ("CONTRIBUTIONS (1Y)", str(data["contributions"])),
        ("ACTIVE DAYS (1Y)", active_val),
        ("REPOSITORIES", str(data["repos"])),
        ("LATEST ACTIVE", data["latest"]),
    ]

    # Build KPI cells
    kpi_svg = []
    col_w = (w - 48) / 4
    for i, (label, val) in enumerate(kpis):
        x = 24 + i * col_w
        val_display = val if len(val) <= 18 else val[:16] + "…"
        kpi_svg.append(
            f'<text x="{x:.1f}" y="38" fill="{t["muted"]}" font-size="10.5" font-weight="600" '
            f'letter-spacing="0.8" font-family="ui-monospace, SFMono-Regular, Menlo, monospace">{html.escape(label)}</text>'
            f'<text x="{x:.1f}" y="66" fill="{t["fg"]}" font-size="22" font-weight="700" '
            f'font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif">{html.escape(val_display)}</text>'
        )

    # Build language bar + legend
    bar_x, bar_y, bar_w, bar_h = 24, 96, w - 48, 7
    bar_rects = []
    legend_items = []
    cur_x = float(bar_x)
    leg_x = float(bar_x)

    for idx, (lang_name, pct) in enumerate(data["langs"]):
        color = t["lang_colors"][idx % len(t["lang_colors"])]
        seg_w = max((pct / 100.0) * bar_w, 2.0)
        bar_rects.append(
            f'<rect x="{cur_x:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="{bar_h}" fill="{color}" />'
        )
        cur_x += seg_w

        label_text = f"{lang_name} {pct:.1f}%"
        legend_items.append(
            f'<circle cx="{leg_x + 4:.1f}" cy="126" r="4" fill="{color}" />'
            f'<text x="{leg_x + 13:.1f}" y="130" fill="{t["muted"]}" font-size="11.5" '
            f'font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif">{html.escape(label_text)}</text>'
        )
        leg_x += len(label_text) * 6.8 + 28

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="GitHub Telemetry">
  <defs>
    <clipPath id="bar-clip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="3.5" ry="3.5" />
    </clipPath>
  </defs>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" ry="10" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1" />
  {''.join(kpi_svg)}
  <g clip-path="url(#bar-clip)">
    {''.join(bar_rects)}
  </g>
  {''.join(legend_items)}
</svg>
'''
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    data = fetch_telemetry()
    for theme_name in ("dark", "light"):
        render_svg(data, theme_name, os.path.join(OUT_DIR, f"telemetry-{theme_name}.svg"))


if __name__ == "__main__":
    main()
