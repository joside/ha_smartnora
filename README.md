# ha_smartnora

Home-Assistant-Integration für [Smart NORA](https://smart-nora.eu/): gibt HA-Entitäten an
Google Home / Google Assistant frei – ohne Node-RED und ohne öffentlich erreichbares Home Assistant.

> **Inoffizielle Integration**, entstanden mit Zustimmung von Andrei Tatar, dem Entwickler von Smart NORA.
> Sie bildet das Protokoll von [node-red-contrib-smartnora](https://github.com/andrei-tatar/node-red-contrib-smartnora)
> nach (siehe [PROTOCOL.md](PROTOCOL.md)). Dieses Protokoll ist **keine stabile öffentliche API** und kann sich
> ändern; die Integration kann dann bis zu einem Update ausfallen. Fragen und Fehler bitte hier als
> [Issue](https://github.com/joside/ha_smartnora/issues) melden, nicht beim Smart-NORA-Support.

## Unterstützte Entitäten

| HA-Domain | Google-Gerät | Sprachbefehl (Beispiel) |
|---|---|---|
| `scene`, `script` | Szene | „Hey Google, Abend aktivieren“ |
| `switch`, `input_boolean` | Schalter | „… Kaffeemaschine einschalten“ |
| `light` | Leuchte (Helligkeit und RGB-Farbe, falls unterstützt) | „… Wohnzimmer auf 40 %“ |
| `climate` | Thermostat (Modus, Solltemperatur) | „… Bad auf 22 Grad“ |

Raum = HA-Bereich der Entität (bzw. ihres Geräts), Name = Anzeigename.

### Umkehrbare Szenen („… deaktivieren“)

Hat ein **Skript** ein Feld `deactivate`, wird es als umkehrbare Google-Szene angelegt. Das Skript bekommt dann
`deactivate: false` bei „aktivieren“ und `deactivate: true` bei „deaktivieren“:

```yaml
fields:
  deactivate:
    default: false
    selector:
      boolean:
sequence:
  - if: "{{ deactivate | default(false) | bool }}"
    then: [...]   # deaktivieren
    else: [...]   # aktivieren
```

## Installation

### HACS (empfohlen)

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=joside&repository=ha_smartnora&category=integration)

1. In HACS nach **„Smart NORA“** suchen (oder den Button oben verwenden).
2. Herunterladen und Home Assistant neu starten.

Solange die Integration noch nicht in der HACS-Standardliste erscheint: HACS → ⋮ → *Benutzerdefinierte Repositories*
→ `https://github.com/joside/ha_smartnora`, Typ *Integration*, hinzufügen.

### Manuell

`custom_components/smartnora` nach `config/custom_components/` kopieren und HA neu starten.

### Einrichtung

1. [![Integration hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=smartnora)
   bzw. *Einstellungen → Geräte & Dienste → Integration hinzufügen → Smart NORA*.
2. Anmeldeart wählen:
   - **Google-Login (SSO-Token):** Im Dialog die *Hilfsseite* öffnen (`/api/smartnora/sso` auf deinem HA),
     dort *Anmelden* klicken, im Popup mit Google anmelden, Token kopieren und einfügen.
     Popup-Blocker für deine HA-Adresse ggf. erlauben.
   - **E-Mail und Passwort:** für Konten mit Passwort.

   Zugangsdaten bzw. Token eingeben. **Gruppe** frei wählen (Standard `homeassistant`), aber **nicht** die Gruppe aus Node-RED.
3. *Konfigurieren* → Entitäten auswählen. Nach dem Speichern synchronisiert die Integration mit Google.

## Parallelbetrieb mit Node-RED

Unterschiedliche Gruppen laufen parallel. Gleich benannte Geräte (z. B. eine Szene in Node-RED und in HA)
verwirren Google – Szenen also einzeln umziehen: in HA anlegen, freigeben, den Node-RED-Node entfernen.
Google-Routinen, die auf alte Geräte zeigen, müssen neu verknüpft werden.

## Fehlersuche

```yaml
logger:
  logs:
    custom_components.smartnora: debug
```

## Noch nicht umgesetzt

Lokale Ausführung (UDP), Farbtemperatur bei Lichtern, Rollläden, Sensoren,
Benachrichtigungen, Zwei-Faktor (PIN), Namen/Räume per Optionen überschreiben.

## Danke

Smart NORA und das Node-RED-Plugin stammen von [Andrei Tatar](https://github.com/andrei-tatar).
Diese Integration ist ein unabhängiger Nachbau und nicht offiziell mit Smart NORA verbunden.
Für Google-Home-Geräte ist ein Smart-NORA-Konto nötig (kostenlos bis 5 Geräte, darüber Abo).
