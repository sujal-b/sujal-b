"""Generate smooth light & dark 30-day multi-repo commit velocity SVGs."""

import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
import json
import urllib.request

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np

USERNAME = os.environ.get("GH_USERNAME", "sujal-b")
TOKEN = os.environ.get("GH_TOKEN", "")
TOP_N_REPOS = 4
DAYS = 30
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "fg": "#e6edf3",
        "muted": "#8b949e",
        "grid": "#21262d",
        "colors": ["#58a6ff", "#bc8cff", "#3fb950", "#f0883e"],
    },
    "light": {
        "bg": "#ffffff",
        "fg": "#1f2328",
        "muted": "#656d76",
        "grid": "#d0d7de",
        "colors": ["#0969da", "#8250df", "#1a7f37", "#bc4c00"],
    },
}


def _gh_get(url: str):
    req = urllib.request.Request(url)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", f"{USERNAME}-readme-velocity")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_repo_daily_commits():
    """Return (dates, [(repo_name, daily_counts), ...]) for the last DAYS days."""
    now = datetime.now(timezone.utc)
    since_dt = (now - timedelta(days=DAYS - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    since_iso = since_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    dates = [since_dt.replace(tzinfo=None) + timedelta(days=i) for i in range(DAYS)]
    date_keys = [d.strftime("%Y-%m-%d") for d in dates]

    # Fetch recently pushed repos (falls back to public /users/{username}/repos if token is repo-scoped)
    public_repos_url = f"https://api.github.com/users/{USERNAME}/repos?sort=pushed&direction=desc&per_page=20&type=owner"
    if TOKEN:
        try:
            repos = _gh_get("https://api.github.com/user/repos?sort=pushed&direction=desc&per_page=20&affiliation=owner")
        except Exception:
            repos = _gh_get(public_repos_url)
    else:
        repos = _gh_get(public_repos_url)
    candidates = [
        r for r in repos
        if not r.get("fork") and r["name"].lower() != USERNAME.lower()
    ]

    series = []
    for repo in candidates:
        full_name = repo["full_name"]
        counts = dict.fromkeys(date_keys, 0)
        page = 1
        while page <= 5:
            url = (
                f"https://api.github.com/repos/{full_name}/commits"
                f"?author={quote(USERNAME)}&since={since_iso}&per_page=100&page={page}"
            )
            try:
                commits = _gh_get(url)
            except Exception:
                break
            if not commits:
                break
            for c in commits:
                dt_str = c.get("commit", {}).get("author", {}).get("date", "")[:10]
                if dt_str in counts:
                    counts[dt_str] += 1
            if len(commits) < 100:
                break
            page += 1

        arr = np.array([counts[k] for k in date_keys], dtype=float)
        if arr.sum() > 0:
            series.append((repo["name"], arr))
        if len(series) >= TOP_N_REPOS:
            break

    return dates, series


def _smooth_curve(x_num: np.ndarray, y: np.ndarray, points: int = 320):
    """Monotone-clamped cubic interpolation (pure numpy)."""
    x_new = np.linspace(x_num[0], x_num[-1], points)
    n = len(y)
    m = np.zeros(n)
    for i in range(1, n - 1):
        d0 = y[i] - y[i - 1]
        d1 = y[i + 1] - y[i]
        if d0 * d1 > 0:
            m[i] = 2.0 * d0 * d1 / (d0 + d1)
    m[0] = y[1] - y[0]
    m[-1] = y[-1] - y[-2]

    y_new = np.zeros_like(x_new)
    for k, xv in enumerate(x_new):
        idx = min(max(int(np.searchsorted(x_num, xv, side="right")) - 1, 0), n - 2)
        h = x_num[idx + 1] - x_num[idx]
        t = (xv - x_num[idx]) / h
        h00 = 2 * t**3 - 3 * t**2 + 1
        h10 = t**3 - 2 * t**2 + t
        h01 = -2 * t**3 + 3 * t**2
        h11 = t**3 - t**2
        y_new[k] = h00 * y[idx] + h10 * h * m[idx] + h01 * y[idx + 1] + h11 * h * m[idx + 1]
    return x_new, np.clip(y_new, 0.0, None)


def render_svg(dates, series, theme_name: str, out_path: str):
    t = THEMES[theme_name]
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "axes.edgecolor": t["grid"],
        "axes.linewidth": 0.8,
        "xtick.color": t["muted"],
        "ytick.color": t["muted"],
        "text.color": t["fg"],
    })

    x_num = mdates.date2num(dates)
    fig, ax = plt.subplots(figsize=(9.4, 3.2), dpi=200)
    fig.patch.set_facecolor(t["bg"])
    ax.set_facecolor(t["bg"])

    y_max = 4.0
    for idx, (name, vals) in enumerate(series):
        color = t["colors"][idx % len(t["colors"])]
        lw = max(2.2 - idx * 0.2, 1.4)
        y_max = max(y_max, float(vals.max()))
        xs, ys = _smooth_curve(x_num, vals, points=320)
        ax.plot(xs, ys, label=f"{name} ({int(vals.sum())})", color=color, linewidth=lw, alpha=0.95, solid_capstyle="round")
        ax.fill_between(xs, ys, 0, color=color, alpha=0.055)
        ax.fill_between(xs, ys * 0.55, 0, color=color, alpha=0.035)
        ax.scatter([xs[-1]], [ys[-1]], color=color, s=22, zorder=5, edgecolors=t["bg"], linewidths=0.8)

    ax.set_title(
        "Figure 1: 30-Day Commit Cadence Across Active Repositories",
        loc="left", fontsize=10.5, fontweight="bold", color=t["fg"], pad=22
    )
    ax.set_ylabel("Commits / day", fontsize=8.5, color=t["muted"], labelpad=8)
    ax.set_ylim(-0.15, y_max * 1.15)
    ax.set_xlim(x_num[0], x_num[-1] + 0.35)
    ax.yaxis.get_major_locator().set_params(integer=True)
    ax.yaxis.grid(True, linestyle=(0, (3, 4)), linewidth=0.6, color=t["grid"], alpha=0.85)
    ax.set_axisbelow(True)

    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(t["grid"])
    ax.spines["bottom"].set_linewidth(0.8)

    ax.xaxis.set_major_locator(mdates.DayLocator(interval=5))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.tick_params(axis="both", labelsize=8.3, length=0, pad=6)

    if series:
        leg = ax.legend(
            loc="upper left", frameon=False, ncol=min(len(series), 4), fontsize=8.3,
            handlelength=1.4, columnspacing=1.6, bbox_to_anchor=(-0.01, 1.11)
        )
        for text in leg.get_texts():
            text.set_color(t["fg"])

    plt.tight_layout()
    fig.savefig(out_path, format="svg", facecolor=t["bg"], bbox_inches="tight")
    plt.close(fig)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    dates, series = fetch_repo_daily_commits()
    for theme_name in ("dark", "light"):
        render_svg(dates, series, theme_name, os.path.join(OUT_DIR, f"velocity-{theme_name}.svg"))


if __name__ == "__main__":
    main()
