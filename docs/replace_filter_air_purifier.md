# Upozornenie na výmenu filtra V7.1.0

Blueprint sleduje vybrané `binary_sensor` entity filtrov čističiek vzduchu. Keď senzor hlási potrebu výmeny, pošle upozornenie. Denná kontrola obsahuje súhrn všetkých aktuálne aktívnych filtrov. Okamžitá notifikácia obsahuje iba filter, ktorého senzor práve prešiel z `off` na `on`.

Táto dokumentácia popisuje produkčnú verziu **7.1.0**.

- Produkčný blueprint: [`blueprints/automation/yanuhr/replace_filter_air_purifier.yaml`](../blueprints/automation/yanuhr/replace_filter_air_purifier.yaml)
- Minimálna verzia Home Assistant: **2024.10.0**
- Git tag: `replace-filter-air-purifier-v7.1.0`

## Hlavné funkcie

- Manuálny výber `binary_sensor` entít. Automatické vyhľadávanie podľa názvov sa nepoužíva.
- Denný súhrn všetkých filtrov, ktoré práve hlásia potrebu výmeny.
- Okamžitá notifikácia iba o konkrétnom filtri po prechode `off` → `on`.
- Pred odoslaním okamžitej notifikácie sa znova overí, že tento senzor je stále `on`.
- Formát `ios_compact` ako jeden riadok a voliteľný `detailed` zoznam.
- Persistentný fallback v Home Assistant, ak nie je nastavená mobilná služba.
- Názov čističky sa berie primárne z `fan` entity na tom istom zariadení.
- Žiadne helpery, história ani periodický polling.

## Import blueprintu

