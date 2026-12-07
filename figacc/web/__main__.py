"""python -m figacc.web [--port 8000]"""

import argparse
import webbrowser

import uvicorn
from dotenv import load_dotenv


def main():
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    url = f"http://127.0.0.1:{a.port}"
    print(f"FigureACC demo on {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    uvicorn.run("figacc.web.server:app", host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
