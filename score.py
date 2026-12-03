"""Grade fingerprint records against the 15 ScrapeOps stealth fingerprint tests.

ScrapeOps publishes the test names, each provider's Pass/Warn/Fail/Critical counts and its raw data, but not its
scoring rules or weights. The rules below are ours, written from the failure reasons ScrapeOps gives in its article.
Each test is graded per session, then a test's status for a configuration is the most common status across its
sessions (ties go to the worse status). Fingerprint Entropy and TLS/JA3 Realism were N/A for every provider in the
ScrapeOps table and are N/A here too.

Usage:
  python score.py <records.jsonl> [--group-by config|mode_label] [--json out.json]
"""

import argparse
import json
import re
from collections import Counter, defaultdict

ORDER = ["Pass", "Warn", "Fail", "Critical"]
TESTS = [
    "Header Realism", "Client Hints Coherence", "Platform Consistency", "Device-Type Coherence",
    "Hardware Realism", "Timezone vs IP Geolocation", "Language/Locale vs IP Region", "Resolution & Pixel Density",
    "Viewport & Geometry", "Fonts & Plugins", "Peripherals Presence", "Graphics Fingerprints (Canvas & WebGL)",
    "Automation Signals",
]
NOT_SCORED = ["Fingerprint Entropy Across Sessions", "TLS/JA3 Realism"]

COUNTRY_NAMES = {"United States": "US", "United Kingdom": "UK", "Germany": "DE", "Japan": "JP", "Russia": "RU"}
TIMEZONES = {"US": ("America/",), "UK": ("Europe/London",), "DE": ("Europe/Berlin",), "JP": ("Asia/Tokyo",),
             "RU": ("Europe/Moscow", "Europe/Samara", "Europe/Kaliningrad", "Europe/Volgograd", "Asia/")}
LANGUAGES = {"US": ("en-US",), "UK": ("en-GB",), "DE": ("de",), "JP": ("ja",), "RU": ("ru",)}
COMMON_SCREENS = {"1920x1080", "1366x768", "1536x864", "1440x900", "1280x800", "1280x720", "1600x900", "1680x1050",
                  "2560x1440", "3840x2160", "1280x1024", "2560x1600", "1920x1200", "3440x1440"}
WINDOWS_ONLY_FONTS = {"Calibri", "Segoe UI", "Segoe UI Light", "Agency FB", "Haettenschweiler", "Univers CE 55 Medium"}
AUTOMATION_FLAGS = ["CDP automation", "CDP automation (in web worker)", "Webdriver", "Webdriver (in iframe)",
                    "Playwright", "PhantomJS (1)", "PhantomJS (2)", "PhantomJS (3)", "Nightmare.js", "Sequentum",
                    "Is Selenium Chrome"]


def ua_os(ua):
    if "Windows" in ua:
        return "Windows"
    if "Macintosh" in ua or "Mac OS X" in ua:
        return "macOS"
    if "Android" in ua:
        return "Android"
    if "Linux" in ua or "X11" in ua:
        return "Linux"
    return "unknown"


