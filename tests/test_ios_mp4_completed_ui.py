"""Completed output access is independent of the current render session."""
from test_ios_unified_web import run_js

OPEN = r'''
const e=environment(),app=api.createSettingsApp(e.scope,e.document,e.timers);
const latest=action=>[...e.posted].reverse().find(row=>row.action===action);
e.respond(latest('status'),status());await flush();
e.elements.get('category-graphics').fire('click');await flush();
e.respond(latest('mp4_options'),{options:{schema:1,fps:60,video_codec:1,bitrate_mode:'recommended',video_bitrate:16000000,resolution_mode:'current',width:1920,height:1080,exclude_audience:false}});
e.respond(latest('mp4_status'),{phase:'idle',ready:false});
e.respond(latest('mp4_queue_status'),{available:false,running:false,phase:'idle',jobs:[]});await flush();
const id='b'.repeat(32),record={export_id:id,bytes:2048,created_ms:1795236000000};
function catalog(records=[record],offset=0,total=records.length){return {schema:1,available:true,records,offset,total,has_more:offset+records.length<total};}
'''


def test_completed_bridge_accepts_only_export_ids_and_bounded_pages():
    run_js(r'''
const e=environment(),b=api.createBridge(e.scope,e.timers),id='a'.repeat(32);
for(const [action,payload] of [
 ['mp4_completed_status',{path:'/tmp/private'}],['mp4_completed_status',{offset:-1}],
 ['mp4_completed_status',{offset:1}],['mp4_completed_status',{offset:65568}],
 ['mp4_save',{export_id:'../foreign'}],['mp4_save',{export_id:id,job_id:id}],
 ['mp4_save',{export_id:id,path:'/tmp/private'}],['mp4_save',{export_id:true}]
])await assert.rejects(b.request(action,payload));
assert.equal(e.posted.length,0);
for(const [action,payload] of [['mp4_completed_status',{}],['mp4_completed_status',{offset:32}],['mp4_save',{export_id:id}]]){
 const p=b.request(action,payload),request=e.posted.at(-1);e.respond(request,{});await p;
}b.dispose();
''')


def test_cold_idle_session_can_save_persisted_export_without_auto_picker():
    run_js(OPEN+r'''
e.respond(latest('mp4_completed_status'),catalog());await flush();
assert.equal(e.elements.get('mp4-save').hidden,true,'No current session is complete');
let rows=e.elements.get('mp4-completed-rows').children;assert.equal(rows.length,1);
assert.match(rows[0].children[0].textContent,/2.0 KB/);assert.doesNotMatch(rows[0].children[0].textContent,/bbbbbb/);
assert.equal(e.posted.some(row=>row.action==='mp4_save'),false,'Loading completed outputs never opens a picker');
rows[0].children[1].fire('click');await flush();
const save=latest('mp4_save');assert.deepEqual(save,{id:save.id,action:'mp4_save',export_id:id});
e.respond(save,{});await flush();
assert.equal(e.elements.get('mp4-completed-rows').children.length,1);
assert.equal(e.elements.get('mp4-completed-rows').children[0].children[1].disabled,false);
app.dispose();
''')


def test_saved_exports_show_their_song_and_their_copy():
    run_js(OPEN+r'''
e.respond(latest('mp4_completed_status'),catalog([{...record,title_localizations:{ko:'노래',ja:'歌'},width:1920,height:1080,fps_num:60,file_copy:'노래 1920x1080 60fps.mp4'}]));await flush();
const row=e.elements.get('mp4-completed-rows').children[0].children;assert.equal(row.length,5);
assert.equal(row[0].textContent,'노래');assert.match(row[2].textContent,/노래 1920x1080 60fps\.mp4/);
row[3].fire('click');await flush();assert.equal(latest('mp4_save').export_id,id);
e.respond(latest('mp4_files'),{enabled:true});await flush();
const box=e.elements.get('mp4-files');assert.equal(box.checked,true);assert.equal(box.disabled,false);
box.checked=false;box.fire('change');await flush();
const change=latest('mp4_files');assert.equal(change.enabled,false);assert.equal(box.disabled,true);
e.respond(change,{enabled:false});await flush();assert.equal(box.checked,false);assert.equal(box.disabled,false);
app.dispose();
''')


