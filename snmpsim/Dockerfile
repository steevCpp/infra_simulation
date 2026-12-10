FROM python:3.11-slim
# cryptography : sans lui snmpsim plante à l'init USM SNMPv3, même en v2c
RUN pip install --no-cache-dir snmpsim cryptography \
 && mkdir -p /data /tmp/snmpsim && chown nobody:nogroup /tmp/snmpsim
# Community SNMP = nom du fichier : /data/public.snmprec -> community "public"
# snmpsim refuse de tourner en root : bind du port 161 puis drop vers nobody.
CMD ["snmpsim-command-responder", "--data-dir=/data", "--cache-dir=/tmp/snmpsim", \
     "--agent-udpv4-endpoint=0.0.0.0:161", \
     "--process-user=nobody", "--process-group=nogroup"]
