#!/usr/bin/env bash
# Vérifie routage et pare-feu. Usage : sudo ./check.sh
set -uo pipefail
cd "$(dirname "$0")"
# shellcheck source=/dev/null
source .lab.env
pid() { [[ $1 == server ]] && docker inspect -f '{{.State.Pid}}' "$ZBX_SERVER" \
                          || docker inspect -f '{{.State.Pid}}' "clab-zbx-$1"; }
nsx() { local n=$1; shift; nsenter -t "$(pid "$n")" -n "$@"; }

ok=0; ko=0
t() { # attendu(0=passe,1=bloqué) description commande...
  local want=$1 desc=$2; shift 2
  if "$@" >/dev/null 2>&1; then got=0; else got=1; fi
  if [[ $got == "$want" ]]; then echo "PASS  $desc"; ok=$((ok+1)); else echo "FAIL  $desc"; ko=$((ko+1)); fi
}
ping1() { nsx "$1" ping -c1 -W1 "$2"; }
tcp()   { nsx "$1" timeout 2 bash -c "</dev/tcp/$2/$3"; }

t 0 "proxy-srv  -> server 10.10.0.10:10051"       tcp proxy-srv 10.10.0.10 10051
t 0 "proxy-net  -> server 10.10.0.10:10051"       tcp proxy-net 10.10.0.10 10051
t 0 "proxy-dmz  -> server 10.10.0.10:10051"       tcp proxy-dmz 10.10.0.10 10051
t 0 "proxy-srv  -> web01 agent :10050"            tcp proxy-srv 10.10.10.11 10050
t 0 "proxy-srv  -> srv-bare01 ssh :2222"          tcp proxy-srv 10.10.10.21 2222
t 0 "proxy-dmz  -> dmz-bare01 ssh :2222"          tcp proxy-dmz 10.10.30.21 2222
t 0 "server     -> web01 (mgmt autorisé)"         ping1 server 10.10.10.11
t 0 "hôte       -> sw-core01 (route via r1)"      ping -c1 -W1 10.10.20.11
t 1 "dmz-web01  -> web01 (DMZ->SRV bloqué)"       ping1 dmz-web01 10.10.10.11
t 1 "web01      -> server :10051 (agent bloqué)"  tcp web01 10.10.0.10 10051
t 1 "proxy-dmz  -> web01 :10050 (bloqué)"         tcp proxy-dmz 10.10.10.11 10050
if command -v snmpget >/dev/null; then
  t 0 "hôte       -> sw-core01 SNMP sysName"  snmpget -v2c -c public -t1 -r0 10.10.20.11 1.3.6.1.2.1.1.5.0
fi
echo "--- $ok PASS / $ko FAIL"
