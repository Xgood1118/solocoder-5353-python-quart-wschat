import urllib.request
import json

ALICE = "skip"
import urllib.request

req = urllib.request.Request(
    "http://127.0.0.1:8205/auth/login",
    data=json.dumps({"user_id":"alice","password":"x"}).encode(),
    headers={"Content-Type":"application/json"},
)
ALICE = json.loads(urllib.request.urlopen(req).read())["data"]["token"]

import os
room_file = "D:/work01/SoloCoder/5353-python-quart-wschat/data/rooms.json"
with open(room_file, encoding="utf-8") as f:
    rooms = json.load(f)
general = next(r for r in rooms if r["name"] == "general")
ROOM = general["id"]

req = urllib.request.Request(
    f"http://127.0.0.1:8205/rooms/{ROOM}/messages",
    data=json.dumps({"content":"@用户bob hello"}, ensure_ascii=False).encode("utf-8"),
    headers={"Content-Type":"application/json; charset=utf-8", "Authorization": f"Bearer {ALICE}"},
    method="POST",
)
resp = urllib.request.urlopen(req)
print(resp.read().decode())