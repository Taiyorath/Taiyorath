#!/usr/bin/env python3
"""Generate a single unified Anime/Mecha Cyber Telemetry Dashboard SVG (assets/telemetry-hud.svg).

Uses GitHub GraphQL API when GITHUB_TOKEN is set (e.g. inside GitHub Actions),
and falls back cleanly to public REST + github-contributions-api endpoints locally.
"""
import datetime as dt
import html
import json
import os
import urllib.request

USERNAME = os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "Taiyorath"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
OUT_PATH = os.environ.get("TELEMETRY_OUT", "assets/telemetry-hud.svg")

LANG_COLORS = {
    "Python": "#00f5ff",
    "Jupyter Notebook": "#ff9e00",
    "JavaScript": "#ffe047",
    "TypeScript": "#38bdf8",
    "CSS": "#9d4edd",
    "HTML": "#ff5c7c",
    "Shell": "#4ade80",
    "C": "#a0aec0",
    "Dockerfile": "#22d3ee",
    "PigLatin": "#f472b6",
    "HiveQL": "#fbbf24",
    "PowerShell": "#60a5fa",
}


def http_get_json(url, headers=None):
    hdrs = {"User-Agent": "taiyorath-telemetry-hud", "Accept": "application/vnd.github+json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def graphql_fetch():
    query = """
    query($login: String!) {
      user(login: $login) {
        followers { totalCount }
        publicReposAll: repositories(ownerAffiliations: OWNER, privacy: PUBLIC) {
          totalCount
        }
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name }
              }
            }
          }
        }
        pullRequests(states: [OPEN, MERGED, CLOSED]) { totalCount }
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
                contributionLevel
              }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "taiyorath-telemetry-hud",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(str(data["errors"]))
    u = data["data"]["user"]
    today_str = dt.datetime.now(dt.timezone.utc).date().isoformat()
    curr_year = today_str[:4]
    # Fetch multi-year history from jogruber for prior-year totals and streak continuity
    cj_data = None
    prior_years_total = 0
    try:
        cj_data = http_get_json(f"https://github-contributions-api.jogruber.de/v4/{USERNAME}")
        for yr, val in (cj_data.get("total") or {}).items():
            if str(yr) < curr_year:
                prior_years_total += int(val)
    except Exception:
        pass

    repos = u["repositories"]
    stars = sum(n["stargazerCount"] for n in repos["nodes"])
    lang_bytes = {}
    for n in repos["nodes"]:
        for edge in n["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]

    lvl_map = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
    days = []
    for w in u["contributionsCollection"]["contributionCalendar"]["weeks"]:
        for d in w["contributionDays"]:
            if d["date"] <= today_str:
                days.append({
                    "date": d["date"],
                    "count": d["contributionCount"],
                    "level": lvl_map.get(d["contributionLevel"], 0),
                })
    days.sort(key=lambda x: x["date"])

    # Merge earlier history (strictly <= today) for accurate streak & total active days
    by_date = {}
    if cj_data:
        for d in cj_data.get("contributions", []):
            if d["date"] <= today_str:
                by_date[d["date"]] = d
    for d in days:
        by_date[d["date"]] = d
    hist_days = sorted(by_date.values(), key=lambda x: x["date"])

    year_total = u["contributionsCollection"]["contributionCalendar"]["totalContributions"]
    curr_year_sum = sum(d["count"] for d in hist_days if d["date"].startswith(curr_year))
    all_time = prior_years_total + max(curr_year_sum, year_total)
    commits = u["contributionsCollection"]["totalCommitContributions"] + u["contributionsCollection"]["restrictedContributionsCount"]
    return {
        "public_repos": u["publicReposAll"]["totalCount"],
        "stars": stars,
        "followers": u["followers"]["totalCount"],
        "prs": u["pullRequests"]["totalCount"],
        "commits": commits,
        "year_contribs": year_total,
        "all_time_contribs": all_time,
        "lang_bytes": lang_bytes,
        "days_365": days[-365:],
        "hist_days": hist_days,
    }


def rest_fallback_fetch():
    hdrs = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}
    user = http_get_json(f"https://api.github.com/users/{USERNAME}", hdrs)
    repos = http_get_json(f"https://api.github.com/users/{USERNAME}/repos?per_page=100", hdrs)
    own_repos = [r for r in repos if not r.get("fork")]
    stars = sum(r.get("stargazers_count", 0) for r in own_repos)
    lang_bytes = {}
    for r in own_repos:
        try:
            lb = http_get_json(f"https://api.github.com/repos/{USERNAME}/{r['name']}/languages", hdrs)
            for k, v in lb.items():
                lang_bytes[k] = lang_bytes.get(k, 0) + v
        except Exception:
            pass

    prs = 0
    try:
        pr_res = http_get_json(f"https://api.github.com/search/issues?q=author:{USERNAME}+type:pr", hdrs)
        prs = pr_res.get("total_count", 0)
    except Exception:
        pass

    cj = http_get_json(f"https://github-contributions-api.jogruber.de/v4/{USERNAME}")
    all_days = sorted(cj.get("contributions", []), key=lambda x: x["date"])
    today_str = dt.date.today().isoformat()
    # Filter future zero-padded dates in current year if API includes Dec 31
    past_days = [d for d in all_days if d["date"] <= today_str]
    all_time = sum((cj.get("total") or {}).values())
    days_365 = past_days[-365:] if len(past_days) >= 365 else past_days
    year_contribs = sum(d["count"] for d in days_365)

    return {
        "public_repos": user.get("public_repos", len(repos)),
        "stars": stars,
        "followers": user.get("followers", 0),
        "prs": prs,
        "commits": year_contribs,
        "year_contribs": year_contribs,
        "all_time_contribs": max(all_time, year_contribs),
        "lang_bytes": lang_bytes,
        "days_365": days_365,
        "hist_days": past_days,
    }


def compute_streaks(hist_days):
    if not hist_days:
        return 0, 0, 0
    longest = 0
    run = 0
    active_days = 0
    for d in hist_days:
        if d["count"] > 0:
            run += 1
            active_days += 1
            if run > longest:
                longest = run
        else:
            run = 0
    # Current streak ending today (or yesterday if today is still 0)
    curr = 0
    idx = len(hist_days) - 1
    if idx >= 0 and hist_days[idx]["count"] == 0:
        idx -= 1
    while idx >= 0 and hist_days[idx]["count"] > 0:
        curr += 1
        idx -= 1
    return curr, longest, active_days


def chamfer_path(x, y, w, h, c):
    return (
        f"M {x+c:.1f},{y:.1f} L {x+w-c:.1f},{y:.1f} L {x+w:.1f},{y+c:.1f} "
        f"L {x+w:.1f},{y+h-c:.1f} L {x+w-c:.1f},{y+h:.1f} L {x+c:.1f},{y+h:.1f} "
        f"L {x:.1f},{y+h-c:.1f} L {x:.1f},{y+c:.1f} Z"
    )


def corner_accents(x, y, w, h, c=11, arm=18, c_tl="#00f5ff", c_tr="#ff1e56", c_bl="#9d4edd", c_br="#00f5ff"):
    return "\n".join([
        f'<path d="M {x+c},{y} L {x},{y+c} L {x},{y+c+arm}" fill="none" stroke="{c_tl}" stroke-width="2.2"/>',
        f'<path d="M {x+w-c},{y} L {x+w},{y+c} L {x+w},{y+c+arm}" fill="none" stroke="{c_tr}" stroke-width="2.2"/>',
        f'<path d="M {x},{y+h-c-arm} L {x},{y+h-c} L {x+c},{y+h}" fill="none" stroke="{c_bl}" stroke-width="2.2"/>',
        f'<path d="M {x+w},{y+h-c-arm} L {x+w},{y+h-c} L {x+w-c},{y+h}" fill="none" stroke="{c_br}" stroke-width="2.2"/>',
    ])


def render_svg(stats):
    W, H = 960, 456
    days_365 = stats["days_365"]
    hist_days = stats["hist_days"]
    curr_streak, longest_streak, active_days_all = compute_streaks(hist_days)
    active_days_365 = sum(1 for d in days_365 if d["count"] > 0)
    today_label = days_365[-1]["date"] if days_365 else dt.date.today().isoformat()

    # Languages top 5
    lb = stats["lang_bytes"]
    total_b = max(1, sum(lb.values()))
    top_langs = sorted(lb.items(), key=lambda kv: -kv[1])[:5]
    # Keep remainder grouped if needed
    lang_rows = []
    for name, val in top_langs:
        pct = (val / total_b) * 100.0
        short = "Jupyter" if name == "Jupyter Notebook" else name
        lang_rows.append((short, pct, LANG_COLORS.get(name, "#00f5ff")))

    # Stacked segmented bar (width = 304)
    bar_x, bar_y, bar_w, bar_h = 44, 194, 302, 8
    seg_svg = []
    cur_x = bar_x
    sum_top = sum(r[1] for r in lang_rows) or 100.0
    for idx, (sname, pct, col) in enumerate(lang_rows):
        sw = bar_w * (pct / sum_top)
        if idx == len(lang_rows) - 1:
            sw = (bar_x + bar_w) - cur_x
        if sw > 0.6:
            seg_svg.append(f'<rect x="{cur_x:.2f}" y="{bar_y}" width="{sw:.2f}" height="{bar_h}" fill="{col}"/>')
        cur_x += sw

    lang_list_svg = []
    ly = 219
    for idx, (sname, pct, col) in enumerate(lang_rows):
        track_w = 136
        fill_w = max(2.0, min(track_w, track_w * (pct / max(lang_rows[0][1], 1.0))))
        delay = idx * 0.14
        lang_list_svg.append(f'''
        <g transform="translate(44, {ly})">
          <circle cx="4" cy="-3.5" r="3" fill="{col}"/>
          <text x="13" y="0" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="11" fill="#e6f7ff">{html.escape(sname)}</text>
          <rect x="96" y="-7.5" width="{track_w}" height="6" rx="1" fill="#0d1726"/>
          <rect x="96" y="-7.5" width="{fill_w:.1f}" height="6" rx="1" fill="{col}" opacity="0.9">
            <animate attributeName="opacity" values="0.72;1;0.72" dur="3.4s" begin="{delay:.2f}s" repeatCount="indefinite"/>
          </rect>
          <text x="302" y="0" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="11" font-weight="700" fill="{col}">{pct:.1f}%</text>
        </g>''')
        ly += 17.5

    # 30-day Pulse Area Chart (x = 406..912, y = 196..268)
    last_30 = days_365[-30:] if len(days_365) >= 30 else days_365
    px0, px1 = 408, 910
    py_top, py_bot = 198, 267
    max_c = max([d["count"] for d in last_30] + [4])
    pts = []
    for i, d in enumerate(last_30):
        x = px0 + (px1 - px0) * (i / max(1, len(last_30) - 1))
        y = py_bot - (py_bot - py_top) * (d["count"] / max_c)
        pts.append((x, y, d["count"], d["date"]))

    # Smooth Catmull-like cubic path
    def smooth_path(points):
        if not points:
            return ""
        d_str = f"M {points[0][0]:.2f},{points[0][1]:.2f}"
        for i in range(len(points) - 1):
            p0 = points[max(0, i - 1)]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[min(len(points) - 1, i + 2)]
            c1x = p1[0] + (p2[0] - p0[0]) / 6.0
            c1y = max(py_top - 4, min(py_bot, p1[1] + (p2[1] - p0[1]) / 6.0))
            c2x = p2[0] - (p3[0] - p1[0]) / 6.0
            c2y = max(py_top - 4, min(py_bot, p2[1] - (p3[1] - p1[1]) / 6.0))
            d_str += f" C {c1x:.2f},{c1y:.2f} {c2x:.2f},{c2y:.2f} {p2[0]:.2f},{p2[1]:.2f}"
        return d_str

    line_d = smooth_path(pts)
    area_d = f"{line_d} L {pts[-1][0]:.2f},{py_bot:.2f} L {pts[0][0]:.2f},{py_bot:.2f} Z" if pts else ""
    peak_pt = max(pts, key=lambda p: p[2]) if pts else (px0, py_bot, 0, today_label)
    dots_svg = []
    for x, y, cnt, _ in pts:
        if cnt > 0:
            col = "#ff1e56" if cnt >= max_c * 0.7 else "#00f5ff"
            dots_svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.7" fill="#f5fbff" stroke="{col}" stroke-width="1.4"/>')
    last_x, last_y, last_c, _ = pts[-1] if pts else (px1, py_bot, 0, today_label)
    first_lbl = last_30[0]["date"][5:] if last_30 else ""
    mid_lbl = last_30[len(last_30) // 2]["date"][5:] if last_30 else ""
    end_lbl = last_30[-1]["date"][5:] if last_30 else ""

    # 3D Isometric / Axonometric Contribution Skyline (53 weeks x 7 days)
    # Fits symmetrically inside x=24..936, y=308..434
    grid_days = days_365[-(53 * 7):]
    if not grid_days:
        grid_days = [{"date": today_label, "count": 0, "level": 0}] * (53 * 7)
    # Align first day to Sunday column start so weeks look tidy
    first_wd = dt.date.fromisoformat(grid_days[0]["date"]).weekday()  # Mon=0..Sun=6
    pad_left = (first_wd + 1) % 7
    padded = [{"date": "", "count": 0, "level": 0}] * pad_left + grid_days
    while len(padded) < 53 * 7:
        padded.append({"date": "", "count": 0, "level": 0})
    padded = padded[-(53 * 7):]

    # Projection params
    origin_x = 122.0
    origin_y = 359.0
    dx_c, dy_c = 14.3, 0.28
    dx_r, dy_r = -9.8, 7.6
    tw_x, tw_y = 10.6, 5.4  # isometric diamond tile footprint
    max_g_cnt = max([d["count"] for d in grid_days] + [4])

    # Theme palette (top, left, right)
    iso_pal = {
        0: ("#0f192b", "#090f1b", "#0b1322", "#172a42"),
        1: ("#177f9e", "#0b4558", "#0f5d75", "#24a3c7"),
        2: ("#9d4edd", "#5b2491", "#7935b8", "#bd7bff"),
        3: ("#00f5ff", "#008da3", "#00b9cc", "#8efbff"),
        4: ("#ff1e56", "#9a0d32", "#c81543", "#ff6b8f"),
    }

    bar_polys = []
    # Draw back-to-front (row 0..6, col 0..52) for proper painter's occlusion
    for row in range(7):
        for col in range(53):
            idx = col * 7 + row
            d = padded[idx]
            lvl = int(d.get("level", 0))
            cnt = int(d.get("count", 0))
            if cnt > 0 and lvl == 0:
                lvl = 1
            cx = origin_x + col * dx_c + row * dx_r
            cy = origin_y + col * dy_c + row * dy_r

            # Tile corners on ground plane (flat diamond shifted gently)
            p_bl = (cx, cy)
            p_br = (cx + tw_x, cy + 0.2)
            p_tr = (cx + tw_x + 3.2, cy - tw_y + 0.2)
            p_tl = (cx + 3.2, cy - tw_y)

            top_c, left_c, right_c, stroke_c = iso_pal[min(4, max(0, lvl))]
            if cnt == 0:
                bar_polys.append(
                    f'<polygon points="{p_bl[0]:.1f},{p_bl[1]:.1f} {p_br[0]:.1f},{p_br[1]:.1f} '
                    f'{p_tr[0]:.1f},{p_tr[1]:.1f} {p_tl[0]:.1f},{p_tl[1]:.1f}" '
                    f'fill="{top_c}" stroke="{stroke_c}" stroke-width="0.45" opacity="0.88"/>'
                )
            else:
                bh = 5.0 + 27.0 * ((cnt / max_g_cnt) ** 0.72)
                q_bl = (p_bl[0], p_bl[1] - bh)
                q_br = (p_br[0], p_br[1] - bh)
                q_tr = (p_tr[0], p_tr[1] - bh)
                q_tl = (p_tl[0], p_tl[1] - bh)
                cls = ' class="peak"' if lvl >= 4 else ''
                bar_polys.append(
                    f'<g{cls}>'
                    # Left/front face
                    f'<polygon points="{p_bl[0]:.1f},{p_bl[1]:.1f} {p_br[0]:.1f},{p_br[1]:.1f} '
                    f'{q_br[0]:.1f},{q_br[1]:.1f} {q_bl[0]:.1f},{q_bl[1]:.1f}" fill="{left_c}"/>'
                    # Right side face
                    f'<polygon points="{p_br[0]:.1f},{p_br[1]:.1f} {p_tr[0]:.1f},{p_tr[1]:.1f} '
                    f'{q_tr[0]:.1f},{q_tr[1]:.1f} {q_br[0]:.1f},{q_br[1]:.1f}" fill="{right_c}"/>'
                    # Glowing top face
                    f'<polygon points="{q_bl[0]:.1f},{q_bl[1]:.1f} {q_br[0]:.1f},{q_br[1]:.1f} '
                    f'{q_tr[0]:.1f},{q_tr[1]:.1f} {q_tl[0]:.1f},{q_tl[1]:.1f}" fill="{top_c}" stroke="{stroke_c}" stroke-width="0.4"/>'
                    f'</g>'
                )

    # Streak mini ring arc (r=18, circumference=113.1)
    streak_ratio = min(1.0, curr_streak / max(1, longest_streak))
    streak_dash = max(14.0, streak_ratio * 113.1)

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Taiyorath Unified Combat Telemetry Dashboard">
  <defs>
    <pattern id="hexGrid" width="48" height="41.57" patternUnits="userSpaceOnUse">
      <path d="M24 0 L48 13.86 L48 27.71 L24 41.57 L0 27.71 L0 13.86 Z" fill="none" stroke="#00f5ff" stroke-opacity="0.045" stroke-width="0.8"/>
    </pattern>
    <radialGradient id="glowTL" cx="14%" cy="18%" r="48%">
      <stop offset="0%" stop-color="#00f5ff" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="#05060c" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="glowBR" cx="85%" cy="78%" r="50%">
      <stop offset="0%" stop-color="#9d4edd" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#05060c" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="glowMid" cx="55%" cy="48%" r="36%">
      <stop offset="0%" stop-color="#ff1e56" stop-opacity="0.09"/>
      <stop offset="100%" stop-color="#05060c" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="pulseStroke" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#9d4edd"/>
      <stop offset="45%" stop-color="#00f5ff"/>
      <stop offset="100%" stop-color="#ff1e56"/>
    </linearGradient>
    <linearGradient id="pulseFill" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#9d4edd" stop-opacity="0.40"/>
      <stop offset="60%" stop-color="#00f5ff" stop-opacity="0.12"/>
      <stop offset="100%" stop-color="#05060c" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="scanSweep" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#00f5ff" stop-opacity="0"/>
      <stop offset="50%" stop-color="#00f5ff" stop-opacity="0.24"/>
      <stop offset="100%" stop-color="#00f5ff" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="3"/>
    </clipPath>
    <clipPath id="gridClip">
      <path d="{chamfer_path(24, 308, 912, 126, 12)}"/>
    </clipPath>
    <style>
      .t-hdr {{ font-family: 'DIN Condensed', 'Arial Narrow', 'Bahnschrift', 'Segoe UI', sans-serif; font-weight: 700; letter-spacing: 1.8px; }}
      .t-num {{ font-family: 'DIN Condensed', 'DIN Alternate', 'Bahnschrift', 'Segoe UI', sans-serif; font-weight: 700; }}
      .t-mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
      .peak {{ animation: peakPulse 2.4s ease-in-out infinite; }}
      .blink {{ animation: blinkDot 1.6s steps(2, start) infinite; }}
      .scanline {{ animation: sweepX 5.2s linear infinite; }}
      .liveRing {{ animation: ringGlow 2.6s ease-in-out infinite; }}
      @keyframes peakPulse {{
        0%, 100% {{ opacity: 0.92; }}
        50% {{ opacity: 1; filter: brightness(1.3); }}
      }}
      @keyframes blinkDot {{
        0%, 49% {{ fill: #ff1e56; }}
        50%, 100% {{ fill: #00f5ff; }}
      }}
      @keyframes sweepX {{
        0% {{ transform: translateX(-160px); }}
        100% {{ transform: translateX(980px); }}
      }}
      @keyframes ringGlow {{
        0%, 100% {{ stroke-opacity: 0.85; }}
        50% {{ stroke-opacity: 1; }}
      }}
    </style>
  </defs>

  <!-- Background obsidian + hex lattice + ambient neon halos -->
  <rect width="{W}" height="{H}" rx="12" fill="#05060c"/>
  <rect width="{W}" height="{H}" rx="12" fill="url(#hexGrid)"/>
  <rect width="{W}" height="{H}" rx="12" fill="url(#glowTL)"/>
  <rect width="{W}" height="{H}" rx="12" fill="url(#glowBR)"/>
  <rect width="{W}" height="{H}" rx="12" fill="url(#glowMid)"/>

  <!-- Outer chamfered frame + neon brackets -->
  <path d="{chamfer_path(8, 8, W - 16, H - 16, 14)}" fill="none" stroke="#18384d" stroke-width="1.2"/>
  {corner_accents(8, 8, W - 16, H - 16, c=14, arm=28)}

  <!-- HEADER BAR -->
  <circle cx="30" cy="36" r="4" class="blink"/>
  <text x="42" y="43" class="t-hdr" font-size="25" fill="#f5fbff">COMBAT TELEMETRY</text>
  <text x="934" y="40" text-anchor="end" class="t-mono" font-size="10.5" fill="#00f5ff">AUTO-SYNC // @{html.escape(USERNAME.upper())}  ·  {today_label}</text>
  <path d="M 26 53 L 640 53 L 656 48 L 934 48" fill="none" stroke="#00f5ff" stroke-width="1.5" opacity="0.85"/>
  <line x1="656" y1="48" x2="934" y2="48" stroke="#ff1e56" stroke-width="1.5"/>

  <!-- ROW 1: 4 KPI CARDS -->
  <!-- Card 1: Total Contributions -->
  <g>
    <path d="{chamfer_path(24, 68, 220, 74, 10)}" fill="#0a101d" fill-opacity="0.90" stroke="#1b3a50" stroke-width="1"/>
    <line x1="34" y1="68" x2="98" y2="68" stroke="#00f5ff" stroke-width="2.4"/>
    <text x="40" y="88" class="t-mono" font-size="9.5" fill="#00f5ff">TOTAL CONTRIBUTIONS</text>
    <text x="40" y="121" class="t-num" font-size="34" fill="#f5fbff">{stats['all_time_contribs']:,}</text>
    <text x="40" y="135" class="t-mono" font-size="9.5" fill="#8dc6da">{stats['year_contribs']:,} in last 365 days</text>
  </g>

  <!-- Card 2: Streak -->
  <g>
    <path d="{chamfer_path(254, 68, 220, 74, 10)}" fill="#0a101d" fill-opacity="0.90" stroke="#1b3a50" stroke-width="1"/>
    <line x1="264" y1="68" x2="328" y2="68" stroke="#ff1e56" stroke-width="2.4"/>
    <text x="270" y="88" class="t-mono" font-size="9.5" fill="#ff1e56">STREAK ENGINE</text>
    <text x="270" y="121" class="t-num" font-size="34" fill="#f5fbff">{curr_streak}d</text>
    <text x="270" y="135" class="t-mono" font-size="9.5" fill="#8dc6da">Best: {longest_streak}d  ·  {active_days_365} active</text>
    <!-- Mini pulsing crimson streak ring -->
    <circle cx="440" cy="107" r="18" fill="none" stroke="#1c2a3d" stroke-width="4"/>
    <circle cx="440" cy="107" r="18" fill="none" stroke="#ff1e56" stroke-width="4" stroke-linecap="round"
            stroke-dasharray="{streak_dash:.1f} 113.1" transform="rotate(-90 440 107)" class="liveRing"/>
    <text x="440" y="111" text-anchor="middle" class="t-mono" font-size="9.5" font-weight="700" fill="#f5fbff">{int(streak_ratio*100)}%</text>
  </g>

  <!-- Card 3: Repos & Stars -->
  <g>
    <path d="{chamfer_path(484, 68, 220, 74, 10)}" fill="#0a101d" fill-opacity="0.90" stroke="#1b3a50" stroke-width="1"/>
    <line x1="494" y1="68" x2="558" y2="68" stroke="#9d4edd" stroke-width="2.4"/>
    <text x="500" y="88" class="t-mono" font-size="9.5" fill="#9d4edd">PUBLIC REPOS</text>
    <text x="500" y="121" class="t-num" font-size="34" fill="#f5fbff">{stats['public_repos']}</text>
    <text x="500" y="135" class="t-mono" font-size="9.5" fill="#8dc6da">★ {stats['stars']} stars  ·  {stats['followers']} followers</text>
  </g>

  <!-- Card 4: Commits & PRs -->
  <g>
    <path d="{chamfer_path(714, 68, 222, 74, 10)}" fill="#0a101d" fill-opacity="0.90" stroke="#1b3a50" stroke-width="1"/>
    <line x1="724" y1="68" x2="788" y2="68" stroke="#00f5ff" stroke-width="2.4"/>
    <text x="730" y="88" class="t-mono" font-size="9.5" fill="#00f5ff">COMMITS &amp; PRs</text>
    <text x="730" y="121" class="t-num" font-size="34" fill="#f5fbff">{stats['commits']:,}</text>
    <text x="730" y="135" class="t-mono" font-size="9.5" fill="#8dc6da">{stats['prs']} PRs  ·  {active_days_all} total days</text>
  </g>

  <!-- ROW 2 LEFT: LANGUAGES LOADOUT -->
  <g>
    <path d="{chamfer_path(24, 156, 342, 138, 12)}" fill="#0a101d" fill-opacity="0.88" stroke="#1b3a50" stroke-width="1"/>
    {corner_accents(24, 156, 342, 138, c=12, arm=16, c_tl="#00f5ff", c_tr="#9d4edd", c_bl="#9d4edd", c_br="#00f5ff")}
    <text x="44" y="180" class="t-mono" font-size="10.5" font-weight="700" fill="#00f5ff">LANGUAGE LOADOUT</text>
    <text x="346" y="180" text-anchor="end" class="t-mono" font-size="9" fill="#6ca0b8">OWN REPOS</text>
    <g clip-path="url(#langBarClip)">
      {''.join(seg_svg)}
    </g>
    {''.join(lang_list_svg)}
  </g>

  <!-- ROW 2 RIGHT: 30-DAY CONTRIBUTION PULSE -->
  <g>
    <path d="{chamfer_path(382, 156, 554, 138, 12)}" fill="#0a101d" fill-opacity="0.88" stroke="#1b3a50" stroke-width="1"/>
    {corner_accents(382, 156, 554, 138, c=12, arm=16, c_tl="#9d4edd", c_tr="#ff1e56", c_bl="#00f5ff", c_br="#ff1e56")}
    <text x="402" y="180" class="t-mono" font-size="10.5" font-weight="700" fill="#ff1e56">30-DAY CONTRIBUTION PULSE</text>
    <text x="916" y="180" text-anchor="end" class="t-mono" font-size="9" fill="#8dc6da">PEAK {peak_pt[2]}  ·  {peak_pt[3][5:]}</text>

    <!-- Subtle horizontal chart gridlines -->
    <line x1="{px0}" y1="{py_top}" x2="{px1}" y2="{py_top}" stroke="#162b40" stroke-width="0.7" stroke-dasharray="3 4"/>
    <line x1="{px0}" y1="{(py_top+py_bot)/2:.1f}" x2="{px1}" y2="{(py_top+py_bot)/2:.1f}" stroke="#162b40" stroke-width="0.7" stroke-dasharray="3 4"/>
    <line x1="{px0}" y1="{py_bot}" x2="{px1}" y2="{py_bot}" stroke="#20405c" stroke-width="0.9"/>

    <path d="{area_d}" fill="url(#pulseFill)"/>
    <path d="{line_d}" fill="none" stroke="url(#pulseStroke)" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>
    {''.join(dots_svg)}
    <!-- Pulsing live tip node -->
    <circle cx="{last_x:.2f}" cy="{last_y:.2f}" r="6.5" fill="none" stroke="#ff1e56" stroke-width="1.2" opacity="0.7">
      <animate attributeName="r" values="4;9;4" dur="2s" repeatCount="indefinite"/>
      <animate attributeName="opacity" values="0.9;0.1;0.9" dur="2s" repeatCount="indefinite"/>
    </circle>
    <circle cx="{last_x:.2f}" cy="{last_y:.2f}" r="3.2" fill="#f5fbff" stroke="#ff1e56" stroke-width="1.5"/>

    <text x="{px0}" y="282" class="t-mono" font-size="8.8" fill="#6ca0b8">{first_lbl}</text>
    <text x="{(px0+px1)/2:.1f}" y="282" text-anchor="middle" class="t-mono" font-size="8.8" fill="#6ca0b8">{mid_lbl}</text>
    <text x="{px1}" y="282" text-anchor="end" class="t-mono" font-size="8.8" fill="#00f5ff">{end_lbl}</text>
  </g>

  <!-- ROW 3: 3D ISOMETRIC 52-WEEK ACTIVITY SKYLINE -->
  <g>
    <path d="{chamfer_path(24, 308, 912, 126, 12)}" fill="#0a101d" fill-opacity="0.90" stroke="#1b3a50" stroke-width="1"/>
    <g clip-path="url(#gridClip)">
      {''.join(bar_polys)}
      <rect x="0" y="308" width="140" height="126" fill="url(#scanSweep)" class="scanline"/>
    </g>
    {corner_accents(24, 308, 912, 126, c=12, arm=18, c_tl="#00f5ff", c_tr="#ff1e56", c_bl="#ff1e56", c_br="#00f5ff")}
    <text x="44" y="330" class="t-mono" font-size="10.5" font-weight="700" fill="#00f5ff">3D ACTIVITY SKYLINE</text>
    <text x="190" y="330" class="t-mono" font-size="9" fill="#6ca0b8">LAST 53 WEEKS</text>
    <!-- Compact neon legend -->
    <g transform="translate(804, 322)">
      <text x="0" y="7" class="t-mono" font-size="8.5" fill="#6ca0b8">LESS</text>
      <rect x="27" y="0" width="8" height="8" rx="1.5" fill="#0f192b" stroke="#1c324a" stroke-width="0.6"/>
      <rect x="38" y="0" width="8" height="8" rx="1.5" fill="#177f9e"/>
      <rect x="49" y="0" width="8" height="8" rx="1.5" fill="#9d4edd"/>
      <rect x="60" y="0" width="8" height="8" rx="1.5" fill="#00f5ff"/>
      <rect x="71" y="0" width="8" height="8" rx="1.5" fill="#ff1e56"/>
      <text x="84" y="7" class="t-mono" font-size="8.5" fill="#6ca0b8">MORE</text>
    </g>
  </g>
</svg>
'''
    return svg


def main():
    stats = None
    if TOKEN:
        try:
            stats = graphql_fetch()
            print("Fetched live stats via GraphQL API.")
        except Exception as exc:
            print(f"GraphQL fallback triggered: {exc}")
    if stats is None:
        stats = rest_fallback_fetch()
        print("Fetched live stats via public REST + contributions API.")

    os.makedirs(os.path.dirname(OUT_PATH) or ".", exist_ok=True)
    svg = render_svg(stats)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Wrote {OUT_PATH} ({len(svg) / 1024:.1f} KB)")
    print(f"Summary: all_time={stats['all_time_contribs']} year={stats['year_contribs']} repos={stats['public_repos']} stars={stats['stars']} prs={stats['prs']}")


if __name__ == "__main__":
    main()