def test_the_place_of_finished_videos_can_be_chosen():
    run_js(OPEN+r'''
const own={enabled:true,folder:null,photos:false,photos_available:true},at=id=>e.elements.get(id);
e.respond(latest('mp4_files'),own);await flush();
assert.equal(at('mp4-folder').disabled,false);assert.equal(at('mp4-folder-reset').hidden,true);assert.equal(at('mp4-photos-row').hidden,false);assert.match(at('mp4-place').textContent,/MP4/);
at('mp4-folder').fire('click');await flush();
let asked=latest('mp4_files');assert.deepEqual(asked,{id:asked.id,action:'mp4_files',folder:'choose'});assert.equal(at('mp4-folder').disabled,true);
e.respond(asked,{...own,folder:'USB $& 메모리'});await flush();
assert.match(at('mp4-place').textContent,/USB \$& 메모리/);assert.equal(at('mp4-folder-reset').hidden,false);assert.equal(at('mp4-folder').disabled,false);
at('mp4-folder').fire('click');await flush();asked=latest('mp4_files');
e.respond(asked,{...own,folder:'USB $& 메모리',problem:'folder_refused'});await flush();assert.match(at('mp4-place').textContent,/다른 폴더/);
at('mp4-folder-reset').fire('click');await flush();asked=latest('mp4_files');assert.equal(asked.folder,'default');
e.respond(asked,own);await flush();assert.equal(at('mp4-folder-reset').hidden,true);assert.match(at('mp4-place').textContent,/MP4/);
at('mp4-photos').checked=true;at('mp4-photos').fire('change');await flush();asked=latest('mp4_files');assert.deepEqual(asked,{id:asked.id,action:'mp4_files',photos:true});
e.respond(asked,{...own,problem:'photos_refused'});await flush();assert.equal(at('mp4-photos').checked,false);assert.match(at('mp4-place').textContent,/권한/);
at('mp4-photos').checked=true;at('mp4-photos').fire('change');await flush();asked=latest('mp4_files');
e.scope.idolyServerReply(asked.id,{id:asked.id,ok:false,error:'mp4_save_busy'});await flush();
const again=latest('mp4_files');assert.notEqual(again.id,asked.id);assert.deepEqual(again,{id:again.id,action:'mp4_files'});
e.respond(again,{...own,photos:true});await flush();assert.equal(at('mp4-photos').checked,true);
// A copy that failed while the page was away is told at the next look.
e.elements.get('panel-mp4').fire('toggle');await flush();const look=latest('mp4_files');assert.notEqual(look.id,again.id);
e.respond(look,{...own,folder:'USB',problem:'folder_unavailable'});await flush();assert.match(at('mp4-place').textContent,/USB|외장/);assert.equal(at('mp4-folder').disabled,false);
app.dispose();
''')


JOIN = OPEN+r'''
const at=name=>e.elements.get(name),ids=['a','b','c'].map(x=>x.repeat(32)),three=()=>catalog(ids.map(x=>({...record,export_id:x})));
const rows=()=>at('mp4-completed-rows').children,more=i=>rows()[i].children.at(-1);
e.respond(latest('mp4_completed_status'),three());await flush();
'''


