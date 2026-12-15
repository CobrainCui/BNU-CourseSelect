const assert=require('node:assert/strict')
const {openEntry}=require(require('node:path').resolve(process.argv[2],'scripts/browser.cjs'))
;(async()=>{
 for(const [mode,problem,expected] of [['auto','',1],['auto','ERR_NAME_NOT_RESOLVED',2],['auto','ERR_ADDRESS_UNREACHABLE',2],['auto','TimeoutError',2],['auto','ERR_CERT_AUTHORITY_INVALID',1],['auto','ERR_ACCESS_DENIED',1],['auto','403',1],['direct','TimeoutError',1],['vpn','',1]]){
  const urls=[]
  const page={isClosed:()=>false,url:()=>'about:blank',goto:async url=>{
   urls.push(url)
   if(urls.length===1 && problem && problem!=='403')throw Object.assign(Error('net::'+problem),{name:problem})
   return {ok:()=>problem!=='403'}
  }}
  try{await openEntry(page,mode,()=>{})}catch(e){assert.equal(e.name,problem)}
  assert.equal(urls.length,expected)
  assert.equal(urls.at(-1),mode==='vpn'||expected===2?'https://onevpn.bnu.edu.cn/':'https://ss.bnu.edu.cn/')
 }
 console.log('9 route checks OK')
})()
