# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from talkbiseo import collector, main, scheduler, store, ui, web  # noqa: E402,F401

store.init()
c = store.connect()
print("tables", [r[0] for r in c.execute("select name from sqlite_master where type='table'")])
print("encrypted", store.ENCRYPTED, "| file header plain:", open(store.DB_PATH, "rb").read(6) == b"SQLite")
c.close()
