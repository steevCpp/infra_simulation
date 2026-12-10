#!/usr/bin/env bash
# Prépare l'hôte et branche TON conteneur Zabbix server existant sur le lab.
#   - détecte le conteneur zabbix_server et sa version -> tag des images proxy/agent
#   - crée br-mgmt comme réseau Docker (10.10.0.0/24) et y connecte le server en 10.10.0.10
#     (persistant : l'IP survit aux redémarrages du conteneur, compose inclus)
#   - crée br-srv/br-net/br-dmz, règles iptables intra-bridge, image snmpsim, topology.clab.yml
# Usage : sudo ./setup.sh                      (détection auto)
#         sudo ZBX_SERVER=mon-zabbix ./setup.sh  (si plusieurs conteneurs / nom atypique)
set -euo pipefail
cd "$(dirname "$0")"

[[ $EUID -eq 0 ]] || { echo "Lancer avec sudo"; exit 1; }
for bin in docker containerlab ip iptables nsenter python3; do
  command -v "$bin" >/dev/null || { echo "Manquant : $bin"; exit 1; }
done

# ---------- 1. conteneur Zabbix server existant
SRV=${ZBX_SERVER:-}
if [[ -z $SRV ]]; then
  mapfile -t cands < <(docker ps --format '{{.Names}}' | while read -r n; do
    docker exec "$n" sh -c 'command -v zabbix_server' >/dev/null 2>&1 && echo "$n"; done)
  (( ${#cands[@]} == 1 )) || { echo "Conteneurs zabbix_server trouvés : ${cands[*]:-aucun}"
                                echo "Préciser : sudo ZBX_SERVER=<nom> ./setup.sh"; exit 1; }
  SRV=${cands[0]}
fi
VER=$(docker exec "$SRV" zabbix_server -V | head -1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')
MM=${VER%.*}                                  # 7.0.5 -> 7.0
TAG=${ZBX_TAG:-alpine-${MM}-latest}
echo "Server : $SRV  (Zabbix $VER)  -> images proxy/agent :$TAG"

# ---------- 2. chevauchement de subnets avec tes réseaux Docker existants
docker network inspect $(docker network ls -q) \
  --format '{{.Name}} {{range .IPAM.Config}}{{.Subnet}} {{end}}' | python3 -c '
import sys, ipaddress
lab = {"10.10.0.0/16": "plan lab", "10.99.99.0/24": "mgmt containerlab"}
ok = True
for line in sys.stdin:
    name, *subs = line.split()
    if name in ("zbx-lab-mgmt", "clab-zbx-mgmt"):
        continue
    for s in subs:
        try: n = ipaddress.ip_network(s)
        except ValueError: continue
        for l, what in lab.items():
            if n.version == 4 and n.overlaps(ipaddress.ip_network(l)):
                print(f"CONFLIT : réseau Docker {name} ({s}) chevauche {what} {l}"); ok = False
sys.exit(0 if ok else 1)'

# ---------- 3. br-mgmt = réseau Docker ; server connecté en 10.10.0.10
if ! docker network inspect zbx-lab-mgmt >/dev/null 2>&1; then
  docker network create --driver bridge \
    --subnet 10.10.0.0/24 --gateway 10.10.0.254 --ip-range 10.10.0.240/29 \
    -o com.docker.network.bridge.name=br-mgmt zbx-lab-mgmt >/dev/null
fi
docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$SRV" | grep -qw zbx-lab-mgmt \
  || docker network connect --ip 10.10.0.10 zbx-lab-mgmt "$SRV"

# ---------- 4. bridges des segments
for br in br-srv br-net br-dmz; do
  ip link show "$br" >/dev/null 2>&1 || ip link add "$br" type bridge
  ip link set "$br" up
done
# Docker : FORWARD DROP + br_netfilter -> autoriser le trafic intra-bridge
chain=FORWARD; iptables -nL DOCKER-USER >/dev/null 2>&1 && chain=DOCKER-USER
for br in br-mgmt br-srv br-net br-dmz; do
  iptables -C "$chain" -i "$br" -o "$br" -j ACCEPT 2>/dev/null \
    || iptables -I "$chain" -i "$br" -o "$br" -j ACCEPT
done

# ---------- 5. image snmpsim + topologie
[[ -f snmpsim/data/sw-core01.snmprec ]] || python3 snmpsim/gen_snmprec.py
docker build -q -t snmpsim-lab:latest snmpsim/ >/dev/null
sed "s/@ZBX_TAG@/$TAG/g" topology.tpl.yml > topology.clab.yml
printf 'ZBX_SERVER=%s\nZBX_TAG=%s\n' "$SRV" "$TAG" > .lab.env

echo "OK. Suite : sudo containerlab deploy -t topology.clab.yml && sudo ./addressing.sh --firewall"
