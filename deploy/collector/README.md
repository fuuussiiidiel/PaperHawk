# PaperHawk-Sammler einrichten (Raspberry Pi oder Debian)

Der Sammler fragt Drucker in einem Kundennetz ab, das der PaperHawk-Server nicht direkt
erreicht – z. B. wenn mehrere Kunden dasselbe Fritzbox-Netz `192.168.178.0/24` haben.

- **Nur ausgehend:** Der Sammler verbindet sich per HTTPS zum Server. Beim Kunden muss **kein
  Port geöffnet** werden.
- **Kein Webinterface:** verwaltet wird er über PaperHawk (*System → Sammler*, nur Oberadmin)
  und bei Bedarf per SSH.
- **Fest an einen Kunden gebunden:** Der Server nimmt nur Werte für die Drucker und
  Netzbereiche dieses Kunden an, die dem Sammler zugeordnet sind.
- **Nur lesend (SNMP).** SNMP-Zugänge bekommt er zur Laufzeit vom Server, sie liegen nur im
  Arbeitsspeicher.

Ablauf: Oberadmin richtet das Gerät vor → koppelt es mit einem Einmal-Code → schickt es zum
Kunden → der Kunde steckt es nur ans Netz (Strom + LAN, DHCP). Alternativ läuft der Sammler auf
einer vorhandenen Debian-Maschine oder VM beim Kunden.

Eine **statische IP-Adresse** braucht der Sammler nicht – er meldet sich immer selbst beim Server.

---

## 1. Voraussetzungen

- Raspberry Pi 4/5 (2 GB RAM reichen) **oder** eine Debian-13-Maschine/VM (1 CPU, 1 GB RAM,
  10 GB Platte reichen)
- Auf dem Pi: **Raspberry Pi OS Lite (64-bit)**, mit dem *Raspberry Pi Imager* geschrieben:
  - Hostname, z. B. `sammler-kita-sonnenschein`
  - **SSH mit öffentlichem Schlüssel** aktivieren (kein Kennwort-Login)
  - Benutzer anlegen, WLAN nur wenn nötig (besser LAN)
- Der PaperHawk-Server ist **vom Kundennetz aus per HTTPS erreichbar** (siehe Abschnitt 6)

## 2. System härten und aktualisieren

Per SSH auf dem Pi:

```bash
sudo apt update && sudo apt full-upgrade -y
```

### Automatische Updates des Betriebssystems

Der Sammler steht beim Kunden und wird selten besucht – das System muss sich deshalb selbst
aktuell halten. Das übernimmt `unattended-upgrades`: Es installiert jede Nacht die
Sicherheitsupdates und startet den Pi bei Bedarf (neuer Kernel) nachts neu. Der Sammler läuft
danach von selbst wieder an (`restart: unless-stopped`).

```bash
sudo apt install -y unattended-upgrades && sudo dpkg-reconfigure -plow unattended-upgrades
```

Ab Werk berücksichtigt es nur die Debian-Sicherheitsupdates. Auf dem Pi kommen Kernel und
Firmware aber aus der **Raspberry-Pi-Paketquelle** – die muss dazu, ebenso der nächtliche
Neustart (sonst wird ein neuer Kernel nie aktiv):

```bash
sudo tee /etc/apt/apt.conf.d/52paperhawk >/dev/null <<'CONF'
Unattended-Upgrade::Origins-Pattern {
  "origin=Debian,codename=${distro_codename},label=Debian";
  "origin=Debian,codename=${distro_codename}-updates";
  "origin=Debian,codename=${distro_codename},label=Debian-Security";
  "origin=Debian,codename=${distro_codename}-security,label=Debian-Security";
  "origin=Raspberry Pi Foundation,codename=${distro_codename}";
  "origin=Docker,codename=${distro_codename}";
};
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "03:30";
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
CONF
```

(Die Zeile `Docker` greift nur, wenn Docker aus der offiziellen Docker-Quelle stammt; sonst ist
sie wirkungslos. Auf einer Debian-VM ohne Raspberry-Pi-Quelle schadet die Pi-Zeile ebenfalls nicht.)

Prüfen, ob die Quellen erkannt werden – jede Paketquelle muss in der Liste „Allowed origins“
auftauchen bzw. ihre Pakete als „Checking: …“ erscheinen:

```bash
sudo unattended-upgrade --dry-run --debug 2>&1 | grep -iE "allowed origins|raspberry|security" | head
```

