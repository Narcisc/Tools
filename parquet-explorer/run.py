#!/usr/bin/env python3
"""
Parquet Explorer – launcher
Run: python run.py
Then open http://127.0.0.1:5757 in your browser (opens automatically).
"""
import threading
import webbrowser
import time
import sys
import os

PORT = 5757

def open_browser():
    time.sleep(1.2)
    webbrowser.open(f"http://127.0.0.1:{PORT}")

if __name__ == "__main__":
    # Add the project dir to sys.path
    sys.path.insert(0, os.path.dirname(__file__))

    print(f"""
  ╔══════════════════════════════════════╗
  ║   ⬡  Parquet Explorer  v2           ║
  ║   http://127.0.0.1:{PORT}              ║
  ║   Press Ctrl+C to quit              ║
  ╚══════════════════════════════════════╝
""")
    threading.Thread(target=open_browser, daemon=True).start()

    from app import app
    app.run(debug=False, port=PORT, host="127.0.0.1", use_reloader=False)
