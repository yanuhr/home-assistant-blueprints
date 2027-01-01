# Door & Lock Monitor V1.0.1

Blueprint monitoruje jedny dvere alebo bránu a najviac jeden voliteľný smart zámok. Posiela krátke slovenské notifikácie. Zámok nikdy automaticky nezamyká ani neodomyká.

Táto dokumentácia popisuje produkčnú verziu **1.0.1**.

- Produkčný blueprint: [`blueprints/automation/yanuhr/door_lock_monitor.yaml`](../blueprints/automation/yanuhr/door_lock_monitor.yaml)
- Minimálna verzia Home Assistant: **2024.10.0**
- Git tag: `door-lock-monitor-v1.0.1`

Jedna inštancia automatizácie patrí jedným fyzickým dverám alebo bráne. Ďalšie dvere vyžadujú ďalšiu inštanciu.

## Hlavné funkcie

- Event-driven monitorovanie bez helperov, externých skriptov a periodického pollingu.
- Samostatný kontaktný senzor dverí, garáže alebo brány.
- Voliteľný smart zámok. Konfigurácia pripúšťa najviac jeden zámok.
- Krátke zoskupenie súvisiacich zmien dverí a zámku.
- Voliteľné okno voľného prechodu po odomknutí.
- Okamžité upozornenie na zaseknutie zámku.
- Voliteľné upozornenie až na potvrdenú nedostupnosť.
- Slovenské notifikácie vhodné pre iOS.

## Predchádzajúce alternatívy

Tento blueprint funkčne nahrádza staršie samostatné monitorovanie. Pôvodné súbory ostávajú v repozitári kvôli spätnej kompatibilite:

- [`blueprints/automation/yanuhr/door_locks.yaml`](../blueprints/automation/yanuhr/door_locks.yaml) – predchádzajúca alternatíva pre notifikácie zámkov
- [`blueprints/automation/yanuhr/open_close_doors.yaml`](../blueprints/automation/yanuhr/open_close_doors.yaml) – predchádzajúca alternatíva pre notifikácie dverí

Nové inštalácie používajte Door & Lock Monitor. Existujúce automatizácie zo starších blueprintov môžu ostať, kým ich neprevediete.

## Import blueprintu

