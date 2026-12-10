#!/usr/bin/env python3
"""Génère les fichiers .snmprec (format snmpsim : OID|tag|valeur, triés par OID).
Tags : 2 Integer, 4 OctetString, 4x OctetString hex, 6 OID, 65 Counter32,
66 Gauge32, 67 TimeTicks, 70 Counter64."""
import os
import random

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
random.seed(42)

SYS = "1.3.6.1.2.1.1"
IF = "1.3.6.1.2.1.2.2.1"
IFX = "1.3.6.1.2.1.31.1.1.1"


def system(descr, objid, name, location, services=6):
    return [
        (f"{SYS}.1.0", 4, descr),
        (f"{SYS}.2.0", 6, objid),
        (f"{SYS}.3.0", 67, "891234500"),  # ~103 jours : pas d'alerte "restarted"
        (f"{SYS}.4.0", 4, "noc@lab.local"),
        (f"{SYS}.5.0", 4, name),
        (f"{SYS}.6.0", 4, location),
        (f"{SYS}.7.0", 2, str(services)),
    ]


def interfaces(ports, prefix, mac_base, down=(), speed=1_000_000_000):
    rows = [("1.3.6.1.2.1.2.1.0", 2, str(len(ports)))]
    for i, (name, alias) in enumerate(ports, start=1):
        up = i not in down
        hs = speed // 1_000_000
        inb = random.randint(10**9, 10**12) if up else 0
        outb = random.randint(10**9, 10**12) if up else 0
        rows += [
            (f"{IF}.1.{i}", 2, str(i)),
            (f"{IF}.2.{i}", 4, f"{prefix}{name}"),
            (f"{IF}.3.{i}", 2, "6"),                  # ethernetCsmacd
            (f"{IF}.4.{i}", 2, "1500"),
            (f"{IF}.5.{i}", 66, str(min(speed, 4294967295))),
            (f"{IF}.6.{i}", "4x", f"{mac_base}{i:02x}"),
            (f"{IF}.7.{i}", 2, "1"),                  # admin up
            (f"{IF}.8.{i}", 2, "1" if up else "2"),   # oper up/down
            (f"{IF}.10.{i}", 65, str(inb % 2**32)),
            (f"{IF}.13.{i}", 65, "0"),
            (f"{IF}.14.{i}", 65, str(random.randint(0, 5) if up else 0)),
            (f"{IF}.16.{i}", 65, str(outb % 2**32)),
            (f"{IF}.19.{i}", 65, "0"),
            (f"{IF}.20.{i}", 65, "0"),
            (f"{IFX}.1.{i}", 4, name),
            (f"{IFX}.6.{i}", 70, str(inb)),
            (f"{IFX}.10.{i}", 70, str(outb)),
            (f"{IFX}.15.{i}", 66, str(hs)),
            (f"{IFX}.18.{i}", 4, alias),
        ]
    return rows


def write(fname, rows):
    rows.sort(key=lambda r: tuple(int(x) for x in r[0].split(".")))
    with open(os.path.join(OUT, fname), "w") as f:
        for oid, tag, val in rows:
            f.write(f"{oid}|{tag}|{val}\n")
    print(f"{fname}: {len(rows)} OIDs")


os.makedirs(OUT, exist_ok=True)

# --- Cisco Catalyst 3750 (sysObjectID enterprises.9.1.516) ---
ports = [(f"Gi1/0/{n}", a) for n, a in
         enumerate(["uplink-r1", "srv-rack1", "srv-rack2", "acc-sw01", "", "", "", ""], 1)]
