import sys
import markdown
from playwright.sync_api import sync_playwright


def md_to_pdf(input_file, output_file):
    # citește markdown
    with open(input_file, "r", encoding="utf-8") as f:
        md_content = f.read()

    # convertește la HTML
    html_content = markdown.markdown(
        md_content,
        extensions=["fenced_code", "tables", "toc"]
    )

    # HTML complet + CSS modern
    html_template = f"""
    <html>
    <head>
        <meta charset="utf-8">
        <style>
            body {{
                font-family: Arial, sans-serif;
                padding: 40px;
                line-height: 1.6;
                color: #333;
            }}

            h1, h2, h3 {{
                color: #2c3e50;
            }}

            pre {{
                background: #2d2d2d;
                color: #f8f8f2;
                padding: 15px;
                border-radius: 8px;
                overflow-x: auto;
            }}

            code {{
                background: #f4f4f4;
                padding: 2px 5px;
                border-radius: 4px;
                color: #c7254e;
            }}

            a {{
                color: #3498db;
            }}

            table {{
                border-collapse: collapse;
                width: 100%;
            }}

            th, td {{
                border: 1px solid #ddd;
                padding: 8px;
            }}

            th {{
                background-color: #f2f2f2;
            }}
        </style>
    </head>
    <body>
        {html_content}
    </body>
    </html>
    """

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.set_content(html_template)
        page.pdf(path=output_file, format="A4")
        browser.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python MdToPdf.py input.md output.pdf")
        sys.exit(1)

    md_to_pdf(sys.argv[1], sys.argv[2])