"""
Parquet Explorer
================
Large files (2 GB+) supported — UI never freezes.

Install dependencies:
    pip install duckdb pandas pyarrow

Usage:
    python parquet_explorer.py
    python parquet_explorer.py D:\\data\\people.parquet
"""

import sys
import os
import threading
import queue
import importlib.util
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ── dependency check ──────────────────────────────────────────────────────────
def check_deps():
    missing = [p for p, m in [("duckdb", "duckdb"), ("pandas", "pandas"), ("pyarrow", "pyarrow")]
               if importlib.util.find_spec(m) is None]
    if missing:
        print(f"\nMissing packages: {', '.join(missing)}")
        print(f"Run: pip install {' '.join(missing)}\n")
        sys.exit(1)

check_deps()
import duckdb   # noqa: E402
import pandas as pd  # noqa: E402

# ─────────────────────────────────────────────────────────────────────────────
#  QUERY WORKER
#  A single background thread owns all DuckDB calls.
#  The UI submits jobs via a queue and stays fully responsive.
#  If a new job arrives before the current one finishes, the worker
#  automatically skips to the latest job (debounce-like behaviour).
# ─────────────────────────────────────────────────────────────────────────────
class QueryWorker:
    def __init__(self):
        self._job_q  = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def submit(self, fn, callback, error_cb):
        """Enqueue a job. Worker executes it and calls callback(result) on the UI thread."""
        self._job_q.put((fn, callback, error_cb))

    def _run(self):
        while True:
            fn, callback, error_cb = self._job_q.get()
            # Skip stale jobs — keep only the most recent one
            while not self._job_q.empty():
                try:
                    fn, callback, error_cb = self._job_q.get_nowait()
                except queue.Empty:
                    break
            try:
                result = fn()
                # Deliver result back to the UI thread safely
                _app.after(0, lambda r=result, cb=callback: cb(r))
            except Exception as e:
                _app.after(0, lambda err=e, eb=error_cb: eb(err))


WORKER = None  # initialised after App() exists

# ─────────────────────────────────────────────────────────────────────────────
#  DuckDB helpers
#  Each call opens its own in-memory connection and registers the parquet
#  file as a view. DuckDB reads only the data needed by the query — no
#  full file load into RAM.
# ─────────────────────────────────────────────────────────────────────────────
def _esc(p):
    """Escape single quotes for DuckDB string literals."""
    return p.replace("'", "''")

def human_size(b):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} PB"

def fmt_val(v):
    """Format a cell value for display."""
    if v is None:
        return "NULL"
    if isinstance(v, float):
        if pd.isna(v):
            return "NULL"
        return f"{v:,.6g}"
    if isinstance(v, int):
        return f"{v:,}"
    s = str(v)
    return (s[:200] + "…") if len(s) > 200 else s

def _con(path):
    """Open an in-memory DuckDB connection with the parquet file registered as 'tbl'."""
    con = duckdb.connect(database=":memory:")
    con.execute(f"CREATE VIEW tbl AS SELECT * FROM read_parquet('{_esc(path)}')")
    return con

def job_schema(path):
    """Return (columns, total_row_count). Runs on the worker thread."""
    con   = _con(path)
    rows  = con.execute("DESCRIBE SELECT * FROM tbl").fetchall()
    total = con.execute("SELECT COUNT(*) FROM tbl").fetchone()[0]
    con.close()
    return [{"name": r[0], "type": r[1]} for r in rows], total

def job_query(path, where, order, limit, offset):
    """Return (dataframe, filtered_total). Runs on the worker thread."""
    con   = _con(path)
    base  = f"FROM tbl {where}"
    total = con.execute(f"SELECT COUNT(*) {base}").fetchone()[0]
    df    = con.execute(f"SELECT * {base} {order} LIMIT {limit} OFFSET {offset}").df()
    con.close()
    return df, total

def job_sql(path, sql):
    """Execute an arbitrary SQL query. The table is aliased as 'tbl'."""
    con = _con(path)
    df  = con.execute(sql).df()
    con.close()
    return df