def test_videos_are_joined_in_the_order_in_which_they_are_chosen():
    run_js(JOIN+r'''
assert.equal(at('mp4-join').hidden,false);assert.equal(at('mp4-join-start').hidden,true);
at('mp4-join').fire('click');await flush();assert.equal(at('mp4-join-start').hidden,false);assert.equal(at('mp4-join-start').disabled,true);
more(2).fire('click');await flush();more(0).fire('click');await flush();more(1).fire('click');await flush();more(0).fire('click');await flush();
assert.match(more(2).textContent,/1/);assert.match(more(1).textContent,/2/);assert.doesNotMatch(more(0).textContent,/[0-9]/);assert.equal(at('mp4-join-start').disabled,false);
at('mp4-join-start').fire('click');await flush();let ask=latest('mp4_join');assert.deepEqual(ask,{id:ask.id,action:'mp4_join',export_ids:[ids[2],ids[1]],mixed:false});assert.equal(at('mp4-join-start').disabled,true);
// Other settings are joined only after the person has read what that means.
e.respond(ask,{phase:'idle',mixed:true});await flush();assert.match(at('mp4-join-told').textContent,/한 번 더/);at('mp4-join-start').fire('click');await flush();ask=latest('mp4_join');assert.equal(ask.mixed,true);
e.respond(ask,{phase:'joining',share:0.25});await flush();assert.match(at('mp4-join-told').textContent,/25%/);assert.equal(at('mp4-join-start').hidden,true);
'''+r'''
const before=latest('mp4_join_status');at('panel-mp4').fire('toggle');await flush();const follow=latest('mp4_join_status');assert.notEqual(follow,before);
e.respond(follow,{phase:'done',share:1});await flush();assert.match(at('mp4-join-told').textContent,/목록/);
e.respond(latest('mp4_completed_status'),three());await flush();app.dispose();
''')


def test_why_videos_cannot_be_joined_and_how_to_stop():
    run_js(JOIN+r'''
at('mp4-join').fire('click');await flush();more(0).fire('click');await flush();more(1).fire('click');await flush();at('mp4-join-start').fire('click');await flush();
let ask=latest('mp4_join');e.scope.idolyServerReply(ask.id,{id:ask.id,ok:false,error:{code:'mp4_join_size_differs',message:'x'}});await flush();
assert.match(at('mp4-join-told').textContent,/크기나 코덱/);assert.equal(at('mp4-join-start').disabled,false);
at('mp4-join-start').fire('click');await flush();ask=latest('mp4_join');e.respond(ask,{phase:'joining',share:0});await flush();
at('mp4-join').fire('click');await flush();const stop=latest('mp4_join_cancel');assert.deepEqual(stop,{id:stop.id,action:'mp4_join_cancel'});e.respond(stop,{phase:'joining',share:0.1});await flush();
e.respond(latest('mp4_join_status'),{phase:'cancelled'});await flush();assert.equal(at('mp4-join-told').textContent,'');assert.equal(at('mp4-join-start').hidden,true);
const b=api.createBridge(e.scope,e.timers);for(const bad of [{export_ids:[ids[0]],mixed:false},{export_ids:[ids[0],ids[0]],mixed:false},{export_ids:ids},{export_ids:['../x',ids[1]],mixed:true},{export_ids:ids,mixed:1}])await assert.rejects(b.request('mp4_join',bad));
app.dispose();
''')


def test_a_kept_video_is_deleted_after_a_second_tap():
    run_js(JOIN+r'''
const asked=()=>e.posted.filter(row=>row.action==='mp4_completed_delete').length;more(1).fire('click');await flush();assert.equal(asked(),0);assert.match(at('mp4-completed-feedback').textContent,/남습니다/);
more(1).fire('click');await flush();const gone=latest('mp4_completed_delete');assert.deepEqual(gone,{id:gone.id,action:'mp4_completed_delete',export_id:ids[1]});e.respond(gone,{});await flush();
e.respond(latest('mp4_completed_status'),catalog([{...record,export_id:ids[0]},{...record,export_id:ids[2],job_id:'d'.repeat(32)}]));await flush();
assert.equal(rows().length,2);assert.equal(rows()[1].children.length,rows()[0].children.length-1);app.dispose();
''')