Die Namen der Quellen zeigt `apt-cache policy` (Angabe `o=…`); weicht dort eine ab (z. B. bei
einer neueren Raspberry-Pi-OS-Version), die Zeile oben entsprechend anpassen.

Ob alles läuft, sieht man später ohne Besuch vor Ort:

- in PaperHawk: Ein Sammler, der nach einem nächtlichen Neustart nicht wiederkommt, steht in der
  Sammlerliste auf *offline* (und löst eine Benachrichtigung aus, falls eingerichtet);
- auf dem Pi (per SSH): `/var/log/unattended-upgrades/unattended-upgrades.log`, und ob ein
  Neustart aussteht: `ls /var/run/reboot-required`.

Neue **Hauptversionen** von Raspberry Pi OS (z. B. Debian 13 → 14) kommen nicht automatisch –
dafür den Pi am besten neu aufsetzen (Abschnitt 1–5; Kopplung neu, Kosten: wenige Minuten).

Firewall: eingehend nur SSH (am besten nur aus dem eigenen Verwaltungsnetz), ausgehend alles:

```bash
sudo apt install -y ufw && sudo ufw default deny incoming && sudo ufw default allow outgoing && sudo ufw allow ssh && sudo ufw enable
```

SSH nur mit Schlüssel (falls im Imager nicht schon so eingestellt):

```bash
echo -e "PasswordAuthentication no\nPermitRootLogin no" | sudo tee /etc/ssh/sshd_config.d/90-paperhawk.conf && sudo systemctl reload ssh
```

## 3. Docker installieren

Auf Debian 13 bzw. Raspberry Pi OS auf Basis von Debian 13 aus den Paketquellen:

```bash
sudo apt install -y docker.io docker-compose git && sudo usermod -aG docker "$USER"
```

Prüfen, ob `docker compose` (mit Leerzeichen) funktioniert:

```bash
docker compose version
```

Meldet das einen Fehler (ältere Systeme, z. B. Debian 12), stattdessen Docker aus der offiziellen
Quelle installieren:

```bash
curl -fsSL https://get.docker.com | sudo sh && sudo apt install -y git && sudo usermod -aG docker "$USER"
```

Einmal ab- und wieder anmelden, damit die Gruppe greift.

## 4. Sammler einrichten

Den Code holen (das Repository ist öffentlich, ein Schlüssel ist nicht nötig):

```bash
mkdir -p /opt/paperhawk-sammler/data && git clone https://github.com/fuuussiiidiel/PaperHawk.git /opt/paperhawk-sammler/app
```

Updates holt das Gerät später selbst aus diesem Repository – aber nur Stände, die auf dem Zweig
`main` liegen, und nur vorwärts (siehe „Updates“). Ändern kann `main` allein der Betreiber des
Repositorys. Geräte, die noch per Deploy Key klonen, laufen unverändert weiter; umstellen mit
`git -C /opt/paperhawk-sammler/app remote set-url origin https://github.com/fuuussiiidiel/PaperHawk.git && git -C /opt/paperhawk-sammler/app config --unset core.sshCommand`.

Einrichten und bauen – der Container läuft als eigene Benutzer-ID, nicht als root:

```bash
cd /opt/paperhawk-sammler && cp app/deploy/collector/docker-compose.yml . && printf 'PUID=10001\nPGID=10001\n' > .env && chown -R 10001:10001 data && chmod 700 data && docker compose build
```

Vorher prüfen, ob der Server vom Kundennetz aus erreichbar ist (Adresse aus *Sammler →
Globale Konfiguration*); erwartet wird `-----BEGIN CERTIFICATE-----`:

```bash
curl -sk https://paperhawk.example.org:8443/api/collector/ca | head -1
```

## 5. Koppeln

In PaperHawk: **System → Sammler → Sammler anlegen** (Kunde, Standort, Name). PaperHawk zeigt
einen **Kopplungscode** (60 Minuten gültig, nur einmal verwendbar) und den fertigen Befehl, z. B.:

```bash
cd /opt/paperhawk-sammler && docker compose run --rm sammler collector enroll --server https://paperhawk.example.org:8443 --code K7QF-2MXR-9PLD --ca-fingerprint 4E:EB:CE:…
```

Mit `--ca-fingerprint` lädt der Sammler das Zertifikat der PaperHawk-CA und vertraut ihm **nur**,
wenn der Fingerabdruck übereinstimmt – ein untergeschobenes Zertifikat (falscher Server, Angriff)
wird abgelehnt. Danach prüft er jede Verbindung gegen diese CA.

