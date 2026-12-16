"""Vorlage für eine erste Richtlinie (kann in der Weboberfläche angepasst werden)."""

BASIS = {
    "name": "Basisschutz",
    "description": "Grundabsicherung für Netzwerkdrucker (Vorlage – bitte prüfen und anpassen).",
    "rules": [
        {"check": "http_to_https", "params": {"port": 80}, "severity": "high"},
        {"check": "port_open", "params": {"port": 443, "service": "HTTPS"}, "severity": "medium"},
        {"check": "tls_legacy_disabled", "params": {"port": 443}, "severity": "medium"},
        {"check": "port_closed", "params": {"port": 21, "service": "FTP"}, "severity": "high"},
        {"check": "port_closed", "params": {"port": 23, "service": "Telnet"}, "severity": "high"},
        {"check": "port_closed", "params": {"port": 445, "service": "SMB"}, "severity": "medium"},
        {"check": "snmp_community_rejected", "params": {"community": "public"}, "severity": "high"},
        {"check": "firmware_current", "params": {}, "severity": "medium"},
    ],
}
