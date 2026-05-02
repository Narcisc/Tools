# Parquet Explorer (Python)

A lightweight explorer designed to **browse huge Parquet files** without loading them fully into memory. Powered by [DuckDB](https://duckdb.org/) under the hood, so it streams and queries multi-GB files directly from disk.

Two interfaces are included — pick whichever fits your workflow:

* 🌐 **Web version** (Flask + browser UI) — more features, accessible from any browser
* 🖥️ **Desktop version** (Tkinter) — single-file, offline, no port needed

---

## 🚀 Features

**Both versions:**

* Inspect schema (column names, types, row count)
* Paginated data viewer with search, sort, and column filtering
* Works on huge files — DuckDB reads Parquet directly, no full load
* UI stays responsive on multi-GB files

**Web version only:**

* Numeric column statistics (min / max / avg / stddev / count)
* Custom read-only `SELECT` SQL queries
* Built-in S3 downloader (anonymous or with credentials)
* Directory browser to pick parquet files

---

## 📦 Installation

```bash
pip install -r requirements.txt
```

---

## ▶️ Usage

### 🌐 Web version (recommended)

```bash
python run.py
```

Then open [http://127.0.0.1:5757](http://127.0.0.1:5757) (opens automatically in your browser).

### 🖥️ Desktop version

```bash
python parquet_explorer.py
```

Or open a file directly:

```bash
python parquet_explorer.py D:\data\people.parquet
```

---

## 📂 Sample data

A small sample file (`iris.parquet`) is included for quick testing.

For a **large sample Parquet file** to test browsing performance, you can use:

👉 [https://www.agentsfordata.com/parquet/sample](https://www.agentsfordata.com/parquet/sample)

---

## 🧠 Why DuckDB?

* Reads Parquet files directly — no full load into memory
* Handles multi-GB files efficiently
* Pushdown filters and projections for fast queries
* Zero-config, embedded engine

---

## 🛠 Future improvements

* Multi-file / dataset browsing (folder of parquet shards)
* Column-level histograms and charts
* Export query results (CSV / JSON / Parquet)
* Remote file URLs (HTTP / S3) without download step
* Dark mode

---

## 📜 License

MIT
