# Adaptívne tienenie V3.2.1

Adaptívne tienenie ovláda rolety vo viacerých miestnostiach podľa jedného spoločného senzora osvetlenia. Cez deň rolety zaťahuje a vyťahuje podľa potvrdeného svetla. Večer ich zatiahne až po potvrdenej tme, nie podľa pevného času. Ak je v miestnosti otvorené okno, roleta ostane hore a automatizácia môže poslať súhrnnú notifikáciu.

Táto dokumentácia popisuje produkčnú verziu **3.2.1**.

- Produkčný blueprint: [`blueprints/automation/yanuhr/adaptive_shading.yaml`](../blueprints/automation/yanuhr/adaptive_shading.yaml)
- Minimálna verzia Home Assistant: **2025.7.0**
- Git tag: `adaptive-shading-v3.2.1`

## Hlavné funkcie

- Jedna automatizácia pre viac miestností a jeden zdieľaný lux senzor.
- Denné ovládanie podľa hysterézie: iná hranica na zatiahnutie a iná na vytiahnutie.
- Časové potvrdenie osvetlenia, aby krátky mrak alebo záblesk rolety nerozhýbal.
- Oddelené denné a večerné potvrdenie tmy.
- Spoločný odstup medzi opačnými automatickými pohybmi. Večerné zatiahnutie je z cooldownu vyňaté.
- Rešpektovanie ručného ovládania roliet počas nepretržitého behu.
- Večerné okno odvodené od západu slnka. Samotný čas ani západ rolety nezatiahnu.
- Po reštarte alebo zmene konfigurácie sa večerné zatiahnutie dokončí podľa aktuálnych stavov.
- V noci sa rolety automaticky nevyťahujú.
- Voliteľný binárny senzor okna. Otvorené okno zablokuje zatiahnutie danej rolety.
- Dvojfázové súhrnné notifikácie otvorených okien.
- Po zatvorení okna sa čakajúca roleta zatiahne až po krátkom potvrdení.
- Konfigurácia miestností cez štruktúrované používateľské rozhranie.
- Žiadne helpery.

## Import blueprintu

1. V Home Assistant otvorte **Nastavenia → Automatizácie a scény → Blueprinty**.
2. Zvoľte **Importovať blueprint**.
3. Vložte URL:

```text
https://github.com/yanuhr/home-assistant-blueprints/blob/main/blueprints/automation/yanuhr/adaptive_shading.yaml
```

