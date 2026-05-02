import os
import json
import math
import threading
import time
from pathlib import Path
from flask import Flask, render_template, request, jsonify, Response
import duckdb
import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError, NoCredentialsError

app = Flask(__name__)

# ─── Global download state ────────────────────────────────────────────────────
download_state = {
    "running": False,
    "progress": [],
    "error": None,
    "done": False,
}

# ─── DuckDB connection (in-memory, queries parquet directly) ──────────────────
def get_conn():
    return duckdb.connect(database=":memory:")


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


# ──────────────────────────────────────────────────────────────────────────────
#  VIEWER
# ──────────────────────────────────────────────────────────────────────────────

@app.route("/api/browse")
def browse():
    """Return directory tree of parquet files under a given path."""
    root = request.args.get("path", os.path.expanduser("~"))
    root = os.path.abspath(root)
    if not os.path.exists(root):
        return jsonify({"error": f"Path does not exist: {root}"}), 400

    result = {"path": root, "dirs": [], "files": []}
    try:
        with os.scandir(root) as it:
            for entry in sorted(it, key=lambda e: (not e.is_dir(), e.name.lower())):
                if entry.is_dir(follow_symlinks=False):
                    result["dirs"].append(entry.name)
                elif entry.name.endswith(".parquet"):
                    size = entry.stat().st_size
                    result["files"].append({
                        "name": entry.name,
                        "path": entry.path,
                        "size": size,
                        "size_human": _human_size(size),
                    })
    except PermissionError as e:
        return jsonify({"error": str(e)}), 403
    return jsonify(result)


@app.route("/api/schema")
def schema():
    """Return column names and types for a parquet file."""
    fpath = request.args.get("file")
    if not fpath or not os.path.exists(fpath):
        return jsonify({"error": "File not found"}), 400
    try:
        conn = get_conn()
        rows = conn.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{_esc(fpath)}')"
        ).fetchall()
        cols = [{"name": r[0], "type": r[1]} for r in rows]
        count = conn.execute(
            f"SELECT COUNT(*) FROM read_parquet('{_esc(fpath)}')"
        ).fetchone()[0]
        conn.close()
        return jsonify({"columns": cols, "total_rows": count})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/query")
