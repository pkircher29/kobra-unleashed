"""Self-check for firmware/topic handling, printer persistence and the OctoPrint endpoints.
Run inside the image:  python test_main.py   (no broker needed)"""
import io
import json
import os
import tempfile

import paho.mqtt.client as mqtt

# importing main connects to the broker; stub the network out
mqtt.Client.connect = lambda *a, **k: 0
mqtt.Client.tls_set = lambda *a, **k: None
mqtt.Client.tls_insecure_set = lambda *a, **k: None
mqtt.Client.loop_start = lambda *a, **k: None
published = []
mqtt.Client.publish = lambda self, topic, payload=None, *a, **k: published.append((topic, payload))

tmp = tempfile.mkdtemp()
os.environ["DATA_DIR"] = tmp
import main  # noqa: E402

main.app.config['UPLOAD_FOLDER'] = tmp


def topics_for(fwver):
    p = main.Printer("abc")
    p.model_id, p.fwver = "20023", fwver
    return p.get_command_topics("print", "start")


base = "anycubic/anycubicCloud/v1/server/printer/20023/abc/print"
assert topics_for(312) == [base]
assert topics_for(220) == [base + "/start"]
assert topics_for(0) == [base, base + "/start"]

# model id + firmware learned from the printer's messages, persisted, restored
class Msg:
    def __init__(self, topic, payload): self.topic, self.payload = topic, json.dumps(payload).encode()

main.parse_message(None, None, Msg("anycubic/anycubicCloud/v1/printer/public/20023/dev1/ota/report",
                                   {"action": "reportVersion", "state": "done", "data": {"firmware_version": "3.1.2"}}))
assert main.printer_list["dev1"].model_id == "20023" and main.printer_list["dev1"].fwver == 312
main.printer_list.clear()
main.load_printers()
assert main.printer_list["dev1"].fwver == 312 and main.printer_list["dev1"].state == "free"

# a print report for a job we never started must not crash
main.parse_message(None, None, Msg("anycubic/anycubicCloud/v1/printer/public/20023/dev1/print/report",
                                   {"action": "done", "state": "free", "data": {"taskid": 7, "filename": "x.gcode"}}))
assert main.printer_list["dev1"].print_job.state == "done"

# OctoPrint upload: single printer works on the bare path, short URL, real filename kept
c = main.app.test_client()
assert c.get("/api/version").json["text"].startswith("OctoPrint")
published.clear()
long_name = "Milwaukee_Wallmount_Angle_v9_PLA_0.2_1h53m_with_a_much_longer_name.gcode"
r = c.post("/api/files/local", data={"print": "true", "file": (io.BytesIO(b"G28\n"), long_name)})
assert r.status_code == 201, r.data
cmd = json.loads(published[-1][1].decode().replace(r"\/", "/"))
assert published[-1][0] == "anycubic/anycubicCloud/v1/server/printer/20023/dev1/print"
assert len(cmd["data"]["url"]) < 128 and cmd["data"]["filename"] == long_name
assert c.post("/api/files/local", data={"print": "false", "file": (io.BytesIO(b"G28\n"), "a.gcode")}).status_code == 409

# several printers: bare path refuses, per-printer path routes to the right one
main.printer_list["dev2"] = main.Printer("dev2")
assert c.post("/api/files/local", data={"print": "true", "file": (io.BytesIO(b"G28\n"), "a.gcode")}).status_code == 409
r = c.post("/printer/dev2/api/files/local", data={"print": "true", "file": (io.BytesIO(b"G28\n"), "a.gcode")})
assert r.status_code == 201 and "/dev2/" in published[-1][0]
assert c.get("/printer/dev2/api/version").status_code == 200
print("all checks passed")
