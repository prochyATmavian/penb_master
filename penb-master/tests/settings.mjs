import assert from "node:assert/strict";
import test from "node:test";
import { AccountSettings, editableProject, sourceLocked } from "../frontend/account.js";
import { requestMessage } from "../frontend/request-error.js";

test("Výpadek služby zobrazí doporučení podle druhu požadavku bez kódu",()=>{
  for (const status of [0,400,401,403,404,409,413,422,429,500,502,503,504]) {
    const message=requestMessage(status,"HTTP "+status);
    assert.doesNotMatch(message,/\bHTTP|\b[45]\d\d\b/);
  }
  assert.match(requestMessage(502,"Bad Gateway"),/za chvíli/);
  assert.match(requestMessage(502,null,true),/zda se změna uložila/);
  assert.equal(requestMessage(422,"Doplňte jméno."),"Doplňte jméno.");
});

test("Dokumenty lze měnit jen u rozpracovaného projektu před zpracováním",()=>{
  assert.equal(editableProject({},"upload"),true);
  assert.equal(editableProject({},"analysis_failed"),true);
  for (const state of [{completed:true},{archived_at:"včera"},{in_progress:true}]) {
    assert.equal(editableProject(state,"upload"),false);
  }
  assert.equal(editableProject({},"questions"),false);
  assert.equal(sourceLocked({studio_from_intake:true}),true);
  assert.equal(sourceLocked({studio_intake_topics:["heating"]}),true);
});

test("Starší odpověď nepřepíše otevřenou sekci a volitelné souhlasy zůstanou vypnuté",async()=>{
  let finish;
  const delayed=new Promise(resolve=>{finish=resolve;});
  const account={...AccountSettings.data(),...AccountSettings.methods,user:{admin:false},
    $refs:{panel:{}},version:"2026-12-14.2",portalApi:path=>path==="/auth/profile"?delayed:{}};
  const old=account.load("profile");
  await account.load("privacy");
  finish({name:"Jana"});
  await old;
  assert.equal(account.profile,null);
  assert.deepEqual(account.privacy,{version:account.version,acknowledged:false,development:false,thesis:false,sunio_mailing:false});
  assert.equal(account.section,"privacy");
});
