"""The voice recorder for friends who lend Lumina their voice: a page where each reads ~250 lines aloud, half narration and half natural speech.

Each speaker has a private link, https://<API_HOST>/record/<key>/, and their own folder. Nothing is
cleaned or trained here (no GPU on this box): takes are kept as recorded, 16-bit WAV from the
browser with its noise suppression, echo cancelling and auto gain off, and the PC pulls them with
research/voice_record/pull.py, then cleans and trains there.

    python server.py                  serve on :8020 (Caddy sends /record/* here, the prefix stripped)
    python server.py add <speaker>    make a speaker and print their link (letters, digits, _ only)
    python server.py list             speakers, their links and how many lines each has recorded
    python server.py admin            the key pull.py uses to list and download every take

On the server:  docker compose -f infra/docker/compose.prod.yml --env-file .env.production \
                  exec recorder python /app/server.py add <speaker>

Data, in the `voicerec` volume (/data):
    speakers.json             {key: speaker}
    admin.key                 the download key, made on first start
    <speaker>/consent.json    who agreed, when, to which wording; nothing is saved before it
    <speaker>/raw/<id>.wav    one take per line, replaced when recorded again

Standard library only, so the container is plain python:3.12-alpine with this folder mounted.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).parent
DATA = Path(os.environ.get("RECORDER_DATA", "/data"))
HOST = os.environ.get("RECORDER_HOST", "api.lumina-video.app")
PORT = int(os.environ.get("RECORDER_PORT", "8020"))

LINES = json.loads((HERE / "lines.json").read_text(encoding="utf8"))
IDS = {r["id"] for r in LINES if not r.get("heading")}
SPEAKER = re.compile(r"^[a-z0-9_]{2,32}$")
KEY = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
MAX_BYTES = 6_000_000  # about 60 s at 48 kHz, 16-bit mono; a line takes under 20 s
MAX_SECONDS = 45.0
LOCK = threading.Lock()

#: Shown on the page and stored with each agreement, so we know what was agreed to.
CONSENT = (
    "I agree that Lumina keeps the recordings I make on this page and uses them to make a "
    "synthetic voice from my voice, for Lumina's videos and product. I can ask to delete my "
    "recordings and the voice at any time."
)


def speakers() -> dict[str, str]:
    f = DATA / "speakers.json"
    return json.loads(f.read_text()) if f.exists() else {}


def admin_key() -> str:
    f = DATA / "admin.key"
    with LOCK:
        if not f.exists():
            f.write_text(secrets.token_urlsafe(32))
            f.chmod(0o600)
    return f.read_text().strip()


def link(key: str) -> str:
    return f"https://{HOST}/record/{key}/"


def wav_info(b: bytes) -> tuple[int, int, int, float] | None:
    """(rate, channels, bits, seconds) of a plain PCM WAV as the page writes it, else None."""
    if len(b) < 44 or b[:4] != b"RIFF" or b[8:12] != b"WAVE" or b[12:16] != b"fmt " or b[36:40] != b"data":
        return None
    fmt, ch, rate = struct.unpack("<HHI", b[20:28])
    bits = struct.unpack("<H", b[34:36])[0]
    if fmt != 1 or ch != 1 or bits != 16 or not 8000 <= rate <= 96000:
        return None
    return rate, ch, bits, (len(b) - 44) / (rate * 2)


def seconds(f: Path) -> float:
    with f.open("rb") as h:
        info = wav_info(h.read(44))
    return round((f.stat().st_size - 44) / (info[0] * 2), 2) if info else 0.0


class Handler(BaseHTTPRequestHandler):
    server_version = "recorder"
    sys_version = ""

    def log_message(self, fmt: str, *args: object) -> None:  # no keys in the log
        pass

    def _send(self, code: int, body: bytes | str, kind: str = "application/json") -> None:
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: object, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _route(self) -> tuple[str, str, dict[str, list[str]]] | None:
        """/<key>/<what> → (speaker, what, query) for a known speaker key, else None."""
        u = urlparse(self.path)
        parts = u.path.strip("/").split("/", 1)
        key = parts[0]
        if not KEY.match(key):
            return None
        who = next((s for k, s in speakers().items() if hmac.compare_digest(k, key)), None)
        if not who:
            return None
        return who, (parts[1] if len(parts) > 1 else ""), parse_qs(u.query)

    def _admin(self) -> tuple[str, dict[str, list[str]]] | None:
        u = urlparse(self.path)
        parts = u.path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "admin" and hmac.compare_digest(parts[1], admin_key()):
            return parts[2], parse_qs(u.query)
        return None

    def _line(self, q: dict[str, list[str]]) -> str | None:
        i = q.get("id", [""])[0]
        return i if i in IDS else None

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/health":
            return self._send(200, "ok", "text/plain")
        if adm := self._admin():
            what, q = adm
            if what == "list":
                out: dict[str, dict[str, object]] = {}
                for who in sorted(set(speakers().values())):
                    d = DATA / who
                    takes = {p.stem: [p.stat().st_size, int(p.stat().st_mtime)] for p in sorted((d / "raw").glob("s*.wav"))}
                    consent = json.loads((d / "consent.json").read_text()) if (d / "consent.json").exists() else None
                    out[who] = {"consent": consent, "takes": takes}
                return self._json(out)
            if what == "take":
                who, i = q.get("speaker", [""])[0], self._line(q)
                f = DATA / who / "raw" / f"{i}.wav"
                if SPEAKER.match(who) and i and f.exists():
                    return self._send(200, f.read_bytes(), "audio/wav")
            return self._send(404, "not found", "text/plain")

        r = self._route()
        if not r:
            return self._send(404, "This link is not valid. Ask for a new one.", "text/plain; charset=utf-8")
        who, what, q = r
        if what == "" and not urlparse(self.path).path.endswith("/"):
            # The page fetches relative paths, so it must be served at …/<key>/.
            self.send_response(301)
            self.send_header("Location", urlparse(self.path).path.rsplit("/", 1)[-1] + "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        if what in ("", "index.html"):
            return self._send(200, (HERE / "recorder.html").read_bytes(), "text/html; charset=utf-8")
        if what == "lines":
            return self._json(LINES)
        if what == "status":
            d = DATA / who
            consent = json.loads((d / "consent.json").read_text()) if (d / "consent.json").exists() else None
            done = {p.stem: seconds(p) for p in (d / "raw").glob("s*.wav")} if (d / "raw").exists() else {}
            return self._json({"speaker": who, "consent": consent, "consent_text": CONSENT, "done": done})
        if what == "clip" and (i := self._line(q)):
            f = DATA / who / "raw" / f"{i}.wav"
            if f.exists():
                return self._send(200, f.read_bytes(), "audio/wav")
        return self._send(404, "not found", "text/plain")

    def _body(self) -> bytes | None:
        n = int(self.headers.get("Content-Length", "0") or 0)
        if n <= 0 or n > MAX_BYTES:
            return None
        return self.rfile.read(n)

    def do_POST(self) -> None:  # noqa: N802
        r = self._route()
        if not r:
            return self._send(404, "not found", "text/plain")
        who, what, q = r
        d = DATA / who
        if what == "consent":
            body = self._body()
            try:
                name = str(json.loads(body or b"{}").get("name", "")).strip()[:80]
            except (ValueError, AttributeError):
                name = ""
            if not name:
                return self._json({"error": "Type your name to agree."}, 400)
            d.mkdir(parents=True, exist_ok=True)
            rec = {"name": name, "speaker": who, "agreed": CONSENT, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "browser": self.headers.get("User-Agent", "")[:200]}
            (d / "consent.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
            return self._json(rec)
        if what == "save":
            i = self._line(q)
            if not i:
                return self._json({"error": "unknown line"}, 400)
            if not (d / "consent.json").exists():
                return self._json({"error": "Agree first."}, 403)
            body = self._body()
            info = wav_info(body or b"")
            if not body or not info or not 0.5 <= info[3] <= MAX_SECONDS:
                return self._json({"error": "That take could not be saved. Record it again."}, 400)
            (d / "raw").mkdir(parents=True, exist_ok=True)
            tmp = d / "raw" / f".{i}.part"
            tmp.write_bytes(body)
            tmp.replace(d / "raw" / f"{i}.wav")
            return self._json({"id": i, "seconds": round(info[3], 2)})
        return self._send(404, "not found", "text/plain")

    def do_DELETE(self) -> None:  # noqa: N802
        r = self._route()
        if not r or r[1] != "clip" or not (i := self._line(r[2])):
            return self._send(404, "not found", "text/plain")
        (DATA / r[0] / "raw" / f"{i}.wav").unlink(missing_ok=True)
        self._json({})


def main(argv: list[str]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if argv[:1] == ["add"] and len(argv) == 2:
        who = argv[1].lower()
        if not SPEAKER.match(who):
            sys.exit("speaker: 2–32 of a-z, 0-9 and _")
        with LOCK:
            s = speakers()
            if who in s.values():
                sys.exit(f"{who} already has a link: python server.py list")
            key = secrets.token_urlsafe(24)
            s[key] = who
            f = DATA / "speakers.json"
            f.write_text(json.dumps(s, indent=1))
            f.chmod(0o600)
        print(f"{who}: {link(key)}")
    elif argv[:1] == ["list"]:
        for key, who in speakers().items():
            n = len(list((DATA / who / "raw").glob("s*.wav"))) if (DATA / who / "raw").exists() else 0
            agreed = "agreed" if (DATA / who / "consent.json").exists() else "not agreed yet"
            print(f"{who:16} {n:4}/{len(IDS)} lines  {agreed:15} {link(key)}")
    elif argv[:1] == ["admin"]:
        print(admin_key())
    elif not argv:
        admin_key()
        print(f"recorder on :{PORT}, {len(IDS)} lines, data in {DATA}", flush=True)
        ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
