# Door & Lock Monitor V2.0.0

Blueprint monitoruje ľubovoľný počet dverí, brán a voliteľných smart zámkov v jednej automatizácii. Každý pár sa spracúva nezávisle a posiela krátke slovenské notifikácie. Zámok nikdy automaticky nezamyká ani neodomyká.

Táto dokumentácia popisuje produkčnú verziu **2.0.0**.

- Produkčný blueprint: [`blueprints/automation/yanuhr/door_lock_monitor.yaml`](../blueprints/automation/yanuhr/door_lock_monitor.yaml)
- Minimálna verzia Home Assistant: **2026.12.0**
- Git tag: `door-lock-monitor-v2.0.0`

Jedna inštancia automatizácie pokrýva všetky nakonfigurované páry. Ďalšie dvere sa pridávajú do toho istého vstupu `door_config`, nie ďalšou automatizáciou.

## Hlavné funkcie

- Event-driven monitorovanie bez helperov, externých skriptov a periodického pollingu.
- Štruktúrovaný zoznam párov: názov, kontaktný senzor a voliteľný smart zámok.
- Samostatný kontaktný senzor dverí, garáže alebo brány. Senzor nemusí mať `device_class` `door`.
- Voliteľný smart zámok pri každom páre.
- Krátke zoskupenie súvisiacich zmien jedného páru.
- Voliteľné okno voľného prechodu po odomknutí, platné iba pre ten istý pár.
- Okamžité upozornenie na zaseknutie zámku.
- Voliteľné upozornenie až na potvrdenú nedostupnosť.
- Slovenské notifikácie vhodné pre iOS.

## Predchádzajúce alternatívy

Tento blueprint funkčne nahrádza samostatné monitorovanie V1 aj staršie oddelené blueprinty. Pôvodné súbory ostávajú v repozitári kvôli spätnej kompatibilite:

- [`blueprints/automation/yanuhr/door_locks.yaml`](../blueprints/automation/yanuhr/door_locks.yaml) – predchádzajúca alternatíva pre notifikácie zámkov
- [`blueprints/automation/yanuhr/open_close_doors.yaml`](../blueprints/automation/yanuhr/open_close_doors.yaml) – predchádzajúca alternatíva pre notifikácie dverí

Nové inštalácie používajte Door & Lock Monitor V2.0.0. Existujúce automatizácie V1.0.1 alebo starších blueprintov môžu ostať, kým ich neprevediete.

## Import blueprintu

1. V Home Assistant otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/door_lock_monitor.yaml
```

[![Import blueprintu Door & Lock Monitor do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fdoor_lock_monitor.yaml)

Po importe vytvorte automatizáciu z blueprintu a vyplňte vstupy.

Ak Home Assistant pri importe hlási nižšiu verziu, najprv aktualizujte Home Assistant aspoň na **2026.12.0**.

## Konfigurácia

Povinné sú aspoň jeden pár v `door_config` a aspoň jedna notifikačná služba. Zámok pri páre je voliteľný.

| Vstup | Predvolená hodnota | Význam |
| --- | --- | --- |
| Dvere, brány a zámky (`door_config`) | prázdny zoznam | Štruktúrovaný zoznam párov. Každý pár má názov, senzor dverí a voliteľný zámok. |
| Notifikačné služby | prázdne | Každú službu, napríklad `notify.mobile_app_iphone`, zadajte na nový riadok. Služby sú spoločné pre všetky páry. |
| Okno zoskupenia udalostí | `10` s | Krátke čakanie pred spoločnou notifikáciou. `0` zoskupovanie vypne. |
| Okno voľného prechodu | `5` min | Po odomknutí potlačí bežné otvorenia a zatvorenia iba toho istého páru. `0` funkcionalitu vypne. |
| Upozorňovať na nedostupnosť | vypnuté | Ak je zapnuté, krátky výpadok sa ignoruje. |
| Potvrdenie nedostupnosti | `120` s | Nedostupnosť sa oznámi až keď trvá aspoň tento čas. |

### Štruktúra `door_config`

Vstup je objektový selektor s viacerými položkami. V editore pridáte riadok pre každé dvere alebo bránu.

| Pole páru | Povinné | Význam |
| --- | --- | --- |
| Názov dverí alebo brány | áno | Názov použitý v notifikáciách, napríklad `Záhradná brána`. |
| Senzor dverí | áno | Jeden `binary_sensor`. `on` znamená otvorené, `off` zatvorené. Výber nie je obmedzený iba na triedu `door`. |
| Smart zámok | nie | Najviac jeden `lock` pre daný pár. Ak ostane prázdny, sledujú sa iba dvere alebo brána. |

Príklad YAML vstupov automatizácie:

```yaml
door_config:
  - name: Záhradná brána
    door_sensor: binary_sensor.garden_gate
    lock_entity: lock.garden_gate
  - name: Garážová brána
    door_sensor: binary_sensor.garage_gate
  - name: Vchodové dvere
    door_sensor: binary_sensor.front_door
    lock_entity: lock.front_door
