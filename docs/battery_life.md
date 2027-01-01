# Battery Monitor V6.1

Battery Monitor raz denne skontroluje batérie a na iPhone pošle jednu súhrnnú notifikáciu so zariadeniami na nastavenom limite alebo pod ním. Automatizácia nepoužíva helpery, neukladá históriu a neposiela okamžité upozornenia pri zmene stavu batérie.

Táto dokumentácia popisuje produkčnú verziu **6.1.0**.

- Produkčný blueprint: [`blueprints/automation/yanuhr/battery_life.yaml`](../blueprints/automation/yanuhr/battery_life.yaml)
- Minimálna verzia Home Assistant: **2024.10.0**
- Git tag: `battery-monitor-v6.1.0`

## Hlavné funkcie

- Denná kontrola v zvolenom čase, predvolene o 08:00:00.
- Manuálny alebo automatický výber batériových senzorov.
- Inkluzívny limit: hodnota rovná limitu patrí do upozornenia.
- Zoradenie slabých batérií od najnižšej skutočnej hodnoty.
- Jedna kompaktná jednoriadková notifikácia pre iPhone.
- Viacero notifikačných služieb `notify.mobile_app_*`.
- Voliteľný persistentný fallback v Home Assistant.
- Žiadne helpery, história ani predikcia vybíjania.

## Import blueprintu