Beim Koppeln erzeugt der Sammler außerdem seinen eigenen Schlüssel (`data/client.key`, Rechte 600)
und erhält ein **Client-Zertifikat** (`data/client.crt`) – damit weist er sich beim Server aus
(mTLS). Es erneuert sich selbst rechtzeitig vor Ablauf.

Wird die CA in PaperHawk später erneuert (*Zertifikate → CA erneuern*), holt sich der Sammler das
neue CA-Zertifikat **automatisch** über seine bestehende, geprüfte Verbindung – kein Besuch vor
Ort nötig.

Danach starten:

```bash
cd /opt/paperhawk-sammler && docker compose up -d
```

Nach wenigen Sekunden erscheint der Sammler in PaperHawk als **online**. Verbindung prüfen:

```bash
cd /opt/paperhawk-sammler && docker compose run --rm sammler collector status
```

Jetzt in PaperHawk Drucker bzw. Netzbereiche dieses Kunden auf **„Abfrage über: Sammler …“**
stellen (Drucker bearbeiten bzw. Verwaltung → Netzsuche). Drucker, die über die Netzsuche des
Sammlers gefunden und übernommen werden, laufen automatisch über ihn.

**Andere Zertifizierungsstelle:** Steht vor PaperHawk ein Reverse-Proxy mit Zertifikat einer
anderen internen CA, deren PEM-Datei nach `/opt/paperhawk-sammler/data/ca.pem` legen und beim
Koppeln statt `--ca-fingerprint` die Option `--ca-file /data/ca.pem` angeben.

## 6. Server erreichbar machen

Der Sammler braucht nur **HTTPS zum Server** – eine Verbindung, die er selbst aufbaut.

**Empfohlen: Port 8443 direkt.** In PaperHawk unter *System → Zertifikate* HTTPS einschalten
(Port 8443, Zertifikat der eigenen CA; als Hostname den DNS-Namen eintragen, unter dem die Sammler
den Server erreichen). Dann auf der Firewall bzw. per Portweiterleitung (NAT) Port 8443 zum
PaperHawk-Server freigeben – aus dem Internet oder nur aus den Kundennetzen bzw. dem VPN. Der
äußere Port darf abweichen (z. B. außen 9443 → innen 8443); die Adresse unter *Sammler → Globale
Konfiguration* nennt dann den äußeren Port.

Nur so funktioniert das **Client-Zertifikat (mTLS)** durchgehend: Der Server sieht das Zertifikat
des Sammlers selbst. Was über 8443 erreichbar ist: Weboberfläche und API, alles nur mit
Anmeldung bzw. Sammler-Ausweis; Fehlversuche werden gebremst. Wer die Weboberfläche aus dem
Internet ganz heraushalten will, gibt 8443 nur aus den Kundennetzen/VPN frei. Der Browser-Port
**8444** (Weboberfläche ohne Frage nach einem Client-Zertifikat) braucht von außen nicht offen zu
sein – Sammler nutzen ihn nicht.

Unter welcher Adresse die Sammler den Server erreichen, steht in PaperHawk unter *System →
Sammler → Globale Konfiguration*. Ändert sich die Adresse später, ziehen die Sammler selbst um,
sobald die neue Adresse mit gültigem Zertifikat funktioniert – kein Besuch vor Ort nötig.

**Alternative: Reverse-Proxy**, der nur `/api/collector/` nach außen gibt. Der Proxy beendet die
TLS-Verbindung, das Client-Zertifikat kommt dann **nicht** beim Server an – die Sammler melden sich
nur mit ihrem Zugangsschlüssel an, und *Nur mit Client-Zertifikat* muss ausgeschaltet bleiben.
Beispiel nginx:

```nginx
location /api/collector/ {
    proxy_pass http://127.0.0.1:8089;
    proxy_set_header Host $host;
    client_max_body_size 10m;
    proxy_read_timeout 90s;   # Long Polling: Anfragen bleiben bis 25 s offen
}
location / {
    allow 10.0.0.0/8;     # nur eigenes Netz
    deny all;
    proxy_pass http://127.0.0.1:8089;
}
```

## 7. Betrieb

