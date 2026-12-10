"""
Xbox Series X stock checker for Microsoft UK.
Loads each live product page in a headless browser and sends a push
notification via ntfy.sh when any of them can be added to the basket.
Read-only: it never clicks, signs in or buys anything.
"""
import datetime
import os
import re
import sys
import urllib.request
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

PRODUCTS = [
    ("Xbox Series X",
     "https://www.microsoft.com/en-gb/d/xbox-series-x/8wj714n3rbtl"),
    ("Xbox Series X 1TB Digital Edition (White)",
     "https://www.microsoft.com/en-gb/d/xbox-series-x-1tb-digital-edition-white/8z1l85h2g116"),
    ("Xbox Series X (Certified Refurbished)",
     "https://www.microsoft.com/en-gb/d/xbox-series-x-certified-refurbished/8zj26xj5cr3q"),
    ("Xbox Series X 1TB Digital Edition (Certified Refurbished)",
     "https://www.microsoft.com/en-gb/d/xbox-series-x-1tb-digital-edition-certified-refurbished/92cc6w0n36g0"),
]
END_DATE = datetime.date(2026, 12, 24)
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
UK = ZoneInfo("Europe/London")

BUY_BUTTON = re.compile(r"add to (cart|basket)|buy now|pre-?order", re.I)
OUT_TEXT = re.compile(r"out of stock|currently unavailable|sold out", re.I)
PRICE = re.compile(r"£\s?\d[\d,]*\.\d{2}")


def notify(title, message, click, priority="high"):
    if not TOPIC:
        print("NTFY_TOPIC secret is not set, cannot notify.")
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{TOPIC}",
        data=message.encode("utf-8"),
        method="POST",
        headers={
            "Title": title,  # keep ASCII: HTTP headers can't carry £
            "Priority": priority,
            "Tags": "video_game",
            "Click": click,
        },
    )
    urllib.request.urlopen(req, timeout=20)


def check(browser, url):
    """Returns (status, price, screenshot). status is IN, OUT or UNKNOWN."""
    page = browser.new_page(
        locale="en-GB",
        viewport={"width": 1366, "height": 900},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
    )
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        page.wait_for_timeout(3000)
        shot = page.screenshot()

        buy_seen = False
        buy_enabled = False
        for button in page.get_by_role("button").all():
            try:
                label = (button.inner_text(timeout=1000) or "").strip()
                if not BUY_BUTTON.search(label) or not button.is_visible():
                    continue
                buy_seen = True
                if button.is_enabled() and button.get_attribute("aria-disabled") != "true":
                    buy_enabled = True
            except Exception:
                continue

        text = page.inner_text("body")
    except Exception as e:
        print(f"  error loading page: {e}")
        return "UNKNOWN", None, None
    finally:
        page.close()

    if "series x" not in text.lower():
        return "UNKNOWN", None, shot  # blocked, error page or redesign
    price_match = PRICE.search(text)
    price = price_match.group(0) if price_match else "price not found"
    if buy_enabled:
        return "IN", price, shot
    if buy_seen or OUT_TEXT.search(text):
        return "OUT", price, shot
    return "UNKNOWN", price, shot


def main():
    now = datetime.datetime.now(UK)

    if os.environ.get("TEST_NOTIFY", "").lower() == "true":
        notify("Xbox checker test", "Test notification. Setup is working.",
               PRODUCTS[0][1], priority="default")
        print("Test notification sent.")
        return

    if now.date() > END_DATE:
        print("Past 24 December 2026. Check ended, disable the workflow.")
        return

    in_stock, unknown = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, url in PRODUCTS:
            status, price, shot = check(browser, url)
            print(f"{now:%Y-%m-%d %H:%M} UK: {name}: {status} ({price})")
            if status == "IN":
                in_stock.append((name, url, price))
            elif status == "UNKNOWN":
                unknown.append(name)
                if shot and not os.path.exists("page.png"):
                    with open("page.png", "wb") as f:
                        f.write(shot)
        browser.close()

    if in_stock:
        lines = [f"{name}: {price}\n{url}" for name, url, price in in_stock]
        notify(
            "Xbox Series X IN STOCK at Microsoft UK",
            "\n\n".join(lines)
            + f"\n\nSeen in stock: {now:%a %d %b, %H:%M} UK time\n"
            "Your £250 Microsoft balance can be used.",
            click=in_stock[0][1],
        )

    if unknown:
        # Failing the run makes GitHub email you, and saves a screenshot.
        print("Could not read stock status for: " + ", ".join(unknown))
        sys.exit(1)


if __name__ == "__main__":
    main()