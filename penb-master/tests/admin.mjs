import assert from "node:assert/strict";
import test from "node:test";

globalThis.window={addEventListener(){}};
const {AdminBoard,loginState,projectPhase}=await import("../frontend/admin.js");
const {FeedbackBoard}=await import("../frontend/pilot.js?v=10");

test("Přihlášení rozlišuje dřívější přístup, neznámou historii a nový účet",()=>{
  assert.equal(loginState({prior:"unknown",logins:0}),"unknown");
  assert.equal(loginState({prior:"confirmed",logins:0}),"yes");
  assert.equal(loginState({prior:null,logins:0}),"no");
  assert.equal(loginState({prior:"unknown",logins:1}),"yes");
  const users=[{name:"Jiří Nový",login:"a@example.invalid",logins:1},{name:"Jiří",login:"b@example.invalid"}];
  assert.deepEqual(AdminBoard.computed.visible.call({users,filter:"yes",search:"jiri"}),[users[0]]);
  assert.deepEqual(AdminBoard.computed.visible.call({users,filter:"",search:" B@EXAMPLE "}),[users[1]]);
});

test("Při rychlém přepnutí účtu starší odpověď nepřepíše seznam projektů",async()=>{
  let release;
  const first=new Promise(resolve=>{release=resolve;});
  const board={...AdminBoard.data(),...AdminBoard.methods,
    portalApi:path=>path.endsWith("/1/projects")?first:[{name:"Druhý",archived:true}]};
  const pending=board.details({id:1});
  const row={id:2};
  await board.details(row);
  release([{name:"První"}]);
  await pending;
  assert.equal(board.selected,2);
  assert.equal(board.projects[0].name,"Druhý");
  assert.equal(row.archived,1);
  assert.equal(row.projects,1);
  assert.equal(projectPhase({phase:"manual_draft"}),"Rozpracované ruční zadání");
  assert.equal(projectPhase({phase:"analysis_failed",cancelled:true}),"Rozbor zastaven");
});

test("Hlášení i počty stavů se filtrují podle účtu bez smíchání se stejným jménem a demem",()=>{
  const items=[{name:"Test",login:"a",status:"new",kind:"bug"},{name:"Test",login:"b",status:"new",kind:"idea"},
    {login:null,status:"new"},{login:"a",status:"done",kind:"idea"}];
  const reports=FeedbackBoard.computed.reports.call({items,author:"a"});
  assert.equal(FeedbackBoard.methods.count.call({reports},"new"),1);
  assert.deepEqual(FeedbackBoard.computed.visible.call({reports,kind:"idea",status:""}),[items[3]]);
  assert.equal(FeedbackBoard.computed.reports.call({items}).length,4);
});
