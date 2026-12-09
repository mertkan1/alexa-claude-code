"""Plays your own MP3 files on the Echo: "play birthday song" plays media/birthday song.mp3.

Put files in the media folder with simple English names; the words of the name are what you say.
Files in media/loop/ repeat until you say stop (white noise, rain...). No restart needed after adding files.
URLs are signed with a secret key, so the public endpoint serves only files the bridge chose to play.
"""
import hashlib
import hmac
import re
import secrets
from pathlib import Path

FILLER = set("please alexa can you could you now open start put on play to me the a an some my our song songs "
             "music track sound sounds again".split())
COMMAND = re.compile(r"^(?:please )?(?:play|put on|start)\b")


def normal(text):
    return " ".join(re.sub(r"[^\w ]", " ", text.lower().replace("'s", "").replace("’s", "")).split())


class Media:
    def __init__(self, conf):
        self.dir = conf["media"]
        self.key_file = conf["state"] / "media_key"

    def items(self):
        out = []
        for f in sorted(self.dir.rglob("*.mp3")):
            rel = f.relative_to(self.dir).as_posix()
            words = set(normal(f.stem.replace("_", " ").replace("-", " ")).split()) - FILLER
            out.append({"id": hashlib.sha1(rel.encode()).hexdigest()[:10], "name": f.stem, "file": f,
                        "words": words, "loop": f.parent.name == "loop"})
        return out

    def find(self, text, need_command=True):
        """Returns {"q": [ids], "l": loop, "name": ...} when the sentence asks for one of the files, else None."""
        t = normal(text)
        if need_command and not COMMAND.search(t):
            return None
        asked = set(t.split()) - FILLER
        if not asked:
            return None
        scored = [(len(asked & x["words"]), x) for x in self.items()]
        best = max((s for s, _ in scored), default=0)
        if best == 0 or len(asked - set().union(*(x["words"] for s, x in scored if s))) > best:
            return None  # "play a story about dragons": unknown words, let Claude answer instead
        chosen = [x for s, x in scored if s == best]
        if chosen[0]["loop"]:
            chosen = chosen[:1]
        name = chosen[0]["name"] if len(chosen) == 1 else f"{len(chosen)} tracks"
        return {"q": [x["id"] for x in chosen][:20], "l": int(chosen[0]["loop"]), "name": name}

    # ---- signed URLs
    def _key(self):
        if not self.key_file.exists():
            self.key_file.write_text(secrets.token_hex(32), encoding="ascii")
        return self.key_file.read_bytes()

    def _sign(self, mid):
        return hmac.new(self._key(), mid.encode(), hashlib.sha256).hexdigest()[:40]

    def url(self, base, mid):
        return f"{base}/media/{self._sign(mid)}/{mid}.mp3"

    def file(self, url_path) -> Path | None:
        m = re.fullmatch(r"/media/([0-9a-f]{40})/([0-9a-f]{10})\.mp3", url_path)
        if not m or not hmac.compare_digest(m[1], self._sign(m[2])):
            return None
        return next((x["file"] for x in self.items() if x["id"] == m[2]), None)