1. V Home Assistant otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/door_lock_monitor.yaml
```

[![Import blueprintu Door & Lock Monitor do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fdoor_lock_monitor.yaml)

Po importe vytvorte automatizáciu z blueprintu a vyplňte vstupy.

## Konfigurácia

Povinné sú názov, senzor dverí a aspoň jedna notifikačná služba. Zámok je voliteľný.

| Vstup | Predvolená hodnota | Význam |
| --- | --- | --- |
| Názov dverí alebo brány | — | Názov použitý v notifikáciách. |
| Senzor dverí | — | `binary_sensor`. `on` znamená otvorené, `off` zatvorené. Výber nie je obmedzený iba na triedu `door`, aby bolo možné použiť aj kontaktné senzory brán. |
| Smart zámok | prázdne | Najviac jeden `lock`. Ak ostane prázdny, sledujú sa iba dvere alebo brána. |
| Notifikačné služby | prázdne | Každú službu, napríklad `notify.mobile_app_iphone`, zadajte na nový riadok. |
| Okno zoskupenia udalostí | `10` s | Krátke čakanie pred spoločnou notifikáciou. `0` zoskupovanie vypne. |
| Okno voľného prechodu | `5` min | Po odomknutí potlačí bežné otvorenia a zatvorenia. `0` funkcionalitu vypne. |
| Upozorňovať na nedostupnosť | vypnuté | Ak je zapnuté, krátky výpadok sa ignoruje. |
| Potvrdenie nedostupnosti | `120` s | Nedostupnosť sa oznámi až keď trvá aspoň tento čas. |

## Dvere a brány bez zámku

Ak zámok nie je nakonfigurovaný, automatizácia hlási skutočné otvorenie a zatvorenie podľa udalosti senzora.

- `off` → `on` oznámi otvorenie.
- `on` → `off` oznámi zatvorenie.
- Zmena samotných atribútov notifikáciu nespustí.
- Zoskupovanie so zámkom ani okno voľného prechodu sa nepoužijú.

Príklady:

- `Záhradná brána: otvorené.`
- `Garážová brána: zatvorené.`

## Dvere so zámkom

Automatizácia vyhodnotí kombináciu aktuálneho stavu dverí a zámku.

- Zatvorené a zamknuté → `Dvere: zatvorené a zamknuté.`
- Zatvorené a odomknuté → `Dvere: zatvorené, ale odomknuté.`
- Otvorené a odomknuté → `Dvere: otvorené a odomknuté.`
- Otvorené a zamknuté → upozornenie na nesúlad stavov.

`unknown` a `unavailable` sa nikdy nepovažujú za zatvorené dvere ani za zamknutý zámok. Ak jedna entita nie je spoľahlivá, notifikácia uvedie iba to, čo je známe.

Relevantné stavy zámku sú `locked`, `unlocked`, `jammed` a `unavailable`. Stavy `open`, `opening`, `locking`, `unlocking` a `unknown` sa ako samostatné udalosti ignorujú. Fyzické otvorenie sa zisťuje dverovým senzorom.

Návrat z `open` alebo `opening` do `unlocked` sa nepovažuje za nové fyzické odomknutie.

## Zoskupenie udalostí

Predvolené okno je 10 sekúnd. Hodnota `0` zoskupovanie vypne.

- Odomknutie počká krátky interval a potom oznámi výsledný stav dverí a zámku.
- Zatvorenie a následné zamknutie v tom istom okne pošle jednu spoločnú notifikáciu.
- Zaseknutie sa oznámi okamžite, bez čakania na zoskupenie.

Ak nie je možné jednoducho potvrdiť, že inú notifikáciu už odošle relevantná udalosť zámku, automatizácia uprednostní odoslanie platnej správy. Občasná duplicita je prijateľnejšia ako strata oznámenia.

## Voľný prechod po odomknutí

Po skutočnom odomknutí sa odošle úvodná notifikácia. Od tohto potvrdeného odomknutia sa počas nasledujúcich minút bežné otvorenia a zatvorenia nehlásia. Pri aktívnom okne voľného prechodu preto stačí spoločná notifikácia z udalosti odomknutia, aj keď sa dvere otvoria ešte počas `group_seconds`.

- Ďalší pohyb dverí toto obdobie nepredlžuje.
- Po uplynutí intervalu sa bežné notifikácie obnovia. Samotné uplynutie notifikáciu nevytvorí.
- Zamknutie obdobie ukončí okamžite.
- Nové skutočné odomknutie môže začať nové obdobie.
- Nesúlad otvorených dverí a zamknutého zámku, zaseknutie a potvrdená nedostupnosť sa nepotláčajú.

Okno sa odhaduje zo stavu zámku a jeho `last_changed`. Tento čas nie je presná história fyzických odomknutí, najmä po reštarte, obnove dostupnosti alebo prechode cez ignorované stavy.

## Nedostupnosť a reštart

- Krátkodobá nedostupnosť sa ignoruje.
- Pri zapnutých upozorneniach sa oznámi až potvrdená nedostupnosť.
- Obnova dostupnosti sa hlási ako obnova, nie ako otvorenie, zatvorenie, zamknutie alebo odomknutie.
- Po krátkom výpadku bez upozornenia sa zbytočná recovery notifikácia neposiela.
- Reštart Home Assistant ani reload nevytvárajú falošné notifikácie o pohybe.
- Nedostupnosť jednej entity neblokuje monitorovanie druhej.
- Manuálne spustenie bez triggera nevyvolá falošnú udalosť.

## Aktualizácia blueprintu

1. Znova importujte ten istý produkčný odkaz.
2. V Home Assistant znova načítajte automatizácie, alebo reštartujte Home Assistant.
3. Otvorte existujúcu automatizáciu a skontrolujte vstupy.

Ak Home Assistant pri importe hlási nižšiu verziu, najprv aktualizujte Home Assistant aspoň na 2024.10.0.

## Známe obmedzenia

- Jedna automatizácia sleduje jedny dvere alebo bránu a najviac jeden zámok.
- Blueprint zámok neovláda.
- `last_changed` zámku nie je spoľahlivá história odomknutí.
- Po reštarte môže `last_changed` vyzerať ako novšia zmena a na krátky čas ovplyvní okno voľného prechodu.
- Pri neobvyklej sekvencii môže vzniknúť duplicitná notifikácia. Prednosť má odoslanie platnej správy.
- Offline regresné testy overujú šablóny blueprintu. Živý beh v Home Assistant táto dokumentácia ako otestovaný neuvádza.

## História zmien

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
