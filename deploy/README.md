# Betrieb auf dem Server (Debian + Docker)

Alles liegt unter `/home/paperhawk` – als normale Dateien, ohne Docker-Volumes:

```
/home/paperhawk/
├── app/                # Git-Klon (Quellcode, daraus wird das Image gebaut)
├── docker-compose.yml  # Kopie von app/deploy/docker-compose.yml
├── .env                # PUID/PGID (Besitzer der Dateien), Kennwort der Datenbank – nur root lesbar
├── config.yaml         # SNMP-Community etc. (nicht im Repository!)
├── postgres/           # Datenbank (PostgreSQL-Container „paperhawk-db“)
├── data/               # secret.key, Firmware-Dateien
├── recordings/         # SNMP-Aufzeichnungen von "paperhawk walk"
├── profiles/custom/    # eigene Profile
├── logs/
└── backups/            # Kopien der Datenbank vor Updates, eigene Sicherungen
```

## Erstinstallation

Alle Befehle als root (ohne sudo) oder als Benutzer mit Docker-Rechten.

Ordner anlegen. Der Besitzer des Ordners wird später auch Besitzer aller Dateien
(Container läuft mit dessen Benutzer-ID) – also den Benutzer wählen, mit dem
WinSCP sich anmeldet (bei root-Anmeldung einfach so lassen):

```bash
mkdir -p /home/paperhawk
```

```bash
chown -R deinbenutzer: /home/paperhawk
```

### Code holen

Das Repository ist öffentlich, ein Schlüssel ist nicht nötig:

```bash
git clone https://github.com/fuuussiiidiel/PaperHawk.git /home/paperhawk/app
```

Bestehende Installationen, die noch per Deploy Key (`ssh://git@ssh.github.com:443/…`) klonen,
laufen unverändert weiter. Umstellen auf HTTPS geht jederzeit:

```bash
git -C /home/paperhawk/app remote set-url origin https://github.com/fuuussiiidiel/PaperHawk.git && git -C /home/paperhawk/app config --unset core.sshCommand
```

Ordnerstruktur, `config.yaml`, `.env` (mit zufälligem Datenbank-Kennwort) und `docker-compose.yml`
anlegen:

```bash
cd /home/paperhawk && bash app/deploy/setup.sh
```

Image bauen und starten – es laufen zwei Container: `paperhawk` (Anwendung) und `paperhawk-db`
(PostgreSQL 17, nur intern erreichbar, Daten unter `/home/paperhawk/postgres`):

```bash
cd /home/paperhawk && docker compose up -d --build
```

Die Weboberfläche ist danach unter **http://<server>:8089** erreichbar. Beim ersten Aufruf
wird das erste Konto angelegt – es wird **Oberadmin**.

HTTPS mit dem Zertifikat der eigenen PaperHawk-CA lässt sich danach in der Weboberfläche
einschalten: *System → Zertifikate* (siehe Handbuch, Abschnitt 2.15). Danach: Browser über
**Port 8444**, Sammler über **Port 8443** (mit Client-Zertifikat). Die Ports bei Bedarf in der
Firewall freigeben.

## Benutzung

Status und Protokoll:

```bash
cd /home/paperhawk && docker compose ps && docker compose logs --tail 50
```

Einen Drucker auf der Kommandozeile abfragen:

```bash
cd /home/paperhawk && docker compose run --rm paperhawk probe 192.168.1.50
```

Alle SNMP-Werte aufzeichnen (landet anonymisiert in `/home/paperhawk/recordings/`):

```bash
cd /home/paperhawk && docker compose run --rm paperhawk walk 192.168.1.50
```

Benutzer anzeigen:

```bash
cd /home/paperhawk && docker compose exec paperhawk paperhawk users list
```

**Kennwort vergessen?** Ausführlich im [Administratorhandbuch](../docs/HANDBUCH.md#4-kennwort-vergessen). Kurz: Notfallzugang (setzt das Kennwort, `--admin` macht den Benutzer
zusätzlich zum aktiven Oberadmin):

```bash
cd /home/paperhawk && docker compose exec paperhawk paperhawk users reset-password BENUTZERNAME --admin
```

## Aktualisieren

```bash
cd /home/paperhawk/app && git pull && cd .. && docker compose build --pull && docker compose up -d
```

Ändert sich die mitgelieferte `docker-compose.yml`, wird das in den Versionshinweisen
erwähnt. Übernehmen mit:

```bash
cd /home/paperhawk && cp app/deploy/docker-compose.yml docker-compose.yml && docker compose up -d --build
```

Datenbank-Änderungen werden beim Start automatisch übernommen.

## Sicherung

PaperHawk sichert sich nicht selbst – das übernimmt der Betreiber (VM-Sicherung oder von Hand).
Was dazugehört und wie die Wiederherstellung geht: [Handbuch, Abschnitt 8](../docs/HANDBUCH.md#8-sicherung-und-wiederherstellung).
Kurz (hält PaperHawk für einige Sekunden an):

```bash
cd /home/paperhawk && docker compose stop && tar czf backups/paperhawk-$(date +%F).tar.gz config.yaml .env docker-compose.yml data postgres profiles/custom; docker compose start
```

Nur die Datenbank, im laufenden Betrieb:

```bash
cd /home/paperhawk && docker compose exec -T db pg_dump -U paperhawk -Fc paperhawk > backups/paperhawk-$(date +%F).dump
```

Datenbank und `data/secret.key` gehören immer zusammen.
