/* Optional offline frontend contract test; fake DOM and fetch, not browser E2E. */
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
class Element {
  constructor(tag){this.tagName=tag;this.children=[];this.className='';this.listeners={};this.value='';this._text='';this.attrs={};}
  set textContent(v){this._text=String(v);this.children=[];}
  get textContent(){return this._text+this.children.map(x=>x.textContent).join('');}
  append(...els){this.children.push(...els);}
  replaceChildren(...els){this._text='';this.children=els;}
  addEventListener(name,fn){this.listeners[name]=fn;}
  setAttribute(name,value){this.attrs[name]=value;}
  set innerHTML(_){throw Error('UNSAFE_HTML');}
}
const ids=Object.fromEntries(['metrics','notice','works','detail','filter','refresh','connection'].map(x=>[x,new Element(x)]));ids.filter.value='all';
const workId='a0000000-0000-4000-8000-000000000001';
const otherId='a0000000-0000-4000-8000-000000000002';
const a={work_id:workId,observed_phase:'completed',kind:'reviewed-draft',repository:'owner/repo',objective:'<script>untrusted</script>',revision:40,state:'completed',grant_admitted:true,revoked:true,expired:false,expires_at:1796462891,host:{armed:false},roles:5,capabilities:4,budget:{sends:12,dispatches:4,steps:4,cycles:2,repairs:4},usage:{sends:5,dispatches:4,steps:4,cycles:2,repairs:0},pending_intents:[],pending_post_intents:[],role_handoffs_unresolved:[],capability_handoffs_unresolved:[],completion_id:'completion',completion_digest:'digest',session_sha256:'session',head_digest:'head',attention:null,publication:{pr:1,head:'head',draft:true,merged:false,writes:5},ci:{run_id:10,status:'completed',conclusion:'success'},timeline:[{sequence:40,kind:'work.completed',created_at:'2026-12-05'}],timeline_total:40};
const b={...a,work_id:otherId,observed_phase:'attention',state:'active',objective:'Needs review',completion_id:null,completion_digest:null,attention:{question:'Question',reason:'Failure'},ci:{run_id:11,status:'completed',conclusion:'failure'}};
const calls=[];let fail=false;
const context=vm.createContext({document:{getElementById:id=>ids[id],createElement:tag=>new Element(tag)},location:{hash:'#test-token'},fetch:async(url,opt)=>{calls.push(url);assert.equal(opt.headers['X-Codexia-Token'],'test-token');assert.equal(opt.method,undefined);return{ok:!fail,status:fail?403:200,json:async()=>url==='/api/works'?{works:[a,b],observed_at:'2026-12-05T00:00:00Z'}:url.endsWith(otherId)?b:a};},setInterval:()=>{},console});
const script=fs.readFileSync(path.join(__dirname,'../tools/dw92c_workspace_app_v1.js'),'utf8');vm.runInContext(script,context);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function find(e,tag){return [...(e.tagName===tag?[e]:[]),...e.children.flatMap(c=>find(c,tag))];}
(async()=>{await flush();assert.equal(ids.works.children.length,2);assert.ok(ids.detail.textContent.includes('<script>untrusted</script>'));assert.deepEqual(find(ids.detail,'a').map(x=>x.href),['https://github.com/owner/repo/pull/1','https://github.com/owner/repo/actions/runs/10']);assert.ok(ids.detail.textContent.includes('40'));const adaptive={...a,publication:{pr:2,head:'second',draft:true,merged:false,writes:5},ci:{run_id:12,head:'second',status:'completed',conclusion:'success'},publications:[a.publication,{pr:2,head:'second'}],ci_runs:[{run_id:10,head:'head',conclusion:'failure'},{run_id:12,head:'second',conclusion:'success'}]};context.renderDetail(adaptive);assert.ok(ids.detail.textContent.includes('failure'));assert.deepEqual(find(ids.detail,'a').map(x=>x.href),['https://github.com/owner/repo/pull/2','https://github.com/owner/repo/actions/runs/12','https://github.com/owner/repo/pull/1','https://github.com/owner/repo/actions/runs/10']);context.renderDetail({...a,repository:'kymuco/adaptive-reservoir',publication:null,ci:null,research_runs:[{run_id:42,assessment:'hypothesis_fail',model_steps:49152,scientific_validity_verified:false,artifact_sha256:'evidence'}]});assert.ok(ids.detail.textContent.includes('hypothesis_fail'));assert.deepEqual(find(ids.detail,'a').map(x=>x.href),['https://github.com/kymuco/adaptive-reservoir/actions/runs/42']);ids.filter.value='attention';ids.filter.listeners.change();assert.equal(ids.works.children.length,1);ids.works.children[0].listeners.click();await flush();assert.ok(ids.detail.textContent.includes('Question'));assert.ok(ids.detail.textContent.includes('failure'));fail=true;await ids.refresh.listeners.click();assert.ok(ids.notice.textContent.includes('устаревшими'));assert.ok(calls.every(x=>x.startsWith('/api/works')));console.log('DW92C_WORKSPACE_JS_CONTRACT_PASS');})().catch(e=>{console.error(e);process.exitCode=1;});
