"""Generate examples/sample.amdb — a small lab rack with nested items."""

import datetime as dt
from pathlib import Path

from assetmgr.model import ColumnDef, ColumnType, Database

today = dt.date.today()
d = lambda days: (today + dt.timedelta(days=days)).isoformat()

db = Database()
db.add_column(ColumnDef("ip_address", "IP Address", width=120))
db.add_column(ColumnDef("hostname", "Hostname", width=130), index=2)
db.add_column(ColumnDef("asset_tag_affixed", "Tagged", ColumnType.BOOL, width=70))

rack = db.add_item(values={"description": "Lab Rack A", "item_type": "Hardware",
                           "location": "Bldg 2 / Room 114", "status": "Active"})

srv = db.add_item(rack.uid, values={
    "description": "Compute Node 01", "item_type": "Hardware", "hostname": "cn01",
    "vendor": "Dell", "part_number": "R760", "serial_number": "7XK2M93",
    "status": "Active", "ip_address": "10.20.0.11", "asset_tag_affixed": True})
for v in [
    {"description": "CPU: Xeon Gold 6430 (x2)", "vendor": "Intel", "part_number": "PK8071305120500"},
    {"description": "RAM: 512 GB DDR5 (16 x 32 GB)", "vendor": "Samsung", "part_number": "M321R4GA3BB6-CQK"},
    {"description": "GPU: L40S", "vendor": "NVIDIA", "part_number": "900-2G133-0080-000", "serial_number": "1654823001234"},
    {"description": "NVMe 3.84 TB", "vendor": "Micron", "part_number": "MTFDKCC3T8TFR", "serial_number": "22403B1F9A1C"},
]:
    db.add_item(srv.uid, values={"item_type": "Hardware", "status": "Active", **v})
os_ = db.add_item(srv.uid, values={"description": "Red Hat Enterprise Linux", "item_type": "Software",
                                   "vendor": "Red Hat", "version": "9.4", "status": "Active"})
db.add_item(os_.uid, values={"description": "RHEL subscription", "item_type": "License",
                             "vendor": "Red Hat", "part_number": "RH00004", "expiration": d(21),
                             "notes": "Renewal quote requested"})
app = db.add_item(srv.uid, values={"description": "MATLAB", "item_type": "Software",
                                   "vendor": "MathWorks", "version": "R2026b"})
db.add_item(app.uid, values={"description": "license.lic", "item_type": "License",
                             "vendor": "MathWorks", "expiration": d(-12),
                             "notes": "Network license file, /usr/local/MATLAB/licenses"})

sw = db.add_item(rack.uid, values={
    "description": "Top-of-rack switch", "item_type": "Network", "hostname": "tor-a",
    "vendor": "Arista", "part_number": "DCS-7050SX3-48YC8", "serial_number": "JPE21390123",
    "version": "EOS 4.32", "ip_address": "10.20.0.2", "status": "Active"})
db.add_item(sw.uid, values={"description": "startup-config", "item_type": "Configuration",
                            "version": "2026-11-30", "notes": "configs/tor-a/startup-config"})
db.add_item(sw.uid, values={"description": "SFP28 25G SR optics (x8)", "item_type": "Hardware",
                            "vendor": "Arista", "part_number": "SFP-25G-SR"})

db.add_item(rack.uid, values={"description": "PDU", "item_type": "Hardware", "vendor": "APC",
                              "part_number": "AP8868", "ip_address": "10.20.0.3"})

spare = db.add_item(values={"description": "Spares shelf", "location": "Bldg 2 / Cage 3",
                            "status": "Spare"})
db.add_item(spare.uid, values={"description": "NVMe 3.84 TB", "item_type": "Hardware",
                               "vendor": "Micron", "status": "Spare"})
db.add_item(values={"description": "VMware vSphere Enterprise Plus", "item_type": "License",
                    "vendor": "Broadcom", "expiration": d(300), "status": "Active"})

out = Path(__file__).with_name("sample.amdb")
db.save(out)
print(f"wrote {out} ({len(db.items)} items)")
