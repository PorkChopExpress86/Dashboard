"""
School Lunch Menu Email Notifier

Sends a 6:30 AM weekday email summarizing today's school lunch menu
and whether Parker and Kylee will want to eat school lunch that day.

Usage:
    cd /path/to/Dashboard && python scripts/send_lunch_email.py

Environment variables (set in .env):
    GMAIL_SENDER        - Gmail address to send from
    GMAIL_APP_PASSWORD  - Gmail App Password (not your regular password)
    GMAIL_RECIPIENT     - Email address to send the report to
"""

import json
import os
import smtplib
import sys
from datetime import date, datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv

# ── Path setup ────────────────────────────────────────────────────────────────
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent

# Load .env from project root
load_dotenv(PROJECT_ROOT / ".env")

# Add project root to sys.path so we can import app modules
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.menu_service import get_menu_for_date  # noqa: E402


# ── Helpers ───────────────────────────────────────────────────────────────────

def load_preferences() -> list[dict]:
    prefs_file = PROJECT_ROOT / "app" / "data" / "kids_preferences.json"
    with open(prefs_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data["children"]


def item_matches_keywords(item_name: str, allergens: list[str], keywords: list[str]) -> bool:
    """Return True if any keyword appears in the item name or allergen list."""
    item_lower = item_name.lower()
    allergens_lower = [a.lower() for a in allergens]
    for kw in keywords:
        kw_lower = kw.lower()
        if kw_lower in item_lower:
            return True
        if any(kw_lower in a for a in allergens_lower):
            return True
    return False


def analyze_child(child: dict, menu: dict) -> dict:
    """
    Returns a dict with:
        liked   - list of (name, calories) tuples the child enjoys
        flagged - list of (name, reason) tuples they cannot eat
        verdict - "SCHOOL LUNCH OK" or "PACK LUNCH"
    """
    liked_keywords = child.get("liked_items", [])
    cannot_keywords = child.get("cannot_eat", [])

    liked = []
    flagged = []

    all_items = []
    for category in ("entrees", "vegetables", "fruits", "milk"):
        all_items.extend(menu.get(category, []))

    for item in all_items:
        name = item.name
        allergens = item.allergens
        calories = item.calories

        if cannot_keywords and item_matches_keywords(name, allergens, cannot_keywords):
            flagged.append((name, "dietary restriction"))
            continue

        if liked_keywords and item_matches_keywords(name, allergens, liked_keywords):
            liked.append((name, calories))

    # Verdict: something they like AND nothing flagged against them
    if liked and not flagged:
        verdict = "SCHOOL LUNCH OK"
    elif flagged:
        verdict = "PACK LUNCH"
    else:
        verdict = "PACK LUNCH"

    return {"liked": liked, "flagged": flagged, "verdict": verdict}


# ── HTML email builder ────────────────────────────────────────────────────────

def build_html(today: date, menu: dict, children: list[dict]) -> str:
    day_str = today.strftime("%A, %B %-d, %Y")

    def menu_section(title: str, items: list) -> str:
        if not items:
            return ""
        rows = "".join(
            f"<tr><td style='padding:4px 8px;'>{i.name}</td>"
            f"<td style='padding:4px 8px;color:#666;'>{i.calories} cal</td>"
            f"<td style='padding:4px 8px;color:#999;font-size:0.85em;'>"
            f"{'  '.join(i.allergens) if i.allergens else '—'}</td></tr>"
            for i in items
        )
        return f"""
        <h3 style='margin:16px 0 4px;color:#444;font-size:1em;text-transform:uppercase;
                   letter-spacing:1px;border-bottom:1px solid #ddd;padding-bottom:4px;'>
            {title}
        </h3>
        <table style='border-collapse:collapse;width:100%;font-size:0.95em;'>
            <thead>
                <tr style='color:#999;font-size:0.8em;'>
                    <th style='text-align:left;padding:2px 8px;'>Item</th>
                    <th style='text-align:left;padding:2px 8px;'>Cal</th>
                    <th style='text-align:left;padding:2px 8px;'>Allergens</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>"""

    menu_html = (
        menu_section("Entrees", menu.get("entrees", []))
        + menu_section("Vegetables", menu.get("vegetables", []))
        + menu_section("Fruits", menu.get("fruits", []))
        + menu_section("Milk", menu.get("milk", []))
    )

    child_sections = ""
    for child in children:
        result = analyze_child(child, menu)
        name = child["name"]
        ok = result["verdict"] == "SCHOOL LUNCH OK"
        verdict_color = "#2e7d32" if ok else "#c62828"
        verdict_bg = "#e8f5e9" if ok else "#ffebee"
        verdict_icon = "✅" if ok else "❌"

        liked_html = ""
        if result["liked"]:
            items_list = "".join(
                f"<li style='margin:2px 0;'>{n} <span style='color:#888;font-size:0.85em;'>({c} cal)</span></li>"
                for n, c in result["liked"]
            )
            liked_html = f"<p style='margin:8px 0 2px;'><strong>Likes on menu:</strong></p><ul style='margin:4px 0 0 16px;padding:0;'>{items_list}</ul>"
        else:
            liked_html = "<p style='margin:8px 0;color:#888;'>Nothing on the menu that they like.</p>"

        flagged_html = ""
        if result["flagged"]:
            items_list = "".join(
                f"<li style='margin:2px 0;color:#c62828;'>{n} — {r}</li>"
                for n, r in result["flagged"]
            )
            flagged_html = f"<p style='margin:8px 0 2px;'><strong>Cannot eat:</strong></p><ul style='margin:4px 0 0 16px;padding:0;'>{items_list}</ul>"

        child_sections += f"""
        <div style='margin:16px 0;padding:16px;background:#fafafa;border:1px solid #e0e0e0;border-radius:8px;'>
            <div style='display:flex;align-items:center;gap:12px;'>
                <span style='font-size:1.3em;font-weight:700;'>{name}</span>
                <span style='padding:4px 14px;border-radius:20px;font-weight:700;
                             background:{verdict_bg};color:{verdict_color};font-size:0.95em;'>
                    {verdict_icon} {result['verdict']}
                </span>
            </div>
            {liked_html}
            {flagged_html}
        </div>"""

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style='font-family:Arial,sans-serif;max-width:640px;margin:0 auto;padding:20px;color:#333;'>
    <h1 style='margin:0 0 4px;font-size:1.4em;color:#1a237e;'>School Lunch Menu</h1>
    <p style='margin:0 0 20px;color:#666;'>{day_str}</p>

    <div style='background:#fff;border:1px solid #e0e0e0;border-radius:8px;padding:16px;'>
        {menu_html}
    </div>

    <h2 style='margin:24px 0 8px;font-size:1.1em;color:#444;'>Lunch Decision</h2>
    {child_sections}

    <p style='margin:24px 0 0;font-size:0.8em;color:#bbb;'>
        Sent by HomeBrain Dashboard &bull; {datetime.now().strftime("%-I:%M %p")}
    </p>
</body>
</html>"""


def build_plain(today: date, menu: dict, children: list[dict]) -> str:
    day_str = today.strftime("%A, %B %-d, %Y")
    lines = [f"SCHOOL LUNCH MENU — {day_str}", "=" * 50, ""]

    for category in ("entrees", "vegetables", "fruits", "milk"):
        items = menu.get(category, [])
        if items:
            lines.append(category.upper())
            for item in items:
                allergens = f"  [{', '.join(item.allergens)}]" if item.allergens else ""
                lines.append(f"  • {item.name} ({item.calories} cal){allergens}")
            lines.append("")

    lines += ["LUNCH DECISIONS", "-" * 30]
    for child in children:
        result = analyze_child(child, menu)
        lines.append(f"{child['name']}: {result['verdict']}")
        if result["liked"]:
            lines.append("  Likes: " + ", ".join(n for n, _ in result["liked"]))
        if result["flagged"]:
            lines.append("  Cannot eat: " + ", ".join(n for n, _ in result["flagged"]))
        lines.append("")

    return "\n".join(lines)


# ── Email sender ──────────────────────────────────────────────────────────────

def send_email(subject: str, html_body: str, plain_body: str) -> None:
    sender = os.environ["GMAIL_SENDER"]
    password = os.environ["GMAIL_APP_PASSWORD"]
    recipient = os.environ["GMAIL_RECIPIENT"]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.attach(MIMEText(plain_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP("smtp.gmail.com", 587) as server:
        server.ehlo()
        server.starttls()
        server.login(sender, password)
        server.sendmail(sender, recipient, msg.as_string())

    print(f"[lunch-emailer] Email sent to {recipient}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    today = date.today()

    # Skip weekends
    if today.weekday() >= 5:
        print(f"[lunch-emailer] Skipping — today is a weekend ({today.strftime('%A')})")
        return

    # Check required env vars
    missing = [v for v in ("GMAIL_SENDER", "GMAIL_APP_PASSWORD", "GMAIL_RECIPIENT") if not os.environ.get(v)]
    if missing:
        print(f"[lunch-emailer] Missing env vars: {', '.join(missing)}. Check your .env file.")
        sys.exit(1)

    # Load menu
    menu = get_menu_for_date(today)
    if not menu:
        print(f"[lunch-emailer] No menu found for {today}. Menu may not have been scraped yet.")
        sys.exit(1)

    # Load preferences
    children = load_preferences()

    # Build and send email
    day_str = today.strftime("%A, %B %-d")
    subject = f"School Lunch — {day_str}"
    html_body = build_html(today, menu, children)
    plain_body = build_plain(today, menu, children)

    send_email(subject, html_body, plain_body)


if __name__ == "__main__":
    main()
