# 🧰 Tools

A collection of small, practical utilities built to solve real-world problems.

This repository serves as a toolbox with scripts and mini-applications written in multiple languages (Python, C#, and more), focused on simplicity, performance, and real usability.

---

## 📦 Structure

Each tool is self-contained in its own folder:

```
tools/
│
├── md-to-pdf/         # Convert Markdown files to PDF
├── parquet-explorer/  # Browse huge Parquet files in the browser
├── future-tool/       # Placeholder
└── ...
```

---

## 🚀 Available Tools

### 📄 Markdown → PDF (Python)

Convert Markdown files into high-quality PDF using a Chromium-based renderer.

**Features:**

* Accurate rendering (browser-based)
* Full CSS support
* Code blocks, tables, links
* Custom styling

📁 Location: `md-to-pdf/`
▶️ See tool-specific README for usage

---

### 🦆 Parquet Explorer (Python)

An explorer to **browse huge Parquet files** without loading them into memory, powered by DuckDB. Ships with both a **web UI** (Flask) and a **desktop UI** (Tkinter).

**Features:**

* Schema inspection and paginated data viewer
* Search, sort, filter by column
* Numeric column statistics (web)
* Custom read-only SQL queries (web)
* Built-in S3 downloader (web)
* Tkinter desktop fallback for offline / no-port use

📁 Location: `parquet-explorer/`
▶️ See tool-specific README for usage (a large sample file is available at [agentsfordata.com/parquet/sample](https://www.agentsfordata.com/parquet/sample))

---

## 🧠 Philosophy

* Keep tools **simple and focused**
* Prefer **real-world usability** over over-engineering
* Minimize external dependencies when possible
* Make everything **easy to run locally**

---

## ⚙️ Requirements

Each tool may have its own requirements.
Check the `README.md` inside each folder.

General dependencies you might encounter:

* Python 3.x
* .NET
* Node.js (for some tools)

---

## ▶️ Usage

Navigate to the tool you want to use and follow its instructions:

```bash
cd md-to-pdf
python md_to_pdf.py input.md output.pdf
```

---

## 📈 Future Ideas

* File converters (various formats)
* Dev utilities (log parsers, generators)
* Automation scripts
* API tools / microservices
* Game-related tools

---

## 🤝 Contributing

This is primarily a personal toolbox, but ideas and improvements are welcome.

---

## 📜 License

MIT
