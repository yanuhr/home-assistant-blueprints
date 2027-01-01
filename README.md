# Home Assistant blueprinty

Tento repozitár obsahuje natívne blueprinty automatizácií pre [Home Assistant](https://www.home-assistant.io/). Cieľom je zdieľať opakovane použiteľné automatizácie, ktoré si v Home Assistant vyplníte vlastnými entitami a nastaveniami.

Aktuálne schválené a zdokumentované produkčné verzie sú **Adaptívne tienenie V3.2.1**, **Battery Monitor V6.1**, **Automatické riadenie odvlhčovača V1.1.0**, **Upozornenie na výmenu filtra V7.1.0**, **Door & Lock Monitor V2.0.0** a **Monitorovanie okien V2.0.0**.

## Princíp projektu

Blueprinty v tomto repozitári sú navrhnuté ako natívne Home Assistant automatizácie. Nepotrebujú vytvárať helpery ani ďalšie pomocné entity na uloženie stavu.

Stav, ktorý automatizácia potrebuje počas behu, ostáva v samotnej automatizácii. Po reštarte Home Assistant sa tento behový stav neobnovuje z externého úložiska.

## Produkčný adresár a DEV

| Adresár | Účel |
| --- | --- |
| [`blueprints/automation/yanuhr/`](blueprints/automation/yanuhr/) | Produkčné blueprinty určené na import do Home Assistant. |
| [`DEV/`](DEV/) | Vývojové kópie a offline testy. Tieto súbory nie sú určené na bežný import. |

Importujte vždy produkčný súbor z adresára `blueprints/`. Adresár `DEV/` slúži na revíziu a overenie pred nasadením do produkcie.

## Katalóg blueprintov

Katalóg vychádza z produkčných YAML súborov v tomto repozitári. Nové verzie a údaje o kompatibilite uvádzame iba pri zrevidovaných blueprintoch.

### Zrevidované blueprinty

#### Adaptívne tienenie

- **Názov:** Adaptívne tienenie - viac miestností (zdieľaný svetelný senzor)
- **Účel:** Automatické ovládanie roliet vo viacerých miestnostiach podľa jedného senzora osvetlenia. Denné a večerné zatiahnutie majú oddelené potvrdenie tmy. Po reštarte vo večernej tme sa zatiahnutie dokončí podľa aktuálnych stavov. Otvorené okno zatiahnutie zablokuje a môže vyvolať súhrnnú notifikáciu.
- **Verzia:** 3.2.1
- **Minimálna verzia Home Assistant:** 2025.7.0
- **Produkčný blueprint:** [`blueprints/automation/yanuhr/adaptive_shading.yaml`](blueprints/automation/yanuhr/adaptive_shading.yaml)
- **Dokumentácia:** [`docs/adaptive_shading.md`](docs/adaptive_shading.md)

[![Import blueprintu Adaptívne tienenie do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fadaptive_shading.yaml)

Priamy odkaz na import:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/adaptive_shading.yaml
```

#### Battery Monitor

- **Názov:** Battery Monitor v6.1 – Simple iOS Daily
- **Účel:** Raz denne skontroluje batérie a na iPhone pošle jednu súhrnnú notifikáciu so zariadeniami na limite alebo pod ním. Manuálny režim kontroluje vybrané senzory. Automatický režim vyhľadá percentuálne batérie a umožní vybrané entity vylúčiť.
- **Verzia:** 6.1.0
- **Minimálna verzia Home Assistant:** 2024.10.0
- **Produkčný blueprint:** [`blueprints/automation/yanuhr/battery_life.yaml`](blueprints/automation/yanuhr/battery_life.yaml)
- **Dokumentácia:** [`docs/battery_life.md`](docs/battery_life.md)

[![Import blueprintu Battery Monitor do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fbattery_life.yaml)

Priamy odkaz na import:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/battery_life.yaml
```

#### Automatické riadenie odvlhčovača

- **Názov:** Automatické riadenie odvlhčovača s hysteréziou
- **Účel:** Zapína a vypína jeden odvlhčovač podľa senzora relatívnej vlhkosti. Horná hranica zariadenie zapne, dolná ho vypne. Medzi prahmi ostane aktuálny stav. Počas behu sa rešpektuje ručné ovládanie. Po reštarte sa stav vyhodnotí znova podľa aktuálnej vlhkosti.
- **Verzia:** 1.1.0
- **Minimálna verzia Home Assistant:** 2024.10.0
- **Produkčný blueprint:** [`blueprints/automation/yanuhr/humidity_dehumidifier.yaml`](blueprints/automation/yanuhr/humidity_dehumidifier.yaml)
- **Dokumentácia:** [`docs/humidity_dehumidifier.md`](docs/humidity_dehumidifier.md)

[![Import blueprintu odvlhčovača do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fhumidity_dehumidifier.yaml)

Priamy odkaz na import:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/humidity_dehumidifier.yaml
```

#### Upozornenie na výmenu filtra

- **Názov:** Upozornenie na výmenu filtra V7
- **Účel:** Sleduje vybrané senzory filtrov čističiek. Denne pošle súhrn všetkých filtrov, ktoré hlásia potrebu výmeny. Okamžitá notifikácia obsahuje iba filter, ktorého senzor prešiel z `off` na `on`.
- **Verzia:** 7.1.0
- **Minimálna verzia Home Assistant:** 2024.10.0
- **Produkčný blueprint:** [`blueprints/automation/yanuhr/replace_filter_air_purifier.yaml`](blueprints/automation/yanuhr/replace_filter_air_purifier.yaml)
- **Dokumentácia:** [`docs/replace_filter_air_purifier.md`](docs/replace_filter_air_purifier.md)

[![Import blueprintu výmeny filtra do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Freplace_filter_air_purifier.yaml)

Priamy odkaz na import:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/replace_filter_air_purifier.yaml
```

#### Door & Lock Monitor

- **Názov:** Door & Lock Monitor V2.0
- **Účel:** V jednej automatizácii monitoruje ľubovoľný počet dverí, brán a voliteľných smart zámkov. Páry sa konfigurujú vo vstupe `door_config`. Posiela krátke slovenské notifikácie o otvorení, zatvorení, zamknutí, odomknutí, zaseknutí a voliteľne o nedostupnosti. Zámok neovláda.
- **Verzia:** 2.0.0
- **Minimálna verzia Home Assistant:** 2026.12.0
- **Produkčný blueprint:** [`blueprints/automation/yanuhr/door_lock_monitor.yaml`](blueprints/automation/yanuhr/door_lock_monitor.yaml)
- **Dokumentácia:** [`docs/door_lock_monitor.md`](docs/door_lock_monitor.md)
- **Predchádzajúce alternatívy:** [`door_locks.yaml`](blueprints/automation/yanuhr/door_locks.yaml) a [`open_close_doors.yaml`](blueprints/automation/yanuhr/open_close_doors.yaml)

[![Import blueprintu Door & Lock Monitor do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fdoor_lock_monitor.yaml)

Priamy odkaz na import:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/door_lock_monitor.yaml
```

#### Monitorovanie okien

- **Názov:** Monitorovanie okien
- **Účel:** Sleduje vybrané okná a pri skutočnom otvorení alebo zatvorení okamžite pošle krátku notifikáciu. Viac okien beží v jednej automatizácii. Súbežné udalosti sa spracujú v poradí a zlyhanie jednej notifikačnej služby neukončí ostatné.
- **Verzia:** 2.0.0
- **Minimálna verzia Home Assistant:** 2026.12.0
- **Produkčný blueprint:** [`blueprints/automation/yanuhr/open_close_windows.yaml`](blueprints/automation/yanuhr/open_close_windows.yaml)
- **Dokumentácia:** [`docs/open_close_windows.md`](docs/open_close_windows.md)

[![Import blueprintu Monitorovanie okien do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fopen_close_windows.yaml)

Priamy odkaz na import:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/open_close_windows.yaml
```

### Ďalšie produkčné blueprinty

Tieto blueprinty ešte neprešli novým kolom revízie. Pri nich uvádzame iba názov, stručný účel podľa produkčného YAML a odkaz na súbor.

| Názov | Účel | Produkčný blueprint |
| --- | --- | --- |
| Aqara P100 Mailbox Notification | Detekcia aktivity schránky zo senzora Aqara P100 cez Zigbee2MQTT a odoslanie mobilnej notifikácie. | [`aqara_p100_mailbox_notification.yaml`](blueprints/automation/yanuhr/aqara_p100_mailbox_notification.yaml) |
| Kontextové vyhodnocovanie vchodových dverí (V1) | Klasifikácia jedného cyklu vchodových dverí a voliteľné notifikácie podľa typu udalosti. | [`door_context.yaml`](blueprints/automation/yanuhr/door_context.yaml) |
| Monitorovanie stavu smart zámkov | Predchádzajúca alternatíva pre notifikácie zámkov. Nové inštalácie používajú Door & Lock Monitor. | [`door_locks.yaml`](blueprints/automation/yanuhr/door_locks.yaml) |
| Frigate – mobilné notifikácie (eventy) | Mobilné notifikácie pri udalostiach z Frigate podľa kamery, štítku, zóny a závažnosti. | [`frigate_notifications.yaml`](blueprints/automation/yanuhr/frigate_notifications.yaml) |
| Ovládanie zámkov hlasom (priamy príkaz) | Ovládanie zámkov presnými hlasovými príkazmi a následná notifikácia. | [`lock_control_tts.yaml`](blueprints/automation/yanuhr/lock_control_tts.yaml) |
| Monitorovanie dverí | Predchádzajúca alternatíva pre notifikácie dverí. Nové inštalácie používajú Door & Lock Monitor. | [`open_close_doors.yaml`](blueprints/automation/yanuhr/open_close_doors.yaml) |
| Autonómne osvetlenie (FP2 + PIR) | Osvetlenie miestnosti podľa kombinácie senzorov prítomnosti FP2 a PIR. | [`presence-based_light_control.yaml`](blueprints/automation/yanuhr/presence-based_light_control.yaml) |
| Upozornenie na zadymenie | Notifikácie pri detekcii dymu a jeho zániku, voliteľne s alarmovou akciou. | [`smoke_detectors.yaml`](blueprints/automation/yanuhr/smoke_detectors.yaml) |
| Test iOS notifikácií (filter / static A-B-C) | Testovacie odoslanie troch statických notifikácií na overenie zobrazenia na iPhone. | [`test_ios_filter_notifications.yaml`](blueprints/automation/yanuhr/test_ios_filter_notifications.yaml) |
| Testovanie hlásení detektorov dymu | Testovacia simulácia hlásenia zadymenia bez aktivácie reálnych senzorov. | [`test_smoke_notification.yaml`](blueprints/automation/yanuhr/test_smoke_notification.yaml) |
| Hlasové ovládanie roliet (SK) | Hlasové príkazy na otvorenie, zatvorenie alebo nastavenie roliet a TTS odpoveď. | [`voice_shades_control.yaml`](blueprints/automation/yanuhr/voice_shades_control.yaml) |
| Weather Voice Assistant (Slovak - autodetect) | Slovenská hlasová odpoveď o počasí cez aktívny Assist Satellite. | [`voice_weather_sk.yaml`](blueprints/automation/yanuhr/voice_weather_sk.yaml) |
| Zigbee2MQTT Doorbell to Assist Satellites | Prehratie zvonenia na vybraných Assist Satellite zariadeniach po stlačení Zigbee2MQTT tlačidla. | [`z2m_doorbell_assist_satellites.yaml`](blueprints/automation/yanuhr/z2m_doorbell_assist_satellites.yaml) |

## Import do Home Assistant

1. Otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL produkčného YAML súboru z tohto repozitára.

Pre Adaptívne tienenie použite:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/adaptive_shading.yaml
```

Pre Battery Monitor použite:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/battery_life.yaml
```

Pre Automatické riadenie odvlhčovača použite:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/humidity_dehumidifier.yaml
```

Pre Upozornenie na výmenu filtra použite:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/replace_filter_air_purifier.yaml
```

Pre Door & Lock Monitor použite:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/door_lock_monitor.yaml
```

Pre Monitorovanie okien použite:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/open_close_windows.yaml
```

Home Assistant si zapamätá URL, z ktorej bol blueprint importovaný. Pri ďalšej aktualizácii preto znova importujte ten istý produkčný odkaz.

## Verzovanie

Každý zrevidovaný blueprint má vlastné nezávislé verzovanie podľa [Semantic Versioning](https://semver.org/).

Formát Git tagu:

```text
<nazov-blueprintu>-v<major>.<minor>.<patch>
```

Aktuálne vydania zrevidovaných blueprintov:

```text
adaptive-shading-v3.2.1
battery-monitor-v6.1.0
humidity-dehumidifier-v1.1.0
replace-filter-air-purifier-v7.1.0
door-lock-monitor-v2.0.0
window-monitor-v2.0.0
```

Ostatné blueprinty dostanú vlastný tag až po individuálnej revízii.

## Licencia

Repozitár je dostupný pod licenciou MIT. Úplné znenie je v súbore [LICENSE.txt](LICENSE.txt).
