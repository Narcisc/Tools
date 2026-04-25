# Markdown to PDF (Python)

A simple but powerful tool to convert Markdown files to high-quality PDF using Chromium (via Playwright).

## 🚀 Features

* Accurate rendering (same as browser)
* Full CSS support
* Code blocks with styling
* Tables, links, headings
* Custom themes via CSS
* CLI usage

---

## 📦 Installation

```bash
pip install -r requirements.txt
python -m playwright install
```

---

## ▶️ Usage

```bash
python md_to_pdf.py input.md output.pdf
```

With custom CSS:

```bash
python md_to_pdf.py input.md output.pdf styles.css
```

---

## 🎨 Customization

Edit `styles.css` to control:

* colors
* fonts
* spacing
* dark mode
* code styling

---

## 🧠 Why Playwright?

Unlike other libraries:

* No GTK / system dependencies
* Uses real Chromium rendering
* Pixel-perfect output

---

## 📄 Example

```bash
python md_to_pdf.py README.md README.pdf
```

---

## 🛠 Future improvements

* Dark mode toggle
* Syntax highlighting (Prism.js)
* Header / footer (page numbers)
* Batch conversion
* Watch mode

---

## 📜 License

MIT
