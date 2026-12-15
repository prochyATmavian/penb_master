import assert from "node:assert/strict";
import test from "node:test";

globalThis.window={addEventListener(){}};
const {AdminBoard,UserHistory,loginState,projectPhase,approvalState}=await import("../frontend/admin.js");
const {FeedbackBoard}=await import("../frontend/pilot.js?v=11");

test("Odkaz z upozornění otevře i starší hlášení až po načtení všech stránek",async t=>{
  const calls=[];
  const button={focus(){calls.push("focus");},scrollIntoView(){calls.push("scroll");}};
  const old=Object.getOwnPropertyDescriptors(globalThis);
  for(const [key,value] of Object.entries({
    location:{hash:"#hlaseni-2",pathname:"/",search:"?prehled=hlaseni"},
    history:{replaceState(a,b,url){calls.push(url);}},
    document:{getElementById(id){calls.push(id);return button;}},
  })){
    Object.defineProperty(globalThis,key,{configurable:true,value});
    t.after(()=>{if(old[key])Object.defineProperty(globalThis,key,old[key]);else delete globalThis[key];});
  }
  const board={...FeedbackBoard.data(),...FeedbackBoard.methods,$el:{isConnected:true},$emit(){},async $nextTick(){},
    portalApi:async path=>path==="/auth/feedback"?Array.from({length:100},(_,i)=>({id:102-i})):[{id:2}]};
  await board.refresh();
  assert.equal(board.expanded,2);
  assert.deepEqual(calls,["/?prehled=hlaseni","hlaseni-2","focus","scroll"]);
  board.portalApi=async()=>[];
  await board.refresh();
  assert.match(board.error,/není dostupné/);
});

test("Historie účtu zachová filtr přihlášení při stránkování i opožděné odpovědi",async()=>{
  let release;
  const slow=new Promise(resolve=>{release=resolve;});
  const history={...UserHistory.data(),...UserHistory.methods,uid:3,portalApi:path=>{
    if(path==="/auth/admin/users/3/activity")return slow;
    if(path.endsWith("?logins=true"))return {events:[{id:12}],before:12};
    assert.equal(path,"/auth/admin/users/3/activity?logins=true&before=12");
    return {events:[{id:7}],before:null};
  }};
  const all=history.load();
  await history.filter(true);
  release({events:[{id:13}],before:null});
  await all;
  await history.load(true);
  assert.deepEqual(history.events,[{id:12},{id:7}]);
  assert.equal(history.before,null);
  assert.equal(history.label("login"),"Přihlášení");
  assert.match(history.when("2026-07-14T13:40:05Z"),/15:40:05/);
});

test("Přihlášení rozlišuje dřívější přístup, neznámou historii a nový účet",()=>{
  assert.equal(loginState({prior:"unknown",logins:0}),"unknown");
  assert.equal(loginState({prior:"confirmed",logins:0}),"yes");
  assert.equal(loginState({prior:null,logins:0}),"no");
  assert.equal(loginState({prior:"unknown",logins:1}),"yes");
  const users=[{name:"Jiří Nový",login:"a@example.invalid",logins:1},{name:"Jiří",login:"b@example.invalid"}];
  assert.deepEqual(AdminBoard.computed.visible.call({users,filter:"yes",search:"jiri"}),[users[0]]);
  assert.deepEqual(AdminBoard.computed.visible.call({users,filter:"",search:" B@EXAMPLE "}),[users[1]]);
});

test("Stav schvalovacího e-mailu se filtruje a obnoví bez zavření detailu",()=>{
  const users=[{id:1,admin:true},{id:2},{id:3,mail_state:"sent"},{id:4,mail_state:"queued",mail_attempts:1},
    {id:5,mail_state:"failed",name:"Jana",login:"j",logins:2},{id:6,mail_state:"unconfigured"},{id:7,mail_state:"sending"}];
  const board={...AdminBoard.data(),...AdminBoard.methods,users,selected:5};
  assert.equal(approvalState(users[0]).label,"Nevztahuje se");
  assert.equal(approvalState(users[1]).label,"Bez záznamu");
  assert.match(approvalState(users[3]).label,/další pokus/);
  assert.deepEqual(AdminBoard.computed.mailCounts.call(board),{sent:1,pending:2,problem:2,missing:1});
  board.showProblems();
  assert.deepEqual(AdminBoard.computed.visible.call(board),[users[4],users[5]]);
  board.search="Jana";
  board.filter="yes";
  assert.deepEqual(AdminBoard.computed.visible.call(board),[users[4]]);
  board.syncMail([{id:5,status:"active",mail_state:"sent",mail_attempts:1,mail_sent_at:"2026-07-14T13:40:05Z"}]);
  assert.equal(board.selected,5);
  assert.deepEqual(AdminBoard.computed.visible.call(board),[]);
  board.mailFilter="sent";
  assert.deepEqual(AdminBoard.computed.visible.call(board),[users[4]]);
  assert.match(board.when(users[4].mail_sent_at),/15:40/);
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
