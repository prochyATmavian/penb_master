// Link the actual browser import graph without executing code or browser APIs.
// A syntax check alone misses absent files and missing named exports.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const root=path.resolve('web');
const modules=new Map();
const aliases=JSON.parse(fs.readFileSync(path.join(root,'index.html'),'utf8').match(/<script type="importmap">(.*?)<\/script>/s)[1]).imports;
function locate(name,parent){
  for(const [key,target] of Object.entries(aliases)){
    if(name===key || key.endsWith('/')&&name.startsWith(key)){name=target+name.slice(key.length);break;}
  }
  name=name.split('?')[0];
  const file=name.startsWith('/')?path.join(root,name.slice(1)):path.resolve(path.dirname(parent),name);
  if(!file.startsWith(root+path.sep))throw Error('Unsupported external module '+name);
  return file;
}
function load(file){
  if(!modules.has(file))modules.set(file,new vm.SourceTextModule(fs.readFileSync(file,'utf8'),{identifier:file}));
  return modules.get(file);
}
try{
  await load(path.join(root,'app.js')).link((name,reference)=>load(locate(name,reference.identifier)));
  console.log(JSON.stringify({passed:true,modules:modules.size,scope:'Static import graph and named exports; no browser execution'}));
}catch(error){
  console.error(error.stack);process.exitCode=1;
}