notification_services:
  - notify.mobile_app_iphone
```

Každý senzor a každý zámok má patriť iba jednému páru. Ak je ten istý senzor alebo zámok uvedený vo viacerých pároch, automatizácia takú udalosť neoznámi.

## Migrácia z V1.0.1

Vstupy V1 a V2 nie sú zameniteľné. Existujúcu automatizáciu V1.0.1 preto neupravujte na mieste.

1. Aktualizujte Home Assistant aspoň na 2026.12.0.
2. Znova importujte produkčný Door & Lock Monitor. Import prepíše blueprint na V2.0.0.
3. Vytvorte **jednu novú** automatizáciu z tohto blueprintu.
4. Do `door_config` preneste každý doterajší pár: názov, senzor dverí a prípadný zámok z pôvodných automatizácií V1.
5. Skopírujte spoločné notifikačné služby, okná zoskupenia, voľného prechodu a nastavenie nedostupnosti.
6. Novú automatizáciu zapnite a overte jednu bežnú zmenu dverí.
7. Pôvodné samostatné automatizácie V1 vypnite alebo zmažte, aby tá istá udalosť neposlala dve notifikácie.

Rovnaký postup platí aj pri prechode zo starších blueprintov `door_locks.yaml` a `open_close_doors.yaml`.

## Dvere a brány bez zámku

Ak pár nemá zámok, automatizácia hlási skutočné otvorenie a zatvorenie podľa udalosti senzora.

- `off` → `on` oznámi otvorenie.
- `on` → `off` oznámi zatvorenie.
- Zmena samotných atribútov notifikáciu nespustí.
- Zoskupovanie so zámkom ani okno voľného prechodu sa pre tento pár nepoužijú.

Príklady:

- `Záhradná brána: otvorené.`
- `Garážová brána: zatvorené.`

## Dvere so zámkom

Automatizácia vyhodnotí kombináciu aktuálneho stavu dverí a zámku toho istého páru.

- Zatvorené a zamknuté → `Dvere: zatvorené a zamknuté.`
- Zatvorené a odomknuté → `Dvere: zatvorené, ale odomknuté.`
- Otvorené a odomknuté → `Dvere: otvorené a odomknuté.`
- Otvorené a zamknuté → upozornenie na nesúlad stavov.

`unknown` a `unavailable` sa nikdy nepovažujú za zatvorené dvere ani za zamknutý zámok. Ak jedna entita nie je spoľahlivá, notifikácia uvedie iba to, čo je známe.

Relevantné stavy zámku sú `locked`, `unlocked`, `jammed` a `unavailable`. Stavy `open`, `opening`, `locking`, `unlocking` a `unknown` sa ako samostatné udalosti ignorujú. Fyzické otvorenie sa zisťuje dverovým senzorom.

Návrat z `open` alebo `opening` do `unlocked` sa nepovažuje za nové fyzické odomknutie.

Udalosť jedného páru nemení rozhodnutie iného páru. Odomknutie vchodových dverí nepotlačí otvorenie záhradnej brány.

## Zoskupenie udalostí

Predvolené okno je 10 sekúnd. Hodnota `0` zoskupovanie vypne.

- Odomknutie počká krátky interval a potom oznámi výsledný stav dverí a zámku toho istého páru.
- Zatvorenie a následné zamknutie v tom istom okne pošle jednu spoločnú notifikáciu.
- Zaseknutie sa oznámi okamžite, bez čakania na zoskupenie.

Ak nie je možné jednoducho potvrdiť, že inú notifikáciu už odošle relevantná udalosť zámku, automatizácia uprednostní odoslanie platnej správy. Občasná duplicita je prijateľnejšia ako strata oznámenia.

## Voľný prechod po odomknutí

Po skutočnom odomknutí sa odošle úvodná notifikácia. Od tohto potvrdeného odomknutia sa počas nasledujúcich minút bežné otvorenia a zatvorenia toho istého páru nehlásia. Pri aktívnom okne voľného prechodu preto stačí spoločná notifikácia z udalosti odomknutia, aj keď sa dvere otvoria ešte počas `group_seconds`.

- Ďalší pohyb dverí toto obdobie nepredlžuje.
- Po uplynutí intervalu sa bežné notifikácie obnovia. Samotné uplynutie notifikáciu nevytvorí.
- Zamknutie obdobie ukončí okamžite.
- Nové skutočné odomknutie môže začať nové obdobie.
- Nesúlad otvorených dverí a zamknutého zámku, zaseknutie a potvrdená nedostupnosť sa nepotláčajú.
- Okno jedného páru neplatí pre ostatné páry.

Okno sa odhaduje zo stavu zámku a jeho `last_changed`. Tento čas nie je presná história fyzických odomknutí, najmä po reštarte, obnove dostupnosti alebo prechode cez ignorované stavy.

## Nedostupnosť a reštart

- Krátkodobá nedostupnosť sa ignoruje. Čakanie sa ukončí hneď, ako sa dostupnosť obnoví alebo sa zmení kontinuita výpadku.
- Pri zapnutých upozorneniach sa oznámi až potvrdená nedostupnosť. Po uplynutí limitu sa znova overí aktuálny stav aj `last_changed` konkrétnej entity.
- Obnova dostupnosti sa hlási ako obnova, nie ako otvorenie, zatvorenie, zamknutie alebo odomknutie.
- Po krátkom výpadku bez upozornenia sa zbytočná recovery notifikácia neposiela.
- Reštart Home Assistant ani reload nevytvárajú falošné notifikácie o pohybe.
- Nedostupnosť jednej entity neblokuje monitorovanie ostatných entít a párov.
- Manuálne spustenie bez triggera nevyvolá falošnú udalosť.

## Aktualizácia blueprintu

1. Znova importujte ten istý produkčný odkaz.
2. V Home Assistant znova načítajte automatizácie, alebo reštartujte Home Assistant.
3. Otvorte existujúcu automatizáciu V2 a skontrolujte vstupy.

Aktualizácia z V1.0.1 nie je iba opätovný import. Postupujte podľa časti Migrácia z V1.0.1.

## Známe obmedzenia

- Blueprint zámok neovláda.
- Automatizácia počúva udalosť `state_changed` pre celý Home Assistant a až potom v podmienke zahodí cudzie entity a zmeny samotných atribútov. Trigger `state` nevie prijať zoznam entít zo šablóny. Účelové triggery `door.opened` a `door.closed` vyžadujú `device_class` `door`, preto by vynechali brány bez tejto triedy. Zoznam `entity_id` v `event_data` nie je filter typu „ktorákoľvek z týchto entít“. Pri veľkom počte zmien stavov preto automatizácia spracuje viac udalostí, než koľko nakoniec oznámi.
- `last_changed` zámku nie je spoľahlivá história odomknutí.
- Po reštarte môže `last_changed` vyzerať ako novšia zmena a na krátky čas ovplyvní okno voľného prechodu.
- Pri neobvyklej sekvencii môže vzniknúť duplicitná notifikácia. Prednosť má odoslanie platnej správy.
- Jedna automatizácia môže mať najviac 20 súbežných behov. Pri bežnom počte dverí to stačí, pri hromadnej zmene mnohých entít naraz môže Home Assistant ďalší beh odmietnuť.
- Regresné testy vyhodnocujú šablóny rendererom Home Assistant Core 2026.12.0 a overujú aj skutočný payload `state_changed` s objektmi `State`. Neoverujú doručenie notifikácie na telefón. Živý beh v testovacom Home Assistant došiel k volaniu notifikačnej služby, ale služba `notify.mobile_app_phone` v tom prostredí neexistovala.

## História zmien

### 2.0.0

- Jedna automatizácia monitoruje ľubovoľný počet dverí, brán a voliteľných zámkov.
- Nový štruktúrovaný vstup `door_config` nahrádza samostatné vstupy názvu, senzora a zámku.
- Páry sa spracúvajú nezávisle, vrátane zoskupenia, voľného prechodu a nedostupnosti.
- Minimálna verzia Home Assistant je 2026.12.0.
- Migrácia z V1.0.1 vyžaduje novú automatizáciu a vypnutie pôvodných samostatných automatizácií.

### 1.0.1

- Okno voľného prechodu potláča bežné udalosti dverí už od potvrdeného odomknutia, nie až po uplynutí `group_seconds`.
- Typické odomknutie a následné otvorenie dverí znova pošle jednu spoločnú notifikáciu.
- Pri vypnutom okne voľného prechodu a `group_seconds = 0` sa bežné udalosti dverí naďalej hlásia.

### 1.0.0

- Nový spoločný monitor dverí, brán a voliteľného zámku.
- Zoskupenie typického zatvorenia so zamknutím a krátke čakanie po odomknutí.
- Voliteľné okno voľného prechodu.
- Samostatné hlásenie zaseknutia, nesúladu a potvrdenej nedostupnosti.
- Pôvodné blueprinty `door_locks.yaml` a `open_close_doors.yaml` ostávajú dostupné ako predchádzajúce alternatívy.