1. V Home Assistant otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/replace_filter_air_purifier.yaml
```

[![Import blueprintu výmeny filtra do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Freplace_filter_air_purifier.yaml)

Po importe vytvorte automatizáciu z blueprintu a vyplňte vstupy.

## Konfigurácia

Povinný je zoznam senzorov filtra. Ostatné vstupy majú predvolené hodnoty.

| Vstup | Predvolená hodnota | Význam |
| --- | --- | --- |
| Senzory filtra | — | Vybrané entity `binary_sensor`. `on` znamená potrebu výmeny. |
| Notifikačné služby | prázdny zoznam | Názvy služieb, napríklad `notify.mobile_app_phone`. Viac služieb zadajte po riadkoch. |
| Persistent fallback | zapnuté | Ak nie je nastavená mobilná služba, vytvorí notifikáciu v Home Assistant. |
| Čas dennej notifikácie | `08:00:00` | Každý deň v tomto čase sa odošle súhrn aktívnych filtrov. |
| Okamžitá notifikácia pri OFF→ON | zapnuté | Pri prechode konkrétneho senzora na `on` pošle upozornenie iba o tomto filtri. |
| Názov notifikácie | `Výmena filtra` | Titulok správy. Pri viacerých filtroch sa doplní počet. |
| Formát správy | `ios_compact` | `ios_compact` je jeden riadok. `detailed` je viacriadkový zoznam. |
| Max dĺžka správy | `140` | Platí iba pre `ios_compact`. |
| Max položiek v správe | `10` | Najvyšší počet zobrazených filtrov v súhrne. |
| Debug | vypnuté | Voliteľná diagnostická persistentná notifikácia. |

Existujúce automatizácie môžu ostať s pôvodnými vstupmi:

- `filter_sensors`
- `notification_services`
- `use_persistent_fallback`
- `notification_time`
- `immediate_notification`
- `title`
- `message_format`
- `max_message_length`
- `max_list_items`
- `debug`

Uložené hodnoty týchto vstupov ostávajú platné.

## Denná a okamžitá notifikácia

**Denná kontrola** a **manuálne spustenie** pošlú jeden súhrn všetkých filtrov, ktoré sú práve `on`. Ak nie je aktívny žiadny filter, správa sa neodošle.

**Okamžitá notifikácia** sa odošle iba pri zapnutom `immediate_notification` a iba po prechode konkrétneho senzora z `off` na `on`. Správa obsahuje iba tento filter, nie celý zoznam. Pri každom ďalšom aktivovanom senzore sa znova neposiela súhrn všetkých aktívnych filtrov.

Tesne pred odoslaním každej okamžitej notifikácie sa znova overí, že daný senzor je stále `on`. Ak sa medzitým vypol, upozornenie sa neodošle.

Pri vypnutom `immediate_notification` ostávajú iba plánované denné upozornenia a manuálne spustenie.

Reštart Home Assistant automaticky neposiela mobilné notifikácie. Obnovenie dostupnosti senzora do `on` nespúšťa okamžité upozornenie. Okamžitá správa vzniká iba pri pôvodnom prechode `off` → `on`.

## Formátovanie

Položky sa zoraďujú podľa názvu. Duplicitné entity sa pred vyhodnotením odstránia.

Názov čističky sa skladá v tomto poradí:

1. `friendly_name` entity `fan` na tom istom zariadení
2. používateľský názov zariadenia
3. názov zariadenia
4. `friendly_name` senzora
5. `entity_id`

Miestnosť sa pridá iba vtedy, keď ešte nie je súčasťou názvu. Ak má jedno zariadenie viac filtrov, názvy sa odlíšia.

**ios_compact** je jeden riadok. Pri jednom filtri má tvar `Výmena filtra: Názov`. Pri viacerých filtroch má tvar `Vymeň filtre (N): Názov; Názov`. Limit `max_message_length` sa uplatní iba tu. Ak sa správa nezmestí, zobrazí sa čo najviac celých položiek a doplní sa `+N ďalších`. Pri veľmi dlhom názve sa skráti názov, ale ostane použiteľný údaj o filtri a počte.

**detailed** je viacriadkový. Pri jednom filtri má tvar `Názov: Vymeň filter.` Pri viacerých filtroch uvedie zoznam s odrážkami. Tento formát sa obmedzuje iba cez `max_list_items`. Nezobrazené položky sa uvedú ako `… a ďalších N`.

## Persistent fallback

Ak nie je nastavená žiadna mobilná služba a fallback je zapnutý, súhrn sa uloží ako persistentná notifikácia v Home Assistant.

Každá inštancia automatizácie má vlastné `notification_id` odvodené od `this.entity_id`. Spoločné fallback ID sa nevytvára. Legacy notifikácia `filter_replace` sa automaticky nemaže, pretože môže patriť inej inštancii.

Persistentná notifikácia obsahuje súhrn všetkých známych filtrov vyžadujúcich výmenu. Vytvoriť alebo aktualizovať ju môže denná kontrola a manuálne spustenie. Prechod `off` → `on` ju môže vytvoriť iba pri zapnutom `immediate_notification`.

Ak sú nastavené mobilné služby alebo je fallback vypnutý, vlastná zastaraná persistentná notifikácia sa odstráni. Toto čistenie nezávisí od dostupnosti senzorov.

## Nedostupné senzory

Stav `unknown` alebo `unavailable` sa nepovažuje za potrebu výmeny ani za úspešnú výmenu filtra.

Prázdny zoznam senzorov sa nepovažuje za potvrdenie, že všetky filtre sú v poriadku.

Ak niektorý sledovaný senzor nie je dostupný, automatizácia neodstráni persistentnú notifikáciu s tvrdením, že všetky filtre boli vymenené.

## Čiastočná a úplná výmena filtrov

**Čiastočná výmena.** Keď sa jeden filter vymení a iné ešte ostávajú aktívne, prechod do `off` nevytvorí novú notifikáciu. Existujúci súhrn sa aktualizuje až pri najbližšej dennej kontrole alebo pri manuálnom spustení.

**Úplná výmena.** Ak všetky sledované senzory spoľahlivo hlásia `off`, automatizácia odstráni vlastnú persistentnú notifikáciu. Nové mobilné upozornenie sa pri výmene neposiela.

Obnovenie dostupnosti senzora do `off` môže spustiť rovnaké čistenie. Nové upozornenie pri tom nevznikne.

## Aktualizácia blueprintu

1. Znova importujte ten istý produkčný odkaz.
2. V Home Assistant znova načítajte automatizácie, alebo reštartujte Home Assistant.
3. Otvorte existujúcu automatizáciu a skontrolujte vstupy.

Ak Home Assistant pri importe hlási nižšiu verziu, najprv aktualizujte Home Assistant aspoň na 2024.10.0.

Po aktualizácii z verzie V6 môže v Home Assistant ostať stará persistentná notifikácia `filter_replace`. Túto legacy notifikáciu automatizácia zámerne nemaže.

## Známe obmedzenia

- Jedna automatizácia sleduje iba ručne vybrané senzory.
- Bez helperov sa pri čiastočnej výmene súhrn neaktualizuje okamžite.
- Ak pri výmene ostane niektorý senzor nedostupný, stará persistentná notifikácia ostane, kým nebude možné spoľahlivo potvrdiť stav všetkých filtrov alebo kým sa fallback nevypne.
- Ak má zariadenie viac `fan` entít, použije sa prvá nájdená.
- Offline regresné testy overujú šablóny blueprintu. Živý beh v Home Assistant táto dokumentácia ako otestovaný neuvádza.

## História zmien

### 7.1.0

- Okamžitá notifikácia obsahuje iba konkrétny filter, ktorý prešiel z `off` na `on`.
- Pred odoslaním okamžitej notifikácie sa znova overí aktuálny stav senzora.
- Persistentné notifikácie majú ID podľa inštancie automatizácie.
- Prechod do `off` nevytvára novú notifikáciu. Pri úplnej výmene sa vlastná persistentná notifikácia odstráni.
- Pri čiastočnej výmene sa súhrn aktualizuje až pri najbližšej dennej kontrole.
- `unknown` a `unavailable` sa neberú ako potreba výmeny ani ako úspešná výmena.
- `max_message_length` platí iba pre `ios_compact`. Detailed formát obmedzuje `max_list_items`.
- Zachované ostali pôvodné vstupy aj predvolené hodnoty.
