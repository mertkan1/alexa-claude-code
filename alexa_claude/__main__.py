"""python -m alexa_claude [config.json]"""
import logging
import sys

from . import config
from .server import serve

conf = config.load(sys.argv[1] if len(sys.argv) > 1 else None)
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(conf["state"] / "bridge.log", encoding="utf-8"), logging.StreamHandler()])
if not conf["skill_ids"] or not conf["public_url"]:
    sys.exit("config.json needs skill_ids and public_url (see README).")
serve(conf)
