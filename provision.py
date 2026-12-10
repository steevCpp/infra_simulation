#!/usr/bin/env python3
"""Configure TON Zabbix existant (6.4+) via l'API pour superviser le lab :
proxies, groupes, script d'install d'agent, règles de discovery par segment,
actions de discovery (SNMP -> template constructeur, SSH -> install agent)
et actions d'autoregistration (HostMetadata -> templates/groupes).

Idempotent : tous les objets du lab sont préfixés "LAB" et recréés à chaque run
(ce qui remet aussi à zéro l'état de discovery -> nouveaux événements "Discovered").

Usage : python3 provision.py [--url http://localhost:<port-frontend>] [--user Admin] [--password zabbix]
Stdlib uniquement.
"""
import argparse
import base64
import json
import sys
import time
import urllib.request

# ---------------------------------------------------------------- API client
class Zbx:
    def __init__(self, url):
        self.url = url.rstrip("/") + "/api_jsonrpc.php"
        self.token = None
        self.i = 0

    def call(self, method, params=None):
        self.i += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params or {}, "id": self.i}
        headers = {"Content-Type": "application/json-rpc"}
        if self.token and method not in ("apiinfo.version", "user.login"):
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.load(r)
        if "error" in res:
            raise RuntimeError(f"{method}: {res['error'].get('data') or res['error']}")
        return res["result"]


def wait_api(z, timeout=300):
    t0 = time.time()
    while True:
        try:
            return z.call("apiinfo.version")
        except Exception as e:  # frontend pas prêt / schéma DB en cours de création
            if time.time() - t0 > timeout:
                sys.exit(f"API injoignable : {e}")
            print("  attente du frontend...")
            time.sleep(5)


# ---------------------------------------------------------------- constantes
# drule dcheck types
SSH, AGENT, SNMPV2, ICMP = 0, 9, 11, 12
# action condition types
C_SERVICE_TYPE, C_RECEIVED, C_DSTATUS, C_DRULE, C_METADATA = 8, 12, 10, 18, 24
EQ, CONTAINS = 0, 2
D_DISCOVERED = "2"
# operation types
OP_CMD, OP_ADD_HOST, OP_ADD_GROUP, OP_LINK_TPL = 1, 2, 4, 6

GROUPS = ["Lab/SRV", "Lab/DMZ", "Lab/Linux", "Lab/Linux/Web", "Lab/Linux/DB",
          "Lab/Linux/Discovered", "Lab/Network/Switches", "Lab/Network/Printers"]

# nom de template -> liste de candidats (le premier trouvé est utilisé)
TEMPLATES = {
    "linux":   ["Linux by Zabbix agent"],
    "nginx":   ["Nginx by Zabbix agent"],
    "pgsql":   ["PostgreSQL by Zabbix agent 2", "PostgreSQL by Zabbix agent"],
    "cisco":   ["Cisco IOS by SNMP", "Network Generic Device by SNMP"],
    "juniper": ["Juniper by SNMP", "Network Generic Device by SNMP"],
    "printer": ["Printer Generic by SNMP", "Generic by SNMP", "Network Generic Device by SNMP"],
}

# Script exécuté sur l'hôte découvert (Alpine / linuxserver openssh-server).
# Hostname = IP : c'est le nom que la discovery a donné à l'hôte, donc
# l'autoregistration qui suit met à jour CE même hôte au lieu d'en créer un doublon.
INSTALL_SH = r"""#!/bin/sh
set -e
IP=$(ip -4 -o addr show dev eth1 | awk '{print $4}' | cut -d/ -f1)
NET=${IP%.*}
PROXY="$NET.2"
case "$NET" in
  10.10.10) SEG=srv ;;
  10.10.20) SEG=net ;;
  10.10.30) SEG=dmz ;;
  *)        SEG=unknown ;;
esac
if apk add --no-cache zabbix-agent2; then
  BIN=zabbix_agent2; CONF=/etc/zabbix/zabbix_agent2.conf; EXTRA="ControlSocket=/tmp/agent.sock
PluginSocket=/tmp/agent.plugin.sock"
else
  apk add --no-cache zabbix-agent
  BIN=zabbix_agentd; CONF=/etc/zabbix/zabbix_agentd.conf; EXTRA="AllowRoot=1"
fi
mkdir -p /etc/zabbix
cat > "$CONF" <<EOF
LogType=file
LogFile=/tmp/zabbix_agent.log
PidFile=/tmp/zabbix_agent.pid
Server=$PROXY
ServerActive=$PROXY
Hostname=$IP
HostMetadata=linux role=bare seg=$SEG installed-by=discovery
$EXTRA
EOF
pkill -x "$BIN" 2>/dev/null || true
nohup "$BIN" -c "$CONF" >/tmp/zabbix_agent.out 2>&1 </dev/null &
echo "agent $BIN -> $PROXY ($SEG)"
"""

