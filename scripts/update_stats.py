#!/usr/bin/env python3
"""Generate dark & light GitHub profile SVG cards (stats, languages, 30-day activity) using stdlib only."""
import json
import os
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
USERNAME = os.environ.get("GITHUB_USERNAME", "hudayihancerli")

TR_MONTHS = ["", "Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
# GraphQL weekday: 0=Sun, 1=Mon, ..., 6=Sat -> display Mon..Sun
WEEKDAY_ORDER = [1, 2, 3, 4, 5, 6, 0]
WEEKDAY_SHORT = {1: "Pzt", 2: "Sal", 3: "Çar", 4: "Per", 5: "Cum", 6: "Cmt", 0: "Paz"}
WEEKDAY_FULL = {1: "Pazartesi", 2: "Salı", 3: "Çarşamba", 4: "Perşembe", 5: "Cuma", 6: "Cumartesi", 0: "Pazar"}

LANG_COLORS = {
    "TypeScript": "#3178c6",
    "C#": "#9b4f96",
    "HTML": "#e34c26",
    "JavaScript": "#f1e05a",
    "CSS": "#663399",
    "Python": "#3572a5",
    "Kotlin": "#a97bff",
    "Shell": "#89e051",
    "EJS": "#a91e50",
    "Swift": "#f05138",
    "Ruby": "#701516",
    "C": "#555555",
    "C++": "#f34b7d",
    "Go": "#00add8",
    "Rust": "#dea584",
    "Nix": "#7e7eff",
    "Dockerfile": "#384d54",
    "Makefile": "#427819",
}

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "card_bg": "#161b22",
        "border": "#21262d",
        "sub_border": "#262c36",
        "title": "#e6edf3",
        "text": "#c9d1d9",
        "muted": "#8b949e",
        "blue": "#58a6ff",
        "violet": "#a371f7",
        "bar_bg": "#21262d",
        "grid": "#21262d",
        "dot_stroke": "#0d1117",
        "area_top": "0.24",
        "area_bot": "0.00",
    },
    "light": {
        "bg": "#f6f8fa",
        "card_bg": "#ffffff",
        "border": "#d0d7de",
        "sub_border": "#d8dee4",
        "title": "#1f2328",
        "text": "#24292f",
        "muted": "#59636e",
        "blue": "#0969da",
        "violet": "#8250df",
        "bar_bg": "#eaeef2",
        "grid": "#d8dee4",
        "dot_stroke": "#f6f8fa",
        "area_top": "0.18",
        "area_bot": "0.00",
    },
}

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    followers { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      totalCount
      nodes {
        name
        isPrivate
        languages(first: 15, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      totalIssueContributions
      totalPullRequestContributions
      totalRepositoryContributions
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            weekday
          }
        }
      }
    }
  }
}
"""


def get_token():
    for env_key in ("GH_STATS_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val, env_key
    res = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip(), "gh_cli"
    raise RuntimeError("No GitHub token found (set GH_STATS_TOKEN / GITHUB_TOKEN or login with gh).")


def get_ssl_context():
    for candidate in (
        os.environ.get("SSL_CERT_FILE"),
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/ssl/certs/ca-bundle.crt",
        "/etc/pki/tls/certs/ca-bundle.crt",
    ):
        if candidate and os.path.isfile(candidate):
            return ssl.create_default_context(cafile=candidate)
    return ssl.create_default_context()


def graphql_request(token, query, variables):
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "hudayihancerli-profile-stats",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30, context=get_ssl_context()) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]["user"]


def xml_esc(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def format_tr_date(iso_date):
    dt = datetime.strptime(iso_date, "%Y-%m-%d")
    return f"{dt.day} {TR_MONTHS[dt.month]}"


def compute_streaks(days):
    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    # Current streak: count backwards from today (if today is 0, allow yesterday)
    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1
    return current, longest


def render_stats_svg(stats, theme_name):
    t = THEMES[theme_name]
    weekday_totals = stats["weekday_totals"]
    max_wd = max(weekday_totals.values()) or 1
    peak_wd = max(WEEKDAY_ORDER, key=lambda w: weekday_totals.get(w, 0))

    # 7 vertical weekday rhythm bars on right side (x: 300..471)
    bars_svg = []
    bar_x0 = 304
    bar_step = 24
    bar_w = 13
    bar_max_h = 66
    bar_base_y = 148
    for i, wd in enumerate(WEEKDAY_ORDER):
        val = weekday_totals.get(wd, 0)
        h = max(4.0, (val / max_wd) * bar_max_h)
        bx = bar_x0 + i * bar_step
        by = bar_base_y - h
        fill = "url(#accent-v)" if wd == peak_wd else t["bar_bg"]
        stroke_attr = "" if wd == peak_wd else f' stroke="{t["sub_border"]}" stroke-width="0.75"'
        bars_svg.append(
            f'<rect x="{bx}" y="{by:.1f}" width="{bar_w}" height="{h:.1f}" rx="3.5" fill="{fill}"{stroke_attr} />'
            f'<text x="{bx + bar_w / 2:.1f}" y="164" text-anchor="middle" class="wd">{WEEKDAY_SHORT[wd]}</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="495" height="195" viewBox="0 0 495 195" role="img" aria-label="GitHub Özeti">
  <defs>
    <linearGradient id="accent-v" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{t["blue"]}" />
      <stop offset="100%" stop-color="{t["violet"]}" />
    </linearGradient>
    <style>
      .title {{ font: 600 15px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["title"]}; }}
      .sub {{ font: 400 11px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["muted"]}; }}
      .kpi-val {{ font: 700 22px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["title"]}; }}
      .kpi-val-accent {{ font: 700 22px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["blue"]}; }}
      .kpi-lbl {{ font: 500 11px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["muted"]}; }}
      .sec-lbl {{ font: 600 11px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["text"]}; }}
      .wd {{ font: 500 9.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; fill: {t["muted"]}; }}
    </style>
  </defs>

  <rect x="0.5" y="0.5" width="494" height="194" rx="10" fill="{t["bg"]}" stroke="{t["border"]}" />

  <text x="24" y="34" class="title">GitHub Özeti</text>
  <text x="471" y="34" text-anchor="end" class="sub">Son 1 yıl · otomatik</text>

  <!-- 2x2 KPI tiles -->
  <rect x="24" y="50" width="120" height="58" rx="8" fill="{t["card_bg"]}" stroke="{t["sub_border"]}" />
  <text x="36" y="77" class="kpi-val-accent">{stats["total_contributions"]:,}</text>
  <text x="36" y="96" class="kpi-lbl">Toplam Katkı</text>

  <rect x="154" y="50" width="120" height="58" rx="8" fill="{t["card_bg"]}" stroke="{t["sub_border"]}" />
  <text x="166" y="77" class="kpi-val">{stats["commits"]:,}</text>
  <text x="166" y="96" class="kpi-lbl">Commit</text>

  <rect x="24" y="118" width="120" height="58" rx="8" fill="{t["card_bg"]}" stroke="{t["sub_border"]}" />
  <text x="36" y="145" class="kpi-val">{stats["repos_count"]}</text>
  <text x="36" y="164" class="kpi-lbl">Repo · {stats["followers"]} takipçi</text>

  <rect x="154" y="118" width="120" height="58" rx="8" fill="{t["card_bg"]}" stroke="{t["sub_border"]}" />
  <text x="166" y="145" class="kpi-val">{stats["longest_streak"]} gün</text>
  <text x="166" y="164" class="kpi-lbl">En Uzun Seri (şu an {stats["current_streak"]})</text>

  <!-- Vertical divider -->
  <line x1="289" y1="52" x2="289" y2="174" stroke="{t["border"]}" stroke-width="1" />

  <!-- Weekly rhythm mini chart -->
  <text x="304" y="64" class="sec-lbl">Haftalık Ritim</text>
  <text x="471" y="64" text-anchor="end" class="sub">En aktif: {WEEKDAY_FULL[peak_wd]}</text>
  {"".join(bars_svg)}
</svg>
'''


def render_languages_svg(lang_items, repos_count, total_contributions, commits, theme_name):
    t = THEMES[theme_name]
    total_bytes = sum(b for _, b, _ in lang_items) or 1

    # Top 6 + Diğer
    top = lang_items[:6]
    other_bytes = sum(b for _, b, _ in lang_items[6:])
    rows = [(name, b, col) for name, b, col in top]
    if other_bytes > 0:
        rows.append(("Diğer", other_bytes, "#6e7681"))

    bar_x = 24.0
    bar_total_w = 447.0
    bar_rects = []
    cur_x = bar_x
    for idx, (name, b, col) in enumerate(rows):
        w = (b / total_bytes) * bar_total_w
        if idx == len(rows) - 1:
            w = max(0.0, (bar_x + bar_total_w) - cur_x)
        bar_rects.append(f'<rect x="{cur_x:.1f}" y="54" width="{w:.1f}" height="10" fill="{col}" />')
        cur_x += w

    legend_svg = []
    for idx, (name, b, col) in enumerate(rows):
        pct = (b / total_bytes) * 100.0
        col_idx = 0 if idx < 4 else 1
        row_idx = idx if idx < 4 else idx - 4
        cx = 30 if col_idx == 0 else 272
        tx = 43 if col_idx == 0 else 285
        px = 228 if col_idx == 0 else 471
        cy = 92 + row_idx * 26
        legend_svg.append(
            f'<circle cx="{cx}" cy="{cy}" r="5" fill="{col}" />'
            f'<text x="{tx}" y="{cy + 4}" class="lang">{xml_esc(name)}</text>'
            f'<text x="{px}" y="{cy + 4}" text-anchor="end" class="pct">{pct:.1f}%</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="495" height="195" viewBox="0 0 495 195" role="img" aria-label="En Çok Kullanılan Diller">
  <defs>
    <clipPath id="bar-clip">
      <rect x="24" y="54" width="447" height="10" rx="5" />
    </clipPath>
    <style>
      .title {{ font: 600 15px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["title"]}; }}
      .sub {{ font: 400 11px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["muted"]}; }}
      .lang {{ font: 600 12px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["text"]}; }}
      .pct {{ font: 400 12px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; fill: {t["muted"]}; }}
    </style>
  </defs>

  <rect x="0.5" y="0.5" width="494" height="194" rx="10" fill="{t["bg"]}" stroke="{t["border"]}" />

  <text x="24" y="34" class="title">En Çok Kullanılan Diller</text>
  <text x="471" y="34" text-anchor="end" class="sub">{repos_count} repo · kod bazlı</text>

  <g clip-path="url(#bar-clip)">
    {"".join(bar_rects)}
  </g>

  {"".join(legend_svg)}
  <text x="272" y="174" class="sub">Son 1 yıl: {total_contributions:,} katkı · {commits:,} commit</text>
</svg>
'''


def build_smooth_path(pts):
    """Build a monotone-clamped cubic Bezier spline SVG path so curves never dip below y_base."""
    if not pts:
        return ""
    if len(pts) == 1:
        return f"M {pts[0][0]:.1f},{pts[0][1]:.1f}"

    n = len(pts)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]

    # Slopes between consecutive points
    d = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) for i in range(n - 1)]
    m = [0.0] * n
    m[0] = d[0]
    m[-1] = d[-1]
    for i in range(1, n - 1):
        if d[i - 1] * d[i] <= 0:
            m[i] = 0.0
        else:
            m[i] = (d[i - 1] + d[i]) / 2.0

    # Fritsch-Carlson monotonicity limiter
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = 0.0
            m[i + 1] = 0.0
        else:
            a = m[i] / d[i]
            b = m[i + 1] / d[i]
            s = a * a + b * b
            if s > 9.0:
                tau = 3.0 / (s ** 0.5)
                m[i] = tau * a * d[i]
                m[i + 1] = tau * b * d[i]

    parts = [f"M {xs[0]:.1f},{ys[0]:.1f}"]
    for i in range(n - 1):
        dx = xs[i + 1] - xs[i]
        c1x = xs[i] + dx / 3.0
        c1y = ys[i] + m[i] * dx / 3.0
        c2x = xs[i + 1] - dx / 3.0
        c2y = ys[i + 1] - m[i + 1] * dx / 3.0
        parts.append(f"C {c1x:.1f},{c1y:.1f} {c2x:.1f},{c2y:.1f} {xs[i + 1]:.1f},{ys[i + 1]:.1f}")
    return " ".join(parts)


def render_activity_svg(last_30_days, theme_name):
    t = THEMES[theme_name]
    width, height = 1000, 240
    pad_l, pad_r, pad_t, pad_b = 58, 30, 62, 42
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    y_base = pad_t + plot_h

    counts = [d["contributionCount"] for d in last_30_days]
    total_30 = sum(counts)
    max_raw = max(counts) if counts else 1
    # Clean rounded Y ceiling
    if max_raw <= 4:
        y_max = 4
    elif max_raw <= 10:
        y_max = 10
    elif max_raw <= 20:
        y_max = 20
    else:
        y_max = ((max_raw + 4) // 5) * 5

    peak_idx = max(range(len(counts)), key=lambda i: counts[i]) if counts else 0
    peak_val = counts[peak_idx] if counts else 0
    peak_date = format_tr_date(last_30_days[peak_idx]["date"]) if last_30_days else "-"

    # Coordinates
    n = len(last_30_days)
    pts = []
    for i, d in enumerate(last_30_days):
        x = pad_l + (i / max(1, n - 1)) * plot_w
        y = y_base - (d["contributionCount"] / y_max) * plot_h
        pts.append((x, y))

    line_d = build_smooth_path(pts)
    area_d = f"{line_d} L {pts[-1][0]:.1f},{y_base:.1f} L {pts[0][0]:.1f},{y_base:.1f} Z" if pts else ""

    # Horizontal gridlines (4 steps)
    grid_svg = []
    for step in range(5):
        frac = step / 4.0
        gy = y_base - frac * plot_h
        val = int(round(frac * y_max))
        dash = "" if step == 0 else ' stroke-dasharray="3 4"'
        grid_svg.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="{t["grid"]}" stroke-width="1"{dash} />'
            f'<text x="{pad_l - 10}" y="{gy + 3.5:.1f}" text-anchor="end" class="axis">{val}</text>'
        )

    # X-axis labels every ~5 days + last day
    label_indices = sorted(set(list(range(0, n, 5)) + [n - 1]))
    xlabels_svg = []
    for idx in label_indices:
        lx = pts[idx][0]
        lbl = format_tr_date(last_30_days[idx]["date"])
        anchor = "start" if idx == 0 else ("end" if idx == n - 1 else "middle")
        xlabels_svg.append(f'<text x="{lx:.1f}" y="{height - 16}" text-anchor="{anchor}" class="axis">{lbl}</text>')

    # Data point dots for non-zero days
    dots_svg = []
    for i, (px, py) in enumerate(pts):
        cnt = counts[i]
        if cnt <= 0:
            continue
        if i == peak_idx:
            dots_svg.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="7" fill="{t["blue"]}" opacity="0.22" />'
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{t["blue"]}" stroke="{t["dot_stroke"]}" stroke-width="1.8" />'
            )
        else:
            dots_svg.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3" fill="{t["violet"]}" stroke="{t["dot_stroke"]}" stroke-width="1.4" />'
            )

    # Peak callout pill near peak point
    callout_svg = ""
    if peak_val > 0 and pts:
        px, py = pts[peak_idx]
        lbl = f"Zirve: {peak_val} ({peak_date})"
        cw = len(lbl) * 6.8 + 18
        cx = min(max(px - cw / 2, pad_l + 4), width - pad_r - cw - 4)
        cy = max(pad_t - 18, py - 30)
        if py - 30 < pad_t - 14:
            # Place to the right or left of peak point if near top
            cx = px + 12 if px + 12 + cw < width - pad_r else px - cw - 12
            cy = py - 11
        callout_svg = (
            f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cw:.1f}" height="22" rx="6" fill="{t["card_bg"]}" stroke="{t["blue"]}" stroke-width="1" />'
            f'<text x="{cx + cw / 2:.1f}" y="{cy + 14.5:.1f}" text-anchor="middle" class="callout">{lbl}</text>'
        )

    date_span = f"{format_tr_date(last_30_days[0]['date'])} – {format_tr_date(last_30_days[-1]['date'])}" if last_30_days else ""

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Son 30 Gün Aktivitesi">
  <defs>
    <linearGradient id="line-grad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t["blue"]}" />
      <stop offset="100%" stop-color="{t["violet"]}" />
    </linearGradient>
    <linearGradient id="area-grad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{t["blue"]}" stop-opacity="{t["area_top"]}" />
      <stop offset="100%" stop-color="{t["violet"]}" stop-opacity="{t["area_bot"]}" />
    </linearGradient>
    <style>
      .title {{ font: 600 15px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["title"]}; }}
      .sub {{ font: 400 11.5px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: {t["muted"]}; }}
      .axis {{ font: 400 10.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; fill: {t["muted"]}; }}
      .callout {{ font: 600 11px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; fill: {t["blue"]}; }}
    </style>
  </defs>

  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="{t["bg"]}" stroke="{t["border"]}" />

  <text x="24" y="34" class="title">Son 30 Gün Aktivitesi</text>
  <text x="{width - 24}" y="34" text-anchor="end" class="sub">{date_span}  ·  Toplam {total_30} katkı</text>

  {"".join(grid_svg)}
  {"".join(xlabels_svg)}

  <path d="{area_d}" fill="url(#area-grad)" />
  <path d="{line_d}" fill="none" stroke="url(#line-grad)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />

  {"".join(dots_svg)}
  {callout_svg}
</svg>
'''


def main():
    token, token_source = get_token()
    user = graphql_request(token, GRAPHQL_QUERY, {"login": USERNAME})

    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    all_days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    last_30 = all_days[-30:]

    weekday_totals = {i: 0 for i in range(7)}
    for d in all_days:
        weekday_totals[d["weekday"]] += d["contributionCount"]

    current_streak, longest_streak = compute_streaks(all_days)
    repos = user["repositories"]["nodes"]
    private_repos = sum(1 for r in repos if r.get("isPrivate"))

    lang_bytes = {}
    lang_colors = dict(LANG_COLORS)
    for r in repos:
        for edge in (r.get("languages") or {}).get("edges", []):
            name = edge["node"]["name"]
            size = edge["size"]
            lang_bytes[name] = lang_bytes.get(name, 0) + size
            if name not in lang_colors and edge["node"].get("color"):
                lang_colors[name] = edge["node"]["color"]

    lang_items = [
        (name, size, lang_colors.get(name, "#8b949e"))
        for name, size in sorted(lang_bytes.items(), key=lambda kv: -kv[1])
    ]

    total_contributions = cal["totalContributions"]
    commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
    repos_count = user["repositories"]["totalCount"]
    followers = user["followers"]["totalCount"]

    stats_data = {
        "total_contributions": total_contributions,
        "commits": commits,
        "repos_count": repos_count,
        "followers": followers,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "weekday_totals": weekday_totals,
    }

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    meta_path = ASSETS_DIR / "meta.json"
    cached_meta = {}
    if meta_path.exists():
        try:
            cached_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            cached_meta = {}

    has_full_scope = private_repos > 0 or not (ASSETS_DIR / "languages-dark.svg").exists()
    if private_repos > 0:
        cached_meta["repos_count"] = repos_count
        meta_path.write_text(json.dumps(cached_meta, indent=2) + "\n", encoding="utf-8")
    elif cached_meta.get("repos_count", 0) > repos_count:
        stats_data["repos_count"] = cached_meta["repos_count"]

    for theme_name in ("dark", "light"):
        (ASSETS_DIR / f"activity-{theme_name}.svg").write_text(
            render_activity_svg(last_30, theme_name), encoding="utf-8"
        )
        (ASSETS_DIR / f"stats-{theme_name}.svg").write_text(
            render_stats_svg(stats_data, theme_name), encoding="utf-8"
        )
        if has_full_scope:
            (ASSETS_DIR / f"languages-{theme_name}.svg").write_text(
                render_languages_svg(lang_items, repos_count, total_contributions, commits, theme_name),
                encoding="utf-8",
            )

    print(
        f"Updated SVGs (source={token_source}, repos={repos_count}, private={private_repos}, "
        f"total_1y={total_contributions}, commits={commits}, streak={current_streak}/{longest_streak}, "
        f"full_scope={has_full_scope})"
    )


if __name__ == "__main__":
    sys.exit(main())
