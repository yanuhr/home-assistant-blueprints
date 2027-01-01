# Automatické riadenie odvlhčovača V1.1.0

Blueprint riadi jeden odvlhčovač podľa jedného senzora relatívnej vlhkosti. Pri vysokej vlhkosti zariadenie zapne, pri nízkej ho vypne. Medzi dvoma prahmi ostane aktuálny stav. Jedna inštancia automatizácie patrí jednej miestnosti.

Táto dokumentácia popisuje produkčnú verziu **1.1.0**.

- Produkčný blueprint: [`blueprints/automation/yanuhr/humidity_dehumidifier.yaml`](../blueprints/automation/yanuhr/humidity_dehumidifier.yaml)
- Minimálna verzia Home Assistant: **2024.10.0**
- Git tag: `humidity-dehumidifier-v1.1.0`

## Hlavné funkcie

- Event-driven riadenie bez helperov, externých skriptov a periodického pollingu.
- Dvojprahová hysterézia so samostatnou hranicou na zapnutie a vypnutie.
- Zachovanie aktuálneho stavu v neutrálnom pásme vrátane hraničných hodnôt.
- Rešpektovanie ručného ovládania počas nepretržitého behu.
- Opätovné vyhodnotenie po štarte Home Assistant, reloade automatizácií, manuálnom spustení a obnove dostupnosti entít.
- Kontrola aktuálnej vlhkosti a stavu zariadenia tesne pred odoslaním príkazu.
- Žiadne redundantné príkazy, ak je odvlhčovač už v požadovanom stave.

## Import blueprintu

