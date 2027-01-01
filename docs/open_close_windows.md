# Monitorovanie okien V2.0.0

Blueprint sleduje vybrané okná a pri skutočnom otvorení alebo zatvorení okamžite pošle krátku slovenskú notifikáciu. Jedna automatizácia pokrýva všetky nakonfigurované senzory.

Táto dokumentácia popisuje produkčnú verziu **2.0.0**.

- Produkčný blueprint: [`blueprints/automation/yanuhr/open_close_windows.yaml`](../blueprints/automation/yanuhr/open_close_windows.yaml)
- Minimálna verzia Home Assistant: **2026.12.0**
- Git tag: `window-monitor-v2.0.0`

## Hlavné funkcie

- Event-driven monitorovanie bez helperov, časovačov, pollingu a interného stavu.
- Viac okien v jednej automatizácii.
- Okamžitá notifikácia pri prechode `off` → `on` a `on` → `off`.
- Názov okna z `friendly_name`, inak `entity_id`.
- Viacero notifikačných služieb. Prázdne a duplicitné položky sa zahodia.
- Zlyhanie jednej notifikačnej služby neukončí odoslanie ostatným.
- Režim `queued` s limitom 20 súbežných behov.
- Manuálne spustenie bez platného triggera automatizáciu korektne ukončí bez notifikácie.

## Import blueprintu

1. V Home Assistant otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/open_close_windows.yaml
```

[![Import blueprintu Monitorovanie okien do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fopen_close_windows.yaml)

Po importe vytvorte automatizáciu z blueprintu a vyplňte vstupy.

Ak Home Assistant pri importe hlási nižšiu verziu, najprv aktualizujte Home Assistant aspoň na **2026.12.0**.

## Konfigurácia

| Vstup | Predvolená hodnota | Význam |
| --- | --- | --- |
| Senzory okien (`window_sensors`) | povinné | Jeden alebo viac `binary_sensor` s `device_class` `window`. `on` znamená otvorené, `off` zatvorené. |
| Notifikačné služby (`notification_services`) | prázdne | Každú službu, napríklad `notify.mobile_app_iphone`, zadajte na nový riadok. |

Príklad YAML vstupov automatizácie:

```yaml
window_sensors:
  - binary_sensor.kitchen_window
  - binary_sensor.bedroom_window
notification_services:
  - notify.mobile_app_iphone
```

Ak nie je nakonfigurovaná žiadna platná notifikačná služba, automatizácia sa ukončí bez chyby a bez notifikácie.

## Správanie

- `off` → `on` oznámi `Názov okna: Otvorené`.
- `on` → `off` oznámi `Názov okna: Zatvorené`.
- Správa vychádza z konkrétnej udalosti triggera, nie z neskoršieho stavu senzora.
- Zmena samotných atribútov notifikáciu nespustí.
- Štart, `unavailable` a obnova dostupnosti sa nepovažujú za otvorenie ani zatvorenie.
- Súbežné udalosti viacerých okien sa spracujú v poradí, v akom prišli. Notifikácie sa nestratia kvôli režimu `single`.
- Ak jedna notifikačná služba zlyhá, ostatné služby sa aj tak zavolajú.

Príklady:

- `Kuchynské okno: Otvorené`
- `Spálňové okno: Zatvorené`

Nadpis notifikácie je vždy `Stav okna`.

## Manuálne spustenie

**Run actions** a `automation.trigger` so `skip_condition` obchádzajú globálne podmienky automatizácie. Kontrola platného triggera je preto na začiatku akcií.

Bez platného `trigger.id` `opened` alebo `closed` a bez `trigger.entity_id` sa automatizácia ukončí. Nevznikne notifikácia ani chyba šablóny.

## Aktualizácia z predchádzajúcej verzie

Vstupy `window_sensors` a `notification_services` ostávajú rovnaké.

1. Aktualizujte Home Assistant aspoň na 2026.12.0.
2. Znova importujte ten istý produkčný odkaz.
3. V Home Assistant znova načítajte automatizácie, alebo reštartujte Home Assistant.
4. Otvorte existujúcu automatizáciu a skontrolujte vstupy.
5. Overte jednu bežnú zmenu okna.

Existujúcu automatizáciu netreba vytvárať nanovo, pokiaľ po importe ostali vyplnené pôvodné vstupy.

## Známe obmedzenia

- Výber senzorov je obmedzený na `binary_sensor` s `device_class` `window`.
- `unknown` a `unavailable` sa nehlásia ako otvorenie ani zatvorenie.
- Jedna automatizácia môže mať najviac 20 súbežných behov. Pri hromadnej zmene mnohých okien naraz môže Home Assistant ďalší beh odmietnuť.
- Regresné testy vyhodnocujú šablóny rendererom Home Assistant Core 2026.12.0. Živé overenie v testovacom Home Assistant použilo jednoduché testovacie notifikačné služby, nie doručenie na telefón.

## História zmien

### 2.0.0

- Moderné kľúče `triggers` a `actions` pre Home Assistant 2026.12.0.
- Okamžité notifikácie podľa identifikátora triggera `opened` a `closed`.
- Normalizácia notifikačných služieb a `continue_on_error` pri zlyhaní jednej služby.
- Režim `queued` namiesto `single`, aby sa súbežné okná nestratili.
- Manuálne spustenie bez platného triggera sa korektne ukončí.
- Minimálna verzia Home Assistant je 2026.12.0.