def query():
    """
    Paginated data fetch with optional column filter, search, and sort.
    Parameters:
      file, limit, offset, columns (comma-sep), search, search_col, sort_col, sort_dir
    """
    fpath     = request.args.get("file")
    limit     = min(int(request.args.get("limit", 100)), 5000)
    offset    = int(request.args.get("offset", 0))
    cols_arg  = request.args.get("columns", "")
    search    = request.args.get("search", "").strip()
    s_col     = request.args.get("search_col", "")
    sort_col  = request.args.get("sort_col", "")
    sort_dir  = request.args.get("sort_dir", "ASC").upper()
    if sort_dir not in ("ASC", "DESC"):
        sort_dir = "ASC"

    if not fpath or not os.path.exists(fpath):
        return jsonify({"error": "File not found"}), 400

    try:
        conn   = get_conn()
        safe   = _esc(fpath)

        # Build SELECT columns clause
        if cols_arg:
            select_cols = ", ".join(f'"{c.strip()}"' for c in cols_arg.split(",") if c.strip())
        else:
            select_cols = "*"

        # Build WHERE clause
        search_safe = search.replace("'", "''")
        where = ""
        if search and s_col:
            where = f"WHERE CAST(\"{s_col}\" AS VARCHAR) ILIKE '%{search_safe}%'"
        elif search:
            # search across all varchar-castable columns — build dynamically
            schema_rows = conn.execute(
                f"DESCRIBE SELECT * FROM read_parquet('{safe}')"
            ).fetchall()
            conditions = " OR ".join(
                f"CAST(\"{r[0]}\" AS VARCHAR) ILIKE '%{search_safe}%'"
                for r in schema_rows
            )
            where = f"WHERE {conditions}"

        # Build ORDER BY
        order = ""
        if sort_col:
            order = f'ORDER BY "{sort_col}" {sort_dir}'

        base_q = f"FROM read_parquet('{safe}') {where}"
        total  = conn.execute(f"SELECT COUNT(*) {base_q}").fetchone()[0]
        rows   = conn.execute(
            f"SELECT {select_cols} {base_q} {order} LIMIT {limit} OFFSET {offset}"
        ).df()
        conn.close()

        # Convert to JSON-safe types
        data = json.loads(rows.to_json(orient="split", date_format="iso", default_handler=str))
        return jsonify({
            "columns": data["columns"],
            "data":    data["data"],
            "total":   total,
            "limit":   limit,
            "offset":  offset,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/stats")
def stats():
    """Return basic numeric statistics for a parquet file."""
    fpath  = request.args.get("file")
    cols_arg = request.args.get("columns", "")
    if not fpath or not os.path.exists(fpath):
        return jsonify({"error": "File not found"}), 400
    try:
        conn  = get_conn()
        safe  = _esc(fpath)
        schema_rows = conn.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{safe}')"
        ).fetchall()

        # Only numeric columns
        numeric_types = ("INTEGER","BIGINT","DOUBLE","FLOAT","DECIMAL","HUGEINT",
                         "SMALLINT","TINYINT","UBIGINT","UINTEGER","REAL","NUMERIC")
        if cols_arg:
            num_cols = [c.strip() for c in cols_arg.split(",")]
        else:
            num_cols = [r[0] for r in schema_rows if any(t in r[1].upper() for t in numeric_types)]

        result = {}
        for col in num_cols[:20]:  # cap at 20 for speed
            try:
                row = conn.execute(
                    f'SELECT MIN("{col}"), MAX("{col}"), AVG("{col}"), '
                    f'STDDEV("{col}"), COUNT("{col}") '
                    f"FROM read_parquet('{safe}')"
                ).fetchone()
                result[col] = {
                    "min": _safe_float(row[0]),
                    "max": _safe_float(row[1]),
                    "avg": _safe_float(row[2]),
                    "std": _safe_float(row[3]),
                    "count": row[4],
                }
            except Exception:
                pass
        conn.close()
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/custom_sql")
def custom_sql():
    """Run an arbitrary SELECT query (read-only) against one or more parquet files."""
    sql   = request.args.get("sql", "").strip()
    fpath = request.args.get("file", "")
    if not sql:
        return jsonify({"error": "No SQL provided"}), 400
    # Safety: only allow SELECT
    if not sql.upper().lstrip().startswith("SELECT"):
        return jsonify({"error": "Only SELECT queries are allowed"}), 400
    try:
        conn = get_conn()
        # Register file as a view so user can write:  SELECT * FROM parquet_file
        if fpath and os.path.exists(fpath):
            conn.execute(f"CREATE VIEW parquet_file AS SELECT * FROM read_parquet('{_esc(fpath)}')")
        rows = conn.execute(sql).df()
        conn.close()
        data = json.loads(rows.head(5000).to_json(orient="split", date_format="iso", default_handler=str))
        return jsonify({"columns": data["columns"], "data": data["data"], "total": len(data["data"])})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ──────────────────────────────────────────────────────────────────────────────
#  DOWNLOADER
# ──────────────────────────────────────────────────────────────────────────────

@app.route("/api/download/start", methods=["POST"])
def download_start():
    global download_state
    if download_state["running"]:
        return jsonify({"error": "A download is already running"}), 409

    body        = request.json or {}
    bucket      = body.get("bucket", "").strip()
    prefix      = body.get("prefix", "").strip()
    local_dir   = body.get("local_dir", ".").strip()
    use_anon    = body.get("anonymous", True)
    aws_key     = body.get("aws_access_key_id", "").strip()
    aws_secret  = body.get("aws_secret_access_key", "").strip()
    aws_region  = body.get("region", "us-east-1").strip()
    endpoint    = body.get("endpoint_url", "").strip()

    if not bucket:
        return jsonify({"error": "Bucket name is required"}), 400

    download_state = {"running": True, "progress": [], "error": None, "done": False}

    def run():
        global download_state
        try:
            if use_anon:
                s3 = boto3.client("s3", config=Config(signature_version=UNSIGNED))
            else:
                kwargs = dict(
                    region_name=aws_region or None,
                    aws_access_key_id=aws_key or None,
                    aws_secret_access_key=aws_secret or None,
                )
                if endpoint:
                    kwargs["endpoint_url"] = endpoint
                s3 = boto3.client("s3", **kwargs)

            paginator = s3.get_paginator("list_objects_v2")
            pages = paginator.paginate(Bucket=bucket, **{"Prefix": prefix} if prefix else {})

            files = []
            for page in pages:
                for obj in page.get("Contents", []):
                    if not obj["Key"].endswith("/"):
                        files.append((obj["Key"], obj["Size"]))

            if not files:
                download_state["progress"].append("⚠ No files found with given prefix.")
                download_state["done"] = True
                download_state["running"] = False
                return

            total_files = len(files)
            for i, (key, size) in enumerate(files, 1):
                local_path = os.path.join(local_dir, key)
                os.makedirs(os.path.dirname(local_path), exist_ok=True)
                msg = f"[{i}/{total_files}] {key}  ({_human_size(size)})"
                download_state["progress"].append(f"⬇ {msg}")
                s3.download_file(bucket, key, local_path)
                download_state["progress"].append(f"✓ Done: {local_path}")

            download_state["progress"].append("🎉 All files downloaded successfully.")
        except (ClientError, NoCredentialsError) as e:
            download_state["error"] = str(e)
            download_state["progress"].append(f"✗ Error: {e}")
        except Exception as e:
            download_state["error"] = str(e)
            download_state["progress"].append(f"✗ Unexpected error: {e}")
        finally:
            download_state["running"] = False
            download_state["done"]    = True

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"status": "started"})


@app.route("/api/download/status")
def download_status():
    return jsonify(download_state)


@app.route("/api/download/cancel")
def download_cancel():
    # Soft cancel — marks done; the thread will finish current file
    download_state["running"] = False
    download_state["done"]    = True
    download_state["progress"].append("⚠ Download cancelled by user.")
    return jsonify({"status": "cancelled"})


# ──────────────────────────────────────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────────────────────────────────────

def _esc(path: str) -> str:
    """Escape single quotes for DuckDB string literals."""
    return path.replace("'", "''")

def _human_size(b: int) -> str:
    for unit in ("B","KB","MB","GB","TB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} PB"

def _safe_float(v):
    if v is None:
        return None
    try:
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else round(f, 6)
    except Exception:
        return None


if __name__ == "__main__":
    app.run(debug=False, port=5757, host="127.0.0.1")
