# Výslovný inventář kapacity a zemní balíčky

Použij pouze pro odborně připravené úplné operandy této vybrané metody.
Nejde o automatické odvození skladby nebo prostorového rozdělení suterénu.

1. Načti aktuální pracovní schéma a zavolej
   `preview_penb_working_calculation(include_explicit_operand_contexts=true)`.
   Bez ročního řešiče získáš skutečné role, zóny, fyzické plochy a jejich
   `source_model_sha256`; prázdná schématová pole nejsou známé vlastnosti.
2. Úplný `internal_mass_inventories_by_role` patří do skupiny `zones`,
   `ground_property_packages_by_role` do `boundaries`, vždy ve
   `value.calculation` příjmu `record_penb_inputs(engine='custom')`.
   Role jsou `actual`, `classification`, `requirement`; pro referenci
   použij její vlastní zdrojové operandy po transformaci U/R/C.
3. Každá část hmoty má právě jednoho vlastníka; žádná hmota se nepřičítá
   současně do agregátu a samostatných uzlů. Balíček zeminy samostatně
   zachovává fyzické Rf a efektivní Rc, skutečné plochy, všechny měsíce
   a doložené prostorové přiřazení. Celek suterénu nepřejmenuj na stěnu.
4. Po změně geometrie, zdrojového SHA, počasí nebo kalendáře připrav nový
   odpovídající kontext; starému balíčku nepřepisuj SHA, aby prošel.
   Z kontextu se vyjímá jen vlastní balíček a nečíselná revizní hlavička
   `zone.source_basis.locator`; ostatní operandy zůstávají vázané.
5. Při pracovním run zachovej stejný `include_explicit_operand_contexts`
   i přesný preview hash. Pipeline následně spotřebuje zaznamenané údaje
   standardní cestou. Zkontroluj skutečný výsledek a přejímku dokumentu.

Tato nová explicitní zemní cesta zatím nepřijímá nenulové vratné systémové
zisky, předehřívací zásobník ani delegovaný previous-surface/partition-cut
výpočet; neobcházej odmítnutí změnou názvu nebo kopírováním referenčního
balíčku. Běžná dříve přijatá větev bez těchto nových voleb zůstává samostatná.

Správné jednotky, bilance a spotřeba operandů nejsou nezávislou přejímkou
celé normové metody. Použité nové volby proto ponechávají konkrétní
výpočtový blocker `explicit_internal_mass_method` nebo
`explicit_ground_package_method`, dokud není doplněno příslušné ověření;
nejde o chybějící fakturu nebo podpis vlastníka budovy.
