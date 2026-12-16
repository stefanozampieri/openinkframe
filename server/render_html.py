"""Standalone HTML -> PNG renderer (runs as a subprocess so the main app
never has to share a thread with Chromium). Usage: render_html.py in.html out.png"""
import sys

from playwright.sync_api import sync_playwright


def main():
    html_path, png_path = sys.argv[1], sys.argv[2]
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--hide-scrollbars"])
        page = browser.new_page(viewport={"width": 1200, "height": 1600},
                                device_scale_factor=1)
        page.goto("file://" + html_path.replace("\\", "/"))
        page.wait_for_timeout(250)   # let fonts settle
        # scale="css": one output pixel per CSS pixel, whatever the DSF
        page.screenshot(path=png_path, scale="css")
        browser.close()


if __name__ == "__main__":
    main()