1. V Home Assistant otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/humidity_dehumidifier.yaml
```

[![Import blueprintu odvlhčovača do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fhumidity_dehumidifier.yaml)

Po importe vytvorte automatizáciu z blueprintu a vyplňte vstupy.

## Konfigurácia

Povinné sú senzor vlhkosti a switch odvlhčovača. Prahy majú predvolené hodnoty.

| Vstup | Predvolená hodnota | Význam |
| --- | --- | --- |
| Senzor relatívnej vlhkosti | — | Entita `sensor` s triedou `humidity`. |
| Odvlhčovač (switch) | — | Entita `switch`. Používajú sa iba `switch.turn_on` a `switch.turn_off`. |
| Horná hranica vlhkosti (zapnutie) | `50` % | Odvlhčovač sa zapne až keď vlhkosť stúpne **nad** túto hodnotu. |
| Dolná hranica vlhkosti (vypnutie) | `40` % | Odvlhčovač sa vypne až keď vlhkosť klesne **pod** túto hodnotu. |

Dolná hranica musí byť ostro menšia ako horná. Ak sú hodnoty rovnaké alebo obrátené, automatizácia nevykoná žiadnu akciu.

Existujúce automatizácie môžu ostať s pôvodnými vstupmi:

- `humidity_sensor`
- `dehumidifier_switch`
- `humidity_high`
- `humidity_low`

Uložené hodnoty týchto vstupov ostávajú platné.

## Riadiaca logika

Automatizácia rozhoduje podľa aktuálnej vlhkosti a aktuálneho stavu switchu.

- Vlhkosť **nad** hornou hranicou a odvlhčovač `off` → zapnutie.
- Vlhkosť **pod** dolnou hranicou a odvlhčovač `on` → vypnutie.
- Vlhkosť medzi hranicami vrátane hraničných hodnôt → stav sa nemení.
- Ak je zariadenie už v požadovanom stave, ďalší rovnaký príkaz sa neodošle.

Hraničná hodnota sama osebe zariadenie neprepne. Pri predvolených prahoch sa zapnutie vykoná až pri vlhkosti vyššej ako 50 % a vypnutie až pri vlhkosti nižšej ako 40 %.

Tesne pred odoslaním príkazu sa znova overí aktuálna vlhkosť aj stav switchu. Ak sa medzitým zmenili tak, že príkaz už nie je potrebný, akcia sa zruší.

## Hysterézia

Dve rôzne hranice vytvárajú neutrálne pásmo. Pri predvolených hodnotách je to 40 % až 50 % vrátane.

- Po zapnutí ostane odvlhčovač zapnutý, kým vlhkosť neklesne pod dolnú hranicu.
- Po vypnutí ostane vypnutý, kým vlhkosť nestúpne nad hornú hranicu.
- Krátky pohyb okolo jednej hranice preto zariadenie neprepína tam a späť.

Zmena hodnoty vlhkosti v neutrálnom pásme automatizáciu spustí, ale príkaz nevydá.

## Manuálne ovládanie

Počas nepretržitého behu sa ručný zásah rešpektuje až do ďalšieho prekročenia prahu.

- Ak pri vysokej vlhkosti odvlhčovač ručne vypnete, ostane vypnutý, kým vlhkosť najprv neklesne na hornú hranicu alebo pod ňu a potom ju znova neprekročí.
- Ak pri nízkej vlhkosti odvlhčovač ručne zapnete, ostane zapnutý, kým vlhkosť najprv nestúpne na dolnú hranicu alebo nad ňu a potom pod ňu znova neklesne.
- Bežné manuálne prepnutie už existujúceho switchu automatickú korekciu polohy nespustí.

Manuálne spustenie automatizácie vyhodnotí aktuálnu vlhkosť a zariadenie rovnako ako inicializácia.

## Reštart, reload a dostupnosť entít

Po štarte Home Assistant alebo reloade automatizácií sa stav vyhodnotí znova podľa aktuálnej vlhkosti a stavu zariadenia.

- Pri vysokej vlhkosti a vypnutom odvlhčovači sa zariadenie zapne.
- Pri nízkej vlhkosti a zapnutom odvlhčovači sa zariadenie vypne.
- Pri neutrálnej vlhkosti ostane aktuálny stav.
- Ak je zariadenie už v požadovanom stave, zbytočný príkaz sa neodošle.

Ak entity pri štarte ešte nie sú dostupné, automatizácia počká. Keď sa senzor vráti z neplatnej hodnoty na platnú vlhkosť, stav sa vyhodnotí znova. Rovnako sa vyhodnotí, keď sa switch vráti z `unavailable` alebo `unknown`, alebo keď sa prvýkrát zaregistruje v stave `on` alebo `off`.

Po reštarte sa nerekonštruuje predchádzajúci ručný zásah. Prednosť má aktuálna vlhkosť a aktuálny stav zariadenia.

Nedostupná, nečíselná, NaN, nekonečná alebo mimo rozsahu 0–100 % vlhkosť sa nepovažuje za 0 %. V takom prípade sa nevykoná žiadna akcia a odvlhčovač ostane v poslednom stave.

## Aktualizácia blueprintu

1. Znova importujte ten istý produkčný odkaz.
2. V Home Assistant znova načítajte automatizácie, alebo reštartujte Home Assistant.
3. Otvorte existujúcu automatizáciu a skontrolujte vstupy.

Ak Home Assistant pri importe hlási nižšiu verziu, najprv aktualizujte Home Assistant aspoň na 2024.10.0.

## Známe obmedzenia

- Jedna automatizácia riadi jeden switch podľa jedného senzora vlhkosti.
- Blueprint ovláda iba doménu `switch`.
- Oneskorená odozva zariadenia sa nečaká. Neskoré zapnutie alebo vypnutie sa bez histórie nedá odlíšiť od ručného zásahu.
- Zlyhaný príkaz sa neopakuje v slučke. Ďalší pokus vznikne až pri ďalšom prekročení prahu, reštarte, reloade alebo obnove dostupnosti.
- Bez helperov sa po reštarte neobnoví interná história ručného ovládania.
- Offline regresné testy overujú šablóny blueprintu. Živý beh v Home Assistant táto dokumentácia ako otestovaný neuvádza.

## História zmien

### 1.1.0

- Samostatné prahové triggery nahradil jeden state trigger na zmenu hodnoty vlhkosti.
- Zmeny samotných atribútov senzora automatizáciu nespúšťajú.
- Pred odoslaním príkazu sa znova overí aktuálna vlhkosť a stav zariadenia.
- Režim automatizácie je `queued`, aby sa ďalšia relevantná zmena nestratila počas behu.
- Manuálne ovládanie počas behu ostáva zachované až do ďalšieho prekročenia prahu.
- Po reštarte, reloade, manuálnom spustení, obnove dostupnosti alebo prvej registrácii switchu sa stav vyhodnotí podľa aktuálnych hodnôt.
- Zachované ostali pôvodné vstupy aj predvolené prahy 50 % a 40 %.
