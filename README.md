# Lab Zabbix multi-segments à superviser depuis TON Zabbix existant

Le lab ne contient **ni server, ni DB, ni frontend**. Ton conteneur `zabbix_server` existant est branché
sur le segment de supervision (10.10.0.10) et pilote 3 proxies, un par segment.

```
   TON conteneur zabbix_server (10.10.0.10)      hôte (10.10.0.254)
                    |                                  |
   br-mgmt 10.10.0.0/24  (réseau Docker "zbx-lab-mgmt") -+
                    |
              eth1 .1 +------------- r1 (FRR + iptables) -------------+
                      | eth2 10.10.10.1   eth3 10.10.20.1   eth4 10.10.30.1 |
                      +-------+-----------------+------------------+--------+
                              |                 |                  |
             br-srv 10.10.10.0/24    br-net 10.10.20.0/24    br-dmz 10.10.30.0/24
              proxy-srv  .2           proxy-net  .2           proxy-dmz  .2
              web01      .11 agent    sw-core01  .11 Cisco    dmz-web01  .11 agent
              db01       .12 agent    sw-acc01   .12 Juniper  dmz-bare01 .21 SSH seul
              srv-bare01 .21 SSH      prn01      .21 HP
```

- eth0 des nœuds du lab = réseau Docker hors-bande `clab-zbx-mgmt` (10.99.99.0/24) : DNS + internet (apk).
- **Pare-feu r1** : FORWARD DROP ; autorisés : mgmt (server, hôte) -> tout, proxies -> server tcp/10051, retours.
- Les agents ne parlent qu'à leur proxy local ; seuls les proxies traversent r1.

## Prérequis

- Linux ou WSL2, **même moteur Docker** que ton conteneur Zabbix (containerlab doit voir ce conteneur
  et faire `nsenter` dans son netns ; Docker Desktop seul sous Windows/Mac ne convient pas).
- Ton server en réseau bridge Docker classique (pas `network_mode: host`).
- Zabbix 6.4+ (API Bearer). Les images proxy/agent prennent automatiquement la même version mineure que ton server
  (un proxy d'une autre version majeure est refusé ou limité par le server).
- `containerlab`, iptables, python3. RAM du lab seul : ~400 Mo.

## Déploiement

```bash
sudo ./setup.sh                            # détecte ton server, le connecte en 10.10.0.10, génère topology.clab.yml
#   nom atypique ou plusieurs servers :  sudo ZBX_SERVER=<nom-conteneur> ./setup.sh
sudo containerlab deploy -t topology.clab.yml
sudo ./addressing.sh --firewall            # IP des nœuds, route 10.10.0.0/16 dans ton server, pare-feu r1
sudo ./check.sh                            # tests routage/filtrage
python3 provision.py --url http://localhost:<port-frontend> --user Admin --password <mdp>
```

`setup.sh` s'arrête si un de tes réseaux Docker chevauche 10.10.0.0/16 ou 10.99.99.0/24.

**Ce qui touche à ton installation existante :**

| Action | Persistant ? | Annulé par |
|---|---|---|
| `docker network connect zbx-lab-mgmt` (IP 10.10.0.10) | oui, survit aux redémarrages | `teardown.sh` |
| route 10.10.0.0/16 via 10.10.0.1 dans le netns du server | **non** : relancer `addressing.sh` après un restart du server | redémarrage |
| objets Zabbix `LAB *`, proxies `proxy-*`, groupes `Lab/*` | oui | suppression manuelle dans le frontend |

`provision.py` ne modifie/supprime que les actions, règles de discovery et scripts dont le nom commence par `LAB `.

## Ce que configure provision.py

| Objet | Détail |
|---|---|
| Proxies | `proxy-srv`, `proxy-net`, `proxy-dmz` (actifs) |
| Drules `LAB SRV` / `LAB DMZ` | 10.10.x.3-254 par le proxy du segment ; checks SSH:2222 + agent `system.hostname` |
| Drule `LAB NET` | 10.10.20.3-254 ; ICMP, SNMPv2 sysObjectID, SNMPv2 sysName (nomme l'hôte) |
| `LAB DISC Cisco/Juniper/Printer` | sysObjectID `enterprises.9.1.` / `.2636.` / `.11.2.3.9.` -> host + groupe + template constructeur |
| `LAB DISC Linux SSH sans agent` | service SSH Discovered -> host + script SSH `LAB install zabbix agent` exécuté par le proxy |
| `LAB AR *` | HostMetadata : `linux` -> Linux by Zabbix agent ; `role=web` -> Nginx ; `role=db` -> PostgreSQL ; `seg=*` -> groupes |

Serveur sans agent : discovery SSH -> hôte créé (nom = IP) -> le proxy installe zabbix-agent2 en SSH avec
`Hostname=<IP>` et `HostMetadata=linux role=bare seg=<seg>` -> autoregistration sur le même hôte -> template Linux.

Relancer `provision.py` recrée les objets `LAB *` et remet l'état de discovery à zéro (rejouer le scénario
après avoir supprimé les hôtes découverts).

## Résultat attendu (~2-3 min)

| Hôte | Groupes | Templates | Arrivé par |
|---|---|---|---|
| web01 | Lab/Linux, Web, SRV | Linux, Nginx | autoregistration |
| db01 | Lab/Linux, DB, SRV | Linux, PostgreSQL | autoregistration |
| dmz-web01 | Lab/Linux, Web, DMZ | Linux, Nginx | autoregistration |
| 10.10.10.21 / 10.10.30.21 | Lab/Linux/Discovered, Linux, SRV/DMZ | Linux | discovery + install SSH + autoreg |
| sw-core01 | Lab/Network/Switches | Cisco IOS by SNMP | discovery SNMP |
| sw-acc01 | Lab/Network/Switches | Juniper by SNMP | discovery SNMP |
| prn01 | Lab/Network/Printers | Printer Generic by SNMP (ou repli) | discovery SNMP |

Proxies : Administration > Proxies, colonne *Last seen* < 10 s. Items Nginx/PostgreSQL en *unsupported* :
normal, pas de vrai service dans les conteneurs agent (on teste le routage des templates).

## Debug

```bash
docker logs -f clab-zbx-proxy-dmz                         # discovery, remote commands
docker exec clab-zbx-dmz-bare01 cat /tmp/zbx-install.log   # sortie du script d'install d'agent
docker exec -it clab-zbx-r1 vtysh -c 'show ip route'
sudo nsenter -t $(docker inspect -f '{{.State.Pid}}' clab-zbx-r1) -n iptables -vnL FORWARD
sudo dmesg | grep r1-drop                                  # flux bloqués par r1
snmpwalk -v2c -c public 10.10.20.11 1.3.6.1.2.1.1          # depuis l'hôte (routes posées par addressing.sh)
ssh -p 2222 zbx@10.10.30.21                                # mdp zbx
```

Ajouter un équipement : profil dans `snmpsim/gen_snmprec.py`, node + link dans `topology.tpl.yml`,
ligne dans `addressing.sh`, puis `sudo ./setup.sh && sudo containerlab deploy -t topology.clab.yml --reconfigure && sudo ./addressing.sh --firewall`.

## Nettoyage

```bash
sudo ./teardown.sh      # détruit le lab, déconnecte ton server du réseau du lab ; ton Zabbix reste intact
```