def size(value):
    match = re.search(r"(\d+)x(\d+)", value or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def header(headers, name):
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None


def grade(record):
    """Return {test: (status, reason)} for one session."""
    di, headers = record["device_info"], record.get("headers", {})
    ua = di.get("User-Agent", "")
    system = ua_os(ua)
    country = COUNTRY_NAMES.get(record.get("ip_country"), record.get("country_code"))
    out = {}

    accept_language = header(headers, "Accept-Language")
    if "HeadlessChrome" in ua or "HeadlessChrome" in (header(headers, "User-Agent") or ""):
        out["Header Realism"] = ("Fail", "User-Agent contains HeadlessChrome")
    elif not accept_language or not header(headers, "sec-ch-ua"):
        out["Header Realism"] = ("Fail", "Accept-Language or sec-ch-ua header missing")
    else:
        out["Header Realism"] = ("Pass", "")

    ch_ua, ch_platform = header(headers, "sec-ch-ua") or "", (header(headers, "sec-ch-ua-platform") or "").strip('"')
    ua_major = re.search(r"Chrome/(\d+)", ua)
    hint_majors = set(re.findall(r'"(?:Chromium|Google Chrome)";v="(\d+)"', ch_ua))
    platform_map = {"Windows": "Windows", "macOS": "macOS", "Linux": "Linux", "Android": "Android"}
    if ua_major and hint_majors and ua_major.group(1) not in hint_majors:
        out["Client Hints Coherence"] = ("Fail", f"sec-ch-ua version {hint_majors} vs UA {ua_major.group(1)}")
    elif ch_platform and platform_map.get(system) != ch_platform:
        out["Client Hints Coherence"] = ("Fail", f"sec-ch-ua-platform {ch_platform} vs UA {system}")
    else:
        out["Client Hints Coherence"] = ("Pass", "")

    nav_platform = di.get("Platform (navigator)", "")
    uad_platform = di.get("Platform (userAgentData)", "")
    expected_nav = {"Windows": "Win", "macOS": "Mac", "Linux": "Linux", "Android": "Linux"}.get(system, "")
    worker_platform = di.get("Platform (in web worker)", "NA")
    if not nav_platform.startswith(expected_nav) or (uad_platform and uad_platform != platform_map.get(system)):
        out["Platform Consistency"] = ("Fail", f"navigator {nav_platform} / userAgentData {uad_platform} vs UA {system}")
    elif worker_platform not in ("NA", "", nav_platform):
        out["Platform Consistency"] = ("Fail", f"worker platform {worker_platform} vs {nav_platform}")
    else:
        out["Platform Consistency"] = ("Pass", "")

    desktop = system in ("Windows", "macOS", "Linux")
    is_mobile = di.get("Is mobile", "false") == "true"
    touch = number(di.get("Screen touch points")) or 0
    if desktop == is_mobile:
        out["Device-Type Coherence"] = ("Fail", f"Is mobile={is_mobile} on {system}")
    elif desktop and (touch > 0 or di.get("Any pointer", "fine").startswith("none")):
        out["Device-Type Coherence"] = ("Warn", f"desktop with touch points {touch} / pointer {di.get('Any pointer')}")
    else:
        out["Device-Type Coherence"] = ("Pass", "")

    gpu = di.get("GPU renderer", "")
    cores = number(di.get("Hardware concurrency"))
    if re.search(r"SwiftShader|llvmpipe|Software", gpu, re.I):
        out["Hardware Realism"] = ("Fail", "software GPU renderer")
    elif cores is not None and cores <= 2:
        out["Hardware Realism"] = ("Warn", f"hardware concurrency {cores:g}")
    else:
        out["Hardware Realism"] = ("Pass", "")

    timezone = di.get("Timezone", "")
    if country not in TIMEZONES:
        out["Timezone vs IP Geolocation"] = ("N/A", f"unknown exit country {record.get('ip_country')}")
    elif timezone.startswith(TIMEZONES[country]):
        out["Timezone vs IP Geolocation"] = ("Pass", "")
    else:
        out["Timezone vs IP Geolocation"] = ("Fail", f"timezone {timezone} for exit country {country}")

    language = di.get("Main language", "")
    if country not in LANGUAGES:
        out["Language/Locale vs IP Region"] = ("N/A", "")
    elif language.startswith(LANGUAGES[country]):
        out["Language/Locale vs IP Region"] = ("Pass", "")
    else:
        out["Language/Locale vs IP Region"] = ("Warn", f"language {language} for exit country {country}")

    screen, available, inner = size(di.get("Screen resolution")), size(di.get("Available screen resolution")), size(
        di.get("Inner resolution"))
    if screen and f"{screen[0]}x{screen[1]}" in COMMON_SCREENS:
        out["Resolution & Pixel Density"] = ("Pass", "")
    else:
        out["Resolution & Pixel Density"] = ("Warn", f"uncommon screen {di.get('Screen resolution')}")

    if not (screen and available and inner):
        out["Viewport & Geometry"] = ("Warn", "geometry missing")
    elif inner in ((800, 600), (1280, 720)) or inner[0] > available[0] or inner[1] > available[1]:
        out["Viewport & Geometry"] = ("Fail", f"inner {inner} with available {available}")
    elif available == screen and system in ("Windows", "macOS"):
        out["Viewport & Geometry"] = ("Warn", f"no taskbar or menu bar: available area equals screen {screen}")
    else:
        out["Viewport & Geometry"] = ("Pass", "")

    fonts = {f.strip() for f in re.split(r",", di.get("List of fonts", "")) if f.strip()}
    plugins = di.get("Plugins", "")
    if system in ("Linux", "Android") and fonts & WINDOWS_ONLY_FONTS:
        out["Fonts & Plugins"] = ("Fail", f"Windows fonts {sorted(fonts & WINDOWS_ONLY_FONTS)} on {system}")
    elif len(fonts) < 3:
        out["Fonts & Plugins"] = ("Fail", f"only {len(fonts)} fonts detected")
    elif not plugins:
        out["Fonts & Plugins"] = ("Warn", "no plugins")
    else:
        out["Fonts & Plugins"] = ("Pass", "")

    devices = [number(di.get(k)) for k in ("Number of microphones", "Number of speakers", "Number of webcams")]
    if all(d == 0 for d in devices if d is not None):
        out["Peripherals Presence"] = ("Warn", "0 microphones, speakers and webcams")
    else:
        out["Peripherals Presence"] = ("Pass", "")

    if re.search(r"SwiftShader|llvmpipe", gpu, re.I):
        out["Graphics Fingerprints (Canvas & WebGL)"] = ("Fail", "software WebGL renderer")
    elif system == "Windows" and "Direct3D" not in gpu:
        out["Graphics Fingerprints (Canvas & WebGL)"] = ("Fail", "Windows UA without a Direct3D renderer")
    elif system != "Windows" and "Direct3D" in gpu:
        out["Graphics Fingerprints (Canvas & WebGL)"] = ("Fail", f"Direct3D renderer on {system}")
    elif di.get("Has modified canvas fingerprint") == "true":
        out["Graphics Fingerprints (Canvas & WebGL)"] = ("Warn", "page detected a modified canvas")
    else:
        out["Graphics Fingerprints (Canvas & WebGL)"] = ("Pass", "")

    flagged = [k for k in AUTOMATION_FLAGS if di.get(k) == "true"]
    if di.get("Are worker values consistent") == "false":
        flagged.append("worker values inconsistent")
    out["Automation Signals"] = ("Critical", ", ".join(flagged)) if flagged else ("Pass", "")
    return out


def combine(statuses):
    scored = [s for s in statuses if s != "N/A"]
    if not scored:
        return "N/A"
    counts = Counter(scored)
    top = max(counts.values())
    return max((s for s, c in counts.items() if c == top), key=ORDER.index)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("records")
    parser.add_argument("--group-by", default="config")
    parser.add_argument("--json")
    args = parser.parse_args()
    records = [json.loads(line) for line in open(args.records) if line.strip()]
    groups = defaultdict(list)
    for record in records:
        if "device_info" in record and "error" not in record:
            groups[record.get(args.group_by)].append(record)

    report = {}
    for name, members in groups.items():
        graded = [grade(r) for r in members]
        tests = {}
        for test in TESTS:
            statuses = [g[test][0] for g in graded]
            reasons = Counter(g[test][1] for g in graded if g[test][1] and g[test][0] != "Pass")
            tests[test] = {"status": combine(statuses), "sessions": dict(Counter(statuses)),
                           "reasons": [r for r, _ in reasons.most_common(3)]}
        totals = Counter(t["status"] for t in tests.values())
        report[name] = {"sessions": len(members), "countries": sorted({r["country_code"] for r in members}),
                        "counts": {s: totals.get(s, 0) for s in ORDER}, "tests": tests,
                        "not_scored": NOT_SCORED}
        c = report[name]["counts"]
        print(f"\n== {name} ({len(members)} sessions): Pass {c['Pass']} | Warn {c['Warn']} | Fail {c['Fail']} | "
              f"Critical {c['Critical']}")
        for test, t in tests.items():
            if t["status"] != "Pass":
                print(f"   {t['status']:8} {test}: {'; '.join(t['reasons'])}")
    if args.json:
        with open(args.json, "w") as handle:
            json.dump(report, handle, indent=2)


if __name__ == "__main__":
    main()
