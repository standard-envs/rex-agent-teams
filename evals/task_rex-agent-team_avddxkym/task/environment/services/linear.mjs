// Load the captured board only after the runner supplies this trial’s roster and files.
import fs from 'node:fs'
import {openLinearTwinDatabase} from '@pome-sh/twin-linear/db'
import {createLinearTwinApp} from '@pome-sh/twin-linear/twin'
import {parseSeed} from '@pome-sh/twin-linear/seed'
const b=JSON.parse(fs.readFileSync('/tmp/board.json','utf8'))
const check=(val,msg)=>{if(!val)throw Error(msg)}
const actors=JSON.parse(process.env.TRIAL_MEMBERS)
const people=[...new Set([...actors,...b.issues.flatMap(q=>[q.creator,q.assignee,...q.comments.map(c=>c.author)]).filter(Boolean)])]
const users=people.map(id=>({id,name:id,email:id+'@example.test'}))
const ids=new Map(b.issues.map(x=>[x.key,x.id]))
const states=b.team.states.map(({id,name,type})=>({id,name,type:type==='duplicate'?'canceled':type}))
const comments=b.issues.flatMap(q=>q.comments.map(c=>({...c,issue:q.id}))).sort((a,b)=>a.createdAt.localeCompare(b.createdAt))
const seed=parseSeed({
 clock:new Date(b.captured[1]).toISOString(),organization:{name:'Local replay',urlKey:'local'},
 users,tokens:actors.map(user=>({user,token:'lin_test_'+user,scopes:['read','write','comments:create']})),
 teams:[{key:b.team.key,id:b.team.id,name:b.team.name,states}],
 projects:[{id:b.project.id,name:b.project.name,team:b.team.id,state:'started'}],
 issues:b.issues.map(q=>({id:q.id,team:b.team.id,title:q.title,description:q.description?.length>65536?null:q.description,
 priority:q.priority,project:b.project.id,creator:q.creator,assignee:q.assignee||undefined,state:q.status,
 createdAt:q.createdAt,updatedAt:q.updatedAt,dueDate:q.dueDate})),
 comments:comments.map(c=>({id:c.id,issue:c.issue,user:c.author||undefined,createdAt:c.createdAt,body:c.body}))
})
function restore(){
 const db=openLinearTwinDatabase('/tmp/rex-linear.db')
 const app=createLinearTwinApp({db,seed})
 // Preserve Linear's sparse issue numbers, full descriptions and reply links before serving any read.
 db.exec("BEGIN;UPDATE issues SET identifier='tmp-'||id, number=-number;")
 const update=db.prepare('UPDATE issues SET identifier=?,number=?,url=?,description=?,parent_id=?,completed_at=?,started_at=?,canceled_at=? WHERE id=?')
 const rel=db.prepare('INSERT OR IGNORE INTO issue_relations(issue_id,related_issue_id,type) VALUES(?,?,?)')
 let max=0,external=0
 for(const q of b.issues){
  const n=Number(q.key.split('-')[1]);max=Math.max(n,max)
  update.run(q.key,n,'https://linear.test/issue/'+q.key,q.description,ids.get(q.parent)??null,q.completedAt??null,q.startedAt??null,q.canceledAt??null,q.id)
  for(const [kind,target] of q.links){
   const type=({relatedTo:'related',blocks:'blocks',blockedBy:'blocked_by'})[kind]
   if(type&&ids.has(target))rel.run(q.id,ids.get(target),type)
   else external++
  }
 }
 db.prepare('UPDATE teams SET issue_sequence=? WHERE id=?').run(max,b.team.id)
 const reply=db.prepare('UPDATE comments SET parent_id=?,updated_at=? WHERE id=?')
 for(const c of comments)reply.run(c.parent??null,c.updatedAt,c.id)
 db.exec("COMMIT")
 const checkOne=(sql)=>db.prepare(sql).get().n
 check(checkOne('SELECT count(*) n FROM issues')===b.issues.length,'issue count')
 check(checkOne('SELECT count(*) n FROM comments')===comments.length,'comment count')
 for(const c of comments){
  const stored=db.prepare('select * from comments where id=?').get(c.id)
  check(stored.issue_id===c.issue && stored.body===c.body && stored.parent_id===(c.parent??null),'comment mismatch')
 }
 console.log('Restored',b.issues.length,'issues',comments.length,'comments',checkOne('SELECT count(*) n FROM issue_relations'),'local relation rows',external,'other references excluded')

 return app
}
const app=restore()
const {serve}=await import('@hono/node-server')
// Only serve attachment bytes supplied in the capture, using the same actor check as Pome.
const attachments=JSON.parse(fs.readFileSync('/tmp/attachments.json','utf8'))
const spec={name:'get_attachment',description:'Read a captured issue attachment by ID',inputSchema:{type:'object',properties:{id:{type:'string'}},required:['id']}}
async function fetch(req) {
 if(new URL(req.url).pathname!=='/mcp'||req.method!=='POST')return app.fetch(req)
 const q=await req.clone().json()
 if(q.method==='tools/list'){
   const res=await app.fetch(req)
   if(!res.ok)return res
   const body=await res.json()
   if(body.result?.tools&&!body.result.tools.some(t=>t.name===spec.name))body.result.tools.push(spec)
   return Response.json(body)
 }
 if(q.method!=='tools/call'||q.params.name!=='get_attachment')return app.fetch(req)
 const a=attachments.find(x=>x.id===q.params.arguments.id)
 if(!a || !actors.some(actor=>req.headers.get('authorization')==='Bearer lin_test_'+actor))
   return Response.json({jsonrpc:'2.0',id:q.id,error:{code:-32602,message:'Attachment unavailable'}})
 return Response.json({jsonrpc:'2.0',id:q.id,result:{content:[{type:'text',text:JSON.stringify(a)}],structuredContent:a}})
}
serve({fetch,hostname:'127.0.0.1',port:3337})