# ─────────────────────────────────────────────────────────────────────────────
#  COLOURS & FONTS
# ─────────────────────────────────────────────────────────────────────────────
C = dict(
    bg      = "#1e1e2e",
    surface = "#252535",
    border  = "#383850",
    accent  = "#89b4fa",
    green   = "#a6e3a1",
    red     = "#f38ba8",
    yellow  = "#f9e2af",
    text    = "#cdd6f4",
    dim     = "#585b70",
    hdr     = "#181825",
)
MONO   = ("Consolas", 10) if sys.platform == "win32" else ("Menlo", 10)
MONO_S = ("Consolas",  9) if sys.platform == "win32" else ("Menlo",  9)
UI     = ("Segoe UI",  9) if sys.platform == "win32" else ("Helvetica Neue", 10)

# ─────────────────────────────────────────────────────────────────────────────
#  APPLICATION
# ─────────────────────────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self, initial_file=None):
        super().__init__()
        self.title("Parquet Explorer")
        self.geometry("1200x780")
        self.configure(bg=C["bg"])
        self.minsize(800, 500)

        # ── state ─────────────────────────────────────────────────────────────
        self.file         = None
        self.schema       = []      # list of {"name": str, "type": str}
        self.total_rows   = 0       # unfiltered row count
        self.filtered     = 0       # row count after applying search filter
        self.offset       = 0       # current page offset
        self.limit        = tk.IntVar(value=200)
        self.sort_col     = ""
        self.sort_dir     = "ASC"
        self.search_str   = tk.StringVar()
        self.search_col   = tk.StringVar(value="")
        self._debounce_id = None
        self._busy        = False   # True while the worker is running a query

        self._apply_style()
        self._build()

        if initial_file and os.path.exists(initial_file):
            self.after(150, lambda: self._open(initial_file))
        else:
            self.after(150, self._dialog_open)

    # ── ttk style ─────────────────────────────────────────────────────────────
    def _apply_style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        bg, sf, br = C["bg"], C["surface"], C["border"]
        tx, dm, ac = C["text"], C["dim"], C["accent"]

        s.configure(".", background=bg, foreground=tx, font=UI,
                     fieldbackground=sf, bordercolor=br, relief="flat",
                     troughcolor=sf, selectbackground=ac, selectforeground=bg)
        s.configure("TFrame",    background=bg)
        s.configure("SF.TFrame", background=sf)
        s.configure("TLabel",    background=bg, foreground=tx, font=UI)
        s.configure("TButton",   background=sf, foreground=tx, bordercolor=br,
                     padding=[10, 4], font=UI, relief="flat")
        s.map("TButton", background=[("active", br)])
        s.configure("Go.TButton", background=ac, foreground=bg,
                     font=(UI[0], UI[1], "bold"), padding=[14, 5])
        s.map("Go.TButton", background=[("active", "#7aa2e8")])
        s.configure("TEntry",    fieldbackground=sf, foreground=tx,
                     insertcolor=ac, bordercolor=br, relief="flat", padding=5)
        s.configure("TCombobox", fieldbackground=sf, foreground=tx,
                     selectbackground=sf, selectforeground=tx,
                     arrowcolor=dm, bordercolor=br)
        s.configure("TSpinbox",  fieldbackground=sf, foreground=tx,
                     insertcolor=ac, arrowcolor=dm, bordercolor=br)
        s.configure("Treeview",  background=sf, foreground=tx,
                     fieldbackground=sf, rowheight=22, borderwidth=0, font=MONO_S)
        s.configure("Treeview.Heading", background=C["hdr"], foreground=dm,
                     font=(UI[0], 9, "bold"), relief="flat", borderwidth=0)
        s.map("Treeview",
              background=[("selected", "#2a2a40")],
              foreground=[("selected", ac)])
        s.map("Treeview.Heading", background=[("active", br)])
        s.configure("TScrollbar", background=br, troughcolor=sf,
                     arrowcolor=dm, bordercolor=sf, relief="flat")
        s.configure("TNotebook", background=bg, tabmargins=[0, 0, 0, 0])
        s.configure("TNotebook.Tab", background=sf, foreground=dm,
                     padding=[14, 6], font=UI)
        s.map("TNotebook.Tab",
              background=[("selected", bg)],
              foreground=[("selected", ac)])

    # ── build UI ──────────────────────────────────────────────────────────────
    def _build(self):
        # Header bar
        hdr = tk.Frame(self, bg=C["surface"], height=44)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)

        tk.Label(hdr, text="⬡ Parquet Explorer",
                 bg=C["surface"], fg=C["accent"],
                 font=(UI[0], 12, "bold")).pack(side="left", padx=16)
        ttk.Button(hdr, text="📂  Open file…",
                   command=self._dialog_open).pack(side="left", padx=4, pady=6)
        self.file_lbl = tk.Label(hdr, text="",
                                  bg=C["surface"], fg=C["dim"], font=MONO_S)
        self.file_lbl.pack(side="left", padx=10)

        # Spinner label (right side of header)
        self.spin_lbl = tk.Label(hdr, text="",
                                  bg=C["surface"], fg=C["yellow"], font=MONO_S)
        self.spin_lbl.pack(side="right", padx=16)
        self.row_lbl = tk.Label(hdr, text="",
                                 bg=C["surface"], fg=C["green"], font=MONO_S)
        self.row_lbl.pack(side="right", padx=8)

        tk.Frame(self, bg=C["border"], height=1).pack(fill="x")

        # Notebook: Viewer | SQL
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)
        self._build_viewer()
        self._build_sql()

        # Indeterminate progress bar — shown only while a query is running
        self.pbar = ttk.Progressbar(self, mode="indeterminate",
                                     style="TProgressbar")

    # ── Viewer tab ────────────────────────────────────────────────────────────
    def _build_viewer(self):
        outer = ttk.Frame(self.nb)
        self.nb.add(outer, text="  Viewer  ")

        # Toolbar
        tb = tk.Frame(outer, bg=C["surface"], pady=5)
        tb.pack(fill="x")

        tk.Label(tb, text="Rows:", bg=C["surface"],
                 fg=C["dim"], font=UI).pack(side="left", padx=(12, 3))
        ttk.Spinbox(tb, from_=50, to=10000, increment=50, width=7,
                    textvariable=self.limit, font=MONO_S,
                    command=self._reload).pack(side="left", padx=(0, 10))

        tk.Frame(tb, bg=C["border"], width=1).pack(side="left", fill="y", padx=8, pady=3)

        tk.Label(tb, text="Search:", bg=C["surface"],
                 fg=C["dim"], font=UI).pack(side="left", padx=(0, 4))
        ttk.Entry(tb, textvariable=self.search_str, width=24,
                  font=MONO_S).pack(side="left")
        self.search_str.trace_add("write", lambda *_: self._debounce())

        tk.Label(tb, text="in:", bg=C["surface"],
                 fg=C["dim"], font=UI).pack(side="left", padx=(6, 3))
        self.col_cb = ttk.Combobox(tb, textvariable=self.search_col,
                                    state="readonly", width=18, font=MONO_S)
        self.col_cb.pack(side="left", padx=(0, 10))
        self.col_cb.bind("<<ComboboxSelected>>", lambda _: self._reload())

        tk.Frame(tb, bg=C["border"], width=1).pack(side="left", fill="y", padx=8, pady=3)
        ttk.Button(tb, text="⟳", width=3, command=self._reload).pack(side="left", padx=2)
        ttk.Button(tb, text="⬇ CSV", command=self._export_csv).pack(side="left", padx=4)

        self.status_lbl = tk.Label(tb, text="",
                                    bg=C["surface"], fg=C["dim"], font=MONO_S)
        self.status_lbl.pack(side="right", padx=12)

        tk.Frame(outer, bg=C["border"], height=1).pack(fill="x")

        # Body: schema sidebar + data table
        body = tk.Frame(outer, bg=C["bg"])
        body.pack(fill="both", expand=True)

        # Schema sidebar
        sp = tk.Frame(body, bg=C["surface"], width=200)
        sp.pack(side="left", fill="y")
        sp.pack_propagate(False)
        tk.Label(sp, text="SCHEMA", bg=C["surface"], fg=C["dim"],
                 font=(UI[0], 8, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        sf2 = tk.Frame(sp, bg=C["surface"])
        sf2.pack(fill="both", expand=True)
        self.schema_lb = tk.Listbox(sf2, bg=C["surface"], fg=C["text"],
                                     selectbackground=C["border"],
                                     selectforeground=C["accent"],
                                     font=MONO_S, bd=0, highlightthickness=0,
                                     activestyle="none", exportselection=False)
        sb_vsb = ttk.Scrollbar(sf2, command=self.schema_lb.yview)
        self.schema_lb.configure(yscrollcommand=sb_vsb.set)
        sb_vsb.pack(side="right", fill="y")
        self.schema_lb.pack(fill="both", expand=True)

        tk.Frame(body, bg=C["border"], width=1).pack(side="left", fill="y")

        # Data table frame
        tf = tk.Frame(body, bg=C["bg"])
        tf.pack(fill="both", expand=True)

        # Loading overlay — shown on top of the table while a query runs
        self.loading_overlay = tk.Frame(tf, bg=C["bg"])
        tk.Label(self.loading_overlay,
                 text="⟳  Running query…\nLarge files may take a few seconds.",
                 bg=C["bg"], fg=C["yellow"],
                 font=(UI[0], 11), justify="center").pack(expand=True)

        self.tree = ttk.Treeview(tf, show="headings", selectmode="browse")
        vsb = ttk.Scrollbar(tf, orient="vertical",   command=self.tree.yview)
        hsb = ttk.Scrollbar(tf, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        hsb.pack(side="bottom", fill="x")
        vsb.pack(side="right",  fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.tag_configure("odd",  background="#252535")
        self.tree.tag_configure("even", background="#1e1e2e")

        # Pagination bar
        pg = tk.Frame(outer, bg=C["surface"], pady=5)
        pg.pack(fill="x")

        self.pg_lbl = tk.Label(pg, text="", bg=C["surface"],
                                fg=C["dim"], font=MONO_S)
        self.pg_lbl.pack(side="left", padx=12)

        for text, direction in [("»", "last"), ("›", "next")]:
            ttk.Button(pg, text=text, width=2,
                       command=lambda d=direction: self._page(d)).pack(side="right", padx=2)

        self.pg_entry = ttk.Entry(pg, width=5, font=MONO_S)
        self.pg_entry.pack(side="right", padx=2)
        self.pg_entry.bind("<Return>", self._jump)

        self.pg_tot = tk.Label(pg, text="/ —", bg=C["surface"],
                                fg=C["dim"], font=MONO_S)
        self.pg_tot.pack(side="right")

        tk.Label(pg, text="Page", bg=C["surface"],
                 fg=C["dim"], font=UI).pack(side="right", padx=(10, 3))

        for text, direction in [("‹", "prev"), ("«", "first")]:
            ttk.Button(pg, text=text, width=2,
                       command=lambda d=direction: self._page(d)).pack(side="right", padx=2)

    # ── SQL tab ───────────────────────────────────────────────────────────────
    def _build_sql(self):
        outer = ttk.Frame(self.nb)
        self.nb.add(outer, text="  SQL  ")

        # Toolbar
        bar = tk.Frame(outer, bg=C["hdr"], pady=4)
        bar.pack(fill="x")
        tk.Label(bar, text="  Table name:  tbl",
                 bg=C["hdr"], fg=C["dim"], font=MONO_S).pack(side="left", padx=8)
        ttk.Button(bar, text="▶  Run   (Ctrl+Enter)",
                   style="Go.TButton", command=self._run_sql).pack(side="right", padx=8)

        # SQL editor
        self.sql_ed = tk.Text(outer, height=8, bg=C["surface"], fg=C["text"],
                               font=MONO, insertbackground=C["accent"],
                               bd=0, padx=10, pady=8, wrap="none",
                               selectbackground="#2a2a40", undo=True)
        self.sql_ed.pack(fill="x")
        self.sql_ed.insert("1.0", "SELECT *\nFROM tbl\nLIMIT 200")
        self.sql_ed.bind("<Control-Return>", lambda _: self._run_sql())

        tk.Frame(outer, bg=C["border"], height=1).pack(fill="x")

        self.sql_status = tk.Label(outer, text="Press Ctrl+Enter or click Run",
                                    bg=C["bg"], fg=C["dim"],
                                    font=MONO_S, anchor="w")
        self.sql_status.pack(fill="x", padx=10, pady=3)

        # Loading overlay for SQL results
        self.sql_overlay = tk.Frame(outer, bg=C["bg"])
        tk.Label(self.sql_overlay, text="⟳  Running SQL…",
                 bg=C["bg"], fg=C["yellow"],
                 font=(UI[0], 11)).pack(expand=True)

        # Results table
        rf = tk.Frame(outer, bg=C["bg"])
        rf.pack(fill="both", expand=True)
        self.sql_tree = ttk.Treeview(rf, show="headings")
        vsb = ttk.Scrollbar(rf, orient="vertical",   command=self.sql_tree.yview)
        hsb = ttk.Scrollbar(rf, orient="horizontal", command=self.sql_tree.xview)
        self.sql_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        hsb.pack(side="bottom", fill="x")
        vsb.pack(side="right",  fill="y")
        self.sql_tree.pack(fill="both", expand=True)
        self.sql_tree.tag_configure("odd",  background="#252535")
        self.sql_tree.tag_configure("even", background="#1e1e2e")

    # ── open file ─────────────────────────────────────────────────────────────
    def _dialog_open(self):
        path = filedialog.askopenfilename(
            title="Open Parquet file",
            filetypes=[("Parquet files", "*.parquet"), ("All files", "*.*")])
        if path:
            self._open(path)

    def _open(self, path):
        path = os.path.normpath(path)
        if not os.path.exists(path):
            messagebox.showerror("Error", f"File not found:\n{path}")
            return

        # Reset state
        self.file       = path
        self.offset     = 0
        self.sort_col   = ""
        self.sort_dir   = "ASC"
        self.search_str.set("")
        self.search_col.set("")

        fname = os.path.basename(path)
        fsize = human_size(os.path.getsize(path))
        self.file_lbl.configure(text=f"  {fname}  ({fsize})", fg=C["text"])
        self.title(f"Parquet Explorer — {fname}")

        # Reset SQL editor hint
        self.sql_ed.delete("1.0", "end")
        self.sql_ed.insert("1.0", "SELECT *\nFROM tbl\nLIMIT 200")

        # Load schema on worker thread (COUNT(*) on large files can be slow)
        self._set_busy(True, "Reading schema…")
        WORKER.submit(
            fn=lambda: job_schema(path),
            callback=self._on_schema,
            error_cb=lambda e: self._on_error(f"Schema error: {e}"))

    def _on_schema(self, result):
        cols, total = result
        self.schema     = cols
        self.total_rows = total
        self.row_lbl.configure(text=f"{total:,} rows total")

        # Populate schema sidebar
        self.schema_lb.delete(0, "end")
        for c in cols:
            self.schema_lb.insert("end", f"  {c['name']}")
            self.schema_lb.insert("end", f"      {c['type'][:14]}")
        # Dim the type rows
        for i in range(1, self.schema_lb.size(), 2):
            self.schema_lb.itemconfig(i, foreground=C["dim"])

        # Populate search-column dropdown
        self.col_cb.configure(values=[""] + [c["name"] for c in cols])

        self._set_busy(False)
        self._load_data()

    # ── data loading ──────────────────────────────────────────────────────────
    def _build_where(self):
        """Build a WHERE clause from the current search inputs."""
        search = self.search_str.get().strip()
        s_col  = self.search_col.get()
        if not search:
            return ""
        safe = search.replace("'", "''")
        if s_col:
            return f"WHERE CAST(\"{s_col}\" AS VARCHAR) ILIKE '%{safe}%'"
        # Search across all columns
        conds = " OR ".join(
            f"CAST(\"{c['name']}\" AS VARCHAR) ILIKE '%{safe}%'"
            for c in self.schema)
        return f"WHERE {conds}" if conds else ""

    def _reload(self):
        """Reset to page 1 and reload data."""
        self.offset = 0
        self._load_data()

    def _debounce(self):
        """Delay search execution until the user stops typing."""
        if self._debounce_id:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(400, self._reload)

    def _load_data(self):
        if not self.file:
            return

        self._set_busy(True, "Running query…")
        self._show_overlay(True)

        where  = self._build_where()
        order  = f'ORDER BY "{self.sort_col}" {self.sort_dir}' if self.sort_col else ""
        limit  = self.limit.get()
        offset = self.offset
        path   = self.file

        WORKER.submit(
            fn=lambda: job_query(path, where, order, limit, offset),
            callback=self._on_data,
            error_cb=lambda e: self._on_error(f"Query error: {e}"))

    def _on_data(self, result):
        df, filtered_total = result
        self.filtered = filtered_total
        self._show_overlay(False)
        self._set_busy(False)
        self._render_table(df, filtered_total)

    def _render_table(self, df, total):
        cols = list(df.columns)
        self.tree["columns"] = cols
        for col in cols:
            self.tree.heading(col, text=col,
                              command=lambda c=col: self._sort(c))
            w = max(70, min(240, len(col) * 9 + 20))
            self.tree.column(col, width=w, minwidth=50, anchor="w")

        self.tree.delete(*self.tree.get_children())
        for idx, (_, row) in enumerate(df.iterrows()):
            tag = "odd" if idx % 2 else "even"
            self.tree.insert("", "end", values=[fmt_val(v) for v in row], tags=(tag,))

        lim     = self.limit.get()
        last_pg = max(1, -(-total // lim))
        cur_pg  = self.offset // lim + 1
        fr, to  = self.offset + 1, min(self.offset + lim, total)

        self.pg_lbl.configure(text=f"rows {fr:,} – {to:,} of {total:,}")
        self.pg_entry.delete(0, "end")
        self.pg_entry.insert(0, str(cur_pg))
        self.pg_tot.configure(text=f"/ {last_pg}")

        sort_info = f"  ↕ {self.sort_col} {self.sort_dir}" if self.sort_col else ""
        self.status_lbl.configure(
            text=f"✓  {len(df):,} rows displayed{sort_info}", fg=C["green"])

    def _sort(self, col):
        """Toggle sort direction, or set a new sort column."""
        if self.sort_col == col:
            self.sort_dir = "DESC" if self.sort_dir == "ASC" else "ASC"
        else:
            self.sort_col, self.sort_dir = col, "ASC"
        self.offset = 0
        self._load_data()

    def _page(self, direction):
        lim  = self.limit.get()
        last = max(0, -(-self.filtered // lim) - 1) * lim
        if   direction == "first": self.offset = 0
        elif direction == "prev":  self.offset = max(0, self.offset - lim)
        elif direction == "next":  self.offset = min(last, self.offset + lim)
        elif direction == "last":  self.offset = last
        self._load_data()

    def _jump(self, _=None):
        """Jump to a specific page number entered in the page field."""
        try:
            p = int(self.pg_entry.get())
        except ValueError:
            return
        lim     = self.limit.get()
        last_pg = max(1, -(-self.filtered // lim))
        self.offset = (max(1, min(p, last_pg)) - 1) * lim
        self._load_data()

    def _export_csv(self):
        if not self.file:
            messagebox.showwarning("Warning", "No file is open.")
            return
        out = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile="export.csv")
        if not out:
            return

        where = self._build_where()
        order = f'ORDER BY "{self.sort_col}" {self.sort_dir}' if self.sort_col else ""
        lim   = self.limit.get()
        off   = self.offset
        path  = self.file

        self._set_busy(True, "Exporting CSV…")
        WORKER.submit(
            fn=lambda: job_query(path, where, order, lim, off),
            callback=lambda r: self._finish_csv(r[0], out),
            error_cb=lambda e: self._on_error(f"Export failed: {e}"))

    def _finish_csv(self, df, out):
        self._set_busy(False)
        try:
            df.to_csv(out, index=False)
            messagebox.showinfo("CSV Export",
                                f"Saved to:\n{out}\n({len(df):,} rows)")
        except Exception as e:
            messagebox.showerror("CSV Error", str(e))

    # ── SQL tab logic ─────────────────────────────────────────────────────────
    def _run_sql(self):
        if not self.file:
            messagebox.showwarning("Warning", "Open a file first.")
            return
        sql = self.sql_ed.get("1.0", "end").strip()
        if not sql:
            return
        self.sql_status.configure(text="⟳  Running…", fg=C["yellow"])
        self._show_sql_overlay(True)
        path = self.file
        WORKER.submit(
            fn=lambda: job_sql(path, sql),
            callback=self._on_sql_result,
            error_cb=lambda e: (
                self._show_sql_overlay(False),
                self.sql_status.configure(text=f"✗  {e}", fg=C["red"])))

    def _on_sql_result(self, df):
        self._show_sql_overlay(False)
        cols = list(df.columns)
        self.sql_tree["columns"] = cols
        for c in cols:
            self.sql_tree.heading(c, text=c)
            self.sql_tree.column(c, width=max(70, min(240, len(c) * 9 + 20)),
                                  minwidth=40, anchor="w")
        self.sql_tree.delete(*self.sql_tree.get_children())
        display = df.head(5000)
        for idx, (_, row) in enumerate(display.iterrows()):
            tag = "odd" if idx % 2 else "even"
            self.sql_tree.insert("", "end",
                                  values=[fmt_val(v) for v in row],
                                  tags=(tag,))
        note = "  (first 5,000 shown)" if len(df) > 5000 else ""
        self.sql_status.configure(
            text=f"✓  {len(df):,} rows returned{note}", fg=C["green"])

    # ── UI helpers ────────────────────────────────────────────────────────────
    def _set_busy(self, busy, msg=""):
        """Show/hide the progress bar and spinner label."""
        self._busy = busy
        if busy:
            self.spin_lbl.configure(text=f"⟳  {msg}", fg=C["yellow"])
            self.pbar.pack(fill="x", side="bottom")
            self.pbar.start(12)
        else:
            self.spin_lbl.configure(text="")
            self.pbar.stop()
            self.pbar.pack_forget()

    def _show_overlay(self, show):
        """Show or hide the loading overlay on the data table."""
        if show:
            self.loading_overlay.place(relx=0.3, rely=0.3,
                                        relwidth=0.4, relheight=0.2)
        else:
            self.loading_overlay.place_forget()

    def _show_sql_overlay(self, show):
        """Show or hide the loading overlay on the SQL results."""
        if show:
            self.sql_overlay.place(relx=0.3, rely=0.5,
                                    relwidth=0.4, relheight=0.1)
        else:
            self.sql_overlay.place_forget()

    def _on_error(self, msg):
        self._set_busy(False)
        self._show_overlay(False)
        self._show_sql_overlay(False)
        self.status_lbl.configure(text=f"✗  {msg}", fg=C["red"])
        messagebox.showerror("Error", msg)


# ─────────────────────────────────────────────────────────────────────────────
_app = None

if __name__ == "__main__":
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    _app    = App(initial_file=initial)
    WORKER  = QueryWorker()
    _app.mainloop()