1. V Home Assistant otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/battery_life.yaml
```

[![Import blueprintu Battery Monitor do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fbattery_life.yaml)

Po importe vytvorte automatizáciu z blueprintu a vyplňte vstupy.

## Režimy monitorovania

### Manuálny režim

Manuálny režim je predvolený. Kontrolujú sa iba entity vybrané vo vstupe **Senzory batérií**.

Tento režim zachováva správanie existujúcich automatizácií z V5: automatizácia sleduje zvolený zoznam a nepridáva ďalšie senzory sama.

Príklad výberu:

```text
sensor.front_door_lock_battery
sensor.living_room_remote_battery
```

### Automatický režim

V automatickom režime automatizácia pri každej dennej kontrole vyhľadá dostupné senzory s triedou `battery` a jednotkou `%`. Nové zariadenie sa zahrnie bez úpravy zoznamu vybraných senzorov.

Senzory napätia a iné nepercentuálne veličiny sa do automatického režimu nezahrnú.

Vstup **Senzory batérií** môže v automatickom režime ostať prázdny.

## Výber batérií a vylúčených entít

Výber prebieha v používateľskom rozhraní Home Assistant. YAML zoznamy ani helpery nie sú potrebné.

- **Senzory batérií** používajú viacnásobný výber entít s filtrom `sensor` a `battery`.
- **Vylúčené senzory batérií** používajú rovnaký filter. Platí len v automatickom režime.

Generický príklad automatického režimu:

| Vstup | Hodnota |
| --- | --- |
| Režim monitorovania | Automatické vyhľadávanie |
| Senzory batérií | ponechané prázdne |
| Vylúčené senzory batérií | `sensor.guest_remote_battery` |

Vylúčená entita sa do dennej kontroly nezahrnie. Ostatné nájdené percentuálne batérie ostávajú sledované.

## Konfiguračné vstupy

Všetky vstupy majú predvolenú hodnotu. V manuálnom režime treba vybrať aspoň jeden senzor batérie.

| Vstup | Predvolená hodnota | Význam |
| --- | --- | --- |
| Režim monitorovania | `manual` | Manuálny výber alebo automatické vyhľadávanie. |
| Senzory batérií | prázdny zoznam | Entity kontrolované v manuálnom režime. |
| Vylúčené senzory batérií | prázdny zoznam | Entity vynechané v automatickom režime. |
| Limit batérie (%) | `20` | Do správy patria batérie s hodnotou nižšou alebo rovnou tomuto limitu. |
| Čas notifikácie | `08:00:00` | Každý deň v tomto čase sa aktuálne stavy vyhodnotia odznova. |
| Notifikačné služby | prázdny zoznam | Názvy služieb, napríklad `notify.mobile_app_phone`. Viac služieb zadajte po riadkoch. |
| Persistent fallback | zapnuté | Ak nie je zadaná mobilná služba, vytvorí notifikáciu v Home Assistant. |
| Max. dĺžka správy | `180` | Pri prekročení sa zobrazia najkritickejšie položky a `+N ďalších`. |

## Denná kontrola a inkluzívny limit

Automatizácia sa spustí raz denne. Vyhodnotí aktuálny stav senzorov, vyfiltruje slabé batérie, zoradí ich a odošle jeden súhrn.

Hodnota `0 %` je platná. Batéria s hodnotou rovnou limitu sa do správy zaradí. Pri limite `20` teda `20 %` ešte patrí medzi slabé batérie a `21 %` už nie.

Ak nie je žiadna slabá batéria, mobilná notifikácia neodíde.

## Zoradenie podľa kritickosti

Slabé batérie sa radia vzostupne podľa skutočnej percentuálnej hodnoty, ešte pred zaokrúhlením na zobrazenie. Najkritickejšia batéria je na začiatku notifikácie.

Pri rovnakej hodnote sa použije stabilné sekundárne zoradenie podľa názvu.

Viacero samostatných batérií jedného zariadenia ostáva ako samostatné položky. Automatizácia ich nezlučuje do jednej hodnoty.

## Kompaktné formátovanie iOS notifikácií

Správa ostáva jednoriadková.

- Uprednostní sa používateľský názov zariadenia.
- Ak názov ešte neobsahuje miestnosť ako samostatný prvok, doplní sa názov miestnosti.
- Názov miestnosti sa neopakuje.
- Pri viacerých senzoroch jedného zariadenia sa použije krátke rozlíšenie.
- Celé technické `entity_id` sa použije iba ako posledná možnosť.

Nadpis pri jednej slabej batérii: `Slabá batéria`  
Nadpis pri viacerých: `Slabé batérie (N)`

Príklad správy:

```text
Vchod – Zámok (12%); Kuchyňa senzor (18%)
```

Ak správa prekročí nastavenú dĺžku, zobrazia sa najkritickejšie položky a na konci `+N ďalších`. Počet v nadpise ostáva počtom všetkých slabých batérií. Pri skrátení najkritickejšieho názvu ostane jeho percentuálna hodnota.

## Persistentný fallback

Ak nie je zadaná žiadna mobilná notifikačná služba a persistentný fallback ostane zapnutý, automatizácia vytvorí notifikáciu v Home Assistant.

Každá inštancia má vlastné stabilné ID odvodené z entity automatizácie. Opakovaná denná kontrola aktualizuje existujúcu notifikáciu tej istej inštancie. Viaceré inštancie si navzájom notifikácie neprepisujú.

Ak používateľ nastaví mobilné služby alebo persistentný fallback vypne, vlastná zastaraná persistentná notifikácia danej inštancie sa odstráni.

Ak už žiadna sledovaná batéria nie je slabá a všetky relevantné hodnoty sú dostupné, vlastná persistentná notifikácia sa tiež odstráni.

Starú legacy notifikáciu s ID `battery_low` môže byť potrebné odstrániť manuálne. Verzia 6.1.0 ju zámerne nemaže, aby nezasiahla do iných automatizácií.

## Nedostupnosť údajov

Hodnoty `unknown`, `unavailable`, nečíselné, `NaN`, nekonečné a hodnoty mimo rozsahu 0–100 % sa nepovažujú za vybitú batériu.

Nedostupnosť senzora sa neinterpretuje ako potvrdenie, že všetky batérie sú v poriadku. V takom prípade sa existujúca persistentná notifikácia neodstráni iba preto, že sa nenašla žiadna platná slabá hodnota.

Ak automatický režim nenájde žiadny percentuálny batériový senzor, výsledok sa tiež nepovažuje za spoľahlivé potvrdenie, že sú všetky batérie v poriadku. Mobilná notifikácia neodíde a persistentná notifikácia sa iba na základe prázdneho výsledku neodstráni.

Ak sú niektoré hodnoty nedostupné a iné platné batérie sú slabé, odošle sa súhrn známych slabých batérií.

## Spätná kompatibilita s V5

Verzia 6.1.0 zachováva pôvodné vstupy a predvolené hodnoty:

- `battery_sensors`
- `threshold` = `20`
- `notification_time` = `08:00:00`
- `notification_services` = prázdny zoznam
- `use_persistent_fallback` = zapnuté
- `max_message_length` = `180`

Predvolený režim je manuálny. Existujúca automatizácia s vybranými senzormi preto po aktualizácii naďalej kontroluje ten istý zoznam.

Nové vstupy `monitoring_mode` a `excluded_battery_sensors` majú predvolené hodnoty a existujúcu konfiguráciu nemenia.

## Aktualizácia existujúcej automatizácie

1. Znova importujte ten istý produkčný odkaz.
2. V Home Assistant znova načítajte automatizácie, alebo reštartujte Home Assistant.
3. Otvorte existujúcu automatizáciu a skontrolujte vstupy.
4. Režim monitorovania ponechajte na **Manuálny výber**, ak chcete zachovať doterajší zoznam senzorov.
5. Ak v Home Assistant ostala stará notifikácia `battery_low`, odstráňte ju manuálne.

Voliteľné prepnutie do automatického režimu:

1. Nastavte **Režim monitorovania** na **Automatické vyhľadávanie**.
2. Vstup **Senzory batérií** môžete ponechať prázdny.
3. Vo vstupe **Vylúčené senzory batérií** vyberte entity, ktoré sa nemajú kontrolovať.
4. Uložte automatizáciu.

Ak Home Assistant pri importe hlási nižšiu verziu, najprv aktualizujte Home Assistant aspoň na 2024.10.0.

## Známe obmedzenia

- Automatický režim zahrnie iba senzory s triedou `battery` a jednotkou presne `%`.
- Manuálny režim kontroluje vybrané entity a sám nevyhľadáva nové zariadenia.
- Automatizácia beží raz denne. Okamžité upozornenie pri zmene batérie neposiela.
- História stavov sa neukladá a vybíjanie sa nepredpovedá.
- Ak chýba identita automatizácie, persistentná notifikácia sa nevytvorí ani neodstráni cez spoločné náhradné ID.
- Legacy notifikácia `battery_low` sa automaticky nemaže.
- Notifikácie vyžadujú správne zadané názvy služieb `notify`.
- Offline regresné testy overujú šablóny blueprintu. Živý beh v Home Assistant táto dokumentácia ako otestovaný neuvádza.

## História zmien

### 6.1.0

Zmeny oproti produkčnej verzii V5:

- Pribudol manuálny a automatický režim monitorovania. Predvolený ostáva manuálny režim.
- Automatický režim pri dennej kontrole vyhľadá percentuálne senzory s triedou `battery` a umožní vybrané entity vylúčiť v používateľskom rozhraní.
- Vstup `battery_sensors` ostal zachovaný a v automatickom režime môže byť prázdny.
- Hodnota `0 %` ostáva platná. Limit je inkluzívny. Neplatné, nedostupné, `NaN` a nekonečné hodnoty sa nepovažujú za vybitú batériu.
- Duplicitné entity sa odstránia pred vyhodnotením. Viaceré batérie jedného zariadenia ostávajú samostatné.
- Slabé batérie sa radia podľa kritickosti, najslabšie ako prvé.
- Kompaktné iOS názvy dopĺňajú miestnosť len vtedy, keď v názve zariadenia nie je ako samostatný prvok.
- Správa dodrží nastavený limit dĺžky aj pri dlhých názvoch a zachová percento najkritickejšej položky.
- Persistentný fallback používa vlastné ID inštancie namiesto spoločného `battery_low`.
- Ak sú všetky relevantné hodnoty dostupné a žiadna batéria nie je slabá, vlastná zastaraná persistentná notifikácia sa odstráni.
- Prázdne automatické vyhľadávanie ani nedostupné údaje sa nepovažujú za potvrdenie, že sú batérie v poriadku.
- Zlyhanie jednej notifikačnej služby nezastaví odoslanie na ostatné služby.
- Minimálna verzia Home Assistant je 2024.10.0.
