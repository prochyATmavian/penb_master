// Keep raw HTTP codes in diagnostics, not in instructions to users.
export function requestMessage(status, detail, writing=false) {
  if (status >= 500 || !status) {
    const cause = !status ? "Spojení se serverem se přerušilo."
      : status===504 ? "Odpověď serveru trvá příliš dlouho." : "Služba je dočasně nedostupná.";
    return cause + (writing
      ? " Než akci zopakujete, zkontrolujte, zda se změna uložila."
      : " Zkuste to za chvíli znovu.");
  }
  if (typeof detail==="string" && detail.trim() && !/\b(?:HTTP\s*)?[45]\d\d\b/i.test(detail)) return detail;
  return ({
    400:"Zkontrolujte zadané údaje a zkuste to znovu.",
    401:"Přihlášení vypršelo. Přihlaste se znovu.",
    403:"K této akci nemáte přístup. Zkontrolujte, pod kterým účtem jste přihlášení.",
    404:"Požadovaná položka už není dostupná.",
    409:"Údaje se mezitím změnily. Načtěte je znovu.",
    413:"Soubor je příliš velký. Zkuste menší soubor.",
    422:"Zkontrolujte vyplněné údaje a zkuste to znovu.",
    429:"Příliš mnoho pokusů. Zkuste to za chvíli znovu.",
  })[status] || "Akci se nepodařilo dokončit. Zkuste to prosím znovu.";
}
