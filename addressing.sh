#!/usr/bin/env bash
# Adressage eth1 + routes dans chaque conteneur, forwarding et pare-feu sur r1.
# Tout passe par nsenter (outils de l'hôte dans le netns du conteneur) :
# aucune dépendance à 'ip'/'iptables' ni aux capabilities dans les images.
# Usage : sudo ./addressing.sh [--firewall]
set -euo pipefail

cd "$(dirname "$0")"
LAB=clab-zbx
FIREWALL=0; [[ "${1:-}" == "--firewall" ]] && FIREWALL=1
[[ $EUID -eq 0 ]] || { echo "Lancer avec sudo"; exit 1; }
# shellcheck source=/dev/null
source .lab.env 2>/dev/null || { echo ".lab.env absent : lancer setup.sh d'abord"; exit 1; }

pid_of() { docker inspect -f '{{.State.Pid}}' "$LAB-$1"; }
nsx()    { local n=$1; shift; nsenter -t "$(pid_of "$n")" -n "$@"; }

# ---------- Ton server Zabbix : IP 10.10.0.10 posée par Docker (setup.sh), on ajoute la route
# vers les segments. Non persistant : relancer ce script après un redémarrage du server.
SPID=$(docker inspect -f '{{.State.Pid}}' "$ZBX_SERVER")
SIF=$(nsenter -t "$SPID" -n ip -4 -o addr show | awk '$4 ~ /^10\.10\.0\.10\// {print $2}')
[[ -n $SIF ]] || { echo "$ZBX_SERVER n'a pas 10.10.0.10 : relancer setup.sh"; exit 1; }
nsenter -t "$SPID" -n ip route replace 10.10.0.0/16 via 10.10.0.1 dev "$SIF"
printf '%-11s %-15s gw %s (%s)\n' "$ZBX_SERVER" 10.10.0.10/24 10.10.0.1 "$SIF"

# ---------- Hôte (10.10.0.254 sur br-mgmt) : accès direct au lab pour snmpwalk, ssh, ping
for n in 10 20 30; do ip route replace "10.10.$n.0/24" via 10.10.0.1 dev br-mgmt; done

# node  ip/cidr          passerelle segment
HOSTS=(
  "proxy-srv  10.10.10.2/24  10.10.10.1"
  "web01      10.10.10.11/24 10.10.10.1"
  "db01       10.10.10.12/24 10.10.10.1"
  "srv-bare01 10.10.10.21/24 10.10.10.1"
  "proxy-net  10.10.20.2/24  10.10.20.1"
  "sw-core01  10.10.20.11/24 10.10.20.1"
  "sw-acc01   10.10.20.12/24 10.10.20.1"
  "prn01      10.10.20.21/24 10.10.20.1"
  "proxy-dmz  10.10.30.2/24  10.10.30.1"
  "dmz-web01  10.10.30.11/24 10.10.30.1"
  "dmz-bare01 10.10.30.21/24 10.10.30.1"
)

for h in "${HOSTS[@]}"; do
  read -r node addr gw <<<"$h"
  nsx "$node" ip link set eth1 up
  nsx "$node" ip addr replace "$addr" dev eth1
  # eth0 (réseau Docker hors-bande) garde la route par défaut : DNS + internet.
  # Tout le plan 10.10.0.0/16 passe par le routeur du segment.
  nsx "$node" ip route replace 10.10.0.0/16 via "$gw" dev eth1
  printf '%-11s %-15s gw %s\n' "$node" "$addr" "$gw"
done

# r1 : FRR pose déjà les adresses (frr.conf) ; on les force au cas où zebra n'a pas les droits.
i=1
for a in 10.10.0.1/24 10.10.10.1/24 10.10.20.1/24 10.10.30.1/24; do
  nsx r1 ip link set "eth$i" up
  nsx r1 ip addr replace "$a" dev "eth$i"
  i=$((i+1))
done
nsx r1 sysctl -qw net.ipv4.ip_forward=1
echo "r1         forwarding on"

if (( FIREWALL )); then
  ipt() { nsx r1 iptables "$@"; }
  ipt -F FORWARD
  ipt -P FORWARD DROP
  ipt -A FORWARD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
  # Segment mgmt : accès admin vers tous les segments
  ipt -A FORWARD -i eth1 -s 10.10.0.0/24 -j ACCEPT
  # Proxies -> server (trapper) : seul flux montant autorisé
  for p in 10.10.10.2 10.10.20.2 10.10.30.2; do
    ipt -A FORWARD -s "$p" -d 10.10.0.10 -p tcp --dport 10051 -j ACCEPT
  done
  ipt -A FORWARD -m limit --limit 6/min -j LOG --log-prefix "r1-drop: "
  echo "r1         firewall : FORWARD DROP, mgmt->*, proxies->server:10051"
fi
