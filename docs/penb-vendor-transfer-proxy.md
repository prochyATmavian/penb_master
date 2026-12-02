# Pracovní náhrada ISO 13789 z dokumentace Energie

Účel: pokračovat ve vývoji s dohledatelnými dílčími vztahy výrobce; úplnou
kontrolu normy odložit jako TODO, bez označení neověřené metody za normově přijatou.

Zdrojem je již uložená nápověda Energie2026.11
`validation/penb/kcad-current-2026-10-21/help-text.json`, položka107 (měrný
tepelný tok) a111 (redukční činitel), a přiložená příručka, strany27–28.
Původní distribuční URL a verze jsou v `source-registry.json` téže složky.
Nejde o extrakci proprietárního kódu, čerstvý srovnávací běh programu ani
úplný text normy; primární zdroj vzorců je zde distribuovaná nápověda výrobce.

Samostatný `backend/penb_vendor_transfer.py` přebírá explicitní měrné toky
Hd (přímo ven), Hg (zeminou), Hiu (interiér–nevytápěný prostor), Hue
(nevytápěný prostor–ven). Pro bezkapacitní sériovou síť bez zisků počítá:

```
b = Hue / (Hiu + Hue)
Hu = Hiu * b
H = Hd + Hg + Hu
```

První a poslední vztah jsou výslovně popsané ve dvou uvedených položkách
nápovědy; prostřední je přenos přes dvě vazby v sérii. Nezaměňuje se
tepelný tok [W] s měrným tokem [W/K] a redukce b se nepoužije podruhé.
Příklad Hiu=50 a Hue=150 W/K dává ekvivalentní Hu=37,5 W/K.

API: `POST /api/penb/vendor-transfer-proxy`; MCP:
`calculate_penb_vendor_transfer_proxy`, schéma v `get_penb_schema.vendor_transfer_proxy`.
Provenance vstupních toků je povinná; chybějící oba toky se nenahradí b=0,5.

TODO zůstává úplný výpočet všech dílčích toků, sezonní upravené Hg pro
časovou konstantu, rozhraní fyzického odporu podlahy/virtuální vrstvy a české
volby podle ověřeného textu normy. Tyto vztahy nelze z uvedených dvou položek
poctivě vyvodit. Měsíční komponenta dál vyžaduje doložené sezonní Hg jako
explicitní vstup; nová náhrada je nevymýšlí. Hodinový solver není změněn.

Normové zkoušky ISO52016 ověřují potřebu tepla budovy; cyklování TČ
ověřuje převod tepla na elektřinu. Při dodání3kWh a COP3 je v bezztrátovém
limitu spotřeba1kWh; současná diagnostická interpretace cyklování vrací0,5kWh
kvůli druhému časovému krácení. Jde o neuzavřený výklad v naší implementaci,
ne o doloženou chybu normy; diagnostika zůstává oddělena od produkční větve.
