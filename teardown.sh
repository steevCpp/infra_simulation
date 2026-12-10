#!/usr/bin/env bash
# Détruit le lab et nettoie l'hôte. Ton conteneur Zabbix n'est PAS supprimé : il est seulement
# déconnecté du réseau du lab. Les proxies/actions/drules "LAB *" restent dans Zabbix
# (les supprimer dans le frontend si besoin).
# Usage : sudo ./teardown.sh
set -uo pipefail
cd "$(dirname "$0")"
# shellcheck source=/dev/null
source .lab.env 2>/dev/null || true

containerlab destroy -t topology.clab.yml --cleanup
for n in 10 20 30; do ip route del "10.10.$n.0/24" 2>/dev/null; done
[[ -n ${ZBX_SERVER:-} ]] && docker network disconnect zbx-lab-mgmt "$ZBX_SERVER" 2>/dev/null
docker network rm zbx-lab-mgmt 2>/dev/null
for br in br-mgmt br-srv br-net br-dmz; do
  for chain in DOCKER-USER FORWARD; do
    while iptables -D "$chain" -i "$br" -o "$br" -j ACCEPT 2>/dev/null; do :; done
  done
  [[ $br != br-mgmt ]] && ip link del "$br" 2>/dev/null
done
echo "Lab détruit, ${ZBX_SERVER:-server} déconnecté de zbx-lab-mgmt."