def test_canceled_save_and_new_render_do_not_remove_completed_output():
    run_js(OPEN+r'''
e.respond(latest('mp4_completed_status'),catalog());await flush();
e.elements.get('mp4-completed-rows').children[0].children[1].fire('click');await flush();
const save=latest('mp4_save');e.scope.idolyServerReply(save.id,{id:save.id,ok:false,error:'cancelled'});await flush();
assert.equal(e.elements.get('mp4-completed-rows').children[0].children[1].disabled,false);
e.elements.get('panel-mp4').fire('toggle');await flush();
e.respond(latest('mp4_status'),{phase:'preparing_audio',ready:false,export_id:'c'.repeat(32)});
e.respond(latest('mp4_queue_status'),{available:true,running:true,phase:'rendering',jobs:[]});
e.respond(latest('mp4_completed_status'),catalog());await flush();
assert.equal(e.elements.get('mp4-save').hidden,true);
assert.equal(e.elements.get('mp4-completed-rows').children.length,1);
e.elements.get('mp4-completed-rows').children[0].children[1].fire('click');await flush();
assert.equal(latest('mp4_save').export_id,id,'Save remains bound to retained output, not the new job');
app.dispose();
''')


def test_completed_poll_keeps_button_identity_and_rejects_untrusted_rows():
    run_js(OPEN+r'''
e.respond(latest('mp4_completed_status'),catalog());await flush();
const button=e.elements.get('mp4-completed-rows').children[0].children[1];
e.elements.get('panel-mp4').fire('toggle');await flush();
e.respond(latest('mp4_completed_status'),catalog());await flush();
assert.equal(e.elements.get('mp4-completed-rows').children[0].children[1],button,'Status polls do not replace touch targets');
e.elements.get('panel-mp4').fire('toggle');await flush();
e.respond(latest('mp4_completed_status'),catalog([{...record,path:'/tmp/private/foreign.mp4'}]));await flush();
assert.equal(e.elements.get('mp4-completed-rows').children[0].children[1],button,'Invalid catalog cannot replace verified rows');
assert.equal(e.posted.some(row=>row.action==='mp4_save'),false);app.dispose();
''')


def test_completed_pagination_and_stale_row_use_stable_ids():
    run_js(OPEN+r'''
const page=Array.from({length:32},(_,index)=>({...record,export_id:(index+1).toString(16).padStart(32,'0')}));
e.respond(latest('mp4_completed_status'),catalog(page,0,33));await flush();
const stale=e.elements.get('mp4-completed-rows').children[0].children[1];
assert.equal(e.elements.get('mp4-completed-next').disabled,false);
e.elements.get('mp4-completed-next').fire('click');await flush();
assert.equal(latest('mp4_completed_status').offset,32);
e.respond(latest('mp4_completed_status'),catalog([record],32,33));await flush();
assert.equal(e.elements.get('mp4-completed-next').disabled,true);
assert.equal(e.elements.get('mp4-completed-previous').disabled,false);
stale.fire('click');await flush();assert.equal(e.posted.some(row=>row.action==='mp4_save'),false);
e.elements.get('mp4-completed-rows').children[0].children[1].fire('click');await flush();
assert.equal(latest('mp4_save').export_id,id);app.dispose();
''')


def test_completed_page_shrinking_returns_to_first_page_without_saving():
    run_js(OPEN+r'''
const page=Array.from({length:32},(_,index)=>({...record,export_id:(index+1).toString(16).padStart(32,'0')}));
e.respond(latest('mp4_completed_status'),catalog(page,0,33));await flush();
e.elements.get('mp4-completed-next').fire('click');await flush();
e.respond(latest('mp4_completed_status'),catalog([],32,1));await flush();
assert.equal(latest('mp4_completed_status').offset,0,'Removed outputs cannot strand the selected page');
e.respond(latest('mp4_completed_status'),catalog());await flush();
assert.equal(e.elements.get('mp4-completed-rows').children.length,1);
assert.equal(e.elements.get('mp4-completed-previous').disabled,true);
assert.equal(e.posted.some(row=>row.action==='mp4_save'),false);app.dispose();
''')
