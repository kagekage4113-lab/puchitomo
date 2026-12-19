const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
(async()=>{
for (const file of ['stt_client.html','stt_client_en.html']){
 const js=fs.readFileSync('app/'+file,'utf8').split('<script>')[1].split('</script>')[0];
 const els={}, posted=[];
 let state={epoch:1,mute_version:0,muted:false,active:true,accepting:true},t=4000,next;
 class MockSpeech{
  start(){this.started=true;this.onstart();this.onaudiostart()}
  abort(){if(this.started){this.started=false;this.onend()}}
 }
 const ctx=vm.createContext({URLSearchParams,location:{search:'?key=demo'},window:{SpeechRecognition:MockSpeech,addEventListener(){}},
   document:{querySelector:s=>els[s]??={dataset:{}}},setTimeout:(f,ms)=>{next=f},Date:{now:()=>t},
   fetch:async(u,o)=>{if(u.startsWith('/result'))posted.push(JSON.parse(o.body));return {ok:true,json:async()=>({...state})}}});
 vm.runInContext(js,ctx);
 await new Promise(r=>setImmediate(r));
 const tick=async()=>{t+=900;await next()};
 els['#start'].onclick();
 const rec=vm.runInContext('rec',ctx);
 assert(rec.started);
 const event={results:[Object.assign([{transcript:'test'}],{isFinal:true})],resultIndex:0};
 Object.assign(state,{muted:true,mute_version:1,accepting:false});await tick();
 assert(!rec.started);await rec.onresult(event);assert.equal(posted.length,0);
 Object.assign(state,{muted:false,mute_version:2,accepting:true});await tick();assert(rec.started);
 await rec.onresult(event);assert.equal(posted.length,1);assert.equal(posted[0].mute_version,2);
 Object.assign(state,{active:false,epoch:2,accepting:false});await tick();
 Object.assign(state,{active:true,epoch:3,accepting:true});await tick();assert(!rec.started);
 console.log('PASS',file,'mic pause/resume, result, new session waits for user');
}
})().catch(e=>{console.error(e);process.exitCode=1})