def ssh_command():
    b64 = base64.b64encode(INSTALL_SH.encode()).decode()
    # Détaché en arrière-plan : la session SSH rend la main tout de suite
    # (évite le Timeout du proxy pendant l'apk add).
    return (f"echo {b64} | base64 -d > /tmp/zbx-install.sh && "
            "echo zbx | sudo -S -p '' sh -c "
            "'nohup sh /tmp/zbx-install.sh >/tmp/zbx-install.log 2>&1 </dev/null &'")


# ---------------------------------------------------------------- helpers
def by_name(z, method, names, field="name"):
    return {o[field]: o for o in z.call(method, {"output": "extend", "filter": {field: names}})}


def purge_lab(z):
    acts = z.call("action.get", {"output": ["actionid", "name"], "search": {"name": "LAB "},
                                 "startSearch": True})
    if acts:
        z.call("action.delete", [a["actionid"] for a in acts])
    drs = z.call("drule.get", {"output": ["druleid"], "search": {"name": "LAB "}, "startSearch": True})
    if drs:
        z.call("drule.delete", [d["druleid"] for d in drs])
    scs = z.call("script.get", {"output": ["scriptid"], "search": {"name": "LAB "}, "startSearch": True})
    if scs:
        z.call("script.delete", [s["scriptid"] for s in scs])
    print(f"  purge : {len(acts)} actions, {len(drs)} drules, {len(scs)} scripts")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--user", default="Admin")
    ap.add_argument("--password", default="zabbix")
    a = ap.parse_args()

    z = Zbx(a.url)
    ver = wait_api(z)
    major = int(ver.split(".")[0])
    print(f"Zabbix API {ver}")
    z.token = z.call("user.login", {"username": a.user, "password": a.password})

    purge_lab(z)

    # ---- proxies (actifs)
    pnames = ["proxy-srv", "proxy-net", "proxy-dmz"]
    pfield = "name" if major >= 7 else "host"
    existing = by_name(z, "proxy.get", pnames, pfield)
    for p in pnames:
        if p not in existing:
            params = {"name": p, "operating_mode": "0"} if major >= 7 else {"host": p, "status": "5"}
            z.call("proxy.create", params)
    proxies = {k: v["proxyid"] for k, v in by_name(z, "proxy.get", pnames, pfield).items()}
    print(f"  proxies : {', '.join(proxies)}")

    # ---- groupes
    existing = by_name(z, "hostgroup.get", GROUPS)
    for g in GROUPS:
        if g not in existing:
            z.call("hostgroup.create", {"name": g})
    gid = {k: v["groupid"] for k, v in by_name(z, "hostgroup.get", GROUPS).items()}

    # ---- templates
    allnames = sorted({n for c in TEMPLATES.values() for n in c})
    found = {t["host"]: t["templateid"] for t in
             z.call("template.get", {"output": ["host"], "filter": {"host": allnames}})}
    tid = {}
    for key, cands in TEMPLATES.items():
        hit = next((c for c in cands if c in found), None)
        if not hit:
            sys.exit(f"Aucun template trouvé pour {key} parmi {cands}")
        if hit != cands[0]:
            print(f"  ! template {cands[0]!r} absent, repli sur {hit!r}")
        tid[key] = found[hit]

    # ---- script SSH d'installation d'agent
    script_id = z.call("script.create", {
        "name": "LAB install zabbix agent (SSH)",
        "type": "2",            # SSH
        "scope": "1",           # utilisable dans les opérations d'action
        "authtype": "0",        # mot de passe
        "username": "zbx",
        "password": "zbx",
        "port": "2222",
        "command": ssh_command(),
    })["scriptids"][0]

    # ---- règles de discovery : une par segment, exécutée par le proxy du segment
    pkey = "proxyid" if major >= 7 else "proxy_hostid"
    agent_check = {"type": AGENT, "ports": "10050", "key_": "system.hostname"}
    rules = {
        "SRV": {"iprange": "10.10.10.3-254", "proxy": "proxy-srv",
                "dchecks": [{"type": SSH, "ports": "2222"}, agent_check]},
        "DMZ": {"iprange": "10.10.30.3-254", "proxy": "proxy-dmz",
                "dchecks": [{"type": SSH, "ports": "2222"}, agent_check]},
        "NET": {"iprange": "10.10.20.3-254", "proxy": "proxy-net",
                "dchecks": [
                    {"type": ICMP},
                    # sysObjectID : sert à choisir le template constructeur
                    {"type": SNMPV2, "ports": "161", "snmp_community": "{$SNMP_COMMUNITY}",
                     "key_": "1.3.6.1.2.1.1.2.0"},
                    # sysName : sert à nommer l'hôte (host_source/name_source = valeur du check)
                    {"type": SNMPV2, "ports": "161", "snmp_community": "{$SNMP_COMMUNITY}",
                     "key_": "1.3.6.1.2.1.1.5.0", "host_source": "3", "name_source": "3"},
                ]},
    }
    drid = {}
    for seg, r in rules.items():
        drid[seg] = z.call("drule.create", {
            "name": f"LAB {seg}", "iprange": r["iprange"], "delay": "1m",
            pkey: proxies[r["proxy"]], "dchecks": r["dchecks"],
        })["druleids"][0]
    print(f"  drules : {', '.join(drid)}")

    # ---- actions de discovery
    def daction(name, conds, ops):
        z.call("action.create", {"name": name, "eventsource": "1", "status": "0",
                                 "filter": {"evaltype": "0", "conditions": conds},
                                 "operations": ops})

    def grp(*names):
        return {"operationtype": OP_ADD_GROUP, "opgroup": [{"groupid": gid[n]} for n in names]}

    def tpl(*keys):
        return {"operationtype": OP_LINK_TPL, "optemplate": [{"templateid": tid[k]} for k in keys]}

    add = {"operationtype": OP_ADD_HOST}
    net_discovered = [
        {"conditiontype": C_DRULE, "operator": EQ, "value": drid["NET"]},
        {"conditiontype": C_DSTATUS, "operator": EQ, "value": D_DISCOVERED},
    ]
    # Fragments de sysObjectID, couvrant les 3 formats de sortie net-snmp :
    # ".1.3.6.1.4.1.9.1.516", "iso.3.6.1.4.1.9.1.516" (sans MIB) et
    # "SNMPv2-SMI::enterprises.9.1.516" (MIB chargées). Même type de condition => OR.
    for name, ent, group, key in [
        ("LAB DISC Cisco",   "9.1.",      "Lab/Network/Switches", "cisco"),
        ("LAB DISC Juniper", "2636.",     "Lab/Network/Switches", "juniper"),
        ("LAB DISC Printer", "11.2.3.9.", "Lab/Network/Printers", "printer"),
    ]:
        daction(name, net_discovered + [
            {"conditiontype": C_RECEIVED, "operator": CONTAINS, "value": f"6.1.4.1.{ent}"},
            {"conditiontype": C_RECEIVED, "operator": CONTAINS, "value": f"enterprises.{ent}"}],
            [add, grp(group), tpl(key)])

    # Linux avec SSH (les hôtes avec agent n'exposent pas de sshd) -> création + install agent
    daction("LAB DISC Linux SSH sans agent -> install", [
        {"conditiontype": C_DRULE, "operator": EQ, "value": drid["SRV"]},
        {"conditiontype": C_DRULE, "operator": EQ, "value": drid["DMZ"]},   # OR (même type)
        {"conditiontype": C_SERVICE_TYPE, "operator": EQ, "value": str(SSH)},
        {"conditiontype": C_DSTATUS, "operator": EQ, "value": D_DISCOVERED},
    ], [add, grp("Lab/Linux/Discovered"),
        {"operationtype": OP_CMD, "opcommand": {"scriptid": script_id},
         "opcommand_hst": [{"hostid": "0"}]}])          # 0 = hôte courant

    # ---- actions d'autoregistration (HostMetadata)
    def araction(name, needle, ops):
        z.call("action.create", {"name": name, "eventsource": "2", "status": "0",
                                 "filter": {"evaltype": "0", "conditions": [
                                     {"conditiontype": C_METADATA, "operator": CONTAINS,
                                      "value": needle}]},
                                 "operations": ops})

    araction("LAB AR linux",    "linux",    [add, grp("Lab/Linux"), tpl("linux")])
    araction("LAB AR role=web", "role=web", [grp("Lab/Linux/Web"), tpl("nginx")])
    araction("LAB AR role=db",  "role=db",  [grp("Lab/Linux/DB"), tpl("pgsql")])
    araction("LAB AR seg=srv",  "seg=srv",  [grp("Lab/SRV")])
    araction("LAB AR seg=dmz",  "seg=dmz",  [grp("Lab/DMZ")])
    print("  actions : 4 discovery, 5 autoregistration")
    print("OK. Hôtes attendus sous ~2 min : Data collection > Hosts, filtre groupe 'Lab'.")


if __name__ == "__main__":
    main()