cisco = system(
    "Cisco IOS Software, C3750E Software (C3750E-UNIVERSALK9-M), Version 15.2(4)E10, RELEASE SOFTWARE (fc2)",
    "1.3.6.1.4.1.9.1.516", "sw-core01", "Paris DC1 / Baie A3",
) + interfaces(ports, "GigabitEthernet", "00a0c9e1d0", down=(5, 6, 7, 8))
cisco += [
    ("1.3.6.1.4.1.9.9.109.1.1.1.1.2.1", 2, "1001"),   # cpmCPUTotalPhysicalIndex
    ("1.3.6.1.4.1.9.9.109.1.1.1.1.6.1", 66, "9"),     # cpmCPUTotal5secRev
    ("1.3.6.1.4.1.9.9.109.1.1.1.1.7.1", 66, "11"),    # cpmCPUTotal1minRev
    ("1.3.6.1.4.1.9.9.109.1.1.1.1.8.1", 66, "12"),    # cpmCPUTotal5minRev
    ("1.3.6.1.4.1.9.9.48.1.1.1.2.1", 4, "Processor"), # ciscoMemoryPoolName
    ("1.3.6.1.4.1.9.9.48.1.1.1.5.1", 66, "98765432"), # Used
    ("1.3.6.1.4.1.9.9.48.1.1.1.6.1", 66, "187654321"),# Free
    ("1.3.6.1.2.1.47.1.1.1.1.11.1001", 4, "FDO1234X0AB"),       # entPhysicalSerialNum
    ("1.3.6.1.2.1.47.1.1.1.1.13.1001", 4, "WS-C3750X-24T-S"),   # entPhysicalModelName
]
write("sw-core01.snmprec", cisco)

# --- Juniper EX2300 (sysObjectID enterprises.2636.1.1.1.2.132) ---
ports = [(f"ge-0/0/{n}", a) for n, a in
         enumerate(["uplink-core", "bureau-101", "bureau-102", "bureau-103",
                    "wifi-ap01", "", "", "", "", "", "", ""])]
juniper = system(
    "Juniper Networks, Inc. ex2300-24t Ethernet Switch, kernel JUNOS 21.4R3-S5.4",
    "1.3.6.1.4.1.2636.1.1.1.2.132", "sw-acc01", "Paris Siege / Etage 1",
) + interfaces(ports, "", "f4b52fa1c0", down=(6, 7, 8, 9, 10, 11, 12))
juniper += [
    ("1.3.6.1.4.1.2636.3.1.2.0", 4, "Juniper EX2300-24T Switch"),  # jnxBoxDescr
    ("1.3.6.1.4.1.2636.3.1.3.0", 4, "JW3619AN0123"),                # jnxBoxSerialNo
    ("1.3.6.1.4.1.2636.3.1.13.1.5.9.1.0.0", 4, "FPC: EX2300-24T @ 0/*/*"),
    ("1.3.6.1.4.1.2636.3.1.13.1.7.9.1.0.0", 66, "41"),   # jnxOperatingTemp
    ("1.3.6.1.4.1.2636.3.1.13.1.8.9.1.0.0", 66, "17"),   # jnxOperatingCPU
    ("1.3.6.1.4.1.2636.3.1.13.1.11.9.1.0.0", 66, "38"),  # jnxOperatingBuffer
]
write("sw-acc01.snmprec", juniper)

# --- Imprimante HP LaserJet (sysObjectID enterprises.11.2.3.9.1) ---
printer = system(
    "HP ETHERNET MULTI-ENVIRONMENT,ROM none,JETDIRECT,JD153,EEPROM JSI23900052",
    "1.3.6.1.4.1.11.2.3.9.1", "prn01", "Paris Siege / Etage 1 / Copieur", services=72,
) + interfaces([("eth0", "")], "", "3ca82a5b70", speed=100_000_000)
printer += [
    ("1.3.6.1.2.1.25.3.2.1.3.1", 4, "HP LaserJet Pro M404dn"),   # hrDeviceDescr
    ("1.3.6.1.2.1.25.3.2.1.5.1", 2, "2"),                        # hrDeviceStatus running
    ("1.3.6.1.2.1.25.3.5.1.1.1", 2, "3"),                        # hrPrinterStatus idle
    ("1.3.6.1.2.1.43.5.1.1.17.1", 4, "PHBQB12345"),              # prtGeneralSerialNumber
    ("1.3.6.1.2.1.43.10.2.1.4.1.1", 65, "48213"),                # prtMarkerLifeCount
    ("1.3.6.1.2.1.43.11.1.1.6.1.1", 4, "Black Cartridge HP CF259A"),
    ("1.3.6.1.2.1.43.11.1.1.8.1.1", 2, "100"),                   # MaxCapacity
    ("1.3.6.1.2.1.43.11.1.1.9.1.1", 2, "14"),                    # Level (bas -> trigger)
    ("1.3.6.1.2.1.43.11.1.1.6.1.2", 4, "Imaging Drum"),
    ("1.3.6.1.2.1.43.11.1.1.8.1.2", 2, "100"),
    ("1.3.6.1.2.1.43.11.1.1.9.1.2", 2, "72"),
]
write("prn01.snmprec", printer)