[![Import blueprintu Adaptívne tienenie do Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyanuhr%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fyanuhr%2Fadaptive_shading.yaml)

Po importe vytvorte automatizáciu z blueprintu a vyplňte vstupy.

## Spoločný senzor osvetlenia

Vyberte jeden senzor osvetlenia s triedou `illuminance`. Tento senzor riadi všetky miestnosti v danej automatizácii.

Príklad:

```text
sensor.outdoor_illuminance
```

Senzor má hlásiť číselnú hodnotu v luxoch. Ak je senzor nedostupný alebo hodnota nie je číslo, automatizácia to nepovažuje za tmu a nové automatické pohyby podľa svetla nespúšťa.

Ak potrebujete rôzne svetelné podmienky pre rôzne časti domu, vytvorte samostatnú automatizáciu z toho istého blueprintu s iným lux senzorom.

## Miestnosti, rolety a senzory okien

Vstup **Konfigurácia miestností** používa štruktúrovaný výber. Miestnosti pridávate a odoberáte v používateľskom rozhraní Home Assistant.

Pre každú miestnosť vyplňte:

| Pole | Povinné | Význam |
| --- | --- | --- |
| Názov miestnosti | áno | Zobrazí sa v zozname a v notifikáciách. |
| Roleta | áno | Jedna entita z domény `cover`. |
| Senzor okna | nie | Jedna entita z domény `binary_sensor`. |

Senzor okna:

- `on` znamená otvorené okno,
- `off` znamená zatvorené okno.

Ak senzor okna nevyberiete, roleta sa ovláda bez ohľadu na stav okna.

Generický príklad konfigurácie:

| Názov miestnosti | Roleta | Senzor okna |
| --- | --- | --- |
| Obývacia izba | `cover.living_room` | `binary_sensor.living_room_window` |
| Spálňa | `cover.bedroom` | `binary_sensor.bedroom_window` |
| Kuchyňa | `cover.kitchen` | ponechané prázdne |

Existujúce automatizácie môžu naďalej používať pôvodný zoznam objektov s kľúčmi `name`, `cover` a `window_sensor`.

## Konfiguračné vstupy

Povinné bez predvolenej hodnoty sú spoločný senzor osvetlenia a konfigurácia miestností. Ostatné vstupy majú predvolené hodnoty.

| Vstup | Predvolená hodnota | Význam |
| --- | --- | --- |
| Senzor osvetlenia (spoločný) | — | Lux senzor pre všetky miestnosti. |
| Ranný čas spustenia | `07:30:00` | Od tohto času sa obnoví denné adaptívne ovládanie. |
| Notifikačné služby | prázdny zoznam | Názvy služieb, napríklad `notify.mobile_app_phone`. Viac služieb zadajte po riadkoch. |
| Konfigurácia miestností | — | Zoznam miestností, roliet a voliteľných senzorov okien. |
| Hranica zatiahnutia | `600` lx | Rolety sa zatiahnu až po potvrdenom poklese pod túto hodnotu. |
| Hranica vytiahnutia | `800` lx | Rolety sa vytiahnu až po potvrdenom náraste nad túto hodnotu. |
| Potvrdenie nízkeho osvetlenia | 15 minút | Denné potvrdenie. Ako dlho musí ostať svetlo pod hranicou zatiahnutia. |
| Potvrdenie vysokého osvetlenia | 15 minút | Ako dlho musí ostať svetlo nad hranicou vytiahnutia. |
| Minimálny interval opačného pohybu | 30 minút | Najkratší čas medzi automatickým pohybom v opačnom smere. |
| Potvrdenie večernej tmy | 5 minút | Večerné potvrdenie tmy pred zatiahnutím. Vstup `night_dark_confirm`. |
| Začiatok večerného okna pred západom slnka | 2 hodiny | Predstih, v ktorom sa začne večerný kontext. |
| Hranica predbežného upozornenia | `800` lx | Vo večernom okne spustí predbežnú notifikáciu po potvrdenom poklese. |
| Potvrdenie predbežného upozornenia | 3 minúty | Ako dlho musí ostať svetlo pod hranicou predbežného upozornenia. |
| Minimálny odstup finálnej notifikácie | 5 minút | Finálna správa neodíde skôr ako tento čas po predbežnom upozornení. |
| Potvrdenie zatvorenia okna večer | 30 sekúnd | Čakajúca roleta sa zatiahne až po nepretržitom zatvorení okna. |
| Diagnostické logovanie | vypnuté | Zapisuje stručné záznamy do logbooku. |

Hranica zatiahnutia musí ostať nižšia ako hranica vytiahnutia. Ak zadáte opačne alebo rovnaké hodnoty, automatizácia použije predvolených 600 lx a 800 lx.

## Režimy ADAPTIVE a NIGHT

Automatizácia pracuje v dvoch režimoch.

### ADAPTIVE

Platí od ranného času spustenia až do večerného prechodu do nočného režimu. V tomto režime sa rolety riadia potvrdeným osvetlením.

- Po potvrdenej tme sa rolety zatiahnu, ak to dovolí okno a aktuálny stav rolety.
- Po potvrdenom svetle sa rolety vytiahnu.
- Vo večernom okne, kým ešte nie je potvrdená večerná tma, ostáva denné ovládanie. Ak sa znova rozvidnie, rolety sa môžu vytiahnuť.

### NIGHT

Vznikne až po potvrdenej večernej tme vo večernom okne. Do ranného času potom platí:

- automatické vytiahnutie je zablokované,
- rolety sa pri rozvidnení samy neotvoria,
- ak bolo okno otvorené, roleta ostane čakať na zatvorenie okna.

Pred ranným časom spustenia automatizácia po štarte Home Assistant začína v režime NIGHT. Od ranného času začína v režime ADAPTIVE.

## Hysterézia, potvrdenie a cooldown

Hranice 600 lx a 800 lx vytvárajú pásmo, v ktorom sa už zvolený svetelný stav nemení. Krátky pohyb okolo jednej hranice preto rolety neprepína tam a späť.

Cez deň zatiahnutie alebo vytiahnutie nastane až vtedy, keď osvetlenie ostane za príslušnou hranicou po celý čas potvrdenia. Predvolene je to 15 minút. Ak sa svetlo medzitým vráti, časovač sa vynuluje.

Večerné zatiahnutie používa rovnaký dôkaz nepretržitej tmy, ale samostatný čas potvrdenia. Predvolene 5 minút. Ak je pri začiatku večerného okna tma už potvrdená dostatočne dlho, ďalší celý interval sa nečaká.

Po automatickom pohybe jedným smerom musí pred opačným automatickým pohybom uplynúť cooldown. Predvolene 30 minút. Cooldown je spoločný pre celú automatizáciu. Večerné zatiahnutie má z cooldownu výnimku.

## Manuálne ovládanie roliet

Automatizácia rešpektuje aktuálny stav rolety.

- Ak je roleta už v cieľovom stave, znova ju neposiela.
- Ak cez deň po zatiahnutí roletu ručne vytiahnete, ostane hore, kým nenastane nová potvrdená zmena svetelnej fázy.
- Ak počas nepretržitého behu v noci roletu ručne vytiahnete, automatizácia ju znova nezatiahne.
- Roleta v stave `unknown` alebo `unavailable` sa automaticky nepohne.
- Po reštarte počas tmy nie je možné spoľahlivo rozpoznať predchádzajúci ručný zásah. Vtedy má prednosť požadovaný večerný stav.

## Večerné zatiahnutie podľa osvetlenia

Večerné okno začína pred západom slnka, predvolene 2 hodiny vopred, a trvá do ranného času. Začiatok okna sám osebe rolety nezatiahne.

Večerné zatiahnutie nastane až keď:

1. beží večerné okno,
2. osvetlenie ostalo pod hranicou zatiahnutia po dobu večerného potvrdenia, predvolene 5 minút,
3. prípadná predbežná notifikácia otvorených okien už odišla, alebo nebola potrebná.

Až potom automatizácia prejde do režimu NIGHT a zatiahne rolety v miestnostiach so zatvoreným oknom, alebo v miestnostiach bez senzora okna.

Ak sa počas večerného okna ešte pred nočným režimom znova potvrdí vysoké osvetlenie, rolety sa môžu vytiahnuť.

## Notifikácie otvorených okien

Notifikácie odídu iba vtedy, keď je zadaná aspoň jedna notifikačná služba a niektorá roleta nie je zatvorená pri otvorenom okne.

### Predbežná notifikácia

Vo večernom okne po potvrdenom poklese pod hranicu predbežného upozornenia, predvolene 800 lx na 3 minúty, odíde jedna súhrnná správa so zoznamom miestností.

Nadpis: `Večerné tienenie: otvorené okná`

Text upozorní, že rolety sa večer v uvedených miestnostiach nezatiahnu, kým ostane okno otvorené.

### Finálna notifikácia

Po prechode do NIGHT, po krátkom čakaní na pohyb roliet a po minimálnom odstupe od predbežnej správy, odíde jedna súhrnná správa. Obsahuje miestnosti, v ktorých roleta ostala hore kvôli stále otvorenému oknu.

Ak medzitým okno zatvoríte a roleta sa stihne zatiahnuť, miestnosť sa vo finálnej správe neuvedie. Ak roletu medzitým ručne vytiahnete, ale okno je zatvorené, miestnosť sa ako zablokovaná oknom tiež neuvedie.

Ak sú všetky okná zatvorené, notifikácia neodíde.

Zlyhanie jednej notifikačnej služby nezastaví odoslanie na ostatné služby ani večerné zatiahnutie ostatných roliet.

## Keď sa okno neskôr zatvorí

Ak večer ostala roleta hore kvôli otvorenému oknu, automatizácia si ju zapamätá ako čakajúcu.

Po zatvorení okna počká predvolene 30 sekúnd nepretržitého stavu `off`. Potom roletu zatiahne, ak je stále v režime NIGHT a roleta sa medzitým nezatvorila.

Ak sa okno počas tohto čakania znova otvorí, roleta ostane čakať. Príkaz na zatiahnutie sa odošle až keď je okno pri odoslaní stále zatvorené.

Cez deň samotné zatvorenie okna roletu nezatiahne. Cez deň rozhoduje osvetlenie.

## Výpadok senzorov a reštart Home Assistant

**Lux senzor.** Nedostupná alebo nečíselná hodnota sa nepovažuje za tmu. Časovače potvrdenia sa vynulujú a nové pohyby podľa svetla sa nespustia.

**Senzor okna.** Stav iný ako `off`, vrátane `unavailable`, sa nepovažuje za zatvorené okno. Roleta sa pri požiadavke na zatvorené okno nezatiahne.

**Slnko.** Ak Home Assistant nemá údaj o najbližšom západe, večerné okno sa neodvodí. Výpadok slnka sám osebe neukončí režim NIGHT.

**Reštart cez deň.** Automatizácia znova načíta aktuálne svetlo a stavy roliet. Rolety hneď neprepína do opačnej polohy.

**Reštart vo večernej tme alebo v noci.** Ochrana `skip_restart_close` už nie je súčasťou blueprintu. Automatizácia začne nové potvrdenie tmy a po jeho splnení dokončí večerné zatiahnutie. Už zatvorená roleta nedostane zbytočný príkaz. Ak je okno otvorené, roleta ostane hore a po zatvorení okna sa zatiahne.

**Reštart alebo zmena konfigurácie počas stmievania.** Ak sa automatizácia znova načíta skôr, ako stihla rolety zatiahnuť, večerný cyklus sa nevynechá. Po novom potvrdení tmy sa zatiahnutie dokončí.

**Reštart pred ranným časom.** Automatické vytiahnutie ostáva zablokované.

**Reštart pred obnovením lux senzora alebo údaja o slnku.** Automatizácia počká, kým sú tieto údaje dostupné, a až potom pokračuje v bežnej logike.

Po reštarte sa neobnovujú interné časovače potvrdenia, cooldown ani príznaky už odoslaných notifikácií. Ďalšie správanie vychádza z aktuálneho času, svetla a stavov zariadení. Pri reštarte počas tmy má prednosť dokončenie večerného zatiahnutia.

## Kompatibilita s existujúcou konfiguráciou

Verzia 3.2.1 zachováva pôvodné vstupy:

- `lux_sensor`
- `morning_trigger_time`
- `notification_services`
- `room_config`

Konfigurácia miestností ostáva zoznamom objektov s poľami `name`, `cover` a voliteľným `window_sensor`. Existujúcu automatizáciu preto možno aktualizovať bez prepisovania týchto vstupov.

Vstup `dark_confirm` ostáva pre denné ovládanie vrátane uloženej hodnoty. Nový vstup `night_dark_confirm` má predvolených 5 minút.

Voliteľný senzor okna môže ostať nevyplnený. Prázdna hodnota sa správa rovnako ako chýbajúci senzor.

## Aktualizácia blueprintu

1. Znova importujte ten istý produkčný odkaz.
2. V Home Assistant znova načítajte automatizácie, alebo reštartujte Home Assistant.
3. Otvorte existujúcu automatizáciu a skontrolujte vstupy.
4. Miestnosti môžete po aktualizácii upraviť v štruktúrovanom formulári.

Ak Home Assistant pri importe hlási nižšiu verziu, najprv aktualizujte Home Assistant aspoň na 2025.7.0.

## Známe obmedzenia

- Jedna automatizácia používa jeden spoločný lux senzor pre všetky svoje miestnosti.
- Stav okna sa vyhodnocuje iba pri nakonfigurovanom binárnom senzore so stavmi `on` a `off`.
- Interný behový stav sa po reštarte neobnoví z helperov, pretože helpery blueprint nepoužíva.
- Po reštarte sa časovač tmy začne odznova. Kvôli strate rozpracovaného časovača sa však večerný cyklus nevynechá.
- Pri reštarte počas tmy sa môže výnimočne zatiahnuť aj roleta, ktorú používateľ predtým ručne vytiahol.
- V režime NIGHT sa rolety automaticky nevyťahujú, ani keď sa vonku rozvidnie.
- Počas nepretržitého behu ostane ručne vytiahnutá roleta v noci hore.
- Bez helperov nie je možné garantovať, že sa notifikácia po reštarte nezopakuje.
- Notifikácie vyžadujú správne zadané názvy služieb `notify`.
- Offline regresné testy overujú šablóny blueprintu. Živý beh v Home Assistant táto dokumentácia ako otestovaný neuvádza.

## História zmien

### 3.2.1

- Denné a večerné potvrdenie tmy je oddelené. Denný vstup `dark_confirm` ostáva, predvolene 15 minút.
- Pribudol vstup `night_dark_confirm` s predvolenou hodnotou 5 minút.
- Mechanizmus `skip_restart_close` bol odstránený.
- Po reštarte alebo zmene konfigurácie sa večerné zatiahnutie dokončí podľa aktuálnych stavov.
- Počas nepretržitého behu ostáva rešpektované ručné vytiahnutie rolety.
- Pri reštarte počas tmy má prednosť dokončenie večerného zatiahnutia.
- Večerné zatiahnutie má výnimku z cooldownu.

### 3.2.0

- Konfigurácia miestností používa štruktúrovaný výber s poľami pre názov, roletu a voliteľný senzor okna.
- Miestnosti možno pridávať a odoberať v používateľskom rozhraní Home Assistant.
- Zachované ostali pôvodné ID vstupov aj formát zoznamu miestností.
- Minimálna verzia Home Assistant je 2025.7.0 kvôli štruktúrovanému výberu objektov.
- Voliteľný senzor okna sa korektne správa aj keď pole ostane prázdne.
