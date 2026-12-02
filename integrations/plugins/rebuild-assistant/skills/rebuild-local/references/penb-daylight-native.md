# Denní světlo ze skutečné geometrie

Použij při požadavku odvodit hodinové FDS z budovy, nikoli pouze převzít
hotové faktory. Načti `get_penb_daylight_schema` a
`get_penb_daylight_geometry(project_id, expected_revision)`; schéma je
autoritativní pro aktuální parametry.

1. Zkontroluj skutečné fyzické buňky, příčky, otvory, střechu a sever.
   Optická geometrie obnovuje příčky uvnitř sloučené tepelné zóny, odečítá
   otvory ze stěn a páruje fyzickou stěnu pouze jednou. Úplnost zdrojových
   příček se musí doložit; samotný uzavřený tepelný objem ji nedokazuje.
2. Přiřaď každé vrácené ploše a otvoru doložený viditelný materiál.
   Odrazivost RGB a vnitřní propustnost materiálu Radiance glass jsou jiné
   veličiny než Uw, Ug či solární g. Nezaměň výrobkovou světelnou propustnost
   za vnitřní propustnost bez správného převodu. Fotometrie celého otvoru
   musí zahrnovat skutečné rámy/znečištění nebo doloženou ekvivalentní
   reprezentaci. Dvě souběžná skla nevytvářejí správný rám.
3. Dolož skutečný bod regulace, pracovní rovinu a prostorovou použitelnost
   každé rovnoměrně řízené oblasti. Více odlišných oblastí v jedné tepelné
   zóně zadej přes `regions` s půdorysy a podlažím; jejich neprotínající se
   plochy musí přesně pokrýt skutečnou podlahu. Neměň kvůli osvětlení
   tepelné zónování. Bod musí ležet uvnitř své oblasti a skutečné buňky
   pod skutečnou střechou. Každá oblast má vlastní bod; výchozí střed kvádru
   ani horní meze půdorysu nenahrazují tyto podklady.
4. Připrav všechny použité geometrické/fotometrické stavy fasády a jejich
   úplný8760 kalendář, zdroj řízení clon, FDC a skutečné provozní doby
   tD/tN před FD/FO/FC. Zbytek hodiny je vypnutí. Nepřidávej druhý násobitel
   stínění ani měsíční FD,R do hodinové řady. Reflexe terénu je samostatný
   viditelný vstup; známé okolí a clony patří do skutečných polygonů.
5. Spusť `prepare_penb_daylight`, sleduj `get_job` do dokončení a stáhni
   `configuration.json`, `preparation.json`, vstup a manifest přes
   `/api/projects/{id}/penb/daylight/files/{job_id}/{filename}`.
   Příprava neukládá změnu budovy. Návrh konfigurace se použije běžným
   PENB příjmem/náhledem; nemění lidská potvrzení.
6. Ověř source hash, úplnost8760, skutečnou vnitřní osvětlenost a FDS/FDC
   hodnocené i referenční budovy. Nová větev používá skutečné lokální
   Radiance procesy, společné klima MPO a výslovný F9 výklad relativní
   expozice. Referenční nevyjmenovaná viditelná fotometrie/řízení se dědí
   podle přílohy1(2), odděleně od předepsaných Uw/g a příkonů svítidel.
   Fotometrický požadavek čidla nesnižuje podíl osvětlené plochy FCA.
7. Změna fyzické geometrie, severu či konkrétního profilu vyžaduje novou
   přípravu; nestačí otisk celého katalogového souboru ani přepsání hashe.
   Zdrojové kontrolní součty neověřují pravost podkladu ani fyzikální
   přesnost metody; komponentní kontrola není přejímka celého PENB.

Výpočet zachovává14 difuzních soumrakových hodin MPO pomocí výslovného
difuzního modelu. Nevymýšlí sluneční výšku a nemaže kladnou osvětlenost.
Klimatická horizontální osvětlenost je nezávislá zdrojová okrajová podmínka,
nikoli cílová energie z jiného programu.
