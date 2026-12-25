import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import vm from 'node:vm';
const root=path.resolve(import.meta.dirname,'..');
const pages=['index.html','tutorial.html','intro.html','teacher.html','student.html','why.html','cards.html','flow.html','levels.html','principles.html'];
for(const page of pages){
 const html=fs.readFileSync(path.join(root,page),'utf8');
 assert.match(html,/<html lang="ko">/);
 assert.match(html,/<main\b/);
 for(const match of html.matchAll(/(?:href|src)="([^"]+)"/g)){
  const link=match[1];
  if(link.startsWith('http')||link.startsWith('#')||link.startsWith('data:'))continue;
  if(link.startsWith('mailto:'))continue;
  const clean=link.split(/[?#]/)[0];
  assert.ok(fs.existsSync(path.join(root,clean)),`${page} references missing ${clean}`);
 }
}
assert.ok(!fs.existsSync(path.join(root,'assets/qu-lesson-model.js')),'the lesson knowledge model panel is retired');
const cfg=JSON.parse(fs.readFileSync(path.join(root,'vercel.json'),'utf8'));
assert.strictEqual(cfg.framework,null,'Static frontend must explicitly select Vercel Other preset');
assert.ok(cfg.headers[0].headers.some(h=>h.key==='Content-Security-Policy'));
// Question-up redesign: entry, teacher and student flows.
const entry=fs.readFileSync(path.join(root,'index.html'),'utf8');
for(const id of ['join-code'])assert.match(entry,new RegExp(`id="${id}"`));
// Entry: one school Google sign-in for both roles; anonymous join and the faculty trial stay available.
for(const id of ['google-start','google-role','google-cancel','login-other','join-form'])assert.match(entry,new RegExp(`id="${id}"`));
{ const sc=[...entry.matchAll(/<script src="assets\/([^"]+)"/g)].map(m=>m[1]);
  assert.deepEqual(sc,['qu-api.js','qu-google.js','qu-entry.js'],'entry loads the API client, Google module, then entry');
  assert.ok(entry.includes('data-role="student"')&&entry.includes('data-role="faculty"'),'role choice on the entry page');
  assert.ok(entry.includes('href="teacher.html"'),'faculty trial still reachable'); }
assert.match(entry,/teacher\.html/);
// 수업 전 연습(tutorial.html): 두 첫 화면에서 열리고, 서버를 부르지 않으며, 수업과 같은 주행 엔진을 쓴다.
{ const tut=fs.readFileSync(path.join(root,'tutorial.html'),'utf8');
  const tsrc=fs.readFileSync(path.join(root,'assets/qu-tutorial.js'),'utf8');
  for(const page of ['index.html','student.html'])assert.ok(fs.readFileSync(path.join(root,page),'utf8').includes('href="tutorial.html"'),`${page} links the tutorial`);
  assert.doesNotMatch(tut,/\sstyle=/,'CSP forbids inline style attributes');
  assert.doesNotMatch(tut,/<script(?![^>]*\bsrc=)[^>]*>/,'CSP forbids inline scripts');
  assert.doesNotMatch(tsrc,/fetch\(|client\(|XMLHttpRequest|sendBeacon/,'the tutorial never talks to the server');
  assert.deepEqual([...tut.matchAll(/<script src="assets\/([^"]+)"/g)].map(m=>m[1]),['qu-api.js','qu-ride-copy.js','qu-ride-terrain.js','qu-ride-scene.js','qu-ride.js','qu-help.js','qu-followup.js','qu-tour.js','qu-tutorial.js'],'the class ride engine, then the tutorial');
  const ctx={window:{},document:{getElementById:()=>null}};
  vm.runInNewContext(tsrc,ctx);
  const {judge,GOALS}=ctx.window.QU.tutorial;
  for(const g of GOALS){
    assert.equal(judge(g.example).level,g.level,g.example);
  }
  assert.equal(judge('언론이 문제라고 생각해요').reason,'statement');
  assert.equal(judge('의제설정을 설명해 주세요').reason,'request');
  assert.equal(judge('잘 모르겠어요').reason,'understanding_gap');
  console.log('OK: the pre-class tutorial is linked, offline and its examples earn the distance they promise');
}
// 사용 가이드: 두 화면에 버튼이 있고, 비추는 곳이 실제로 있다(잠긴 채팅은 수업 화면에만).
{ const src=fs.readFileSync(path.join(root,'assets/qu-tour.js'),'utf8');
  assert.doesNotMatch(src,/fetch\(|client\(|XMLHttpRequest|sendBeacon/,'the guide never talks to the server');
  const ctx={window:{},document:{getElementById:()=>null}};
  vm.runInNewContext(src,ctx);
  for(const page of ['student.html','tutorial.html']){
    const html=fs.readFileSync(path.join(root,page),'utf8');
    assert.ok(html.includes('id="guide-open"')&&html.includes('assets/qu-tour.js'),`${page} opens the guide`);
    for(const {target} of ctx.window.QU.tour.STEPS){
      if(!target||(page==='tutorial.html'&&target==='#chat-lock'))continue;
      const first=target.split(' ')[0];
      assert.ok(first[0]==='#'?html.includes(`id="${first.slice(1)}"`):new RegExp(`class="[^"]*${first.slice(1)}[ "]`).test(html),`${page} has ${target}`);
    }
  }
  console.log('OK: the guide tour points at controls that exist on both screens');
}
// 연습은 수업과 같은 전송 규칙을 가르친다: 같은 요소, 깊은 질문만, 하나만, 한 번만.
{ const read=file=>fs.readFileSync(path.join(root,file),'utf8');
  const [student,tutorial,tutorialJs,studentJs,tourJs]=['student.html','tutorial.html','assets/qu-tutorial.js','assets/qu-student.js','assets/qu-tour.js'].map(read);
  for(const id of ['question-selection','question-disclosure','question-summary','question-count','question-batch-rule','question-options','question-batch-send','question-batch-status','to-mine','ride','ride-chip','q-input','composer','send','thread']){
    assert.ok(student.includes(`id="${id}"`),`student.html: #${id}`);
    assert.ok(tutorial.includes(`id="${id}"`),`tutorial.html: #${id}`);
  }
  const line=(html,id)=>html.match(new RegExp(`<[^>]*id="${id}"[^>]*>[^<]*`))[0];
  for(const id of ['question-selection-title','question-batch-rule','question-options','question-batch-send'])assert.equal(line(tutorial,id),line(student,id),`#${id} reads the same in class and in practice`);
  assert.ok(!/type: 'checkbox'/.test(tutorialJs)&&/type: 'radio'/.test(tutorialJs),'tutorial: one pick only');
  assert.match(tutorialJs,/result\.level === 'deep'\) offer\(/,'tutorial: only what the class would offer');
  assert.ok(!/깊은 질문 \$\{/.test(tutorialJs+studentJs),'no level words in the student list');
  assert.ok(!tourJs.includes('보내지 않은 질문도 교수자의 수업 분석에 들어가요'),'old claim removed');
  assert.ok(!tourJs.includes('교수자가 허용한 쪽'),'no page permission wording');
  console.log('OK: the practice teaches the same one-question send rule as the class');
}
// 되묻는 말 안내: 두 화면에 있고, 끝나는 때가 서버의 도착 규칙과 같다.
{ const ctx={window:{}};
  vm.runInNewContext(fs.readFileSync(path.join(root,'assets/qu-followup.js'),'utf8'),ctx);
  const {progress,COPY}=ctx.window.QU.followUp;
  for(const page of ['student.html','tutorial.html'])assert.ok(fs.readFileSync(path.join(root,page),'utf8').includes('assets/qu-followup.js'),`${page} explains the coach's question`);
  assert.match(progress({questions:3,goal:10,arrived:false}),/10개.*지금 3개/);
  assert.equal(progress({questions:10,goal:10,arrived:true}),COPY.arrived);
  const rule=fs.readFileSync(path.join(root,'../backend/learningx/question_categories.py'),'utf8').match(/ARRIVAL_QUESTIONS\s*=\s*(\d+)/);
  assert.ok(COPY.goalOnly.includes(`${rule[1]}개`),'the guide names the same arrival count as the server');
  assert.ok(!COPY.how.join(' ').includes('무엇에 관한 말인지'),'the guide no longer asks students to repeat the topic: the coach knows the conversation');
  const stuJs=fs.readFileSync(path.join(root,'assets/qu-student.js'),'utf8');
  assert.ok(stuJs.includes('body.follows = st.thread') && stuJs.includes('st.thread = draft.id'),'a reply to the coach continues the earlier question (only its id is sent)');
  assert.ok(stuJs.includes('!st.current && st.thread && !questionAnchor'),'a new passage starts a new topic; a revision already has its thread');
  console.log('OK: the coach question is explained: why, how to write, when it ends; replies continue the conversation');
}
// 질문 도움: 수업 화면에도 있고, 거리·수준을 말하지 않으며, 서버를 부르지 않는다.
{ const src=fs.readFileSync(path.join(root,'assets/qu-help.js'),'utf8');
  const stu=fs.readFileSync(path.join(root,'student.html'),'utf8');
  assert.ok(stu.includes('id="question-help"')&&stu.indexOf('qu-help.js')<stu.indexOf('qu-student.js')&&stu.includes('qu-help.js'),'the class screen loads the question help');
  assert.doesNotMatch(src,/fetch\(|client\(|XMLHttpRequest|sendBeacon/,'the help never talks to the server');
  const ctx={window:{}};
  vm.runInNewContext(src,ctx);
  for(const g of ctx.window.QU.questionHelp.GROUPS){
    assert.doesNotMatch([g.name,g.tip,...g.frames].join(' '),/\d|미터|거리|얕은|중간|깊은|멀리/,'the help shows no distance or level');
    for(const f of g.frames)assert.match(f,/___.*\?$/,f);
  }
  console.log('OK: question help offers ways to ask, without distances or levels');
}
const teacher=fs.readFileSync(path.join(root,'teacher.html'),'utf8');
for(const id of ['guest-start','course-list','upload-form','candidate-list','ai-consent','approve-start','board','level-filter','projector','live-dashboard','screen-dashboard','fd-tabs','fd-view','fd-capture','fd-live'])assert.match(teacher,new RegExp(`id="${id}"`));
const student=fs.readFileSync(path.join(root,'student.html'),'utf8');
for(const id of ['join-form','thread','composer','send-now','screen-sent','screen-dashboard','dashboard-view','dashboard-closed','dashboard-back','dashboard-rejoin','sent-dashboard','to-mine'])assert.match(student,new RegExp(`id="${id}"`));
for(const gone of ['screen-mine','mine-list','mine-back','mine-rejoin','sent-mine','dashboard-mine'])assert.doesNotMatch(student,new RegExp(`id="${gone}"`),`the 내 질문 middle screen is gone: ${gone}`);
for(const html of [entry,teacher,student]){
 assert.doesNotMatch(html,/\sstyle=/,'CSP forbids inline style attributes');
 assert.doesNotMatch(html,/<script>(?!<\/script>)|<script(?![^>]*\bsrc=)[^>]*>/,'CSP forbids inline scripts');
}
const studentSrc=fs.readFileSync(path.join(root,'assets','qu-student.js'),'utf8');
assert.match(studentSrc,/const SAVED = 'qu\.class\.v1'/,'one storage key for the class token');
assert.match(studentSrc,/saved\.write\(joinTicket \? null :/,'a school-account (Google) join never stores its token');
for(const file of ['qu-api.js','qu-entry.js','qu-tutorial.js','qu-help.js','qu-tour.js','qu-followup.js','qu-teacher.js','qu-student.js','qu-live.js','qu-live-protocol.js','qu-objective.js','qu-google.js','qu-dashboard.js','qu-ride.js','qu-ride-copy.js','qu-ride-terrain.js','qu-ride-scene.js','qu-capture.js','qu-faculty.js']){
 const src=fs.readFileSync(path.join(root,'assets',file),'utf8');
 // Only the student page may keep one thing: the anonymous class token, in this tab's session storage.
 const stripped=file==='qu-student.js'?src.replaceAll('sessionStorage.getItem(SAVED','').replaceAll('sessionStorage.setItem(SAVED','').replaceAll('sessionStorage.removeItem(SAVED',''):src;
 assert.doesNotMatch(stripped,/localStorage|sessionStorage|document\.cookie|indexedDB/,`${file} must keep tokens in memory only (student: only the anonymous class token in sessionStorage)`);
 assert.doesNotMatch(src,/innerHTML|insertAdjacentHTML|eval\(|new Function/,`${file} must not inject HTML or code`);
 assert.doesNotMatch(src,/setAttribute\(\s*['"]style/,`${file} must not set style attributes (CSP)`);
}
for(const html of [teacher,student]){
 const order=[...html.matchAll(/<script src="assets\/([^"]+)"/g)].map(m=>m[1]);
 assert.ok(order.indexOf('qu-api.js')<order.indexOf('qu-live-protocol.js')&&order.indexOf('qu-live-protocol.js')<order.indexOf('qu-live.js'),
  'qu-live-protocol.js must load after qu-api.js and before qu-live.js: '+order.join(', '));
}
const quApi=fs.readFileSync(path.join(root,'assets/qu-api.js'),'utf8');
assert.match(quApi,/credentials: 'omit'/);
const quTeacher=fs.readFileSync(path.join(root,'assets/qu-teacher.js'),'utf8');
for(const ep of ['/v1/faculty/guest','/uploads/initiate','/candidates','/approve','/policy','/sessions','/board','/project','/analysis','/analysis/pages/','/feedback'])assert.ok(quTeacher.includes(ep),`teacher flow calls ${ep}`);
const quStudent=fs.readFileSync(path.join(root,'assets/qu-student.js'),'utf8');
for(const ep of ['/v1/join','/questions','/revisions','/submit','/mine'])assert.ok(quStudent.includes(ep),`student flow calls ${ep}`);
assert.ok(quStudent.includes('/dashboard/me/overview'),'내 질문 opens the whole-class dashboard directly');
assert.doesNotMatch(quStudent,/showMine|paintMine|withJourney|'mine'\)/,'no middle list screen is left in the student flow');
assert.match(quStudent,/if \(st\.session\.status === 'CLOSED'\) showDashboard\(\); else startCoach/,'a returning student of a closed class lands on the dashboard');
assert.match(quStudent,/!\$\('screen-dashboard'\)\.hidden\) showDashboard\(\)/,'the class ending refreshes the dashboard so unsent questions appear');
console.log('OK: 내 질문 goes straight to the whole-class dashboard; no middle list screen');
// 화면 저장: a real, working button on the dashboard that saves the whole analysis as a PNG on this device only
{
 const btn = student.match(/<button[^>]*id="dashboard-capture"[^>]*>/);
 assert.ok(btn, 'the dashboard has a capture button');
 assert.match(btn[0], /type="button"/); assert.match(btn[0], /aria-label="[^"]*이미지[^"]*"/); assert.match(btn[0], /\sdisabled(\s|>)/, 'disabled until the analysis is drawn');
 assert.ok(student.indexOf('id="dashboard-capture"') > student.indexOf('id="screen-dashboard"') && student.indexOf('id="dashboard-capture"') < student.indexOf('id="dashboard-view"'), 'the button sits above the analysis, outside what is captured');
 assert.match(student, /<svg[^>]*aria-hidden="true"[^>]*>[\s\S]*?<\/svg>\s*<span>화면 저장<\/span>/, 'icon plus a short label');
 assert.match(student, /id="dashboard-capture-note"[^>]*role="status"/, 'the result is announced');
 const order = [...student.matchAll(/<script src="assets\/([^"]+)"/g)].map((m) => m[1]);
 assert.ok(order.indexOf('qu-capture.js') > order.indexOf('qu-dashboard.js') && order.indexOf('qu-capture.js') < order.indexOf('qu-student.js'), 'the capture module loads before the screen code');
 assert.match(quStudent, /\$\('dashboard-capture'\)\.disabled = true;[\s\S]{0,80}captureNote\(''\)/, 'a new load disables the button and clears the note');
 assert.match(quStudent, /renderOverview\(view, data[^)]*\);\s*\$\('dashboard-capture'\)\.disabled = false;/, 'the button turns on once the analysis is drawn');
 assert.match(quStudent, /QU\.capture\.save\(\$\('dashboard-view'\)\)/, 'it saves the whole analysis view');
 assert.match(quStudent, /if \(capturing \|\| !window\.QU\.capture\) return;/, 'a second click while working is ignored');
 const capSrc = fs.readFileSync(path.join(root, 'assets/qu-capture.js'), 'utf8');
 assert.doesNotMatch(capSrc, /fetch\(|XMLHttpRequest|sendBeacon|WebSocket/, 'nothing is sent anywhere');
 assert.doesNotMatch(capSrc.replace(/http:\/\/www\.w3\.org\/(1999\/xhtml|2000\/svg)/g, ''), /https?:\/\//, 'only XML namespaces, no hosts');
 assert.doesNotMatch(capSrc, /\.style\.[a-zA-Z]+\s*=|cssText|setAttribute\(\s*['"]style|innerHTML|insertAdjacentHTML|localStorage|sessionStorage|indexedDB|document\.cookie/, 'no inline style, no HTML strings, no storage');
 const win = {};
 vm.runInContext(capSrc, vm.createContext({window: win, document: {}, console}));
 const C = win.QU.capture;
 assert.equal(C.fileName(new Date(2026, 11, 22, 19, 7)), 'question-up-2026-12-22-1907.png');
 assert.equal(C.fileName(new Date(2027, 0, 3, 4, 5)), 'question-up-2027-01-03-0405.png', 'zero padded');
 assert.equal(C.scaleFor(430, 900, 3), 2, 'at most 2x');
 assert.equal(C.scaleFor(430, 900, 1), 1);
 assert.equal(C.scaleFor(430, 900, 0), 1, 'a missing ratio counts as 1');
 const huge = C.scaleFor(500, 60000, 2);
 assert.ok(huge < 1 && 500 * huge * 60000 * huge <= 16e6 * 1.001 && 60000 * huge <= 16000, `a very long page is scaled down (${huge.toFixed(2)})`);
 assert.equal(C.declaration('color', 'rgb(1, 2, 3)'), 'color:rgb(1, 2, 3);');
 for (const p of ['transition-duration', 'animation-name', 'cursor', 'pointer-events', 'will-change']) assert.equal(C.declaration(p, 'x'), '', `${p} is left out`);
 assert.equal(C.declaration('background-image', 'url("https://example.test/a.png")'), '', 'no outside address in the picture');
 assert.equal(C.declaration('background-image', 'url("assets/a.svg")'), '', 'no relative file either (it would not load)');
 assert.ok(C.declaration('background-image', 'url("data:image/svg+xml;base64,AAAA")').startsWith('background-image:'), 'inline data pictures stay');
 assert.equal(C.declaration('color', ''), '');
 const sh = C.sheet();
 assert.equal(sh.classFor('a:1;'), sh.classFor('a:1;'), 'the same style shares one class');
 assert.notEqual(sh.classFor('a:1;'), sh.classFor('b:2;'));
 assert.equal(sh.size, 2); assert.match(sh.css(), /^\.qc0\{a:1;\}\n\.qc1\{b:2;\}$/);
 console.log('OK: 화면 저장 — working PNG button on the dashboard, on-device only, CSP-safe, scale and style rules');
}
console.log(`OK: ${pages.length} linked HTML pages, Question-up contract hooks, token hygiene, CSP hygiene, Vercel headers`);

// Exercise the actual request client without network: a shared link must never
// redirect the faculty invite code or bearer token to another API origin.
for (const [hostname, query, expected] of [
 ['learning-x-one.vercel.app','https://outside.example','https://p01--learningx-shared-api--rdbm26q7ps85.code.run'],
 ['learning-x-one.vercel.app','http://localhost:8000','https://p01--learningx-shared-api--rdbm26q7ps85.code.run'],
 ['localhost','http://localhost:8000','http://localhost:8000'],
 ['localhost','http://localhost.evil.example:8000','https://p01--learningx-shared-api--rdbm26q7ps85.code.run'],
 ['localhost','https://user:password@localhost:8000','https://p01--learningx-shared-api--rdbm26q7ps85.code.run'],
 ['learning-x-one.vercel.app','https://outside.example/path','https://p01--learningx-shared-api--rdbm26q7ps85.code.run'],
]) {
 const calls=[];
 const ctx=vm.createContext({window:{},location:{hostname,search:'?api='+encodeURIComponent(query)},URL,URLSearchParams,AbortController,setTimeout,clearTimeout,
  fetch:async(url,options)=>{calls.push({url,options});return {ok:true,json:async()=>({ok:true})};}});
 vm.runInContext(quApi,ctx);
 await ctx.window.QU.client(()=> 'test-only-token')('/v1/beta/faculty/session',{method:'POST',body:{code:'test-only-code'}});
 assert.equal(calls[0].url,expected+'/v1/beta/faculty/session');
 assert.equal(calls[0].options.headers.Authorization,'Bearer test-only-token');
}
console.log('OK: API origin confinement protects invite codes and tokens');

{
 // A question whose judgment failed has no level: neutral label, own filter, no plant.
 const ctx = vm.createContext({window:{}, location:{hostname:'localhost', search:''}, URL, URLSearchParams,
  AbortController, setTimeout, clearTimeout, fetch: async () => { throw new Error('offline'); }, document:{}, Node:class {}});
 vm.runInContext(quApi, ctx);
 const {levelText} = ctx.window.QU;
 assert.equal(levelText('unassessed'), '수준 판정 보류');
 assert.equal(levelText('deep'), '깊은 질문');
 assert.match(teacher, /data-level="unassessed"[^>]*>판정 보류 <span data-count="unassessed">/);
 assert.ok(quTeacher.includes("['all', 'deep', 'mid', 'shallow', 'unassessed']"), 'teacher paints the unassessed count');
 // The student's coaching renderer no longer draws levels, plants or question frames (stage 4 cleanup).
 const start = quStudent.indexOf('  function renderCoaching(');
 const end = quStudent.indexOf("  $('send-now').addEventListener", start);
 const hidden = [];
 const bubbles = [];
 const rendered = [];
 const student = vm.createContext({NO_MODEL_TEXT: '판정 보류 안내', hideRide(){ hidden.push(true); }, rideCopy: () => ({noModel: '판정 보류 안내'}),
  statusBubble: (text, kind) => bubbles.push([text, kind]), renderRide: (c) => rendered.push(c)});
 vm.runInContext(quStudent.slice(start, end) + '\nthis.renderCoaching = renderCoaching;', student);
 student.renderCoaching({status: 'no_model'});
 assert.equal(hidden.length, 1, 'a class without a model hides the stage');
 assert.deepEqual(bubbles, [['판정 보류 안내', undefined]], 'and shows one plain status bubble');
 assert.ok(!JSON.stringify(bubbles).includes('얕은') && !JSON.stringify(bubbles).includes('깊은'), 'no level words');
 student.renderCoaching({follow_up_question: '옛 필드', level_visible: true});
 assert.equal(bubbles.length, 2, 'an old-shape response only gets the status bubble: no plant, level badge or frame');
 assert.equal(rendered.length, 0);
 student.renderCoaching({reply: {gist: 'a', answer: 'b', follow_up: 'c'}, advanced: true, meters_gained: 200});
 assert.equal(rendered.length, 1, 'a ride response goes to the ride renderer');
 console.log('OK: unassessed questions show no level, keep their own filter; the student renderer shows only ride replies or a status bubble');
}

{
 // Unit learning objective step: its own screen after evidence approval (the preview coaches from approved evidence).
 const order=[...teacher.matchAll(/<script src="assets\/([^"]+)"/g)].map(m=>m[1]);
 assert.ok(order.indexOf('qu-api.js')<order.indexOf('qu-objective.js')&&order.indexOf('qu-objective.js')<order.indexOf('qu-teacher.js'));
 assert.ok(teacher.indexOf('id="screen-prepare"') < teacher.indexOf('id="screen-objective"'), 'approval screen precedes the objective');
 assert.ok(!teacher.includes('objective-panel'), 'objective is no longer bundled into the approval screen');
 for (const id of ['objective-form','objective-status','objective-bar','objective-next','objective-skip','objective-error','approval-summary-text','approval-edit'])
  assert.ok(teacher.includes(`id="${id}"`), id);
 assert.deepEqual([...teacher.matchAll(/<span data-step="\d"><i>\d<\/i>([^<]+)<\/span>/g)].map(m=>m[1]), ['교안 올리기','교안 승인','학습목표','수업 시작']);
 assert.ok(quTeacher.includes("case 'objective'") && quTeacher.includes('go(`prepare/${u.courseId}/${job.material_id}`)'), 'upload continues to approval');
 assert.ok(quTeacher.includes('go(`objective/${p.course.id}/${p.material.id}`)'), 'approval continues to the objective step');
 assert.ok(quTeacher.includes("material.status !== 'FACULTY_SIGNED'"), 'the objective step sends unapproved materials back to approval');
 assert.ok(!teacher.includes('id="objective-summary"'), 'approval no longer summarizes a later step');
 assert.ok(quTeacher.includes('objectiveForm.save()') && quTeacher.includes('objectiveForm.discard()'), 'next confirms, skip discards');
 assert.ok(quTeacher.includes('await startClass(btn)') && quTeacher.includes('startClass(btn);'), 'both objective buttons open the class');
 assert.ok(!quTeacher.includes('objectivePanel'), 'old panel wiring removed');
 const quObjective = fs.readFileSync(path.join(root,'assets/qu-objective.js'),'utf8');
 assert.ok(quObjective.includes("card('단원 학습목표 *'"), 'the required field is marked with *');
 assert.ok(!quObjective.includes("card('목표 사고 과정 *'") && !quObjective.includes("card('코칭 지원 정도 *'"), 'defaulted fields are not marked');
 assert.ok(teacher.includes('class="objective-legend"'), 'the * legend is shown');
 // School Google sign-in (Neon Auth): shared module, lazy client, one-time role choice on both pages.
 const quGoogle = fs.readFileSync(path.join(root,'assets/qu-google.js'),'utf8');
 const studentHtml = fs.readFileSync(path.join(root,'student.html'),'utf8');
 const quStudentSrc = fs.readFileSync(path.join(root,'assets/qu-student.js'),'utf8');
 for (const page of [teacher, studentHtml]) {
  assert.ok(page.includes('id="google-start"') && page.includes('id="google-role"') && page.includes('data-role="faculty"') && page.includes('data-role="student"'), 'role choice on both pages');
  assert.ok(!/<script src="assets\/vendor\/neon-auth\.js"/.test(page), 'the Neon Auth bundle is not loaded up front');
  const scripts = [...page.matchAll(/<script src="assets\/([^"]+)"/g)].map(m=>m[1]);
  assert.ok(scripts.indexOf('qu-api.js') < scripts.indexOf('qu-google.js'), 'qu-google.js loads after the API client');
 }
 assert.ok(!teacher.includes('google-invite'), 'no invite code step any more');
 assert.ok(fs.existsSync(path.join(root,'assets/vendor/neon-auth.js')), 'vendored Neon Auth bundle');
 assert.ok(quGoogle.includes("'role_required'") && quGoogle.includes('/v1/auth/neon/session'), 'first sign-in asks for a role');
 assert.ok(quTeacher.includes('const authApi = client(() => null)') && quStudentSrc.includes('const authApi = client(() => null)'),
  'the exchange cannot loop through the 401 handler');
 assert.ok(quTeacher.includes("google.goTo('student.html', 'student')") && quStudentSrc.includes("google.goTo('teacher.html', 'faculty')"), 'each role is sent to its page with the chosen role');
 assert.ok(quGoogle.includes('roleHint()') && quGoogle.includes('detail.master'), 'masters choose a role on every sign-in without a second prompt');
 assert.ok(quStudentSrc.includes('client(() => joinTicket)'), 'a Google student joins with the join ticket');
 // Faculty board: a Google student's name is masked until clicked; the projector never shows it.
 assert.ok(quTeacher.includes('function studentChip(q)') && quTeacher.includes('revealedNames'), 'masked name chip with a remembered reveal');
 assert.ok(!/proj-[a-z]+'\)\.textContent = [^;]*student/.test(quTeacher), 'the projector never renders a student name');
 assert.ok(studentHtml.includes('id="google-privacy"'), 'students are told their name reaches the faculty');
 const ctx = vm.createContext({window:{QU:{el(){}}}});
 vm.runInContext(fs.readFileSync(path.join(root,'assets/qu-objective.js'),'utf8'), ctx);
 const R = ctx.window.QU.objectiveRules;
 const plain = value => JSON.parse(JSON.stringify(value));
 assert.deepEqual(plain(R.SUPPORT.map(([k]) => k)), ['minimal','directional','stepwise']);
 const empty = R.emptyDraft();
 assert.deepEqual(plain(empty), {objective:'', support:'directional'}, 'only the objective and the support level');
 assert.deepEqual(plain(R.missing(empty)), ['학습목표']);
 const draft = {...empty, objective:'  학생은 분포를 보고 평균 변화의 원인을 설명할 수 있다. '};
 assert.deepEqual(plain(R.missing(draft)), []);
 assert.deepEqual(plain(R.payload(draft)), {objective:'학생은 분포를 보고 평균 변화의 원인을 설명할 수 있다.', support:'directional'});
 const saved = {version:2, objective:draft.objective.trim(), support:'directional'};
 assert.ok(R.same(R.fromProfile(saved), draft), 'whitespace-only differences are not unsaved changes');
 assert.ok(!R.same(R.fromProfile(saved), {...draft, support:'stepwise'}));
 assert.equal(R.summary(null), '미설정 · 기존 코칭 흐름을 사용합니다');
 assert.equal(R.summary(saved), 'v2 · 방향 제시 · 학생은 분포를 보고 평균 변화의 원인을 설명할 수 있다.');
 const objectiveSource = fs.readFileSync(path.join(root,'assets/qu-objective.js'),'utf8');
 assert.ok(!/process_weights|knowledge_type|other_items|\/interpret|\/preview/.test(objectiveSource), 'retired objective fields are gone');
 console.log('OK: learning objective step keeps the objective and the coaching support level only');
}

{
 const liveSource = fs.readFileSync(path.join(root,'assets/qu-live.js'),'utf8');
 const protocolSource = fs.readFileSync(path.join(root,'assets/qu-live-protocol.js'),'utf8');
 const stubbed = liveSource.replace("import(pdfBase + 'build/pdf.min.mjs')", 'loadFixtureRenderer()');
 assert.notEqual(stubbed, liveSource);
 function node(tag, attrs = {}, ...children) {
  const fixture = {children:[], classes: (attrs.class || '').split(' '), style:{setProperty(){}},
   clientWidth:640, textContent:attrs.text ?? '',
   append(...nodes){for (const n of nodes.filter(Boolean)) { n.parent = this; this.children.push(n); }},
   replaceChildren(...nodes){this.children=[]; this.append(...nodes);},
   remove(){this.parent.children=this.parent.children.filter(n=>n!==this);},
   querySelector(selector){
    for (const n of this.children) {
     if (n.classes.includes(selector.slice(1))) return n;
     const inner = n.querySelector(selector);
     if (inner) return inner;
    }
    return null;
   }, listeners:new Map(), addEventListener(type, fn){this.listeners.set(type,fn);}, removeEventListener(type){this.listeners.delete(type);}};
  fixture.append(...children);
  return fixture;
 }
 const children = new Map();
 const panel = node();
 panel.querySelector = key => {
  if (key === '[data-live-confused]' || key === '[data-live-ask]') return null;
  if (!children.has(key)) children.set(key,node());
  return children.get(key);
 };
 const menu = panel.querySelector('[data-live-actions]');
 const menuClasses = new Set();
 menu.classList = {add: name => menuClasses.add(name), remove: name => menuClasses.delete(name)};
 menu.contains = target => target === menu;
 panel.getBoundingClientRect = () => ({left:0, top:0, width:640, height:480});
 let textSelection = null;
 const response = {arrayBuffer: async () => new ArrayBuffer(10)};
 const error = status => Object.assign(new Error('fixture HTTP '+status),{status});
 const slide = (page, version, after) => ({page, version, after, total:9, pdf:true});
 let latest = slide(1,'v1',2);
 const timeline = [latest];
 const painted = [];
 let liveIndex = [];
 const css = fs.readFileSync(path.join(root, 'assets/qu.css'), 'utf8');
 assert.doesNotMatch(css, /:fullscreen[^{}]*\.live-marks[^{}]*\{[^{}]*display:\s*none/);
 let failedLatest = false;
 let releaseStalled;
 const stalled = new Promise(resolve => { releaseStalled = resolve; });
 const calls = [];
 let lastRendered = null;
 const content = panel.querySelector('[data-live-content]');
 const replace = content.replaceChildren.bind(content);
 content.replaceChildren = (...nodes) => {
  replace(...nodes);
  if (nodes.length) {
   lastRendered = panel.querySelector('[data-live-page]').textContent;
   painted.push(lastRendered);
  }
 };
 let clock = 0;
 const workers = [];
 const api = async (path, {readBody} = {}) => {
  const url = new URL(path,'https://fixture.local');
  if (!url.pathname.includes('/page/')) {
   await new Promise(resolve => setTimeout(resolve,8));
   const cursor = timeline.findIndex(item=>item.version===url.searchParams.get('cursor'));
   const data = {status:'OPEN', slide:latest, index:liveIndex, revision:latest.version,
    transitions: cursor >= 0 ? timeline.slice(cursor+1) : []};
   if (latest.version === 'v7' && url.searchParams.get('version') !== 'v7') {
    assert.equal(url.searchParams.get('inline_page'), 'true');
    const metadata = new TextEncoder().encode(JSON.stringify(data));
    const framed = new Uint8Array(4 + metadata.length + 10);
    new DataView(framed.buffer).setUint32(0, metadata.length);
    framed.set(metadata, 4);
    return readBody({headers: new Headers({'Content-Type':'application/vnd.question-up.live-page'}),
      arrayBuffer: async () => framed.buffer});
   }
   return data;
  }
  calls.push([url.pathname.split('/').pop(),Number(url.searchParams.get('page'))]);
  if (url.pathname.endsWith('/v6')) return readBody(await stalled);
  if (url.pathname.endsWith('/v4') && !failedLatest) {
   failedLatest = true;
   throw error(503);
  }
  return readBody(response);
 };
 const page = {getViewport:({scale})=>({width:100*scale,height:100*scale,scale}),
  render:()=>({promise:Promise.resolve()}),streamTextContent(){}};
 const windowListeners = new Map();
 const htmlClasses = new Set();
 const mockWindow = {QU:{el:node,LEVEL:{}}, scrollX:0, scrollY:120, getSelection:()=>textSelection,
  scrollTo(x,y){this.scrollX=x; this.scrollY=y;},
  addEventListener(type,fn){windowListeners.set(type,fn);}, removeEventListener(type){windowListeners.delete(type);}};
 const ctx = vm.createContext({
  window:mockWindow,
  document:{addEventListener(){},removeEventListener(){},documentElement:{classList:{add:x=>htmlClasses.add(x),remove:x=>htmlClasses.delete(x)}}},
  innerHeight:720, devicePixelRatio:1,
  URLSearchParams,TextDecoder,setTimeout,clearTimeout,AbortController,performance:{now:()=>clock+=400},
  loadFixtureRenderer: async ()=>({
   GlobalWorkerOptions:{},TextLayer:class {async render(){}},
   PDFWorker:class {
    constructor(){ this.promise=Promise.resolve(); workers.push(this); }
   },
   getDocument:({worker})=>{
    assert.equal(worker,workers[0]);
    return {promise:Promise.resolve({getPage:async()=>page,destroy:async()=>{},numPages:1})};
   },
  }),
 });
 vm.runInContext(protocolSource,ctx);
 vm.runInContext(stubbed,ctx);
 const view = ctx.window.QU.createLiveView({api,session:'fixture',panel,
  initial:{status:'OPEN',slide:latest,index:[]},onState(){},onQuestion(){}});
 async function until(condition, label) {
  const deadline = Date.now()+1500;
  while (!condition() && Date.now()<deadline) await new Promise(resolve=>setTimeout(resolve,5));
  assert.ok(condition(),label);
 }
 try {
  await until(()=>view.page()===1,'first page rendered');
  assert.deepEqual(calls,[['v1',1]],'no adjacent page request for the student');
  latest = slide(2,'v4',3);
  timeline.push(slide(6,'v2',7),slide(8,'v3',9),latest);
  await until(()=>view.page()===2,'student retries the latest page without another teacher transition');
  assert.deepEqual(painted,['1 / 9','2 / 9']);
  assert.ok(!calls.some(([version])=>version==='v2'||version==='v3'));
  assert.equal(calls.filter(([v,p])=>v==='v4'&&p===2).length,2);
  await new Promise(resolve=>setTimeout(resolve,25));
  const sameFrame = content.children[0];
  const selection = {left:.2, top:.3, right:.4, bottom:.35};
  const anchored = (id, rects) => ({id, level:'mid', page:2, text:'왜 그런가요?', anchor:{x:.3, y:.3, quote:'구절', rects}});
  liveIndex = [anchored('q1', [selection])];
  await until(()=>content.querySelector('.live-highlight')?.style.left==='20%','an anchored question gets an overlay');
  liveIndex = [anchored('q1', [selection]), anchored('q2', [{left:.23, top:.3, right:.31, bottom:.35},
   {left:.2, top:.38, right:.85, bottom:.43}])];
  await until(()=>content.querySelector('.live-highlight-group')?.children.length===3,'same-page question marks update; overlaps share one opacity layer');
  assert.equal(content.querySelector('.live-mark').style.left,'30%');
  assert.ok(!content.querySelector('.live-mark.confused'),'no 헷갈려요 marks');
  assert.equal(content.children[0],sameFrame,'question marks update the overlay without replacing the slide');
  const oldDraw = painted.length;
  latest = slide(1,'v5');
  timeline.push(latest);
  await until(()=>painted.length>oldDraw && view.page()===1,'return to a previously rendered page');
  assert.ok(calls.some(([version, number])=>version==='v5'&&number===1),'a new broadcast version is authorized by the server');
  latest = slide(5,'v6');
  timeline.push(latest);
  await until(()=>calls.some(([version])=>version==='v6'),'intermediate page request is stalled');
  latest = slide(8,'v7');
  timeline.push(latest);
  await until(()=>view.page()===8,'latest page catches up while past download is stalled');
  assert.deepEqual(painted.slice(-2),['1 / 9','8 / 9']);
  assert.ok(!calls.some(([version])=>version==='v7'),'inline PDF avoids a second HTTP request');
  assert.equal(workers.length,1,'successive slides reuse one PDF worker');
  releaseStalled(response);
  await new Promise(resolve=>setTimeout(resolve,25));
  assert.equal(lastRendered,'8 / 9','late old frame does not roll back the visible page');
  const drag = {pointerId:1,pointerType:'mouse',button:0,target:{closest:()=>true}};
  content.listeners.get('pointerdown')(drag);
  assert.ok(htmlClasses.has('live-selecting'));
  mockWindow.scrollY=180;
  windowListeners.get('scroll')();
  assert.equal(mockWindow.scrollY,120);
  latest = slide(9,'v8');
  timeline.push(latest);
  await until(()=>calls.some(([version])=>version==='v8'),'new page is fetched during text selection');
  assert.equal(view.page(),8,'selection keeps the current slide in place');
  windowListeners.get('pointerup')(drag);
  await until(()=>view.page()===9,'latest page resumes after selection');
  assert.ok(!htmlClasses.has('live-selecting'));
  const frame = content.querySelector('.live-pdf');
  const layer = frame.querySelector('.live-pdf-text');
  const anchor = {};
  layer.contains = node => node === anchor;
  frame.getBoundingClientRect = () => ({left:0,top:0,width:640,height:480});
  const rect = {left:130,top:90,right:220,bottom:114,width:90,height:24};
  const range = {startContainer:anchor,endContainer:anchor,getBoundingClientRect:()=>rect,
   getClientRects:()=>[rect],toString:()=> 'fixture selection'};
  textSelection = {anchorNode:anchor,isCollapsed:false,rangeCount:1,getRangeAt:()=>({cloneRange:()=>range})};
  ctx.document.fullscreenElement = panel;
  content.listeners.get('pointerdown')(drag);
  windowListeners.get('pointerup')(drag);
  assert.ok(menuClasses.has('selection-actions'));
  assert.equal(menu.style.top,'122px');
  panel.listeners.get('pointerdown')({target:menu});
  assert.ok(menuClasses.has('selection-actions'),'menu click preserves selected anchor');
  panel.listeners.get('pointerdown')({target:content});
  assert.ok(!menuClasses.has('selection-actions'),'outside press dismisses menu');
 } finally {
  releaseStalled(response);
  view.stop();
 }
 console.log('OK: live slide skips stale transitions and retries the latest page');
}

{
 // Student page errors: 409 means the shared page moved on (fetch the latest
 // state, no retry of the stale page); 401/403 means access ended (stop and
 // clear, and a slow render finishing later must not repaint the lesson).
 const liveSource = fs.readFileSync(path.join(root,'assets/qu-live.js'),'utf8')
  .replace("import(pdfBase + 'build/pdf.min.mjs')", 'loadFixtureRenderer()');
 function node(attrs = {}) {
  return {children:[], classes:(attrs.class || '').split(' '), style:{setProperty(){}}, clientWidth:640,
   textContent:attrs.text ?? '', classList:{add(){}, remove(){}, contains:() => false}, contains:() => false,
   append(...nodes){for (const n of nodes.filter(Boolean)) { n.parent = this; this.children.push(n); }},
   replaceChildren(...nodes){this.children=[]; this.append(...nodes);},
   remove(){this.parent.children=this.parent.children.filter(n=>n!==this);},
   querySelector(selector){
    for (const n of this.children) {
     if (n.classes.includes(selector.slice(1))) return n;
     const inner = n.querySelector(selector);
     if (inner) return inner;
    }
    return null;
   }, addEventListener(){}, removeEventListener(){}};
 }
 const error = status => Object.assign(new Error('fixture HTTP ' + status), {status});
 const slide = (page, version) => ({page, version, total:9, pdf:true});
 const page = {getViewport:({scale})=>({width:100*scale,height:100*scale,scale}),
  render:()=>({promise:Promise.resolve()}), streamTextContent(){}};
 async function until(condition, label) {
  const deadline = Date.now() + 1500;
  while (!condition() && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 5));
  assert.ok(condition(), label);
 }
 function harness(pageResponse, {parkMs = 40} = {}) {
  const parts = new Map();
  const panel = node();
  panel.querySelector = key => {
   if (key === '[data-live-confused]' || key === '[data-live-ask]') return null;
   if (!parts.has(key)) parts.set(key, node());
   return parts.get(key);
  };
  panel.getBoundingClientRect = () => ({left:0, top:0, width:640, height:480});
  const state = {latest: slide(1, 'v1'), polls: [], pages: [], cancelled: 0, panel};
  const api = async (pathname, {readBody, signal} = {}) => {
   const url = new URL(pathname, 'https://fixture.local');
   if (!url.pathname.includes('/page/')) {
    state.polls.push(Object.fromEntries(url.searchParams));
    // A poll with `after` parks until its timeout: this server never wakes it,
    // as when the presenter's change reached another API instance.
    await new Promise((resolve, reject) => {
     const wait = setTimeout(resolve, url.searchParams.has('after') ? parkMs : 4);
     signal?.addEventListener('abort', () => {
      clearTimeout(wait);
      state.cancelled += 1;
      reject(Object.assign(new Error('cancelled'), {status:0, detail:'cancelled'}));
     });
    });
    return {status:'OPEN', slide:state.latest, index:[], revision:'r-' + state.latest.version};
   }
   const version = url.pathname.split('/').pop();
   state.pages.push(version);
   return pageResponse(version, readBody, state);
  };
  const ctx = vm.createContext({
   window:{QU:{el:(tag, attrs, ...kids) => { const n = node(attrs); n.append(...kids); return n; }, LEVEL:{}},
    scrollX:0, scrollY:0, getSelection:() => null, addEventListener(){}, removeEventListener(){}},
   document:{addEventListener(){}, removeEventListener(){}, documentElement:{classList:{add(){}, remove(){}}}},
   innerHeight:720, devicePixelRatio:1, URLSearchParams, TextDecoder, setTimeout, clearTimeout, AbortController,
   loadFixtureRenderer: async () => ({GlobalWorkerOptions:{}, TextLayer:class {async render(){}},
    PDFWorker:class { constructor(){ this.promise = Promise.resolve(); } destroy(){} },
    getDocument:() => ({promise:Promise.resolve({getPage:async () => page, destroy:async () => {}, numPages:1})})}),
  });
  vm.runInContext(fs.readFileSync(path.join(root,'assets/qu-live-protocol.js'),'utf8'), ctx);
  vm.runInContext(liveSource, ctx);
  state.view = ctx.window.QU.createLiveView({api, session:'fixture', panel,
   initial:{status:'OPEN', slide:state.latest, index:[]}, onState(){}, onQuestion(){}});
  state.content = panel.querySelector('[data-live-content]');
  state.status = panel.querySelector('[data-live-status]');
  return state;
 }
 const pdfBody = readBody => readBody({headers:new Headers(), arrayBuffer:async () => new ArrayBuffer(10)});

 // 409: the presenter moved on before the student's page request was answered.
 const moved = harness((version, readBody, state) => {
  if (version === 'v1') { state.latest = slide(2, 'v2'); throw error(409); }
  return pdfBody(readBody);
 });
 try {
  await until(() => moved.view.page() === 2, 'student shows the latest page after a 409');
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.equal(moved.pages.filter(v => v === 'v1').length, 1, 'the stale page is not retried');
  assert.ok(moved.polls.some((poll, i) => i > 0 && !('after' in poll)), 'a 409 polls the latest state without waiting');
 } finally { moved.view.stop(); }

 // 409 while a poll is already parked on the old revision and is never woken.
 let staleAt;
 const parked = harness(async (version, readBody, state) => {
  if (version === 'v1') {
   await until(() => state.polls.some(poll => 'after' in poll), 'a poll parks before the page answers');
   state.latest = slide(2, 'v2');
   staleAt = performance.now();
   throw error(409);
  }
  return pdfBody(readBody);
 }, {parkMs: 1000});
 try {
  await until(() => parked.view.page() === 2, 'latest page shown after a 409 during a parked poll');
  const elapsed = performance.now() - staleAt;
  assert.equal(parked.cancelled, 1, 'the parked poll is cancelled');
  assert.ok(elapsed < 300, `latest page took ${elapsed.toFixed(0)} ms; the parked poll would wait 1000 ms`);
  assert.equal(parked.pages.filter(v => v === 'v1').length, 1, 'the stale page is not retried');
  parked.parkedMs = elapsed;
 } finally { parked.view.stop(); }

 // 403: access revoked while a slow page download is in flight.
 let finishSlow;
 const slow = new Promise(resolve => { finishSlow = resolve; });
 const revoked = harness(async (version, readBody) => {
  if (version === 'v1') { await slow; return pdfBody(readBody); }
  throw error(403);
 });
 try {
  await until(() => revoked.pages.includes('v1'), 'slow first page requested');
  revoked.latest = slide(3, 'v3');
  await until(() => revoked.pages.includes('v3'), 'next page requested after revocation');
  await until(() => revoked.status.textContent === '교안 접근 권한이 없습니다.', 'revocation stops the view');
  const pollsAtStop = revoked.polls.length;
  finishSlow();
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.equal(revoked.content.children.length, 0, 'a render finishing after revocation does not repaint');
  assert.equal(revoked.view.page(), null);
  assert.equal(revoked.polls.length, pollsAtStop, 'no polling after access ends');
  assert.equal(revoked.pages.filter(v => v === 'v3').length, 1, 'a revoked page is not retried');
 } finally { finishSlow(); revoked.view.stop(); }
 console.log('OK: student view refetches on 409 (parked poll cancelled, latest page in',
  parked.parkedMs.toFixed(0), 'ms) and stops on 401/403 without late repaint');
}

{
 // Live protocol rules on their own: decoding, poll query and version decisions.
 const ctx = vm.createContext({window:{QU:{el(){}}}, URLSearchParams, TextDecoder});
 vm.runInContext(fs.readFileSync(path.join(root,'assets/qu-live-protocol.js'),'utf8'), ctx);
 const P = ctx.window.QU.liveProtocol;
 assert.ok(ctx.window.QU.el, 'protocol keeps existing QU members');
 const plain = value => JSON.parse(JSON.stringify(value));

 assert.ok(P.isLivePage('application/vnd.question-up.live-page'));
 assert.ok(!P.isLivePage('application/json') && !P.isLivePage(null));
 const meta = new TextEncoder().encode(JSON.stringify({status:'OPEN', slide:{page:3, version:'v3', sequence:4}}));
 const pdf = new TextEncoder().encode('%PDF-1.7 page');
 const frame = new Uint8Array(4 + meta.length + pdf.length);
 new DataView(frame.buffer).setUint32(0, meta.length);
 frame.set(meta, 4); frame.set(pdf, 4 + meta.length);
 const decoded = P.decodeLiveFrame(frame.buffer);
 assert.deepEqual(plain({status:decoded.status, slide:decoded.slide}), {status:'OPEN', slide:{page:3, version:'v3', sequence:4}});
 assert.equal(new TextDecoder().decode(decoded.inlinePdf), '%PDF-1.7 page');
 assert.throws(() => P.decodeLiveFrame(frame.buffer.slice(0, 4 + meta.length)), /Incomplete/, 'metadata without a page');
 assert.throws(() => P.decodeLiveFrame(new ArrayBuffer(2)), /Incomplete/, 'truncated length prefix');

 const query = text => Object.fromEntries(new URLSearchParams(text));
 assert.deepEqual(query(P.pollQuery({})), {version:''});
 assert.deepEqual(query(P.pollQuery({version:'v1', stamp:'r1', indexVersion:'i1', inline:true})),
  {version:'v1', after:'r1', index_version:'i1', inline_page:'true', partial_page:'true'});
 assert.deepEqual(query(P.pollQuery({version:'v1', stamp:'r1', indexVersion:'i1', inline:true, fresh:true})),
  {version:'v1', index_version:'i1', inline_page:'true', partial_page:'true'}, 'right after a 409 the poll does not park');
 assert.deepEqual(query(P.pollQuery({version:'v1', stamp:'', inline:false})), {version:'v1', after:''});

 const s = (version, sequence) => ({version, sequence, page:sequence});
 let r = P.applyUpdate({slide:s('a',2), confirmed:s('a',2)}, {revision:'r9', slide:s('b',3)});
 assert.deepEqual(plain(r), {stamp:'r9', delay:0, stale:false, confirmed:s('b',3), changed:true});
 r = P.applyUpdate({slide:s('b',3), confirmed:s('b',3)}, {revision:'r9', slide:s('a',2)});
 assert.equal(r.stale, true, 'an older sequence never replaces the slide on screen');
 assert.deepEqual(plain(r.confirmed), s('b',3));
 r = P.applyUpdate({slide:s('a',2), confirmed:s('a',2)}, {partial:true, revision:'r9', slide:s('b',3)});
 assert.deepEqual([r.stamp, r.delay, r.changed], [undefined, 0, true], 'partial responses poll again at once without a stamp');
 r = P.applyUpdate({slide:s('a',2), confirmed:s('c',5)}, {slide:s('b',3)});
 assert.deepEqual([r.stamp, r.delay, r.stale, r.changed], [undefined, 2000, false, true]);
 assert.deepEqual(plain(r.confirmed), s('c',5), 'a newer confirmed publish is kept');
 r = P.applyUpdate({slide:s('a',2), confirmed:s('a',2)}, {revision:'r1', slide:s('a',2)});
 assert.equal(r.changed, false);
 r = P.applyUpdate({slide:s('a',2), confirmed:s('a',2)}, {revision:'r1', status:'CLOSED', slide:null});
 assert.deepEqual([r.stale, r.changed], [false, true], 'closing clears the slide');
 assert.deepEqual(plain(P.applyUpdate({slide:null, confirmed:null}, {revision:'r1', slide:{version:'x'}}).confirmed), {version:'x'});

 assert.ok(P.acceptsAcknowledgement(s('a',3), s('b',3)) && P.acceptsAcknowledgement(null, {}));
 assert.ok(!P.acceptsAcknowledgement(s('a',4), s('b',3)));

 const n = args => P.neighborPage({visiblePages:[], navigation:null, pageCount:5, ...args});
 assert.equal(n({visiblePages:[1,3,4], current:3, delta:1}), 4);
 assert.equal(n({visiblePages:[1,3,4], current:1, delta:-1}), undefined);
 assert.equal(n({navigation:{page:3, pdf:true, before:1, after:4}, current:3, delta:-1}), 1);
 assert.equal(n({navigation:{page:3, pdf:true, before:1, after:4}, current:2, delta:1}), 3);
 assert.equal(n({current:5, delta:1}), null);
 console.log('OK: live protocol decodes frames, builds poll queries and orders slide versions');
}

{
 const source = fs.readFileSync(path.join(root, 'assets/qu-teacher.js'), 'utf8');
 const nodes = new Map();
 const $ = id => {
  if (!nodes.has(id)) nodes.set(id, {});
  return nodes.get(id);
 };
 const state = {live: {items: ['first', 'second', 'third'].map(id => ({id, text:id, level_label:'깊은'}))}};
 const proj = {hidden:true, classList:{remove(){}}};
 const writes = [];
 let release;
 const blocked = new Promise(resolve => { release = resolve; });
 const api = async (url, options) => {
  writes.push({url, ...JSON.parse(JSON.stringify(options))});
  if (writes.length === 1) await blocked;
 };
 const ctx = vm.createContext({state, $, proj, api, setTimeout, performance,
  openProjector(){proj.hidden = false;}, globalError(message){throw Error(message);}});
 const start = source.indexOf('  function project(id)');
 const end = source.indexOf("  $('proj-prev').addEventListener", start);
 vm.runInContext(source.slice(start, end), ctx);
 const started = performance.now();
 ctx.project('first');
 const firstPaintMs = performance.now() - started;
 assert.equal($('proj-text').textContent, 'first');
 assert.equal(writes.length, 0, 'initial projection renders before any network request');
 assert.equal(state.live.prevId, 'third', 'previous wraps to the last question');
 while (!writes.length) await new Promise(resolve => setTimeout(resolve, 5));
 const nextStarted = performance.now();
 ctx.project(state.live.nextId);
 const nextPaintMs = performance.now() - nextStarted;
 assert.equal($('proj-text').textContent, 'second');
 ctx.project(state.live.nextId);
 assert.equal($('proj-text').textContent, 'third');
 assert.equal(writes.length, 1, 'a stalled write does not block UI or start an overlapping write');
 release();
 await state.live.projectionSync;
 assert.deepEqual(writes.map(({url, body}) => [url, body.displayed_ids]), [
  ['/v1/session-questions/first/project', []],
  ['/v1/session-questions/third/project', ['second']],
 ]);
 console.log('OK: question projection renders immediately and persists the latest selection in order',
  {firstUpdateMs: firstPaintMs.toFixed(2), nextUpdateMs: nextPaintMs.toFixed(2)});
}

{
 const start = quStudent.indexOf('  const EDIT_MULTIPLE_WARNING =');
 const end = quStudent.indexOf('  /* ---------- 입장', start);
 const elements = new Map();
 const el = (tag, attrs = {}, ...kids) => ({
  tag, attrs, kids, disabled: !!attrs.disabled, contains: () => false,
  replaceChildren(...children) { this.kids = children; },
  addEventListener(name, handler) { this[name] = handler; },
 });
 const $ = id => {
  if (!elements.has(id)) elements.set(id, el('div'));
  return elements.get(id);
 };
 const requests = [];
 const coaching = [];
 const replies = [];
 const ctx = vm.createContext({$, el, token: 'test', document: {}, clearTimeout(){}, setTimeout(){},
  st: {session: {id:'class', status:'OPEN', chat_open:true}, sentCount:0}, crypto: {randomUUID: () => 'batch-id'},
  updateComposer(){}, coachMsg(...parts){ replies.push(parts); }, hideThinking(){}, showThinking(){}, thinkingNode: null,
  renderCoaching(...parts){ coaching.push(parts); },
  api: async (path, options) => {
   if (path.endsWith('/mine')) return {
    suitability: {policy_version: 'test'}, items: [
     {id: 'd', revision_id: 'rev-d', suitability: {status: 'needs_revision'}},
    ],
   };
   requests.push({path, ...options});
   if (requests.length === 1) throw new Error('network error');
   return {submitted: options.body.items};
  },
 });
 vm.runInContext(quStudent.slice(start, end) + `
   batchSupported = true;
   for (const [id, status, deep] of [['a','eligible',true],['b','eligible',true],['c','needs_revision',true],['d','pending',true],['e','eligible',false]]) {
    drafts.set(id, {id, text: id, revision_id: 'rev-' + id, deep, suitability: {status, primary_reason: 'off_topic'}});
   }
   paintDrafts();`, ctx);
 const boxes = () => $('question-options').kids.map(card => card.kids[0].kids[0]);
 assert.deepEqual(Array.from(boxes(), box => box.disabled), [false, false]);
 for (const box of boxes().slice(0,2)) box.attrs.onchange({target:{checked:true}});
 assert.equal($('question-batch-send').textContent, '이 질문 보내기');
 assert.equal($('question-count').textContent, '보낼 수 있는 질문 2개', 'only sendable (deep + eligible) drafts are offered');
 assert.deepEqual(Array.from(boxes(), box => box.attrs.type), ['radio', 'radio'], 'one question only');
 assert.deepEqual(Array.from(vm.runInContext('Array.from(selected.keys())', ctx)), ['b'], 'picking a second question replaces the first');
 await $('question-batch-send').click();
 await $('question-batch-send').click();
 assert.equal(requests[0].path, '/v1/sessions/class/questions/submit-batch');
 assert.equal(JSON.stringify(requests[0].body), JSON.stringify(requests[1].body));
 assert.deepEqual(Array.from(requests[1].body.items, item => item.revision_id), ['rev-b']);
 assert.deepEqual(Array.from(boxes(), box => box.attrs.id), []);
 assert.equal(ctx.st.sentCount, 1);
 assert.equal($('question-selection').hidden, true, 'once one is sent the list closes');
 replies.length = 0;
 await ctx.refreshDrafts();
 assert.equal($('question-options').kids.length, 0);
 // 내 질문 분석 단추: 수업 중엔 보낸 뒤에, 수업이 끝나면 보낸 게 없어도 보인다.
 const mineRule = quStudent.match(/\$\('to-mine'\)\.hidden = (.+);/)[1];
 const mineHidden = (sentCount, status) => vm.runInNewContext(mineRule, {st: {sentCount, session: {status}}});
 assert.equal(mineHidden(0, 'OPEN'), true, 'during class nothing sent: hidden');
 assert.equal(mineHidden(0, 'PAUSED'), true, 'paused class nothing sent: hidden');
 assert.equal(mineHidden(1, 'OPEN'), false, 'during class after sending: shown');
 assert.equal(mineHidden(0, 'CLOSED'), false, 'after class ends: shown to everyone');
 assert.deepEqual(coaching, []);
 assert.equal(replies.length, 1);
 assert.equal(replies[0][0].attrs.class, 'question-rejection');
 assert.equal(replies[0][0].kids[0].attrs.text, '!');
 assert.equal(replies[0][0].kids[1].attrs.text, '반응만 적기보다 수업에서 궁금하거나 더 알아보고 싶은 내용을 적어 주세요.');
 await ctx.refreshDrafts();
 assert.equal(replies.length, 1, 'a subsequent poll does not repeat the rejection');
 console.log('OK: one sendable draft is chosen and submitted, other drafts stay out of the list, and network retries retain the batch ID');
}

{
 const card = student.match(/<details id="question-disclosure"[^>]*>/)?.[0];
 assert.ok(card && !/\bopen\b/.test(card), 'draft card starts collapsed');

 const nodes = new Map();
 const $ = id => {
  if (!nodes.has(id)) nodes.set(id, {
   value: '', style: {}, addEventListener(event, handler) { this[event] = handler; },
  });
  return nodes.get(id);
 };
 const requests = [];
 const drafts = new Map();
 const outcomes = [];
 const ctx = vm.createContext({
  $, drafts, token: 'test', st: {session: {id: 'class'}}, questionAnchor: null,
  liveView: null, pendingAsk: null, draftRead: 0, batchSupported: true, selected: new Map(),
  crypto: {randomUUID: () => String(requests.length)}, updateComposer(){}, paintDrafts(){},
  ASK_WAIT_MS: 75000, retryText: null, meMsg(){}, scrollThread(){}, renderCoaching(){}, scheduleDraftPoll(){}, coachMsg(){}, hideThinking(){}, showThinking(){}, thinkingNode: null,
  showDraftOutcome(draft){ outcomes.push(draft); },
  el: () => ({remove(){}}),
  api: async (url, options) => {
   requests.push({url, options});
   const id = url.includes('/revisions') ? 'q1' : 'q' + requests.length;
   const text = options.body.question ?? options.body.text;
   const status = text === '차단 예시' ? 'needs_revision' : 'eligible';
   return {id, level: 'mid', revision_id: 'rev' + requests.length, suitability: {status}};
  },
 });
 $('thread').append = () => {};
 const start = quStudent.indexOf("  $('composer').addEventListener('submit'");
 const end = quStudent.indexOf('  function renderCoaching(', start);
 vm.runInContext(quStudent.slice(start, end), ctx);
 const submit = async text => {
  $('q-input').value = text;
  await $('composer').submit({preventDefault(){}});
 };
 await submit('처음 작성한 질문입니다.');
 await submit('두 번째 질문도 저장합니다.');
 assert.deepEqual(requests.map(({url}) => url), [
  '/v1/sessions/class/questions', '/v1/sessions/class/questions',
 ]);
 assert.deepEqual([...drafts.keys()], ['q1', 'q2']);
 ctx.st.current = {...drafts.get('q1')};
 await submit('첫 번째 질문을 더 구체적으로 썼습니다.');
 assert.equal(requests[2].url, '/v1/session-questions/q1/revisions');
 assert.deepEqual([...drafts.keys()], ['q1', 'q2'], 'editing keeps the original position');
 assert.equal(drafts.get('q2').text, '두 번째 질문도 저장합니다.');
 assert.equal(ctx.st.current, null, 'the next entry starts a new draft after a revision');
 await submit('차단 예시');
 assert.deepEqual([...drafts.keys()], ['q1', 'q2']);
 assert.equal(outcomes.at(-1).suitability.status, 'needs_revision');
 console.log('OK: the card starts collapsed, new questions accumulate, and a revision changes only one draft');
}
{
 // Faculty hold the question chat: locked by default, unlocked from the live board.
 assert.ok(teacher.includes('id="chat-toggle"') && !teacher.includes('id="pause-toggle"'), 'the chat switch replaces the pause button');
 assert.ok(quTeacher.includes('/chat`, { method: \'PUT\', body: { open: !s.chat_open } }'), 'the switch flips the chat');
 assert.ok(student.includes('id="chat-lock"'), 'students see the locked notice');
 assert.ok(quStudent.includes("const openForQuestions = () => st.session?.status === 'OPEN' && chatOpen();"), 'writing needs an open chat');
 assert.ok(quStudent.includes("st.session?.chat_open === true"), 'a missing flag counts as locked');
 assert.ok(quStudent.includes("err.detail === 'CHAT_LOCKED') applyChat(false)"), 'a locked reply locks the screen');
 const css = fs.readFileSync(path.join(root,'assets/qu.css'),'utf8');
 assert.ok(css.includes('#screen-coach.is-chat-locked .composer-wrap'), 'the composer is hidden while locked');
 console.log('OK: the question chat stays locked until the teacher opens it');
}
{
 // Students read any page on their own; there is nothing for faculty to allow.
 assert.ok(!teacher.includes('id="browse-form"') && !teacher.includes('id="browse-pages"') && !teacher.includes('id="browse-all"') && !teacher.includes('id="browse-save"'), 'no page-access controls on the teacher screen');
 assert.ok(!quTeacher.includes("method: 'PUT', body })") || !quTeacher.includes('/browse`'), 'teacher no longer saves a page list');
 assert.ok(!quTeacher.includes('saveBrowse') && !quTeacher.includes('paintBrowse') && !quTeacher.includes('parsePages'), 'page-access code is gone');
 assert.ok(teacher.includes('id="browse-hint"') && teacher.includes('모든 쪽'), 'the teacher screen says students may read every page');
 assert.ok(teacher.includes('보여 주기 싫은 쪽은 업로드 전에 빼 주세요'), 'the teacher is told to remove pages before upload');
 assert.ok(!teacher.includes('나머지는 학생에게 보이지 않습니다'), 'the old claim that unapproved content is hidden from students is gone');
 assert.ok(teacher.split('숨긴 슬라이드').length - 1 >= 3, 'every teacher notice about lesson visibility names the hidden slides');
 assert.ok(student.includes('id="student-browse"') && student.includes('id="browse-view" data-copy-protected'), 'student viewer is copy-protected');
 assert.ok(quStudent.includes('#student-browse [data-copy-protected]'), 'copying from the viewer is blocked');
 assert.ok(quStudent.includes('/browse/${page}`') && quStudent.includes('{ raw: true }'), 'pages load one at a time');
 assert.ok(quStudent.includes('/live/page/${encodeURIComponent(browse.liveVersion)}'), 'the page being shared opens through the live route');
 assert.ok(!quStudent.includes('browse_pages') && !quStudent.includes('applyBrowse'), 'the student screen does not wait for a page list');
 {
  const from = quStudent.indexOf('const browsable = () =>'), to = quStudent.indexOf('function syncBrowseControls');
  const ctx = { browse: { total: 4 } }; vm.createContext(ctx);
  vm.runInContext(quStudent.slice(from, to) + ';this.list = Array.from(browsable());', ctx);
  assert.deepEqual(Array.from(ctx.list), [1, 2, 3, 4], 'every page up to the lesson total opens');
 }
 assert.ok(student.includes('id="stu-tabs"') && student.includes('id="tab-live"') && student.includes('id="tab-ask"') && student.includes('id="browse-ask"'), 'two folder tabs; asking lives in the viewer tab');
 assert.ok(!student.includes('data-live-actions') && !student.includes('id="browse-open"'), 'the shared-slide tab no longer carries the ask button');
 assert.ok(quStudent.includes('askable: false') && quStudent.includes('function askAbout('), 'the shared slide is read-only; questions attach from the viewer');
 const quLive = fs.readFileSync(path.join(root,'assets/qu-live.js'),'utf8');
 assert.ok(quLive.includes('window.QU.renderPdfImage') && quLive.includes('window.QU.renderPdfSelectable') && quLive.includes('window.QU.selectionAnchor'), 'standalone pages render with a selectable text layer');
 console.log('OK: students browse every page; faculty have no page list to manage');
}
{
 // 내 수업: each course can be deleted with a two-step confirm.
 assert.ok(quTeacher.includes("class: 'btn ghost sm course-delete'"), 'each course has a delete button');
 assert.ok(quTeacher.includes("api(`/v1/courses/${course.id}`, { method: 'DELETE' })"), 'delete calls the API');
 assert.ok(quTeacher.includes("btn.dataset.confirm !== '1'"), 'the first press only asks');
 console.log('OK: faculty can delete a course from 내 수업 after confirming');
}
{
 // Live broadcast must survive the sign-in token expiring mid-class and a failed whole-PDF download.
 const quApi = fs.readFileSync(path.join(root,'assets/qu-api.js'),'utf8');
 assert.ok(quApi.includes("renewApi('/v1/auth/refresh'") && quApi.includes('keepTokenFresh, tokenExpiry'), 'pages renew their token');
 assert.ok(quTeacher.includes('const api = client(() => token, lostAuth);'), 'a 401 tries to recover before signing out');
 assert.ok(quTeacher.includes("if (err.status === 401 && recovering)"), 'a publish retries after renewal');
 assert.ok(quStudent.includes('window.QU.keepTokenFresh'), 'students renew too');
 const quLive = fs.readFileSync(path.join(root,'assets/qu-live.js'),'utf8');
 assert.ok(quLive.includes("if (!deck && !slide) return null;") && !quLive.includes("if (!deck) return null;"), 'presenter can move without the whole PDF');
 assert.ok(quLive.includes("{raw: true, timeout: 180000}") && quLive.includes('loadDeck(attempt + 1)'), 'the whole PDF retries with a longer timeout');
 const ctx = {atob: s => Buffer.from(s, 'base64').toString('binary')}; vm.createContext(ctx);
 const start = quApi.indexOf('function tokenExpiry'), end = quApi.indexOf('// Renews the in-memory token');
 vm.runInContext(quApi.slice(start, end) + ';this.tokenExpiry=tokenExpiry;', ctx);
 const payload = Buffer.from(JSON.stringify({exp: 1700000000})).toString('base64url');
 assert.equal(ctx.tokenExpiry('h.' + payload + '.s'), 1700000000000);
 assert.equal(ctx.tokenExpiry('garbage'), null);
 console.log('OK: the live broadcast survives token expiry and a failed whole-PDF download');
}
{
 // A render failure must not leave '교안 화면을 불러오지 못했습니다' on screen: every view retries.
 const quLive = fs.readFileSync(path.join(root,'assets/qu-live.js'),'utf8');
 assert.ok(!quLive.includes("shown === 'stale' || faculty ||"), 'the presenter view retries too');
 assert.ok(quLive.includes('function resetPdfWorker') && quLive.includes('if (!httpError(err)) resetPdfWorker();'), 'a broken PDF.js worker is replaced');
 assert.ok(quLive.includes('deckRenderFailed();') && quLive.includes("pageFrame({...target, version, pdf: true}"), 'whole-PDF render failures fall back to the page route');
 assert.ok(quLive.includes('within(cached(key') && quLive.includes('RENDER_TIMEOUT'), 'hung renders time out');
 assert.ok(quLive.includes("text: '다시 불러오기'") && quLive.includes("document.addEventListener('visibilitychange', wake)"), 'manual retry and wake-up retry');
 assert.ok(!quLive.includes("status.textContent = '교안 화면을 불러오지 못했습니다.'"), 'no dead-end error text');
 console.log('OK: live pages keep retrying, replace broken PDF workers and never stick on a load error');
}
{
 // Starter questions (definitions, unclear targets, statements) are coached and the thread stays on them.
 assert.ok(quStudent.includes('if (res.revision_id && res.starter && res.coaching) {'), 'starter responses show coaching');
 assert.ok(!quStudent.includes('아래 질문을 참고해'), 'the old frame-pointing starter note is gone with the frames');
 console.log('OK: starter questions get coaching and continue as the same question');
}
{
 // While the AI answers, an animated status replaces the old one-line "살펴보는 중" text.
 const quApi = fs.readFileSync(path.join(root,'assets/qu-api.js'),'utf8');
 const quCss = fs.readFileSync(path.join(root,'assets/qu.css'),'utf8');
 assert.ok(quApi.includes('function thinking(') && quApi.includes("role: 'status', 'aria-live': 'polite'"), 'shared indicator with a polite status');
 assert.ok(quStudent.includes('showThinking();') && !quStudent.includes("class: 'typing'"), 'student chat uses the indicator');
 assert.ok(quStudent.includes('if (thinkingNode) thinkingNode.draftId = draft.id;') && quStudent.includes('hideThinking(draft.id);'), 'kept until the pending check shows its coaching');
 assert.ok(quStudent.includes('setTimeout(() => hideThinking(), ASK_WAIT_MS)') && quStudent.includes('const ASK_WAIT_MS = 75000;'), 'never spins forever: it waits a little longer than the 60 s the server gives one turn');
 assert.ok(!quStudent.includes('timeout: 90000') && quStudent.includes('timeout: ASK_WAIT_MS'), 'asking waits for the coach as long as the server does');
 assert.ok(quCss.includes('@keyframes qu-dot') && quCss.includes('.thinking-dots i{opacity:.7}.thinking-bar{display:none}'), 'animation with a reduced-motion fallback');
 console.log('OK: the chatbot shows an animated status while the AI answers');
}
{
 // Faculty interview (2026-11): QR entry added, 헷갈려요 removed.
 const studentHtml = fs.readFileSync(path.join(root,'student.html'),'utf8');
 const teacherHtml = fs.readFileSync(path.join(root,'teacher.html'),'utf8');
 const quLive = fs.readFileSync(path.join(root,'assets/qu-live.js'),'utf8');
 const quApi = fs.readFileSync(path.join(root,'assets/qu-api.js'),'utf8');
 const quTeacher = fs.readFileSync(path.join(root,'assets/qu-teacher.js'),'utf8');
 assert.ok(!studentHtml.includes('헷갈려요') && !teacherHtml.includes('data-live-confusion'), 'no 헷갈려요 button or counter');
 assert.ok(!quLive.includes('/confusion'), 'the live view sends no reactions');
 assert.ok(teacherHtml.includes('assets/vendor/qrcode-generator-1.4.4.js') && teacherHtml.includes('id="live-qr"') && teacherHtml.includes('id="proj-qr"'), 'QR on the code card and the full-screen code');
 assert.ok(quTeacher.includes("renderJoinQr($('live-qr'), session.join_code)") && quTeacher.includes("renderJoinQr($('proj-qr'), state.live.session.join_code)"), 'both QR codes drawn');
 // joinUrl builds the student link with the code (and the local API override only on localhost).
 const ctx = {location: {pathname: '/teacher.html', origin: 'https://learning-x-one.vercel.app', hostname: 'learning-x-one.vercel.app', search: '?api=http://evil.example'}, URL, URLSearchParams};
 vm.createContext(ctx);
 vm.runInContext(quApi.slice(quApi.indexOf('  function joinUrl(code)'), quApi.indexOf('  function qrSvg(')) + ';globalThis.joinUrl = joinUrl;', ctx);
 assert.equal(ctx.joinUrl('AB12CD'), 'https://learning-x-one.vercel.app/student.html?code=AB12CD');
 console.log('OK: QR entry links to the student page with the code; 헷갈려요 is gone');
}
{
 // Stage 4 cleanup: the student screen carries no plant, level marks, thinking-flow panel or question frames.
 // (Replaces the old cases for the thinking view, support bubble, reframe button, flow panel, frames and plant guide tips.)
 const studentHtml = fs.readFileSync(path.join(root,'student.html'),'utf8');
 assert.ok(!fs.existsSync(path.join(root,'assets/qu-plant.js')), 'qu-plant.js is deleted');
 for (const gone of ['qu-plant.js','plant-badge','plant-panel','panel-plant','panel-flow','panel-cap','panel-change','panel-tiphint','badge-plant','badge-level'])
  assert.ok(!studentHtml.includes(gone), `student.html has no ${gone}`);
 for (const gone of ['plant(', 'setStage', 'setThinkingStage', 'renderThinking', 'renderQuestionGuide', 'guideFor', 'useTemplate', 'supportBubble',
  'LEVEL_MARKS', 'THINK_MARKS', 'TEMPLATES', 'BLANK', 'question_frames', 'c.reframe', '처음 질문 다시 쓰기', 'c.reflection', 'level_visible', 'levelsVisible'])
  assert.ok(!quStudent.includes(gone), `qu-student.js no longer has ${gone}`);
 assert.ok(!/\.plant-|\.growth\b|\.opts?\b|\.flow\b|\.support\b/.test(fs.readFileSync(path.join(root,'assets/qu.css'),'utf8')), 'no plant, growth, option or flow CSS');
 assert.ok(!/\.level\b/.test(quStudent) && !quStudent.includes('levelText'), 'the student screen reads no level (the server no longer sends one)');
 console.log('OK: the student screen carries no plant, level marks, flow panel or question frames');
{ const stu = fs.readFileSync(path.join(root,'assets/qu-student.js'),'utf8');
  const html = fs.readFileSync(path.join(root,'student.html'),'utf8');
  const nav = html.indexOf('id="stu-tabs"'), box = html.indexOf('id="objective-box"'), slide = html.indexOf('id="student-slide"'), browse = html.indexOf('id="student-browse"');
  assert.ok(nav > 0 && box > nav && box < slide && box < browse, 'the learning objective box sits under the tabs and above the lesson panels');
  assert.ok(!/id="objective-box"[^>]*data-screen/.test(html), 'the box is not a screen, so both tabs keep it');
  assert.ok(stu.includes("$('objective-box-text').textContent = text"), 'the objective is inserted as plain text');
  assert.ok(stu.includes('learning_objective')&&stu.includes('paintObjective()'), 'the student page reads the objective from the session');
  assert.ok(/function hideTabs\(\) \{[^}]*objective-box'\)\.hidden = true/.test(stu), 'the box goes away with the tabs');
  console.log('OK: the learning objective box shows the faculty objective under the tabs'); }
 const teacherHtml = fs.readFileSync(path.join(root,'teacher.html'),'utf8');
 assert.ok(!teacherHtml.includes('lesson-model'), 'no lesson knowledge model panel on the objective step');
 console.log('OK: students see their thinking flow, not levels; the lesson knowledge model is retired');
}

{
 // Ride engine (frontend design spec 3b): pure math, event decision, and the state machine with a fake clock.
 const fixtures = JSON.parse(fs.readFileSync(path.join(root,'tests/fixtures/ride-responses.json'),'utf8'));
 const warnings = [];
 const consoleStub = {warn: (...a) => warnings.push(a.join(' ')), log(){}, error(){}};
 const load = (withTerrain = false) => {
  const win = {};
  const ctx = vm.createContext({window: win, console: consoleStub, setTimeout, clearTimeout, performance: {now: () => 0},
   CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } },
   document: {hidden: false, addEventListener(){}, removeEventListener(){}, createElement: () => makeEl()}});
  vm.runInContext(fs.readFileSync(path.join(root,'assets/qu-ride-copy.js'),'utf8'), ctx);
  if (withTerrain) vm.runInContext(fs.readFileSync(path.join(root,'assets/qu-ride-terrain.js'),'utf8'), ctx);
  if (withTerrain) vm.runInContext(fs.readFileSync(path.join(root,'assets/qu-ride-scene.js'),'utf8'), ctx);
  vm.runInContext(fs.readFileSync(path.join(root,'assets/qu-ride.js'),'utf8'), ctx);
  return win.QU;
 };
 function makeEl() {
  const classes = new Set(); const attrs = {}; const events = [];
  return {textContent: '', hidden: false, width: 0, height: 0, parentNode: null, events,
   classList: {add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c)},
   setAttribute(k, v) { attrs[k] = String(v); }, getAttribute: (k) => (k in attrs ? attrs[k] : null),
   addEventListener(){}, removeEventListener(){}, dispatchEvent(e) { events.push(e); },
   getBoundingClientRect: () => ({width: 360, height: 270}), getContext: null};
 }
 const fakeCtx = new Proxy({}, {get: (t, k) => (k in t ? t[k] : (k === 'createLinearGradient' || k === 'createRadialGradient' ? () => ({addColorStop(){}}) : () => {})),
  set: (t, k, v) => { t[k] = v; return true; }});
 function stage({canvas = true, reduced = false, terrain = false, seed} = {}) {
  const parts = {canvas: makeEl(), '#ride-odo': makeEl(), '#ride-gain': makeEl(), '#ride-notice': makeEl(), '#ride-live': makeEl()};
  if (terrain) { parts['#ride-terrain'] = makeEl(); parts['#ride-stamp'] = makeEl(); }
  if (canvas) parts.canvas.getContext = () => fakeCtx;
  const container = Object.assign(makeEl(), {querySelector: (sel) => parts[sel] || null});
  let t = 0; const rafs = [];
  const QU = load(terrain);
  const ride = QU.ride.mount(container, {now: () => t, raf: (fn) => rafs.push(fn), caf(){}, reducedMotion: reduced, seed});
  const tick = () => { t += 16; rafs.splice(0).forEach((fn) => fn(t)); };
  const run = async (promise, limit = 8000) => {
   let done = false; promise.then(() => { done = true; });
   for (let i = 0; i < limit / 16 && !done; i += 1) { tick(); await Promise.resolve(); }
   assert.ok(done, 'the event finished in time');
  };
  return {QU, ride, container, parts, run, tick, terrainEvents: () => container.events.filter((e) => e.type === 'ride:terrain'), odo: () => parts['#ride-odo'].textContent, state: () => container.getAttribute('data-state')};
 }
 const QU0 = load();
 const core = QU0.ride.core;

 // pure math: the speed profile integrates to exactly the meters gained
 for (const [name, tier] of Object.entries(core.TIERS)) {
  for (const vs of [0, 35]) {
   const D = tier.ms / 1000; const vp = core.peakSpeed(tier.meters, D, vs);
   assert.ok(Math.abs(core.posAt(D, D, vs, vp) - tier.meters) < 1e-6, `${name} ends exactly at +${tier.meters} m (vs=${vs})`);
   let sum = 0; const n = 20000;
   for (let i = 0; i < n; i += 1) sum += core.speedAt(((i + 0.5) / n) * D, D, vs, vp) * (D / n);
   assert.ok(Math.abs(sum - tier.meters) < 0.5, `${name} speed integral ${sum.toFixed(2)} matches ${tier.meters} m`);
  }
 }
 assert.deepEqual([100, 200, 300].map((m) => Math.round(core.peakSpeed(m, {100: 1.4, 200: 2.0, 300: 2.6}[m], m === 100 ? 35 : 35))), [93, 134, 156]);
 assert.deepEqual([6, 7, 8, 9, 10].map(core.beaconSize), [0, 0.3, 0.45, 0.65, 1]);
 assert.equal(core.formatMeters(1200), '1,200');
 assert.equal(core.plainMeters(1200), '1200', 'screen-reader numbers carry no thousands comma');

 // event decision (spec 3.1)
 const D = QU0.ride.decide;
 assert.deepEqual(JSON.parse(JSON.stringify(D(fixtures.judge_failed))), {type: 'fail', kind: 'judge'});
 assert.deepEqual(JSON.parse(JSON.stringify(D(fixtures.reply_failed))), {type: 'fail', kind: 'reply'});
 for (const [name, reason] of [['stall_statement', 'statement'], ['stall_gap', 'understanding_gap'], ['stall_request', 'request'], ['stall_off_topic', 'off_topic']])
  assert.deepEqual(JSON.parse(JSON.stringify(D(fixtures[name]))), {type: 'stall', reason});
 assert.deepEqual([D(fixtures.shallow).tier, D(fixtures.mid).tier, D(fixtures.deep).tier], ['shallow', 'mid', 'deep']);
 assert.equal(D(fixtures.tenth).arrive, true);
 assert.equal(D(fixtures.shallow).arrive, false);
 assert.equal(D(fixtures.bad_meters).type, 'ignore', 'an out-of-range gain is ignored, never rounded');
 assert.equal(D({}).type, 'ignore');
 assert.equal(D(null).type, 'ignore');
 assert.equal(D({advanced: false, reason: 'verification'}).type, 'ignore');
 assert.equal(D({status: 'no_model'}).type, 'ignore');

 // T1: one shallow event
 {
  const s = stage(); const seen = [];
  s.container.addEventListener = (n, f) => seen.push(n);
  const p = s.ride.advance(D(fixtures.shallow));
  assert.equal(s.state(), 'advancing');
  await s.run(p);
  assert.equal(s.odo(), '100');
  assert.equal(s.parts['#ride-gain'].textContent, '+100 m');
  assert.ok(s.parts['#ride-gain'].classList.contains('is-on'));
  assert.deepEqual(s.container.events.map((e) => [e.type, e.detail.meters]), [['ride:settled', 100]]);
  assert.equal(s.state(), 'idle');
  assert.equal(s.parts['#ride-live'].textContent, '질문이 이동 거리를 100미터 늘렸어요. 총 100미터예요.');
  s.ride.destroy();
 }
 // T2: mid then deep add up, and no level words appear in the fixed UI
 {
  const s = stage();
  await s.run(s.ride.advance(D(fixtures.shallow)));
  await s.run(s.ride.advance(D(fixtures.mid)));
  await s.run(s.ride.advance(D(fixtures.deep)));
  assert.equal(s.odo(), '600');
  const ui = Object.values(s.parts).map((n) => n.textContent).join('|');
  for (const word of ['얕음', '중간', '깊음', '얕은', '깊은', '인과']) assert.ok(!ui.includes(word), `no level word in the fixed ride UI: ${word}`);
  s.ride.destroy();
 }
 // T3: the four non-questions leave the odometer alone and show the copy
 {
  const s = stage();
  await s.run(s.ride.advance({tier: 'deep', meters_gained: 300, journey: null}));
  for (const name of ['stall_statement', 'stall_gap', 'stall_request', 'stall_off_topic']) {
   const reason = D(fixtures[name]).reason;
   await s.run(s.ride.stall(reason));
   assert.equal(s.odo(), '300', name);
   assert.equal(s.parts['#ride-notice'].textContent, QU0.rideCopy.notice[reason], name);
   assert.ok(!s.parts['#ride-gain'].classList.contains('is-on'), 'no gain chip on a stall');
   assert.equal(s.state(), 'idle');
  }
  assert.equal(s.parts['#ride-live'].textContent.includes('늘렸어요'), true, 'the earlier advance announcement stays; a stall writes nothing to #ride-live');
  s.ride.destroy();
 }
 // T4 (engine part): failures keep the odometer and show the failed line
 {
  const s = stage();
  await s.run(s.ride.advance(D(fixtures.shallow)));
  await s.run(s.ride.fail('judge'));
  assert.equal(s.odo(), '100');
  assert.equal(s.parts['#ride-notice'].textContent, '잠시 응답이 늦어지고 있어요. 다시 시도해 주세요');
  assert.equal(s.parts['#ride-notice'].getAttribute('data-kind'), 'fail');
  s.ride.destroy();
 }
 // T5: the tenth question arrives
 {
  const s = stage();
  s.ride.setJourney({meters: 1600, questions: 9, arrived: false});
  await s.run(s.ride.advance(D(fixtures.tenth)));
  assert.equal(s.state(), 'arrived');
  assert.equal(s.odo(), '1,800');
  assert.equal(s.parts['#ride-live'].textContent, '도착했어요. 총 1800미터예요. 축하드립니다! 1.8킬로미터를 달성했어요.');
  s.ride.destroy();
 }
 // T7: a bad gain is ignored by the screen and warned once by the engine
 {
  const s = stage(); warnings.length = 0;
  await s.run(s.ride.advance({tier: 'mid', meters_gained: 150, journey: null}));
  assert.equal(s.odo(), '0');
  assert.equal(warnings.length, 1);
  s.ride.destroy();
 }
 // server wins when the totals differ (spec 4.8)
 {
  const s = stage(); warnings.length = 0;
  await s.run(s.ride.advance({tier: 'shallow', meters_gained: 100, journey: {meters: 130, questions: 1, arrived: false}}));
  assert.equal(s.odo(), '130');
  assert.equal(warnings.length, 1);
  s.ride.destroy();
 }
 // T8: reduced motion updates at once, with no count-up
 {
  const s = stage({reduced: true});
  const p = s.ride.advance({tier: 'deep', meters_gained: 300, journey: null});
  await p;
  assert.equal(s.odo(), '300', 'final value without ticking a frame');
  assert.equal(s.state(), 'idle');
  s.ride.destroy();
 }
 // T9 (engine part): waiting shows the reading line and clears it when the answer comes
 {
  const s = stage();
  s.ride.waiting(true);
  assert.equal(s.state(), 'waiting');
  assert.equal(s.parts['#ride-notice'].textContent, '질문을 읽고 있어요');
  s.ride.waiting(false);
  assert.equal(s.parts['#ride-notice'].textContent, '');
  s.ride.destroy();
 }
 // T10: no canvas context -> the static picture and the plain DOM updates keep working
 {
  const s = stage({canvas: false});
  await s.run(s.ride.advance({tier: 'mid', meters_gained: 200, journey: null}));
  assert.equal(s.odo(), '200');
  assert.ok(s.parts.canvas.hidden, 'the canvas is hidden when it cannot draw');
  s.ride.destroy();
 }
 // T11: overlapping events end at the sum of every gain
 {
  const s = stage();
  const all = [s.ride.advance(D(fixtures.shallow)), s.ride.advance(D(fixtures.mid)), s.ride.advance(D(fixtures.deep))];
  await s.run(Promise.all(all));
  assert.equal(s.odo(), '600');
  s.ride.destroy();
 }
 // restore without animation, and a stage without markup is refused
 {
  const s = stage();
  s.ride.setJourney({meters: 1200, questions: 7, arrived: false});
  assert.equal(s.odo(), '1,200');
  assert.equal(s.ride.meters, 1200);
  const bare = Object.assign(makeEl(), {querySelector: () => null});
  assert.throws(() => QU0.ride.mount(bare, {}), /markup/);
  s.ride.destroy();
 }
 // Terrain legs: a new landscape every 1 km, random in distance (0-400 m after the mark) and in kind, fixed per seed
 {
  const TQ = load(true);
  const TR = TQ.rideTerrain;
  const plans = Array.from({length: 300}, (_, i) => TR.plan(`seed-${i}`));
  assert.deepEqual(TR.plan('same'), TR.plan('same'), 'the same seed draws the same road');
  const firsts = new Set(); const jitters = new Set();
  for (const legs of plans) {
   assert.equal(legs.length, 4); assert.deepEqual({id: legs[0].id, from: legs[0].from}, {id: 'meadow', from: 0}, 'every journey starts on the meadow');
   assert.equal(new Set(legs.map((l) => l.id)).size, 4, 'no terrain repeats in one journey');
   legs.slice(1).forEach((leg, i) => {
    const k = i + 1; const jitter = leg.from - k * 1000;
    assert.equal(leg.km, k); assert.ok(jitter >= 0 && jitter <= 400 && jitter % 100 === 0, `leg ${k} starts 0-400 m after the ${k} km mark in 100 m steps (${leg.from})`);
    assert.ok(Object.keys(TR.TERRAINS).includes(leg.id));
    if (k === 1) { firsts.add(leg.id); jitters.add(jitter); }
   });
  }
  assert.equal(firsts.size, 5, 'every terrain can be the first change'); assert.equal(jitters.size, 5, 'every 100 m offset happens');
  const legs = TR.plan('x');
  assert.deepEqual([0, 999, legs[1].from - 1, legs[1].from, legs[2].from, legs[3].from + 5000, NaN].map((m) => TR.indexAt(legs, m)), [0, 0, 0, 1, 2, 3, 0]);
  assert.equal(TR.mixColor('#000000', '#FFFFFF', 0.5), 'rgb(128,128,128)'); assert.equal(TR.mixColor('#102030', 'rgb(0,0,0)', 0), 'rgb(16,32,48)'); assert.equal(TR.mixColor('nope', '#fff', 0.2), 'nope');
  assert.equal(TR.seedFrom('s1', 'tok'), TR.seedFrom('s1', 'tok')); assert.notEqual(TR.seedFrom('s1', 'tok'), TR.seedFrom('s1', 'tok2')); assert.notEqual(TR.seedFrom('s1', 'tok'), TR.seedFrom('s2', 'tok'));
  assert.ok(!TR.seedFrom('s1', 'tok').includes('tok'), 'the token itself is not part of the seed');
  assert.notEqual(TR.seedFrom('s1', null), TR.seedFrom('s1', null), 'without a token every visit draws a new road');
  // the gate stands where the odometer reaches the mark: scene position and odometer agree at that instant
  const c0 = TQ.ride.core;
  for (const [m0, gain, vs] of [[900, 300, 0], [950, 200, 35], [1050, 100, 35], [0, 300, 0]]) {
   const tier = c0.tierOf(gain); const D = c0.TIERS[tier].ms / 1000; const vp = c0.peakSpeed(gain, D, vs); const b = m0 + Math.round(gain * 0.4);
   const gz = c0.gateZAt(10, m0, m0 + gain, b, D, vs, vp);
   assert.ok(gz > 10 && gz <= 10 + gain + 1e-6, 'the gate lies on the stretch driven in this event');
   let lo = 0; let hi = D; for (let i = 0; i < 60; i += 1) { const mid = (lo + hi) / 2; if (10 + c0.posAt(mid, D, vs, vp) < gz) lo = mid; else hi = mid; }
   const odo = m0 + gain * c0.easeOutCubic(Math.min(1, lo / (D * 0.8)));
   assert.ok(Math.abs(odo - b) < 0.5, `odometer ${odo.toFixed(2)} meets the mark ${b} where the bike meets the gate`);
  }
  // engine: crossing a mark switches the chip once, shows the stamp, tells screen readers, and fires ride:terrain
  const crossing = async (reduced) => {
   const s = stage({terrain: true, seed: 'alpha', reduced});
   const plan = s.ride.plan; const b1 = plan[1].from; const name1 = s.QU.rideCopy.terrain[plan[1].id];
   assert.equal(s.parts['#ride-terrain'].textContent, '초원'); assert.equal(s.parts['#ride-terrain'].getAttribute('data-terrain'), 'meadow');
   s.ride.setJourney({meters: b1 - 100, questions: 4, arrived: false});
   await s.run(s.ride.advance({tier: 'shallow', meters_gained: 100, journey: {meters: b1, questions: 5, arrived: false}}));
   assert.equal(s.terrainEvents().length, 1, `the ${b1} m mark itself counts as crossed`);
   assert.deepEqual(JSON.parse(JSON.stringify(s.terrainEvents()[0].detail)), {index: 1, id: plan[1].id, km: 1, from: b1, visited: ['초원', name1]});
   assert.equal(s.parts['#ride-terrain'].textContent, name1); assert.equal(s.parts['#ride-terrain'].getAttribute('data-terrain'), plan[1].id);
   assert.equal(s.parts['#ride-stamp'].textContent, s.QU.rideCopy.terrainEnter(1, name1)); assert.ok(s.parts['#ride-stamp'].classList.contains('is-on'));
   assert.ok(s.parts['#ride-live'].textContent.endsWith(s.QU.rideCopy.live.terrain(1, name1)), 'the live line names the new landscape');
   await s.run(s.ride.advance({tier: 'mid', meters_gained: 200, journey: {meters: b1 + 200, questions: 6, arrived: false}}));
   assert.equal(s.terrainEvents().length, 1, 'a mark counts once');
   assert.ok(!s.parts['#ride-live'].textContent.includes(s.QU.rideCopy.live.terrain(1, name1)), 'the next announcement does not repeat it');
   s.ride.destroy();
  };
  await crossing(false); await crossing(true);
  {
   const s = stage({terrain: true, seed: 'alpha'}); const plan = s.ride.plan; const b1 = plan[1].from;
   s.ride.setJourney({meters: b1 - 400, questions: 2, arrived: false});
   await s.run(s.ride.advance({tier: 'shallow', meters_gained: 100, journey: {meters: b1 - 300, questions: 3, arrived: false}}));
   assert.equal(s.terrainEvents().length, 0, 'no change before the mark'); assert.equal(s.ride.terrain, 'meadow');
   // a refresh restores the landscape of the odometer silently
   s.ride.setJourney({meters: plan[2].from + 50, questions: 8, arrived: false});
   assert.equal(s.terrainEvents().length, 0, 'restoring a journey announces nothing'); assert.equal(s.ride.terrain, plan[2].id);
   assert.equal(s.parts['#ride-terrain'].textContent, s.QU.rideCopy.terrain[plan[2].id]); assert.ok(!s.parts['#ride-stamp'].classList.contains('is-on'));
   assert.deepEqual(Array.from(s.ride.visited()), ['초원', 1, 2].map((k) => (k === '초원' ? k : s.QU.rideCopy.terrain[plan[k].id])));
   // the tenth question ends the count: the trail is shown and no landscape changes after it
   await s.run(s.ride.advance({tier: 'mid', meters_gained: 200, journey: {meters: plan[2].from + 250, questions: 10, arrived: true}}));
   const names = s.ride.visited();
   assert.equal(s.parts['#ride-stamp'].textContent, s.QU.rideCopy.congrats(c0.formatKm(plan[2].from + 250)), 'the congratulation comes first; the trail follows it later');
   assert.ok(s.parts['#ride-live'].textContent.includes(s.QU.rideCopy.live.trail(names)));
   assert.equal(s.terrainEvents().length, 0); assert.equal(s.state(), 'arrived');
   s.ride.destroy();
   assert.equal(s.parts['#ride-terrain'].textContent, '', 'destroy clears the chip');
  }
  // without the terrain module (or the chip) the engine still runs as before
  { const s = stage({seed: 'alpha'}); assert.equal(s.ride.terrain, 'meadow'); assert.equal(s.ride.plan.length, 1); s.ride.destroy(); }
  const copyNames = Object.values(TQ.rideCopy.terrain).join(' ');
  for (const word of ['얕음', '중간', '깊음', '얕은', '깊은', '인과']) assert.ok(!copyNames.includes(word) && !TQ.rideCopy.terrainEnter(1, '숲').includes(word), `no level word in terrain copy: ${word}`);
  assert.deepEqual(Object.keys(TQ.rideCopy.terrain).sort(), ['meadow', ...Object.keys(TR.TERRAINS)].sort(), 'every terrain has a name');
  console.log('OK: ride terrain — seeded legs every 1 km (0-400 m jitter), gates meet the odometer, chip/stamp/live/event, silent restore, trail on arrival');
 }

 // Arrival celebration: after the last question's response, a congratulation with the km reached and confetti
 {
  const c1 = QU0.ride.core;
  assert.deepEqual([1000, 1800, 2350, 2345, 3000, 1250].map(c1.formatKm), ['1', '1.8', '2.35', '2.35', '3', '1.25']);
  assert.equal(QU0.rideCopy.congrats('1.8'), '축하드립니다! 1.8 km를 달성하셨습니다!');
  const s = stage();
  s.ride.setJourney({meters: 1600, questions: 9, arrived: false});
  assert.equal(s.ride.cheering, false, 'no confetti before the last question');
  const done = s.ride.advance(D(fixtures.tenth));
  await s.run(done);
  assert.equal(s.ride.cheering, true, 'confetti plays once the bike reaches the gate');
  for (let i = 0; i < 260; i += 1) s.tick();
  assert.equal(s.ride.cheering, false, 'the confetti ends by itself');
  s.ride.destroy();
  const t1 = stage({terrain: true, seed: 'alpha'});
  t1.ride.setJourney({meters: 1600, questions: 9, arrived: false});
  await t1.run(t1.ride.advance(D(fixtures.tenth)));
  assert.equal(t1.parts['#ride-stamp'].textContent, QU0.rideCopy.congrats('1.8'));
  assert.equal(t1.parts['#ride-stamp'].getAttribute('data-kind'), 'cheer'); assert.ok(t1.parts['#ride-stamp'].classList.contains('is-on'));
  t1.ride.destroy();
  const calm = stage({terrain: true, seed: 'alpha', reduced: true});
  calm.ride.setJourney({meters: 1600, questions: 9, arrived: false});
  await calm.run(calm.ride.advance(D(fixtures.tenth)));
  assert.equal(calm.ride.cheering, false, 'reduced motion: the message shows, the confetti does not');
  assert.equal(calm.parts['#ride-stamp'].textContent, QU0.rideCopy.congrats('1.8'));
  calm.ride.destroy();
  console.log('OK: ride arrival — congratulation with km, confetti that ends, quiet under reduced motion');
 }
 // T13 (new files): the markup is in place but hidden until the screen code connects it
 const stuHtml = fs.readFileSync(path.join(root,'student.html'),'utf8');
 assert.match(stuHtml, /<div id="ride" class="ride" data-state="idle" role="group" aria-label="이동 거리" hidden>/);
 for (const id of ['ride-canvas', 'ride-odo', 'ride-gain', 'ride-notice', 'ride-live', 'ride-chip', 'ride-terrain', 'ride-stamp']) assert.ok(stuHtml.includes(`id="${id}"`), id);
 const order = [...stuHtml.matchAll(/<script src="assets\/([^"]+)"/g)].map((m) => m[1]);
 assert.ok(order.indexOf('qu-ride-copy.js') < order.indexOf('qu-ride.js') && order.indexOf('qu-ride.js') < order.indexOf('qu-student.js'), 'copy, engine, then the screen');
 assert.ok(order.indexOf('qu-ride-copy.js') < order.indexOf('qu-ride-terrain.js') && order.indexOf('qu-ride-terrain.js') < order.indexOf('qu-ride.js'), 'terrain plan loads between the copy and the engine');
 for (const file of ['qu-ride.js', 'qu-ride-copy.js', 'qu-ride-terrain.js', 'qu-ride-scene.js']) {
  const src = fs.readFileSync(path.join(root, 'assets', file), 'utf8');
  assert.doesNotMatch(src, /https?:\/\//, `${file} names no external host`);
  assert.doesNotMatch(src, /\.style\.[a-zA-Z]+\s*=|cssText/, `${file} sets no inline style`);
 }
 const copySrc = fs.readFileSync(path.join(root, 'assets/qu-ride-copy.js'), 'utf8');
 for (const word of ['얕음', '중간', '깊음', '인과 선행']) assert.ok(!copySrc.includes(word), `the copy never names levels or categories: ${word}`);
 // 1인칭 차: 앞바퀴는 지나온 길만큼 구르고, 서 있으면 서 있는다
 {
  const w = stage({terrain: true, seed: 'wheel'});
  const seen = [];
  w.QU.rideScene.drawCar = (_c, _w, _h, _u, st) => seen.push({turns: st.turns, spin: st.spin});
  w.ride.setJourney({meters: 0, questions: 0});
  const first = seen[seen.length - 1];
  assert.equal(first.spin, 0, 'standing still: the wheels do not spin');
  await w.run(w.ride.advance({type: 'advance', tier: 'deep', meters_gained: 300, journey: {meters: 300, questions: 1, arrived: false}}));
  const turns = seen.map((x) => x.turns);
  assert.ok(turns.every((t, i) => i === 0 || t >= turns[i - 1]), 'the wheels only ever roll forward');
  assert.ok(Math.abs(turns[turns.length - 1] - 300 / 40) < 0.7, `300 m of road is about 7.5 wheel turns (got ${turns[turns.length - 1].toFixed(2)})`);
  assert.ok(Math.max(...seen.map((x) => x.spin)) > 0.9, 'at speed the wheels are drawn as a blur');
  const settled = seen.length;
  w.ride.setJourney({meters: 300, questions: 1});
  assert.equal(seen[settled].turns, seen[settled - 1].turns, 'a redraw at rest does not turn the wheels');
  assert.equal(seen[settled].spin, 0);
 }
 assert.ok(fs.existsSync(path.join(root, 'assets/ride-fallback.svg')));
 console.log('OK: ride engine — exact distance profile, event decision, state machine, reduced motion, fallback, overlap, hygiene');
}

{
 // 1인칭 차 앞머리·앞바퀴와 지형별 길가 사물(qu-ride-scene.js)
 const win = {};
 const sctx = vm.createContext({window: win, console});
 vm.runInContext(fs.readFileSync(path.join(root, 'assets/qu-ride-scene.js'), 'utf8'), sctx);
 const S = win.QU.rideScene;
 assert.deepEqual([...S.themes].sort(), ['arctic', 'city', 'desert', 'forest', 'meadow', 'sea']);
 const recorder = () => {
  const log = [];
  const ctx = new Proxy({}, {get: (t, k) => (k in t ? t[k] : (k === 'createLinearGradient' || k === 'createRadialGradient' ? () => ({addColorStop(){}}) : (...a) => { log.push([k, ...a]); })),
   set: (t, k, v) => { t[k] = v; log.push(['set', k, v]); return true; }});
  return {ctx, log};
 };
 const row = (theme, side, n = 400) => Array.from({length: n}, (_, i) => S.pick(theme, i, side));
 const kindsOf = (theme) => new Set([...row(theme, -1), ...row(theme, 1)].filter(Boolean).map((p) => p.kind));
 for (const theme of S.themes) {
  const left = row(theme, -1); const right = row(theme, 1);
  assert.deepEqual(row(theme, -1), left, `${theme}: the same stretch of road always has the same things beside it`);
  const share = left.filter(Boolean).length / left.length;
  assert.ok(share > 0.3 && share < 0.8, `${theme}: roadside things stand on ${(share * 100).toFixed(0)}% of the stretches`);
  assert.notDeepEqual(left, right, `${theme}: the two sides are not mirror images`);
  assert.ok(kindsOf(theme).size >= 3, `${theme}: more than two kinds of things`);
  const at = left.map((p, i) => (p ? i : -1)).filter((i) => i >= 0);
  const gaps = new Set(at.slice(1).map((i, k) => i - at[k]));
  assert.ok(gaps.size >= 4, `${theme}: the spacing is irregular (${[...gaps].sort().join(',')})`);
  for (const p of left.concat(right).filter(Boolean)) {
   assert.ok(S.kinds.includes(p.kind), `${theme}: ${p.kind} has a drawing`);
   assert.ok(p.off >= 1.2 && p.off < 5.5 && p.size > 0.6 && p.size < 1.4, `${theme}: ${p.kind} stands clear of the road`);
  }
 }
 const has = (theme, ...kinds) => kinds.every((k) => kindsOf(theme).has(k));
 assert.ok(has('meadow', 'tree', 'bush', 'flowers'), 'meadow: trees, bushes, flowers');
 assert.ok(has('desert', 'cactus', 'shrub', 'rock') && !has('desert', 'pine') && !has('desert', 'palm'), 'desert: cactus, dry scrub, rock');
 assert.ok(has('city', 'tower', 'lamp'), 'city: buildings and lamps');
 assert.ok(has('sea', 'palm', 'reed', 'buoy'), 'sea: palms, beach grass, buoys');
 assert.ok(has('arctic', 'snowpine', 'crag', 'mound'), 'arctic: snowy pines, ice, snow mounds');
 assert.ok(has('forest', 'pine', 'fir', 'birch'), 'forest: pines, firs, birches');
 assert.ok(!has('forest', 'cactus') && !has('arctic', 'palm') && !has('city', 'tree'), 'nothing out of place in a theme');
 // every kind draws; a fast ride drags a faint ghost behind near things and not behind far ones
 const palette = {accent: '#2F7D4A'};
 for (const kind of S.kinds) {
  const {ctx, log} = recorder();
  S.drawProp(ctx, {kind, size: 1, tone: 0.5, n: 1, off: 1.5}, 100, 200, 90, palette, 0, 1);
  assert.ok(log.length > 1, `${kind} draws something`);
  assert.ok(!log.some((c) => c[0] === 'fillText' || c[0] === 'strokeText'), `${kind} writes no text`);
 }
 const ops = (streak, u) => { const {ctx, log} = recorder(); S.drawProp(ctx, {kind: 'tree', size: 1, tone: 0.5, n: 1, off: 1.5}, 100, 200, u, palette, streak, 1); return log.length; };
 assert.ok(ops(1, 90) > ops(0, 90) * 1.8, 'a fast ride leaves a ghost behind a near tree');
 assert.equal(ops(1, 10), ops(0, 10), 'far things get no ghost');
 // car: the front tyres roll with the road and are drawn as a blur when fast; no text, no brand
 const car = (turns, spin) => { const {ctx, log} = recorder(); S.drawCar(ctx, 440, 190, 190 / 240, {turns, spin, lamp: 1, body: '#E5484D', bodyDark: '#B3363B', stripe: '#F2C94C'}); return log; };
 const a = car(0, 0.5); const b = car(0.05, 0.5);
 const dashes = (log) => log.filter((c) => c[0] === 'set' && c[1] === 'lineDashOffset').map((c) => c[2]);
 assert.equal(dashes(a).length, 2, 'two front wheels');
 assert.notDeepEqual(dashes(a), dashes(b), 'the dashed band on the tyre side turns with the distance');
 const treadY = (log) => log.filter((c) => c[0] === 'fillRect' && Math.abs(c[4] - c[4] | 0) === 0).map((c) => c[2].toFixed(2)).join();
 assert.notEqual(treadY(a), treadY(b), 'the tread stripes move');
 assert.ok(car(0, 1.2).length > a.length, 'at speed the tyre side gets a blur band');
 assert.ok(!a.some((c) => c[0] === 'fillText' || c[0] === 'strokeText'), 'no text or brand on the car');
 assert.ok(a.some((c) => c[0] === 'ellipse'), 'the car is drawn with shapes');
 // F1 풍 차체: 좁은 앞머리·다층 윙·엔드플레이트·위시본, 오래된 브라우저에서도 도는 둥근 모서리, 실패하면 띠가 흐려짐
 assert.ok(!a.some((c) => c[0] === 'roundRect'), 'no roundRect: older browsers draw the tyres too');
 assert.ok(a.filter((c) => c[0] === 'arcTo').length >= 8, 'two rounded tyres');
 assert.ok(a.filter((c) => c[0] === 'bezierCurveTo').length >= 12, 'the nose is a long curved taper, not a block');
 assert.ok(a.filter((c) => c[0] === 'fill').length >= 20, 'wing planes, end plates, nose, side pods and tyres are all drawn');
 assert.ok(a.filter((c) => c[0] === 'stroke').length >= 12, 'wishbones, push rods and the wing edge line');
 const alphas = (lamp) => { const {ctx, log} = recorder(); S.drawCar(ctx, 440, 190, 190 / 240, {turns: 0, spin: 0, lamp, body: '#E5484D', bodyDark: '#B3363B', stripe: '#F2C94C'}); return log.filter((c) => c[0] === 'set' && c[1] === 'globalAlpha').map((c) => c[2]); };
 assert.ok(Math.min(...alphas(0)) < Math.min(...alphas(1)) - 0.1, 'when the answer is late the car\'s livery stripe dims');
 for (const [w, h] of [[360, 160], [440, 330], [900, 700]]) {
  const {ctx, log} = recorder(); S.drawCar(ctx, w, h, h / 240, {turns: 3.3, spin: 1.2, lamp: 1, body: '#E5484D', bodyDark: '#B3363B', stripe: '#F2C94C'});
  const nums = log.flatMap((c) => c.slice(1)).filter((v) => typeof v === 'number');
  assert.ok(nums.every(Number.isFinite), `${w}x${h}: every coordinate is a finite number`);
  const reach = Math.max(...log.filter((c) => c[0] === 'moveTo' || c[0] === 'lineTo').map((c) => -c[2]));
  assert.ok(reach <= h * 0.45, `${w}x${h}: the car stays in the lower part of the picture (reaches ${(reach / h * 100).toFixed(0)}%)`);
 }
 console.log('OK: first-person car and roadside — rolling front tyres, themed irregular trees and bushes, speed ghost, no text');
}

{
 // 내 질문 전체 분석: one page from one overview response, drawn with a tiny fake DOM (no inline style, no HTML strings).
 class FakeNode {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.kids = []; this.className = ''; this.own = ''; }
  set textContent(v) { this.own = String(v); }
  get textContent() { return this.own + this.kids.map((k) => k.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener() {}
  append(...n) { this.kids.push(...n); }
  replaceChildren(...n) { this.kids = n; }
 }
 const fakeDoc = { createElement: (t) => new FakeNode(t), createElementNS: (_n, t) => new FakeNode(t), createTextNode: (t) => { const n = new FakeNode('#text'); n.own = t; return n; } };
 const win = {};
 const dctx = vm.createContext({ window: win, document: fakeDoc, Node: FakeNode, console });
 // qu-api.js needs a real window; the dashboard only needs `el`, so give it the same helper as qu-api.js defines.
 vm.runInContext(`window.QU = { el: (tag, attrs = {}, ...children) => { const node = document.createElement(tag);
   for (const [k, v] of Object.entries(attrs)) { if (v === undefined || v === null || v === false) continue;
     if (k === 'class') node.className = v; else if (k === 'text') node.textContent = v;
     else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v); else node.setAttribute(k, v === true ? '' : String(v)); }
   for (const c of children.flat()) { if (c === null || c === undefined || c === false) continue; node.append(c instanceof Node ? c : document.createTextNode(String(c))); }
   return node; } };`, dctx);
 vm.runInContext(fs.readFileSync(path.join(root, 'assets/qu-dashboard.js'), 'utf8'), dctx);
 const walk = (n, f) => { f(n); n.kids.forEach((k) => walk(k, f)); };
 const all = (n) => { const out = []; walk(n, (x) => out.push(x)); return out; };
 const basis = (label, level) => ({ label, level, did: '했어요', why: '이유예요' });
 const turn = (n, text, advanced, label, level) => ({ turn: n, text, coach: '코치 말', advanced, gain_m: advanced ? 100 : 0, basis: basis(label, level) });
 const data = {
  session: { status: 'OPEN', course_title: '생물' },
  groups: [
   { id: 'a1', slide_page: 3, submitted: true, submitted_at: null, legacy: false, change: 'deeper', level: 'mid', change_label: '더 깊어졌어요', moved: 1,
     turns: [turn(1, '광합성이 뭐예요?', true, '정의', 'shallow'), turn(2, '그냥 알려 주세요', false, '요청', null)] },
   { id: 'b2', slide_page: null, submitted: true, submitted_at: null, legacy: false, change: 'same', level: 'deep', change_label: '깊이를 지켰어요', moved: 1,
     turns: [turn(3, '호흡과 뭐가 다른가요?', true, '비교', 'mid')] },
   { id: 'c3', slide_page: null, submitted: false, submitted_at: null, legacy: true, turns: [{ text: '예전 질문이에요', coach: null }] }],
  summary: { questions: 2, turns: 3, moved: 2, arrived: false, counted: 2, goal: 10 },
  growth: { first: '광합성이 뭐예요?', final: '호흡과 뭐가 다른가요?', change: 'deeper', message: '한 걸음 더 깊이 들어갔어요.' },
  mix: { levels: { shallow: 1, mid: 1, deep: 0, none: 1 }, kinds: [{ label: '정의', level: 'shallow', count: 1 }, { label: '요청', level: null, count: 1 }] },
  ride: { stops: [{ turn: 1, advanced: true, label: '정의', level: 'shallow', from: 0, to: 0.5 }, { turn: 2, advanced: false, label: '요청', level: null, from: 0.5, to: 0.5 },
                  { turn: 3, advanced: true, label: '비교', level: 'mid', from: 0.5, to: 1 }] },
  highlights: [], guide: null };
 const box = new FakeNode('div');
 win.QU.dashboard.renderOverview(box, data, { course: '생물' });
 const text = box.textContent;
 assert.ok(text.includes('내 질문 전체 분석') && text.includes('생물 · 수업 중'), 'title and class');
 assert.ok(text.includes('한눈에 보기') && text.includes('2 / 10') && text.includes('8번 더 하면 도착해요'), 'summary with the way to the arrival');
 assert.ok(text.includes('질문 여정') && text.includes('광합성이 뭐예요?') && text.includes('그냥 알려 주세요') && text.includes('호흡과 뭐가 다른가요?'), 'every turn on the one page, in one list');
 assert.ok(!text.includes('질문 1') && !text.includes('오늘의 성장') && !text.includes('처음 질문') && !text.includes('마지막 질문'), 'no per-question grouping and no growth card');
 assert.ok(!text.includes('더 깊어졌어요') && !text.includes('깊이를 지켰어요'), 'no per-question change tag');
 const nested = all(box).filter((n) => String(n.className).includes('qd-nested'));
 assert.equal(nested.length, 1, 'a remark that is not a question sits one level inside the question before it');
 assert.ok(nested[0].textContent.includes('그냥 알려 주세요') && !nested[0].textContent.includes('광합성이 뭐예요?'), 'only the non-question turn is nested');
 assert.ok(!text.includes('아직 패턴') && !text.includes('다음 수업 때 해 볼 것'), 'no insights in the response, no insight cards');
 assert.ok(text.includes('예전 기준으로 판정된 질문은 분석에 넣지 않았어요'), 'legacy question is noted, not analysed');
 assert.ok(text.includes('질문 종류 분포') && text.includes('얕은 질문') && text.includes('질문이 아닌 말') && text.includes('정의 1'), 'mix of kinds');
 assert.ok(text.includes('오늘의 라이딩'), 'one ride for all questions');
 const ids = all(box).map((n) => n.attrs.id).filter(Boolean);
 assert.deepEqual(ids, [], 'no per-question anchors: the live index is gone');
 assert.ok(all(box).every((n) => !('style' in n.attrs)), 'CSP: no style attributes');
 const bars = all(box).filter((n) => String(n.attrs.class || '').includes('qd-mixbar'));
 assert.deepEqual(bars.map((n) => n.attrs.width), ['70', '70', '70'], 'bars are sized by SVG attributes (1 of 3 turns each; the empty deep row has no bar)');
 // after the class ended, an unsent question says why; a student with nothing sent sees a plain message
 const closed = new FakeNode('div');
 win.QU.dashboard.renderOverview(closed, { ...data, session: { status: 'CLOSED' } }, {});
 assert.ok(closed.textContent.includes('수업 종료'), 'closed class');
 const none = new FakeNode('div');
 win.QU.dashboard.renderOverview(none, { session: { status: 'OPEN' }, groups: [], summary: { questions: 0, turns: 0, moved: 0, arrived: false, counted: 0, goal: 10 }, growth: null, mix: { levels: {}, kinds: [] }, ride: null, highlights: [], guide: null }, {});
 assert.ok(none.textContent.includes('아직 보낸 질문이 없어요'));
 console.log('OK: 내 질문 전체 분석 — one page for every question, summary, mix, ride, one list with nested non-questions, legacy and closed states');
}

{
 // Ride connected to the student screen (3b-2): the block between the ride markers, run with a stub controller.
 const fixtures = JSON.parse(fs.readFileSync(path.join(root,'tests/fixtures/ride-responses.json'),'utf8'));
 const src = fs.readFileSync(path.join(root,'assets/qu-student.js'),'utf8');
 const block = src.slice(src.indexOf('/* ride:start */'), src.indexOf('/* ride:end */'));
 assert.ok(block.length > 500, 'the ride block is present');
 const warnings = [];
 const win = {};
 const load = (name) => vm.runInContext(fs.readFileSync(path.join(root,'assets',name),'utf8'), ctxBase);
 const ctxBase = vm.createContext({window: win, console: {warn: (...a) => warnings.push(a.join(' ')), log(){}, error(){}}, setTimeout, clearTimeout,
  performance: {now: () => 0}, document: {hidden: false, addEventListener(){}, removeEventListener(){}}});
 load('qu-ride-copy.js'); load('qu-ride.js');
 const el = (tag, attrs = {}, ...kids) => ({tag, attrs, kids: kids.flat(), remove(){ this.removed = true; }, style: {vars: {}, setProperty(k, v) { this.vars[k] = v; }},
  get text() { return attrs.text; }});
 const text = (node) => (node.attrs && node.attrs.text) || (node.kids || []).map(text).join('');
 const make = () => {
  const calls = []; const messages = []; const thread = [];
  const nodes = {};
  const $ = (id) => (nodes[id] = nodes[id] || {hidden: false, textContent: '', attrs: {}, placeholder: '', addEventListener(){}, removeEventListener(){},
   append: (n) => thread.push(n)});
  const controller = {waiting: (on) => calls.push(['waiting', on]), advance: (e) => { calls.push(['advance', e.tier, e.meters_gained]); return Promise.resolve(); },
   stall: (r) => { calls.push(['stall', r]); return Promise.resolve(); }, fail: (k) => { calls.push(['fail', k]); return Promise.resolve(); },
   setJourney: (j) => calls.push(['setJourney', j.meters]), destroy(){}};
  const ctx = vm.createContext({window: win, console: {warn: (...a) => warnings.push(a.join(' ')), log(){}}, $, el,
   coachMsg: (...kids) => { const n = {kids}; messages.push(n); return n; }, nearBottom: () => true, scrollThread(){},
   document: {querySelectorAll: () => []}, thread, retryText: null, st: {sending: false}, updateComposer(){}});
  vm.runInContext(block + '\nthis.api = {renderRide, showOutage, isOutage, replyBubble, setRide(r){ ride = r; }, setSynced(v){ rideSynced = v; }, rideWaiting, statusBubble, pendingRetry(){ return retryText; }};', ctx);
  ctx.api.setRide(controller);
  return {api: ctx.api, calls, messages, thread, nodes, $, st: ctx.st};
 };
 const slotTexts = (msg) => msg.kids[0].kids.map((n) => [n.attrs.class, n.attrs.text, n.style.vars['--slot-delay']]);

 // T1/T2 screen side: a fixture becomes one ride call, and the reply shows its three slots in order
 {
  const t = make(); t.api.setSynced(true);
  t.api.renderRide({...fixtures.shallow}, null);
  assert.deepEqual(t.calls, [['advance', 'shallow', 100]]);
  assert.deepEqual(slotTexts(t.messages[0]).map((s) => s[0]), ['slot gist', 'slot answer', 'slot follow-up'], 'T6: gist, answer, follow-up in DOM order');
  assert.deepEqual(slotTexts(t.messages[0]).map((s) => s[2]), ['200ms', '500ms', '900ms']);
  t.api.renderRide({...fixtures.mid}, null); t.api.renderRide({...fixtures.deep}, null);
  assert.deepEqual(t.calls.map((c) => c[1]), ['shallow', 'mid', 'deep']);
  // T6: an empty answer slot is not drawn and the others keep their delays
  const e = make(); e.api.setSynced(true); e.api.renderRide({...fixtures.empty_slots}, null);
  assert.deepEqual(slotTexts(e.messages[0]).map((s) => s[0]), ['slot gist', 'slot follow-up']);
  assert.deepEqual(slotTexts(e.messages[0]).map((s) => s[2]), ['200ms', '900ms']);
  // the first event of a visit starts the stage from the server's total, so only this gain is animated
  const f = make(); f.api.renderRide({...fixtures.deep}, null);
  assert.deepEqual(f.calls, [['setJourney', 300], ['advance', 'deep', 300]]);
 }
 // T3: the four non-questions stall, add no gain, and off-topic keeps its short reply
 {
  for (const [name, reason] of [['stall_statement', 'statement'], ['stall_gap', 'understanding_gap'], ['stall_request', 'request'], ['stall_off_topic', 'off_topic']]) {
   const t = make(); t.api.renderRide({...fixtures[name]}, null);
   assert.deepEqual(t.calls, [['stall', reason]], name);
   assert.equal(t.messages.length, name === 'stall_off_topic' ? 1 : 0, name);
  }
 }
 // T4: failures show a status bubble that is not a coach message and carries no question
 {
  for (const [name, kind] of [['judge_failed', 'judge'], ['reply_failed', 'reply']]) {
   const f = make();
   f.api.renderRide({...fixtures[name]}, null);
   assert.deepEqual(f.calls, [['fail', kind]], name);
   assert.equal(f.messages.length, 0, 'no coach reply on a failure');
   assert.equal(f.thread[0].attrs.class, 'coach-status', name);
  }
  const t = make(); t.api.showOutage();
  assert.deepEqual(t.calls, [['fail', 'network']]);
  assert.equal(t.messages.length, 0, 'no coach message for an outage');
  assert.equal(t.thread[0].attrs.class, 'coach-status');
  assert.equal(t.thread[0].attrs.text, '잠시 응답이 늦어지고 있어요. 다시 시도해 주세요');
  assert.equal(t.thread[0].attrs.role, 'status');
  assert.ok(![0, 502, 503, 504].some((s) => !t.api.isOutage({status: s})) && !t.api.isOutage({status: 423}) && !t.api.isOutage({status: 409}), 'only outages, not a closed chat or a duplicate');
 }
 // A failed turn offers "다시 보내기": the same words go out again, once, without a second bubble of the student's own
 {
  const t = make(); const sent = [];
  t.$('composer').requestSubmit = () => sent.push(t.$('q-input').value);
  t.api.showOutage(undefined, '다시 보낼 질문이에요');
  const bubble = t.thread[0];
  assert.equal(bubble.attrs.class, 'coach-status has-action'); assert.equal(bubble.attrs.role, 'status');
  assert.equal(text(bubble.kids[0]), '잠시 응답이 늦어지고 있어요. 다시 시도해 주세요');
  const button = bubble.kids[1];
  assert.equal(button.tag, 'button'); assert.equal(button.attrs.text, '다시 보내기'); assert.equal(button.attrs.type, 'button');
  assert.deepEqual(t.calls, [['fail', 'network']]);
  button.attrs.onclick();
  assert.deepEqual(sent, ['다시 보낼 질문이에요'], 'the composer sends the same text again');
  assert.equal(t.api.pendingRetry(), '다시 보낼 질문이에요', 'the send is marked as a resend, so no second student bubble is drawn');
  assert.equal(bubble.removed, true, 'the failure bubble goes away once the resend starts');
  // while a send is running the button does nothing
  const u = make(); u.$('composer').requestSubmit = () => { throw new Error('must not send twice'); };
  u.api.showOutage(undefined, '또 보내요'); u.st.sending = true;
  u.thread[0].kids[1].attrs.onclick();
  assert.equal(u.thread[0].removed, undefined, 'a running send keeps the bubble and sends nothing');
  // a failure with no words to resend (a server status on a reloaded draft) offers no button
  const v = make(); v.api.showOutage('judge');
  assert.equal(v.thread[0].attrs.class, 'coach-status'); assert.equal(v.thread[0].kids.length, 0);
 }
 // T5: the tenth question adds the arrival bubble
 {
  const t = make(); t.api.setSynced(true); t.api.renderRide({...fixtures.tenth}, null);
  assert.deepEqual(t.calls, [['advance', 'mid', 200]]);
  assert.equal(t.thread[0].attrs.class, 'coach-status is-arrived');
  assert.equal(t.thread[0].attrs.text, '축하드립니다! 1.8 km를 달성하셨습니다! 오늘 수업의 질문 여정을 마쳤어요.', 'the closing line names the distance reached in km');
 }
 // T7: an out-of-range gain moves nothing and warns once
 {
  const t = make(); warnings.length = 0;
  t.api.renderRide({...fixtures.bad_meters}, null);
  assert.deepEqual(t.calls, []);
  assert.equal(warnings.length, 1);
 }
 // T9: waiting follows the thinking indicator, and the composer is reopened by the existing finally
 {
  const t = make(); t.api.rideWaiting(true); t.api.rideWaiting(false);
  assert.deepEqual(t.calls, [['waiting', true], ['waiting', false]]);
  assert.match(src, /showThinking\(\) \{[\s\S]{0,260}rideWaiting\(true\)/);
  assert.match(src, /thinkingNode = null;\s+rideWaiting\(false\);/);
  assert.match(src, /finally \{\s+if \(token === access\) \{ st\.sending = false; updateComposer\(\); paintDrafts\(\); \}/, 'the composer is reopened even when the answer fails');
 }
 // T10: no engine -> the old screen is untouched; a missing ride never throws
 {
  const t = make(); t.api.setRide(null);
  assert.doesNotThrow(() => t.api.renderRide({...fixtures.shallow}, null));
  assert.equal(t.messages.length, 1, 'the reply still shows');
  assert.doesNotThrow(() => t.api.showOutage());
 }
 // wiring: old-shape rows get only a status bubble; no-model classes hide the stage; the stage opens with the coach screen
 assert.match(src, /c\.status === 'reply_failed' \|\| \(c\.reply && typeof c\.reply === 'object'\)\)\) return renderRide\(c, draft\)/);
 assert.match(src, /c\.status === 'no_model'\) \{[^}]*hideRide\(\)/);
 assert.match(src, /showScreen\('coach'\);\s+mountRide\(\);/);
 assert.ok(!/ride-plant|rideLevel/.test(src));
 // T12: the entry, composer and sent-question screens keep their ids and handlers
 for (const frag of ["$('composer').addEventListener('submit'", 'async function submitCurrent()', 'function showSent(res)', 'async function showDashboard()', 'id="question-selection"'])
  assert.ok(src.includes(frag) || stuHtmlHas(frag), frag);
 function stuHtmlHas(frag) { return fs.readFileSync(path.join(root,'student.html'),'utf8').includes(frag); }
 // T13: still no inline style or script in the page, and no new external host in the screen code
 assert.doesNotMatch(fs.readFileSync(path.join(root,'student.html'),'utf8'), /\sstyle=/);
 console.log('OK: ride connected to the student screen — events, three-slot reply, outage bubble, arrival, waiting, fallbacks');
}

// 수업 평가: after the class ends, a school-account student rates (stars required, review optional) before the analysis
{
 const html = fs.readFileSync(path.join(root,'student.html'),'utf8');
 const src = fs.readFileSync(path.join(root,'assets/qu-student.js'),'utf8');
 const css = fs.readFileSync(path.join(root,'assets/qu-dashboard.css'),'utf8');
 for (const id of ['screen-feedback', 'feedback-form', 'fb-stars', 'fb-comment', 'fb-send', 'fb-privacy', 'fb-error'])
  assert.ok(html.includes(`id="${id}"`), `student.html has ${id}`);
 assert.match(html, /id="fb-send"[^>]*disabled/, 'the send button starts disabled: the rating is required');
 assert.match(html, /id="fb-comment"[^>]*maxlength="500"/, 'the review stops at 500 characters, as the server does');
 assert.ok(!/id="fb-skip"|건너뛰기/.test(html), 'no way to skip the rating');
 assert.match(html, /별점과 후기는 내 이름·학교 이메일과 함께 교수자에게 전달돼요/, 'the screen says who sees the review');
 assert.ok(html.includes('수업이 끝나면 남기는 별점과 후기도 이름과 함께'), 'the join screen tells school-account students about it');
 assert.ok(fs.readFileSync(path.join(root,'teacher.html'),'utf8').includes('수업 후기는 이름과 함께'), 'the teacher page role card says the same');
 // the gate sits between the closed-class overview and the analysis, and only a closed class asks
 assert.match(src, /closed && await ratingRequired\(read\)/);
 assert.match(src, /api\(`\/v1\/sessions\/\$\{st\.session\.id\}\/feedback\/me`\)/);
 assert.match(src, /method: 'POST', body: \{ rating: feedback\.rating, comment: \$\('fb-comment'\)\.value\.trim\(\) \|\| null \}/);
 assert.match(src, /feedback\.sending = false;\s+showDashboard\(\);/, 'sending the rating opens the analysis');
 assert.match(src, /catch \{ return false; \}/, 'if the check fails the analysis still opens');
 assert.match(src, /name === 'feedback'\) hideTabs\(\)|name === 'feedback'\) hideTabs/, 'the rating screen has no tabs');
 // five stars, one of them chosen, each a labelled radio button; no style attribute is set from script
 assert.match(src, /\[1, 2, 3, 4, 5\]\.map\(\(n\) => el\('button'/);
 assert.match(src, /role: 'radio'/);
 assert.ok(css.includes('.fb-star.on'), 'chosen stars are drawn with a class');
 const rating = src.slice(src.indexOf('수업 평가 (수업이 끝난 뒤'), src.indexOf("$('dashboard-back').addEventListener"));
 assert.ok(rating.length > 500 && !/\.style\b|cssText|innerHTML|localStorage|cookie/.test(rating), 'the rating code stays inside the page rules');
 // students never read level words on this screen
 const screen = html.slice(html.indexOf('id="screen-feedback"'), html.indexOf('id="screen-dashboard"'));
 for (const word of ['얕음', '중간', '깊음', '얕은', '깊은', '인과']) assert.ok(!screen.includes(word) && !rating.includes(word), `no level word: ${word}`);
 console.log('OK: class rating screen — required stars, optional review, gate before the analysis, privacy copy');
}

// 학생 대시보드 분석 결과: 패턴 · 빌드업 · 좋은 점/아쉬운 점 · 다음 수업 행동 (서버가 계산한 insights를 그대로 그린다)
{
 const dashSrc = fs.readFileSync(path.join(root, 'assets/qu-dashboard.js'), 'utf8');
 const sample = JSON.parse(fs.readFileSync(path.join(root, 'tools/dashboard-preview/overview.json'), 'utf8'));
 class N { constructor(t){this.tag=t;this.attrs={};this.kids=[];this.className='';this.textContent_=null;}
  setAttribute(k,v){this.attrs[k]=v;} addEventListener(){} append(...c){this.kids.push(...c);} replaceChildren(...c){this.kids=c;}
  set textContent(v){this.kids=[];this.textContent_=String(v);} get textContent(){return (this.textContent_||'')+this.kids.map((k)=>k.textContent).join(' ');} }
 const doc = { createElement: (t) => new N(t), createElementNS: (ns, t) => new N(t), createTextNode: (t) => { const n = new N('#text'); n.textContent_ = String(t); return n; } };
 const ctx = vm.createContext({ window: {}, document: doc, Node: N, console });
 vm.runInContext(`window.QU = { el: (tag, attrs = {}, ...children) => { const node = document.createElement(tag);
   for (const [k, v] of Object.entries(attrs)) { if (v === undefined || v === null || v === false) continue;
     if (k === 'class') node.className = v; else if (k === 'text') node.textContent = v; else node.setAttribute(k, v === true ? '' : String(v)); }
   for (const c of children.flat()) { if (c === null || c === undefined || c === false) continue; node.append(c instanceof Node ? c : document.createTextNode(String(c))); }
   return node; } };`, ctx);
 vm.runInContext(dashSrc, ctx);
 const all = (n) => [n, ...n.kids.flatMap((k) => (k instanceof N ? all(k) : []))];
 const cls = (n) => String(n.className || n.attrs.class || '');
 const box = new N('div');
 ctx.window.QU.dashboard.renderOverview(box, sample, { course: '생물' });
 const text = box.textContent;
 // each part of the analysis is on the page
 for (const frag of ['내 질문 패턴', '빌드업', '좋은 점과 아쉬운 점', '다음 수업 때 해 볼 것', '써 볼 질문 틀'])
  assert.ok(text.includes(frag), `the page shows ${frag}`);
 assert.ok(!text.includes('잘된 점'), 'the old praise card gives way to the review (no duplicate)');
 const ins = sample.insights;
 for (const p of ins.patterns) assert.ok(text.includes(p.title) && text.includes(p.detail), `pattern ${p.code}`);
 for (const s of ins.review.strengths) assert.ok(text.includes(s.title) && text.includes(s.principle), `strength ${s.title}`);
 for (const a of ins.actions) assert.ok(text.includes(a.title) && text.includes(a.how) && text.includes(a.frame), `action ${a.code}`);
 assert.ok(text.includes(ins.buildup.message), 'the build-up sentence');
 // build-up: one bar (or a stop dot) per turn, sized by SVG attributes only
 const bars = all(box).filter((n) => cls(n).includes('qd-bu-bar'));
 const dots = all(box).filter((n) => cls(n).includes('qd-bu-stop'));
 assert.equal(bars.length + dots.length, ins.buildup.steps.length, 'every turn is a bar or a stop');
 assert.equal(dots.length, ins.buildup.steps.filter((s) => !s.level).length);
 assert.ok(bars.every((b) => Number(b.attrs.height) > 0 && !('style' in b.attrs)), 'bar heights are attributes');
 const heights = (lv) => bars.filter((b) => cls(b).includes('lv-' + lv)).map((b) => Number(b.attrs.height));
 assert.ok(Math.max(...heights('shallow')) < Math.min(...heights('mid')) && Math.max(...heights('mid')) < Math.min(...heights('deep')), 'deeper is taller');
 // the tag follows the server's wording, and nothing on the page sets a style or injects HTML
 assert.ok(all(box).every((n) => !('style' in n.attrs)), 'CSP: no style attributes');
 assert.ok(!/innerHTML|insertAdjacentHTML|\.style\.|cssText/.test(dashSrc), 'no HTML strings or style writes in the dashboard code');
 // empty sides are plain sentences, never invented praise or blame
 const thin = new N('div');
 ctx.window.QU.dashboard.renderOverview(thin, { ...sample, insights: { ...ins, review: { strengths: [], gaps: [{ principle: '질문으로 묻기', title: '질문이 아닌 말이 많았어요', detail: '5번 중 3번', why: '물음표로 끝나게 써 보세요', quote: null }] }, actions: [] } }, {});
 assert.ok(thin.textContent.includes('아직 뽑을 좋은 점이 없어요'), 'no strengths: said plainly');
 assert.ok(thin.textContent.includes('질문이 아닌 말이 많았어요') && !thin.textContent.includes('눈에 띄는 아쉬운 점은 없어요'));
 const onlyGood = new N('div');
 ctx.window.QU.dashboard.renderOverview(onlyGood, sample, {});
 assert.ok(onlyGood.textContent.includes('눈에 띄는 아쉬운 점은 없어요'), 'no gaps: said plainly');
 assert.ok(!thin.textContent.includes('다음 수업 때 해 볼 것'), 'no actions, no card');
 // nothing to say at all: the review card is hidden
 const quiet = new N('div');
 ctx.window.QU.dashboard.renderOverview(quiet, { ...sample, insights: { ...ins, review: { strengths: [], gaps: [] } } }, {});
 assert.ok(!quiet.textContent.includes('좋은 점과 아쉬운 점'));
 // other students never appear in this analysis
 for (const word of ['다른 학생', '평균', '순위']) assert.ok(!text.includes(word), `no ${word}`);
 console.log('OK: 학생 대시보드 분석 결과 — patterns, build-up bars, good points and gaps, next-class actions');
}

{
 // 교수자 수업 대시보드: 지난 수업 결과 → 대시보드, CSV 탭 삭제, 탭 다섯 개를 실제 응답 모양(sample.json)으로 그림.
 const T = fs.readFileSync(path.join(root, 'teacher.html'), 'utf8');
 const TS = fs.readFileSync(path.join(root, 'assets/qu-teacher.js'), 'utf8');
 const FS = fs.readFileSync(path.join(root, 'assets/qu-faculty.js'), 'utf8');
 const FC = fs.readFileSync(path.join(root, 'assets/qu-faculty.css'), 'utf8');
 // 화면 연결
 assert.ok(!T.includes('export-csv') && !T.includes('CSV') && !T.includes('screen-end'), 'the CSV download and the old end screen are gone');
 assert.ok(!TS.includes('/export') && !TS.includes('renderEnd') && !TS.includes('.csv'), 'the teacher script no longer downloads CSV');
 assert.ok(TS.includes("href: `#dashboard/${c.lastSession.id}`, text: '지난 수업 결과'"), '지난 수업 결과 opens the dashboard');
 assert.ok(!/go\(`end\//.test(TS), 'a finished class opens the dashboard, never the old end screen');
 assert.ok(TS.includes("case 'end': return go(`dashboard/${a}`)"), 'old #end links still land on the dashboard');
 assert.ok(TS.includes("case 'dashboard': return await renderDashboard(a, b, c)"), 'dashboard route with tab and student number');
 assert.ok(TS.includes('$(\'live-dashboard\').href'), 'the live screen links to the dashboard');
 assert.ok(TS.includes('state.dashTimer') && TS.includes('document.hidden') && TS.includes('DASH_REFRESH_MS = 15000'), 'auto refresh every 15 s while the class runs, paused in a hidden tab');
 assert.ok(TS.includes("session.status !== 'CLOSED'") && TS.includes('key === d.key'), 'no refresh after the class ends; repaint only when something changed');
 const order = [...T.matchAll(/<script src="assets\/([^"]+)"/g)].map((m) => m[1]);
 assert.ok(order.indexOf('qu-capture.js') < order.indexOf('qu-teacher.js') && order.indexOf('qu-faculty.js') < order.indexOf('qu-teacher.js') && order.indexOf('qu-api.js') < order.indexOf('qu-faculty.js'), 'faculty modules load before the teacher script');
 assert.ok(T.includes('assets/qu-faculty.css'));
 assert.ok(!/url\(|@import/.test(FC), 'the faculty stylesheet loads nothing from outside');
 assert.ok(!/innerHTML|insertAdjacentHTML|\.style\.|cssText|setAttribute\(\s*['"]style/.test(FS), 'no HTML strings or style writes in the faculty view');
 // 그리기
 class N {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.kids = []; this.className = ''; this.own = ''; }
  set textContent(v) { this.own = String(v); }
  get textContent() { return this.own + this.kids.map((k) => k.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(type, fn) { (this.on = this.on || {})[type] = fn; }
  append(...n) { this.kids.push(...n); }
  replaceChildren(...n) { this.kids = n; }
 }
 const doc = { createElement: (t) => new N(t), createElementNS: (_n, t) => new N(t), createTextNode: (t) => { const n = new N('#text'); n.own = t; return n; } };
 const win = {};
 const ctx = vm.createContext({ window: win, document: doc, Node: N, console });
 vm.runInContext(`window.QU = { el: (tag, attrs = {}, ...children) => { const node = document.createElement(tag);
   for (const [k, v] of Object.entries(attrs)) { if (v === undefined || v === null || v === false) continue;
     if (k === 'class') node.className = v; else if (k === 'text') node.textContent = v;
     else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v); else node.setAttribute(k, v === true ? '' : String(v)); }
   for (const c of children.flat()) { if (c === null || c === undefined || c === false) continue; node.append(c instanceof Node ? c : document.createTextNode(String(c))); }
   return node; } };`, ctx);
 vm.runInContext(FS, ctx);
 const F = win.QU.faculty;
 const data = JSON.parse(fs.readFileSync(path.join(root, 'tools/faculty-preview/sample.json'), 'utf8'));
 const walk = (n, f) => { f(n); n.kids.forEach((k) => walk(k, f)); };
 const all = (n) => { const out = []; walk(n, (x) => out.push(x)); return out; };
 const cl = (n) => (n.className && n.className.baseVal !== undefined ? n.className.baseVal : n.className) || n.attrs.class || '';
 assert.deepEqual([...F.TABS].map((t) => t[1]), ['수업 한눈에', '질문 지도', '통계', '후기'], 'four tabs: no one-student screens');
 const sid = 'sample';
 // 수업 한눈에
 const ov = F.overview({ analysis: data.analysis, feedback: data.feedback }, { sessionId: sid, status: 'CLOSED' });
 const ovt = ov.textContent;
 for (const word of ['입장한 학생', '12명', '정 · 반 · 합', '처음 던진 질문', '코치가 되물어도 막힌 곳', '마지막으로 보낸 질문', '3.8 / 5', '혼란이 모인 쪽 상위 3개']) assert.ok(ovt.includes(word), `overview: ${word}`);
 assert.ok(ovt.includes('참고용 · 12명'), 'fewer than 30 students: the distance is marked 참고용');
 assert.ok(all(ov).every((n) => !('style' in n.attrs)), 'CSP: no style attributes');
 assert.ok(all(ov).some((n) => n.tag === 'a' && n.attrs.href === '#dashboard/sample/map'), 'overview links to the question map');
 assert.ok(!('students' in F) && !('student' in F), 'no per-student views');
 const few = JSON.parse(JSON.stringify(data.analysis)); few.distance.sample = { n: 3, small: true, reference_only: true };
 assert.ok(F.overview({ analysis: few, feedback: data.feedback }, { sessionId: sid, status: 'CLOSED' }).textContent.includes('표본 적음 · 3명'), 'under five: 표본 적음');
 const none = JSON.parse(JSON.stringify(data.analysis)); none.analysed.questions = 0; none.distance.sample = { n: 0, small: true, reference_only: true }; none.distance.mean = null;
 assert.ok(F.overview({ analysis: none, feedback: { ...data.feedback, rating: { average: null, count: 0, distribution: {} } } }, { sessionId: sid, status: 'OPEN' }).textContent.includes('아직 분석할 질문이 없어요'), 'an empty class says so');
 // 질문 지도
 const pageOf = (p) => (p === null ? '쪽 미상' : `${p}쪽`);
 const conf = F.map(data.analysis, { order: 'confusion' }).textContent;
 for (const p of data.analysis.pages.order.confusion) assert.ok(conf.includes(pageOf(p)), `confusion order lists ${pageOf(p)}`);
 assert.ok(conf.includes('혼란 신호가 없는 쪽: 쪽 미상'), 'pages with no signal are listed apart');
 const byPage = F.map(data.analysis, { order: 'page' });
 const labels = all(byPage).filter((n) => cl(n).split(/\s+/).includes('fd-rank')).map((n) => n.textContent);
 assert.deepEqual(labels, data.analysis.pages.pages.map((p) => pageOf(p.page)), 'lesson order follows the page list, unknown last');
 assert.equal(labels[labels.length - 1], '쪽 미상');
 assert.ok(byPage.textContent.includes('“쪽 미상”은 어느 쪽을 보며 물었는지'), 'the unknown bucket is explained');
 const cur = all(F.map(data.analysis, { order: 'curiosity' })).filter((n) => cl(n).split(/\s+/).includes('fd-page')).map((n) => n.textContent);
 assert.deepEqual(cur, data.analysis.pages.order.curiosity.map(pageOf), 'curiosity order');
 const thinMap = JSON.parse(JSON.stringify(data.analysis)); thinMap.pages.pages[0].thin = true;
 assert.ok(F.map(thinMap, { order: 'page' }).textContent.includes('표본 적음'), 'a page with few questions is marked');
 let picked = null;
 all(F.map(data.analysis, { order: 'confusion', onOrder: (v) => { picked = v; } })).filter((n) => n.tag === 'button')[2].on.click();
 assert.equal(picked, 'page');
 // 쪽별 질문 목록(펼치면 그 쪽의 질문을 불러옴)
 const pq = { page: 3, questions: [
   { id: 'a', number: 1, name: '김하늘', submitted: true, hidden: false, first: '광합성이 뭐예요?', final: '그 기준은 어떻게 세우나요?', rewrites: 2, first_level: 'shallow', final_level: 'deep', movement: 'deeper', stalled: 1 },
   { id: 'b', number: 4, name: null, submitted: true, hidden: true, first: '엽록체는 무엇인가요?', final: '엽록체는 무엇인가요?', rewrites: 0, first_level: 'mid', final_level: 'mid', movement: 'same', stalled: 0 }] };
 const pqText = F.pageQuestions(pq).textContent;
 for (const word of ['김하늘', '익명 4번', '광합성이 뭐예요?', '그 기준은 어떻게 세우나요?', '얕은 → 깊은', '2번 고쳐 씀', '전진 못함 1', '보드에서 숨김', '처음 질문', '마지막 질문']) assert.ok(pqText.includes(word), `page question list: ${word}`);
 assert.ok(!pqText.includes('엽록체는 무엇인가요?엽록체는 무엇인가요?'), 'an unchanged question is shown once');
 assert.ok(F.pageQuestions({ page: 9, questions: [] }).textContent.includes('이 쪽에서 나온 질문이 없어요'));
 assert.ok(!pqText.includes('아직 보내지 않음'), 'unsent questions are not listed');
 const unsentNote = F.pageQuestions({ page: 3, questions: pq.questions, not_sent: 2 }).textContent;
 assert.ok(unsentNote.includes('보내지 않은 질문 2개는 이름과 내용 없이 질문 개수에만 들어가요'), 'unsent questions are only counted');
 assert.ok(F.pageQuestions({ page: 3, questions: [], not_sent: 1 }).textContent.includes('학생이 보낸 질문이 없어요'));
 const pageAsked = []; const openState = [];
 const withLoader = F.map(data.analysis, { order: 'page', loadQuestions: (page) => { pageAsked.push(page); return Promise.resolve(pq); }, opened: new Set(), onOpen: (page, o) => openState.push([page, o]) });
 const details = all(withLoader).filter((n) => n.tag === 'details');
 assert.ok(details.length > 0 && details.length <= data.analysis.pages.pages.length, 'an expandable list for pages that have questions');
 assert.ok(details.every((d) => all(d).some((n) => n.tag === 'summary' && /^질문 \d+개 보기$/.test(n.textContent))), 'the summary says how many questions');
 assert.equal(pageAsked.length, 0, 'nothing is fetched until a list is opened');
 const noLoader = F.map(data.analysis, { order: 'page' });
 assert.equal(all(noLoader).filter((n) => n.tag === 'details').length, 0, 'without a loader the map is the plain list');
 const reopen = F.map(data.analysis, { order: 'page', loadQuestions: (page) => { pageAsked.push(page); return Promise.resolve(pq); }, opened: new Set([data.analysis.pages.pages[0].page]), onOpen() {} });
 assert.equal(pageAsked.length, 1, 'a list that was open before a refresh is loaded again');
 // 통계
 const stats = F.stats(data.analysis, { curve: false });
 const sx = stats.textContent;
 for (const word of ['이동 거리', '평균', '중앙값', '최빈값 구간', '표준편차', '최소 ~ 최대', '도착', '질문 깊이', '학생별 평균 깊이', '참고용 · 12명']) assert.ok(sx.includes(word), `stats: ${word}`);
 const d = data.analysis.distance;
 assert.ok(sx.includes(`${d.mean.toLocaleString('ko-KR', { maximumFractionDigits: 0 })}m`), 'the mean distance is shown');
 const bars = all(stats).filter((n) => cl(n).split(/\s+/).includes('fd-bar'));
 assert.ok(bars.length >= d.histogram.filter((b) => b.count).length, 'a bar for every filled bin');
 assert.ok(bars.every((b) => Number(b.attrs.height) > 0 && !('style' in b.attrs)), 'bar sizes are attributes');
 const svgs = all(stats).filter((n) => n.tag === 'svg' && n.attrs.role === 'img' && n.attrs['aria-label'] === '학생별 이동 거리 분포');
 const ticks = all(svgs[0]).filter((n) => cl(n).split(/\s+/).includes('fd-tick') && n.textContent.endsWith('m'));
 assert.ok(ticks.length < d.histogram.length, 'the axis stops after the last filled bin instead of running to the 3000 m ceiling');
 assert.equal(all(stats).filter((n) => n.tag === 'polyline').length, 0, 'the normal curve is off by default');
 const curved = F.stats(data.analysis, { curve: true });
 assert.equal(all(curved).filter((n) => n.tag === 'polyline').length, 1, 'the normal curve is drawn when asked for');
 assert.ok(curved.textContent.includes('정규분포 곡선 겹쳐 보기(참고용)'));
 const marks = all(stats).filter((n) => cl(n).split(/\s+/).includes('fd-marktext')).map((n) => n.textContent);
 assert.ok(marks.some((m) => m.startsWith('평균')) && marks.some((m) => m.startsWith('중앙값')), 'mean and median are marked');
 const sd = all(stats).filter((n) => cl(n).split(/\s+/).includes('fd-marktext'));
 const anchors = sd.slice(0, 2).map((n) => n.attrs['text-anchor']);
 assert.notEqual(anchors[0], anchors[1], 'the two labels sit on opposite sides of their lines');
 const lonely = JSON.parse(JSON.stringify(data.analysis)); lonely.distance = { ...lonely.distance, sample: { n: 0, small: true, reference_only: true }, mean: null, median: null, mode: null, histogram: [], normal: null };
 assert.ok(F.stats(lonely, { curve: true }).textContent.includes('아직 움직인 학생이 없어요'));
 // 후기
 const rv = F.reviews(data.feedback);
 const rvt = rv.textContent;
 for (const r of data.feedback.reviews) assert.ok(rvt.includes(r.text) && rvt.includes(r.name) && rvt.includes(r.email), `review by ${r.name}`);
 assert.ok(rvt.includes('이름과 학교 이메일이 함께 전달돼요') && rvt.includes('응답률 100%'));
 assert.ok(!rvt.includes('고침'), 'a review written once is not marked edited');
 assert.ok(F.reviews({ ...data.feedback, reviews: [{ ...data.feedback.reviews[0], edited: true }] }).textContent.includes('고침'));
 const noRate = { ...data.feedback, rating: { average: null, count: 0, distribution: { 5: 0, 4: 0, 3: 0, 2: 0, 1: 0 } }, students: { eligible: 0, rated: 0, response_rate: null }, reviews: [] };
 assert.ok(F.reviews(noRate).textContent.includes('학교 계정으로 입장한 학생이 없어 평가를 받을 수 없어요') && F.reviews(noRate).textContent.includes('남겨진 후기가 없어요'));
 // 글은 textContent로만: 학생이 쓴 HTML 모양 글도 글자로만 들어감
 const tricky = JSON.parse(JSON.stringify(data.feedback)); tricky.reviews[0].text = '<img src=x onerror=alert(1)>';
 assert.ok(all(F.reviews(tricky)).every((n) => n.tag !== 'img'), 'review text never becomes markup');
 assert.ok(quTeacher.includes('const dashHas =') && quTeacher.includes('const cached = !!dashHas(d)') && quTeacher.includes('prev ? prev.session : await api'), 'moving between dashboard tabs reuses the loaded class data');
 console.log('OK: 교수자 수업 대시보드 — 5 tabs, 지난 수업 결과 → dashboard, CSV removed, stats/map/students/reviews');
}
