# Sicherheit

PaperHawk verwaltet Zugangsdaten für Drucker (SNMP, Weboberflächen), eine eigene
Zertifizierungsstelle und die Schlüssel der Sammler in Kundennetzen. Sicherheitslücken bitte
**nicht** als öffentliches Issue melden.

## Lücke melden

Auf GitHub im Repository unter **Security → Report a vulnerability** eine
vertrauliche Meldung anlegen. Hilfreich sind:

- betroffene Version (steht unter „Über PaperHawk“ und im [Changelog](CHANGELOG.md)),
- Beschreibung und Auswirkung,
- Schritte zum Nachvollziehen, falls möglich.

Ich melde mich so bald wie möglich zurück. PaperHawk ist ein privat gepflegtes
Projekt ohne feste Reaktionszeiten.

## Unterstützte Versionen

Sicherheitskorrekturen gibt es nur für die jeweils neueste Version. Bitte regelmäßig
aktualisieren (`docker compose build --pull && docker compose up -d`, siehe
[Handbuch, Abschnitt 7](docs/HANDBUCH.md)) – `--pull` holt dabei auch die Sicherheitsupdates
des Betriebssystems im Container.

## Grundsätze

- SNMP ausschließlich lesend, keine Firmware-Updates. Einzige Ausnahme: Die optionale
  Prüfregel „SNMP-Community nur lesend“ schreibt den Kontakt-Eintrag (sysContact) mit seinem
  eigenen Wert zurück – am Gerät ändert sich dadurch nichts.
- Zwei-Faktor-Anmeldung (TOTP), Pflicht je Rolle oder Kunde durch den Oberadmin
- Zugangsdaten verschlüsselt, Kennwörter mit Argon2, Sitzungen `HttpOnly`/`SameSite`, über
  HTTPS `Secure`, CSRF-Schutz, Content-Security-Policy, Anmeldesperre nach Fehlversuchen
- Datenbank (PostgreSQL) ohne Port nach außen, zufälliges Kennwort je Installation
- Strikte Mandantentrennung, Abfragen über den Server für Kundenadministratoren nur in
  freigegebenen Netzen
- Sammler nur ausgehend, Client-Zertifikat (mTLS) und sperrbarer Schlüssel, Aktualisierung nur
  aus dem offiziellen Repository und ohne Downgrade
- Abhängigkeiten mit festen, geprüften Versionen (`requirements.lock`, `package-lock.json`);
  automatische Prüfung auf bekannte Schwachstellen bei jeder Änderung und wöchentlich