| Aufgabe | Befehl / Ort |
|---|---|
| Protokoll | `cd /opt/paperhawk-sammler && docker compose logs --tail 50` |
| Aktualisieren | **mit Update-Dienst:** in PaperHawk *Sammler → ⋯ → Jetzt aktualisieren* bzw. *Alle veralteten aktualisieren* (Abschnitt 9) · **von Hand:** `cd /opt/paperhawk-sammler/app && git pull && cd .. && docker compose build --pull && docker compose up -d` (danach mit Update-Dienst: `sudo app/deploy/collector/updater/update.sh --status`) |
| Neu koppeln (z. B. nach Neuinstallation) | PaperHawk: *Sammler → Neuer Kopplungscode*, dann Abschnitt 5 |
| Gerät verloren/gestohlen | PaperHawk: *Sammler → Sperren* – der Schlüssel ist sofort ungültig |

Ein gesperrter oder neu gekoppelter Sammler wird vom Server abgewiesen und wartet mit einer
Meldung im Protokoll auf eine neue Kopplung. Fällt die Verbindung aus, versucht er es mit wachsendem Abstand
weiter (bis 5 Minuten) und meldet den Fehler, sobald er wieder durchkommt.

## 8. Sicherheit: was wo liegt

**Beim Koppeln** (ein Befehl, siehe Abschnitt 5):

1. Der Sammler holt das CA-Zertifikat und vergleicht es mit dem **Fingerabdruck** aus dem
   Befehl – passt er nicht, bricht er ab (falscher Server).
2. Er erzeugt **selbst** einen privaten Schlüssel. Der verlässt das Gerät nie.
3. Er schickt Kopplungscode und Zertifikatsanforderung (nur der öffentliche Teil).
4. Der Server prüft den Code (richtig, nicht abgelaufen, einmalig), vergibt einen
   **Zugangsschlüssel** und stellt mit der PaperHawk-CA ein **Client-Zertifikat** aus.

**Auf dem Sammler** (`/opt/paperhawk-sammler/data/`, nur für den Sammler lesbar):

| Datei | Inhalt | Zweck |
|---|---|---|
| `ca.pem` | Zertifikat der PaperHawk-CA | erkennt den richtigen Server; bei einem CA-Wechsel automatisch aktualisiert |
| `client.key` | privater Schlüssel | Ausweis des Sammlers – entsteht hier, verlässt das Gerät nie |
| `client.crt` | Client-Zertifikat (397 Tage) | Bestätigung der CA; erneuert sich 30 Tage vor Ablauf selbst |
| `collector.json` | Server-Adresse, Zugangsschlüssel | Anmeldung beim Server |

**Auf dem Server:** vom Zugangsschlüssel und vom Kopplungscode nur eine Prüfsumme, vom
Client-Zertifikat der öffentliche Teil und der Fingerabdruck; der CA-Schlüssel verschlüsselt.

**Bei jeder Verbindung:** Der Sammler prüft das HTTPS-Zertifikat des Servers gegen `ca.pem`;
der Server prüft Client-Zertifikat **und** Zugangsschlüssel und nimmt nur Werte für Drucker
dieses Sammlers und Kunden an. Fehlversuche bremsen die Absender-Adresse aus.

**Sofortige Aufträge ohne offenen Port (Long Polling):** Der Sammler hält seine Anfrage bis
25 Sekunden offen; neue Aufträge erreichen ihn so in ein bis zwei Sekunden.

## 9. Update-Dienst (Aktualisierung per Knopf)

Damit sich Sammler aus PaperHawk heraus aktualisieren lassen, einmal je Gerät einrichten (die
Befehle stehen auch in PaperHawk unter *Sammler → Aktualisierung der Sammler*):

```bash
cd /opt/paperhawk-sammler/app && git pull && cd .. && docker compose build --pull && docker compose up -d
```

```bash
sudo /opt/paperhawk-sammler/app/deploy/collector/updater/install.sh
```

Danach zeigt PaperHawk je Sammler „aktuell“ oder „veraltet“; *Jetzt aktualisieren*, *Alle
veralteten aktualisieren* oder – wenn eingeschaltet – nachts zwischen 2 und 4 Uhr automatisch.
Ziel ist immer genau der Stand des Servers.

**Sicherheit:** Der Sammler-Container bleibt ohne Sonderrechte; er legt nur eine Anforderung
(`data/update-request`) ab. Aktualisieren darf allein der Update-Dienst auf dem Gerät
(`paperhawk-sammler-update.path` und `.service`, systemd), und nur, wenn der angeforderte Stand
**im offiziellen Repository** (Zweig `main`) liegt und **nicht älter** ist als der installierte.
Ein übernommener PaperHawk-Server kann so keinen fremden Code einschleusen und keine alte Version
zurückspielen. Ergebnis und Protokoll: `data/version.json`, `data/update.log`.
