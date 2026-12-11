"""Local launcher; a second launch opens the existing app."""
import argparse
import os
import threading
import urllib.request
import webbrowser
import uvicorn


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--lan', action='store_true', help='Allow devices on your trusted LAN')
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--no-browser', action='store_true')
    args = p.parse_args()
    url = f'http://127.0.0.1:{args.port}'
    try:
        with urllib.request.urlopen(url + '/api/health', timeout=1) as r:
            if r.status == 200:
                if not args.no_browser:
                    webbrowser.open(url)
                print('应用已运行：' + url)
                return
    except Exception:
        pass
    if args.lan:
        os.environ['GM_WEB_LAN'] = '1'
    if not args.no_browser:
        def open_when_ready():
            import time
            for _ in range(100):
                try:
                    with urllib.request.urlopen(url + '/api/health', timeout=.5):
                        webbrowser.open(url)
                        return
                except Exception:
                    time.sleep(.2)
        threading.Thread(target=open_when_ready, daemon=True).start()
    print('余烬桌：' + url)
    uvicorn.run('app.main:app', host='0.0.0.0' if args.lan else '127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
