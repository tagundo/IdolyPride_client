"""Execute the shipping native host's file gate with real filesystem objects."""
from pathlib import Path
import os
import platform
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "ios-unified/native/IdolyEmbeddedServer.m"
IDENTIFIER = "a" * 32


@pytest.fixture(scope="module")
def gate(tmp_path_factory):
    compiler = shutil.which("clang") or shutil.which("cc")
    if not compiler:
        pytest.skip("Native C compiler required")
    folder = tmp_path_factory.mktemp("ios-mp4-host-file-gate")
    source, output = folder / "gate.c", folder / "gate"
    host = HOST.read_text()
    policy = host.split("// BEGIN_MP4_QUEUE_FILE_POLICY", 1)[1].split("// END_MP4_QUEUE_FILE_POLICY", 1)[0]
    source.write_text("""#define _GNU_SOURCE
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdio.h>
""" + policy + """
int main(int argc,char **argv) {
    if (argc != 3) return 2;
    printf("%d %d %d\\n",IDMP4HexIdentifier(argv[2]),IDMP4PrivateDirectory(argv[1]),IDMP4FinishedFile(argv[1],argv[2]));
    return 0;
}
""")
    subprocess.run([compiler,"-std=c11","-Wall","-Wextra","-Werror",str(source),"-o",str(output)],
                   check=True,capture_output=True,text=True,timeout=30)

    def run(root, identifier=IDENTIFIER):
        result = subprocess.run([str(output),str(root),identifier],check=True,capture_output=True,text=True,timeout=2)
        return tuple(map(int,result.stdout.split()))
    return run


def test_owned_completed_output_can_be_saved_without_a_client_path(gate, tmp_path):
    tmp_path.chmod(0o700)
    output = tmp_path / (IDENTIFIER + ".mp4")
    output.write_bytes(b"owned-completed-MP4")
    before = output.read_bytes()
    assert gate(tmp_path) == (1,1,1)
    assert output.read_bytes() == before


@pytest.mark.parametrize("identifier", ["", "a"*31, "a"*33, "A"*32, "."*32, "../"+"a"*29, "a"*31+"/"])
def test_client_identity_cannot_select_a_path(gate, tmp_path, identifier):
    assert gate(tmp_path,identifier) == (0,1,0)


@pytest.mark.parametrize("kind", ["empty","directory","fifo","symlink","hardlink"])
def test_save_rejects_unfinished_or_unowned_file_shapes_without_deleting_them(gate, tmp_path, kind):
    output = tmp_path / (IDENTIFIER + ".mp4")
    foreign = tmp_path / "foreign"
    if kind == "empty":
        output.write_bytes(b"")
    elif kind == "directory":
        output.mkdir()
    elif kind == "fifo":
        os.mkfifo(output,0o600)
    else:
        foreign.write_bytes(b"keep-foreign-output")
        if kind == "symlink":
            output.symlink_to(foreign)
        else:
            os.link(foreign,output)
    assert gate(tmp_path) == (1,1,0)
    assert output.lstat()
    if foreign.exists():
        assert foreign.read_bytes() == b"keep-foreign-output"


def test_export_root_must_be_private_and_cannot_be_a_symlink(gate, tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    (private / (IDENTIFIER + ".mp4")).write_bytes(b"owned")
    alias = tmp_path / "alias"
    alias.symlink_to(private,target_is_directory=True)
    assert gate(alias) == (1,0,0)
    private.chmod(0o755)
    assert gate(private) == (1,0,0)
    assert private.stat().st_mode & 0o777 == 0o755


def test_missing_output_never_becomes_a_new_empty_file(gate, tmp_path):
    assert gate(tmp_path) == (1,1,0)
    assert not list(tmp_path.iterdir())


def test_real_foundation_host_validates_queue_commands_and_private_configuration(tmp_path):
    """Run the real Objective-C command/sanitizer code on Apple's Foundation.

    Native Unity callbacks and the serial worker are deterministic fakes. The
    shipping request, JSON, private-directory, lifecycle and save code runs
    unchanged. This does not prove actual UIKit or Unity rendering behavior.
    """
    if platform.system() != "Darwin" or not shutil.which("xcrun"):
        pytest.skip("Actual Apple Foundation SDK required")
    host = HOST.read_text()
    section = host[host.index("// BEGIN_IDMP4_DIAGNOSTIC_POLICY"):host.index("static NSURL *mp4FilesFolder(BOOL shared) {")]
    # The app's folder and its watcher, beside the ones of this test.
    watcher = host[host.index("static NSURL *mp4FilesFolder(BOOL shared) {"):host.index("void IdolyEmbeddedServerCryptoSelfTest(")]
    watcher = watcher.replace("mp4FilesFolder", "appFilesFolder").replace("mp4WatchOutputs", "appWatchOutputs")
    source, output = tmp_path / "queue-host.m", tmp_path / "queue-host"
    source.write_text(r'''
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <string.h>
#include <dlfcn.h>
#include <stdio.h>
#import "MP4LifecyclePolicy.h"
#import "IdolyMP4Library.h"
#import "IdolyMP4Files.h"
static NSURL *mp4FilesFolder(BOOL shared);
static unsigned watches;static void mp4WatchOutputs(void){++watches;}
static NSString *IDMP4InterfaceLanguage(void){return @"ko";}
static NSString *rootDirectory,*mp4ExportDirectory,*mp4PersistentExportDirectory,*mp4ConfiguredDirectory,*mp4ConfiguredQueueDirectory;
static NSDictionary *mp4TitleCatalog;
static const NSUInteger IDJSONLimit=65536;
static uint64_t mp4ConfiguredEpoch;
static atomic_bool pythonReady;
static IDMP4LifecyclePolicy mp4Lifecycle=ID_MP4_LIFECYCLE_POLICY_INITIALIZER;
static NSDictionary *descriptor,*nativeQueue;
static unsigned configurations,queueConfigurations,enqueues,starts,operations,runs,pauses,resumes,nativeResumes;
static uint32_t lastVideoBitrate,lastWidth,lastHeight;
static int operationCode,operationPosition,lastSuspend;
static NSString *operationJob;
static NSString *nativeSessionPhase=@"rendering";
static bool nativeSceneReady=true;
static NSString *nativeExport=nil;
static size_t fakeDiagnostics(char*p,size_t cap){int n=snprintf(p,cap,"{\"session_progress\":{\"job_stage\":\"frame_request\",\"cleanup_stage\":\"none\",\"cleanup_wait_ms\":0,\"remaining_ms\":61000,\"timeline\":\"tln_live_tri-004\"}}");return n>0?(size_t)n:0;}
static size_t fakeExportStatus(char*p,size_t cap){int n=snprintf(p,cap,"{\"phase\":\"%s\",\"export_id\":\"%s\",\"frames\":5,\"total_frames\":100,\"width\":1280,\"height\":720,\"fps_num\":30}",nativeSessionPhase.UTF8String,nativeExport.UTF8String);return n>0?(size_t)n:0;}
static size_t fakeStatus(char *p,size_t cap){int n=snprintf(p,cap,"{\"phase\":\"%s\",\"frames\":5,\"total_frames\":100,\"ready\":false,\"selected_mv\":true,\"selection_error\":\"none\",\"source_width\":1921,\"source_height\":1081,\"video_bitrate\":17420000,\"readiness_error\":\"scene_surface_pending\",\"unity_ticks\":9,\"capture_acks\":5}",nativeSessionPhase.UTF8String);return n>0&&(size_t)n<cap?(size_t)n:0;}
static int fakeReady(void){return nativeSceneReady?1:0;}
static NSString *JSON(id value){return [[NSString alloc]initWithData:[NSJSONSerialization dataWithJSONObject:value options:0 error:NULL] encoding:NSUTF8StringEncoding];}
static size_t fakeQueueStatus(char*p,size_t cap){if(!nativeQueue)return 0;NSData*d=[JSON(nativeQueue)dataUsingEncoding:NSUTF8StringEncoding];if(d.length>=cap)return 0;memcpy(p,d.bytes,d.length);p[d.length]=0;return d.length;}
static int fakeConfigure(const char*b,uint64_t e,const char*c,const char*o,int p){assert(b&&e&&c&&o&&p==2);++configurations;return 0;}
static int fakeConfigureQueue(const char*q,const char*o){assert(q&&o);++queueConfigurations;return 0;}
static uint32_t lastNoAudience;
static int fakeEnqueue(uint32_t f,uint32_t d,uint32_t c,uint32_t v,uint32_t a,uint32_t w,uint32_t h,uint32_t x){lastNoAudience=x;assert(f==60&&d==1&&c==2&&a==192000);lastVideoBitrate=v;lastWidth=w;lastHeight=h;++enqueues;return 0;}
static int fakeStart(uint32_t f,uint32_t d,uint32_t c,uint32_t v,uint32_t a,uint32_t w,uint32_t h,uint32_t x){lastNoAudience=x;assert(f==60&&d==1&&c==2&&a==192000);lastVideoBitrate=v;lastWidth=w;lastHeight=h;++starts;return nativeSceneReady?0:-1;}
static int fakeRun(void){++runs;return 0;}
static int fakePause(void){++pauses;return 0;}
static int fakeResume(void){++resumes;return 0;}
static int fakeCommand(int op,const char*id,int p){assert(p>=0&&p<8);++operations;operationCode=op;operationPosition=p;operationJob=[NSString stringWithUTF8String:id];return 0;}
static void fakeSuspend(int reason){lastSuspend=reason;}
static void fakeSessionResume(void){++nativeResumes;lastSuspend=0;}
static void fakeCancel(void){}
static void* fakeDlsym(void*scope,const char*name){(void)scope;
 if(!strcmp(name,"IDMP4SessionStatus"))return nativeExport?(void*)fakeExportStatus:(void*)fakeStatus;
 if(!strcmp(name,"IDMP4SessionDiagnostics"))return nativeExport?(void*)fakeDiagnostics:NULL;
 if(!strcmp(name,"IDMP4SessionReady"))return(void*)fakeReady;
 if(!strcmp(name,"IDMP4SessionConfigure"))return(void*)fakeConfigure;
 if(!strcmp(name,"IDMP4QueueConfigure"))return(void*)fakeConfigureQueue;
 if(!strcmp(name,"IDMP4QueueStatus"))return(void*)fakeQueueStatus;
 if(!strcmp(name,"IDMP4QueueEnqueueV3"))return(void*)fakeEnqueue;
 if(!strcmp(name,"IDMP4SessionStartV3"))return(void*)fakeStart;
 if(!strcmp(name,"IDMP4QueueRun"))return(void*)fakeRun;
 if(!strcmp(name,"IDMP4QueuePause"))return(void*)fakePause;
 if(!strcmp(name,"IDMP4QueueResume"))return(void*)fakeResume;
 if(!strcmp(name,"IDMP4QueueCommand"))return(void*)fakeCommand;
 if(!strcmp(name,"IDMP4SessionSuspend"))return(void*)fakeSuspend;
 if(!strcmp(name,"IDMP4SessionResume"))return(void*)fakeSessionResume;
 if(!strcmp(name,"IDMP4SessionCancel"))return(void*)fakeCancel;
 return NULL;
}
#define dlsym fakeDlsym
#define dispatch_async(queue,block) (block)()
@interface TestWorker:NSObject
- (void)enqueue:(void(^)(void))block;
@end
@implementation TestWorker
- (void)enqueue:(void(^)(void))block{block();}
@end
static TestWorker *worker;
static NSString *IDNativeDataDirectory(void){return rootDirectory;}
static NSURL *mp4FilesFolder(BOOL shared){return [NSURL fileURLWithPath:[rootDirectory stringByAppendingPathComponent:shared?@"Documents/MP4":@"tmp/share"]isDirectory:YES];}
static NSMutableArray *joinAsked;static NSDictionary *joinLook,*joinNow; // What idoly_local.mp4_join is asked, and what it says.
static NSString *callHost(const char*name,NSString*argument,NSString**error){*error=nil;
 if(!strcmp(name,"mp4_join")){NSDictionary *ask=[NSJSONSerialization JSONObjectWithData:[argument dataUsingEncoding:NSUTF8StringEncoding]options:0 error:NULL];[joinAsked addObject:ask];
  if([ask[@"do"]isEqual:@"look"])return JSON(joinLook);if([ask[@"do"]isEqual:@"start"]){NSMutableDictionary *now=[joinNow mutableCopy];now[@"id"]=ask[@"id"];joinNow=now;}return JSON(joinNow);}
 assert(!strcmp(name,"mp4_configuration"));assert(argument==nil);return JSON(descriptor);}
''' + section + watcher + r'''
static NSDictionary *request(NSDictionary *value){__block NSDictionary *reply=nil;IdolyEmbeddedServerMP4Command(JSON(value),^(NSString*r){reply=[NSJSONSerialization JSONObjectWithData:[r dataUsingEncoding:NSUTF8StringEncoding] options:0 error:NULL];});assert(reply);return reply;}
static void mkdirs(NSString*p){BOOL good=[NSFileManager.defaultManager createDirectoryAtPath:p withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:NULL];assert(good);assert(chmod(p.fileSystemRepresentation,0700)==0);}
int main(int argc,char**argv){@autoreleasepool{
 assert(argc==2||argc==3);rootDirectory=[[NSString stringWithUTF8String:argv[1]]stringByResolvingSymlinksInPath];
 if(argc==3){
   NSString *phase=[NSString stringWithUTF8String:argv[2]];
   NSDictionary *options=@{@"schema":@1,@"fps":@120,@"video_codec":@2,@"bitrate_mode":@"custom",@"video_bitrate":@12345678,@"resolution_mode":@"custom",@"width":@1280,@"height":@720,@"exclude_audience":@YES};
   if([phase isEqual:@"prefs-write"]){
     [NSUserDefaults.standardUserDefaults removeObjectForKey:@"IdolyMP4ExportOptions.v1"];
     assert([request(@{@"id":@1,@"action":@"mp4_options"})[@"result"][@"options"]isEqual:mp4DefaultOptions()]);
     NSDictionary *r=request(@{@"id":@2,@"action":@"mp4_options_save",@"options":options});assert([r[@"ok"]isEqual:@YES]&&[r[@"result"][@"options"]isEqual:options]);
     for(NSDictionary *change in @[@{@"width":@17},@{@"height":@YES},@{@"video_bitrate":@99999},@{@"video_bitrate":@200000001},@{@"fps":@90},@{@"path":@"/private/forbidden"},@{@"exclude_audience":@1}]){
       NSMutableDictionary *bad=[options mutableCopy];[bad addEntriesFromDictionary:change];assert([request(@{@"id":@3,@"action":@"mp4_options_save",@"options":bad})[@"ok"]isEqual:@NO]);
     }
     assert([request(@{@"id":@4,@"action":@"mp4_options"})[@"result"][@"options"]isEqual:options]);
     // Force the preference daemon flush in this short-lived command-line
     // harness before the independent process checks normal relaunch storage.
     assert([NSUserDefaults.standardUserDefaults synchronize]);puts("PASS persistent MP4 preferences write");return 0;
   }
   assert([phase isEqual:@"prefs-read"]);
   assert([request(@{@"id":@5,@"action":@"mp4_options"})[@"result"][@"options"]isEqual:options]);
   // Saved by an app that did not have the choice about the crowd yet.
   NSMutableDictionary *older=[options mutableCopy];[older removeObjectForKey:@"exclude_audience"];
   [NSUserDefaults.standardUserDefaults setObject:older forKey:@"IdolyMP4ExportOptions.v1"];
   older[@"exclude_audience"]=@NO;assert([request(@{@"id":@7,@"action":@"mp4_options"})[@"result"][@"options"]isEqual:older]);
   [NSUserDefaults.standardUserDefaults setObject:@{@"width":@YES}forKey:@"IdolyMP4ExportOptions.v1"];
   assert([request(@{@"id":@6,@"action":@"mp4_options"})[@"result"][@"options"]isEqual:mp4DefaultOptions()]);
   [NSUserDefaults.standardUserDefaults removeObjectForKey:@"IdolyMP4ExportOptions.v1"];puts("PASS persistent MP4 preferences relaunch");return 0;
 }
 worker=[TestWorker new];atomic_store(&pythonReady,true);
 for(NSString *key in @[@"IdolyMP4Names.v1",@"IdolyMP4FilesCopy.v1",@"IdolyMP4Folder.v1",@"IdolyMP4Photos.v1"])[NSUserDefaults.standardUserDefaults removeObjectForKey:key];
 assert([mp4DiagnosticSnapshot()[@"diagnostics_available"]isEqual:@NO]);
 NSString *session=[rootDirectory stringByAppendingPathComponent:@".idoly-mp4-audio-0123456789abcdef0123456789abcdef"];
 NSString *exports=[session stringByAppendingPathComponent:@"exports"],*library=[rootDirectory stringByAppendingPathComponent:@".idoly-mp4-library"];
 NSString *queue=[library stringByAppendingPathComponent:@"queue"],*persistent=[library stringByAppendingPathComponent:@"exports"];
 mkdirs(session);mkdirs(exports);mkdirs(library);mkdirs(queue);mkdirs(persistent);
 descriptor=@{@"schema":@1,@"available":@YES,@"directory":session,@"export_directory":exports,@"capability":@"cccccccccccccccccccccccccccccccc",@"epoch":@7,@"queue_directory":queue,@"persistent_export_directory":persistent,
 @"title_catalog":@{@"ko":@{@"tln_live_tri-004":@"한국어 노래"},@"ja":@{@"tln_live_tri-004":@"日本語の歌"},@"en":@{@"tln_live_tri-004":@"English song"},@"fr":@{@"tln_live_tri-004":@"Ignored language"}}};
 nativeQueue=@{@"schema":@1,@"available":@YES,@"can_run":@YES,@"command_pending":@NO,@"running":@NO,@"paused":@NO,@"phase":@"idle",@"error_code":@"none",@"capacity":@8,@"last_added_job_id":@"",@"current_job_id":@"",@"jobs":@[],@"directory":@"/private/secret-must-not-leak"};
 NSDictionary *queueDiagnostics=mp4DiagnosticSnapshot();
 assert([queueDiagnostics[@"queue_phase"]isEqual:@"idle"]&&[queueDiagnostics[@"queue_job_count"]isEqual:@0]&&[queueDiagnostics[@"queue_job_states"]count]==0);
 // No progress timer runs in this harness: Hide/new-job transitions must use
 // the current native phase, not the previous visible overlay's cached phase.
 assert(!IdolyEmbeddedServerMP4IsFinishing());nativeSessionPhase=@"finishing";assert(IdolyEmbeddedServerMP4IsFinishing());
 nativeSessionPhase=@"completed";assert(!IdolyEmbeddedServerMP4IsFinishing());nativeSessionPhase=@"preparing_audio";assert(!IdolyEmbeddedServerMP4IsFinishing());
 nativeSessionPhase=@"finishing";assert(IdolyEmbeddedServerMP4IsFinishing());nativeSessionPhase=@"rendering";
 // Actual selected-MV observation and queue capture remain independent of
 // export admission. Adding a recipe must never resume the paused source.
 nativeSceneReady=false;NSMutableDictionary *split=[nativeQueue mutableCopy];split[@"can_add"]=@YES;split[@"add_error"]=@"none";split[@"can_run"]=@NO;nativeQueue=split;
 NSDictionary *splitStatus=mp4QueueStatus();assert([splitStatus[@"can_add"]isEqual:@YES]&&[splitStatus[@"can_run"]isEqual:@NO]);
 assert([splitStatus[@"session"][@"selected_mv"]isEqual:@YES]&&[splitStatus[@"session"][@"ready"]isEqual:@NO]);
 unsigned resumeBeforeAdd=nativeResumes;
 NSDictionary*r=request(@{@"id":@1,@"action":@"mp4_enqueue",@"fps":@60,@"video_codec":@2,@"video_bitrate":@16000000});
 assert([r[@"ok"]isEqual:@YES]&&enqueues==1&&configurations==1&&queueConfigurations==1);assert([JSON(r)rangeOfString:@"secret-must-not-leak"].location==NSNotFound);
 assert(nativeResumes==resumeBeforeAdd);split[@"can_add"]=@1;assert([mp4QueueStatus()[@"available"]isEqual:@NO]);split[@"can_add"]=@YES;
 assert(lastVideoBitrate==16000000&&lastWidth==0&&lastHeight==0);
 assert([request(@{@"id":@2,@"action":@"mp4_queue_status"})[@"ok"]isEqual:@YES]);assert(configurations==1&&queueConfigurations==1);
 // The native host forwards a ready paused source MV. It must not override a
 // genuinely false snapshot or permanently cache that failure in the menu.
 nativeSessionPhase=@"idle";nativeSceneReady=false;
 assert([request(@{@"id":@2,@"action":@"mp4_status"})[@"result"][@"ready"]isEqual:@NO]);
 NSDictionary *preview=request(@{@"id":@2,@"action":@"mp4_status"})[@"result"];
 assert([preview[@"source_width"]isEqual:@1921]&&[preview[@"source_height"]isEqual:@1081]&&[preview[@"video_bitrate"]isEqual:@17420000]&&[preview[@"readiness_error"]isEqual:@"scene_surface_pending"]);
 r=request(@{@"id":@2,@"action":@"mp4_start",@"fps":@60,@"video_codec":@2,@"video_bitrate":@16000000});assert([r[@"ok"]isEqual:@NO]&&[r[@"error"][@"code"]isEqual:@"mp4_scene_not_ready"]&&starts==1);
 nativeSceneReady=true;
 split[@"can_run"]=@YES;
 assert([request(@{@"id":@2,@"action":@"mp4_status"})[@"result"][@"ready"]isEqual:@YES]);
 r=request(@{@"id":@2,@"action":@"mp4_start",@"fps":@60,@"video_codec":@2,@"video_bitrate":@16000000});assert([r[@"ok"]isEqual:@YES]&&starts==2);
 r=request(@{@"id":@2,@"action":@"mp4_start",@"fps":@60,@"video_codec":@2,@"video_bitrate":@0,@"width":@1280,@"height":@720});assert([r[@"ok"]isEqual:@YES]&&starts==3&&lastVideoBitrate==0&&lastWidth==1280&&lastHeight==720);
 r=request(@{@"id":@2,@"action":@"mp4_enqueue",@"fps":@60,@"video_codec":@2,@"video_bitrate":@12345678,@"width":@3840,@"height":@2160});assert([r[@"ok"]isEqual:@YES]&&enqueues==2&&lastVideoBitrate==12345678&&lastWidth==3840&&lastHeight==2160&&lastNoAudience==0);
 r=request(@{@"id":@2,@"action":@"mp4_enqueue",@"fps":@60,@"video_codec":@2,@"video_bitrate":@0,@"width":@0,@"height":@0,@"exclude_audience":@YES});assert([r[@"ok"]isEqual:@YES]&&enqueues==3&&lastNoAudience==1&&lastWidth==0);--enqueues;
 assert([request(@{@"id":@2,@"action":@"mp4_enqueue",@"fps":@60,@"video_codec":@2,@"video_bitrate":@0,@"width":@0,@"height":@0,@"exclude_audience":@1})[@"ok"]isEqual:@NO]);
 for(NSDictionary *change in @[@{@"width":@0},@{@"width":@17},@{@"height":@4098},@{@"height":@YES},@{@"video_bitrate":@99999},@{@"video_bitrate":@200000001}]){
   NSMutableDictionary *bad=[@{@"id":@2,@"action":@"mp4_start",@"fps":@60,@"video_codec":@2,@"video_bitrate":@0,@"width":@1280,@"height":@720}mutableCopy];[bad addEntriesFromDictionary:change];assert([request(bad)[@"ok"]isEqual:@NO]);
 }
 nativeSessionPhase=@"rendering";
 NSArray *invalid=@[@{@"id":@YES,@"action":@"mp4_queue_run"},@{@"id":@3,@"action":@"mp4_queue_move",@"job_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",@"position":@YES},@{@"id":@3,@"action":@"mp4_enqueue",@"fps":@YES,@"video_codec":@2,@"video_bitrate":@16000000},@{@"id":@3,@"action":@"mp4_queue_status",@"path":@"/private"},@{@"id":@3,@"action":@"mp4_queue_cancel",@"job_id":@"../aaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},@{@"id":@3,@"action":@"mp4_queue_run_unknown"}];
 for(NSDictionary*i in invalid)assert([request(i)[@"ok"]isEqual:@NO]);assert(operations==0&&runs==0&&enqueues==2);
 NSString *embedded=[@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"stringByAppendingFormat:@"%Cevil",(unichar)0];assert([request(@{@"id":@4,@"action":@"mp4_queue_cancel",@"job_id":embedded})[@"ok"]isEqual:@NO]);
 r=request(@{@"id":@5,@"action":@"mp4_queue_move",@"job_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",@"position":@0});assert([r[@"ok"]isEqual:@YES]&&operations==1&&operationCode==4&&[operationJob isEqual:@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]);
 for(id consent in @[@NO,@1,@"true",NSNull.null])assert([request(@{@"id":@5,@"action":@"mp4_queue_remove",@"job_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",@"delete_output":consent})[@"ok"]isEqual:@NO]);
 assert(operations==1);r=request(@{@"id":@5,@"action":@"mp4_queue_remove",@"job_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"});assert([r[@"ok"]isEqual:@YES]&&operations==2&&operationCode==2&&operationPosition==0);
 r=request(@{@"id":@5,@"action":@"mp4_queue_remove",@"job_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",@"delete_output":@YES});assert([r[@"ok"]isEqual:@YES]&&operations==3&&operationCode==2&&operationPosition==1);
 IdolyEmbeddedServerMP4SetLifecycleActive(NO);unsigned before=nativeResumes;
 assert([request(@{@"id":@6,@"action":@"mp4_queue_run"})[@"ok"]isEqual:@YES]);assert(lastSuspend==1&&nativeResumes==before);
 assert([request(@{@"id":@7,@"action":@"mp4_queue_pause"})[@"ok"]isEqual:@YES]);assert(lastSuspend==3);IdolyEmbeddedServerMP4SetLifecycleActive(YES);assert(nativeResumes==before&&lastSuspend==3);
 assert([request(@{@"id":@8,@"action":@"mp4_queue_resume"})[@"ok"]isEqual:@YES]);assert(nativeResumes==before+1&&runs==1&&pauses==1&&resumes==1);
 NSMutableDictionary *row=[@{@"job_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",@"output_id":@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",@"timeline":@"tln_live_tri-004",@"actor_count":@5,@"width":@1920,@"height":@1080,@"fps_num":@60,@"video_codec":@2,@"state":@"completed",@"error_code":@""}mutableCopy];
 NSMutableDictionary *saved=[nativeQueue mutableCopy];saved[@"jobs"]=@[row];nativeQueue=saved;
 NSDictionary *localized=request(@{@"id":@8,@"action":@"mp4_queue_status"})[@"result"][@"jobs"][0][@"title_localizations"];
 assert(localized.count==3&&[localized[@"ko"]isEqual:@"한국어 노래"]&&[localized[@"ja"]isEqual:@"日本語の歌"]&&[localized[@"en"]isEqual:@"English song"]&&localized[@"fr"]==nil);
 row[@"timeline"]=@"tln_live_unknown";assert(request(@{@"id":@8,@"action":@"mp4_queue_status"})[@"result"][@"jobs"][0][@"title_localizations"]==nil);row[@"timeline"]=@"tln_live_tri-004";
 NSDictionary *badTitles=mp4SanitizeTitleCatalog(@{@"en":@{@"good":@"Readable title",@"bad_newline":@"Line\nbreak",@"bad_space":@"  ",@"bad_long":[@"a"stringByPaddingToLength:193 withString:@"a" startingAtIndex:0],@"../bad_key":@"Rejected key"}});
 assert([badTitles[@"en"]count]==1&&[badTitles[@"en"][@"good"]isEqual:@"Readable title"]);
 NSMutableDictionary *tooMany=[NSMutableDictionary new];for(unsigned i=0;i<2049;++i)tooMany[[NSString stringWithFormat:@"tln_live_%u",i]]=@"Title";assert(mp4SanitizeTitleCatalog(@{@"en":tooMany}).count==0);
 NSString *file=[persistent stringByAppendingPathComponent:@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.mp4"];assert([@"finished"writeToFile:file atomically:NO encoding:NSUTF8StringEncoding error:NULL]);assert(chmod(file.fileSystemRepresentation,0600)==0);
 __block NSURL *chosen=nil;IdolyEmbeddedServerMP4ExportJob(row[@"job_id"],^(NSURL*u,NSString*error){assert(error==nil);chosen=u;});assert([chosen.path isEqual:file]);
 // The picker pins an immutable output. No second save or concurrent explicit
 // queue deletion can race it, and stale dismissal cannot release a newer flow.
 __block uint64_t lease=0;IdolyEmbeddedServerMP4BeginSave(row[@"job_id"],nil,^(NSURL*u,NSString*error,uint64_t token){assert(u&&error==nil&&token);lease=token;});
 IdolyEmbeddedServerMP4BeginSave(nil,row[@"output_id"],^(NSURL*u,NSString*error,uint64_t token){assert(!u&&[error isEqual:@"mp4_save_busy"]&&!token);});
 unsigned oldOperations=operations,oldStarts=starts,oldRuns=runs,oldResumes=resumes;
 for(NSString *blocked in @[@"mp4_queue_run",@"mp4_queue_resume"]){r=request(@{@"id":@50,@"action":blocked});assert([r[@"error"][@"code"]isEqual:@"mp4_save_busy"]);}
 r=request(@{@"id":@50,@"action":@"mp4_start",@"fps":@60,@"video_codec":@2,@"video_bitrate":@0});assert([r[@"error"][@"code"]isEqual:@"mp4_save_busy"]&&starts==oldStarts&&runs==oldRuns&&resumes==oldResumes);
 r=request(@{@"id":@50,@"action":@"mp4_queue_remove",@"job_id":row[@"job_id"],@"delete_output":@YES});assert([r[@"ok"]isEqual:@NO]&&[r[@"error"][@"code"]isEqual:@"mp4_save_busy"]&&operations==oldOperations);
 IdolyEmbeddedServerMP4EndSave(lease+1);assert(mp4SaveLease==lease);IdolyEmbeddedServerMP4EndSave(lease);assert(!mp4SaveLease);
 IdolyEmbeddedServerMP4BeginSave(nil,row[@"output_id"],^(NSURL*u,NSString*error,uint64_t token){assert(u&&!error&&token>lease);lease=token;});IdolyEmbeddedServerMP4EndSave(lease-1);assert(mp4SaveLease==lease);IdolyEmbeddedServerMP4EndSave(lease);
 assert([NSFileManager.defaultManager fileExistsAtPath:file]);
 NSDictionary *catalog=request(@{@"id":@51,@"action":@"mp4_completed_status"})[@"result"];
 assert([catalog[@"total"]isEqual:@1]&&[catalog[@"records"][0][@"export_id"]isEqual:row[@"output_id"]]&&catalog[@"records"][0][@"_root"]==nil);
 catalog=request(@{@"id":@51,@"action":@"mp4_completed_status",@"offset":@65536})[@"result"];assert([catalog[@"offset"]isEqual:@65536]&&[catalog[@"records"]count]==0&&[catalog[@"total"]isEqual:@1]&&[catalog[@"has_more"]isEqual:@NO]);
 for(id offset in @[@1,@65568,@YES,@(-32)])assert([request(@{@"id":@51,@"action":@"mp4_completed_status",@"offset":offset})[@"ok"]isEqual:@NO]);
 // A video that is watched from its start is named after its song and copied to
 // the Files folder once, without a tap. An older one is offered under its name only.
 NSURL *folder=mp4FilesFolder(YES);NSArray *(^shared)(void)=^NSArray*{return [[NSFileManager.defaultManager contentsOfDirectoryAtPath:folder.path error:NULL]sortedArrayUsingSelector:@selector(compare:)]?:@[];};
 assert(watches>0&&shared().count==0&&[catalog[@"total"]isEqual:@1]);
 catalog=request(@{@"id":@51,@"action":@"mp4_completed_status"})[@"result"];
 assert([catalog[@"records"][0][@"title_localizations"][@"ko"]isEqual:@"한국어 노래"]&&[catalog[@"records"][0][@"width"]isEqual:@1920]&&!catalog[@"records"][0][@"file_copy"]);
 IdolyEmbeddedServerMP4BeginSave(row[@"job_id"],nil,^(NSURL*u,NSString*error,uint64_t token){assert(!error);lease=token;chosen=u;});IdolyEmbeddedServerMP4EndSave(lease);
 assert([chosen.lastPathComponent isEqual:@"한국어 노래 1920x1080 60fps.mp4"]&&[[NSString stringWithContentsOfURL:chosen encoding:NSUTF8StringEncoding error:NULL]isEqual:@"finished"]);
 nativeExport=@"dddddddddddddddddddddddddddddddd";nativeSessionPhase=@"rendering";
 r=request(@{@"id":@51,@"action":@"mp4_status"})[@"result"];
 assert([r[@"remaining_ms"]isEqual:@61000]&&[r[@"title_localizations"][@"en"]isEqual:@"English song"]&&!r[@"timeline"]&&!r[@"file_copy"]&&shared().count==0);
 NSString *made=[exports stringByAppendingPathComponent:[nativeExport stringByAppendingString:@".mp4"]];
 assert([@"one shot"writeToFile:made atomically:NO encoding:NSUTF8StringEncoding error:NULL]&&chmod(made.fileSystemRepresentation,0600)==0);
 request(@{@"id":@51,@"action":@"mp4_status"});assert(shared().count==0); // Not before the encoder says so.
 assert([request(@{@"id":@51,@"action":@"mp4_files"})[@"result"][@"enabled"]isEqual:@YES]);
 for(id bad in @[@1,@"true",NSNull.null])assert([request(@{@"id":@51,@"action":@"mp4_files",@"enabled":bad})[@"ok"]isEqual:@NO]);
 assert([request(@{@"id":@51,@"action":@"mp4_files",@"enabled":@NO})[@"result"][@"enabled"]isEqual:@NO]);
 nativeSessionPhase=@"completed";request(@{@"id":@51,@"action":@"mp4_status"});assert(shared().count==0);
 assert([request(@{@"id":@51,@"action":@"mp4_files",@"enabled":@YES})[@"result"][@"enabled"]isEqual:@YES]);
 for(unsigned i=0;i<3;++i)r=request(@{@"id":@51,@"action":i?@"mp4_status":@"mp4_queue_status"})[@"result"];
 assert([shared()isEqual:@[@"한국어 노래 1280x720 30fps.mp4"]]&&[r[@"file_copy"]isEqual:shared()[0]]);
 assert([[NSString stringWithContentsOfURL:[folder URLByAppendingPathComponent:shared()[0]]encoding:NSUTF8StringEncoding error:NULL]isEqual:@"one shot"]&&[NSFileManager.defaultManager fileExistsAtPath:made]);
 assert(mp4NoteOutputs()==NO);nativeExport=nil;nativeSessionPhase=@"rendering";assert(mp4NoteOutputs()==YES);
 assert([NSFileManager.defaultManager removeItemAtPath:made error:NULL]);
 // The next one goes to a chosen folder and to Photos, both outside the worker, and only when it is finished.
 NSURL *chosenFolder=[NSURL fileURLWithPath:[rootDirectory stringByAppendingPathComponent:@"chosen"]isDirectory:YES];
 assert([NSFileManager.defaultManager createDirectoryAtURL:chosenFolder withIntermediateDirectories:YES attributes:nil error:NULL]&&IDMP4FolderChoose(chosenFolder));
 __block unsigned pictures=0;__block NSString *pictured=nil;__block BOOL works=NO;IDMP4PhotosSetWanted(YES);
 IDMP4PhotosSave=^(NSURL *taken,NSString *name,void (^done)(BOOL)){assert([NSFileManager.defaultManager fileExistsAtPath:taken.path]);++pictures;pictured=name;done(works);};
 nativeExport=@"abababababababababababababababab";made=[exports stringByAppendingPathComponent:[nativeExport stringByAppendingString:@".mp4"]];
 assert([@"third"writeToFile:made atomically:NO encoding:NSUTF8StringEncoding error:NULL]&&chmod(made.fileSystemRepresentation,0600)==0);
 request(@{@"id":@51,@"action":@"mp4_status"});assert(pictures==0&&!mp4FolderBusy);
 nativeSessionPhase=@"completed";NSArray *(^there)(void)=^NSArray*{return [NSFileManager.defaultManager contentsOfDirectoryAtPath:chosenFolder.path error:NULL]?:@[];};
 for(unsigned i=0;i<100&&(mp4FolderBusy||!there().count);++i){request(@{@"id":@51,@"action":@"mp4_status"});[NSThread sleepForTimeInterval:0.05];}
 assert([there()isEqual:@[@"한국어 노래 1280x720 30fps.mp4"]]&&shared().count==1);
 for(unsigned i=0;i<5;++i)request(@{@"id":@51,@"action":@"mp4_status"});
 assert(pictures==3&&[pictured isEqual:there()[0]]&&[request(@{@"id":@51,@"action":@"mp4_files"})[@"result"][@"problem"]isEqual:@"photos_failed"]); // Three tries, then not before the next start
 works=YES;IdolyEmbeddedServerMP4PlaceChanged();for(unsigned i=0;i<3;++i)request(@{@"id":@51,@"action":@"mp4_status"});
 assert(pictures==4&&!request(@{@"id":@51,@"action":@"mp4_files"})[@"result"][@"problem"]); // or a change of place, and once is enough.
 assert(IDMP4FolderChoose(nil));IDMP4PhotosSetWanted(NO);IDMP4PhotosSave=nil;nativeExport=nil;nativeSessionPhase=@"rendering";
 assert([NSFileManager.defaultManager removeItemAtPath:made error:NULL]);
 // Two videos become one: asked first when their settings differ, listed and copied only when it is whole, and deleted alone.
 joinAsked=[NSMutableArray new];NSString *first=@"c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1",*second=@"c2c2c2c2c2c2c2c2c2c2c2c2c2c2c2c2";NSArray *pair=@[second,first];NSUInteger sharedBefore=shared().count;
 for(NSString *one in pair){NSString *at=[exports stringByAppendingPathComponent:[one stringByAppendingString:@".mp4"]];assert([one writeToFile:at atomically:NO encoding:NSUTF8StringEncoding error:NULL]&&chmod(at.fileSystemRepresentation,0600)==0);}
 IDMP4FilesNote(first,@{@"title_localizations":@{@"ko":@"하나",@"ja":@"一"},@"width":@1280,@"height":@720,@"fps_num":@30},NO);IDMP4FilesNote(second,@{@"title_localizations":@{@"ko":@"둘",@"ja":@"二"},@"width":@1280,@"height":@720,@"fps_num":@60},NO);
 for(NSDictionary *bad in @[@{@"export_ids":@[first],@"mixed":@NO},@{@"export_ids":pair},@{@"export_ids":pair,@"mixed":@1},@{@"export_ids":@[first,@"../x"],@"mixed":@NO},@{@"export_ids":first,@"mixed":@NO}]){NSMutableDictionary *ask=[bad mutableCopy];ask[@"id"]=@51;ask[@"action"]=@"mp4_join";assert([request(ask)[@"ok"]isEqual:@NO]);}
 assert(joinAsked.count==0&&[request(@{@"id":@51,@"action":@"mp4_join_status"})[@"result"][@"phase"]isEqual:@"idle"]);
 joinLook=@{@"ok":@NO,@"same":@NO,@"error":@"mp4_join_size_differs"};r=request(@{@"id":@51,@"action":@"mp4_join",@"export_ids":pair,@"mixed":@NO});assert([r[@"error"][@"code"]isEqual:@"mp4_join_size_differs"]);
 NSArray *paths=joinAsked.lastObject[@"paths"];assert(paths.count==2&&[[paths[0]lastPathComponent]isEqual:[second stringByAppendingString:@".mp4"]]&&[NSFileManager.defaultManager fileExistsAtPath:paths[1]]);
 joinLook=@{@"ok":@YES,@"same":@NO,@"error":NSNull.null};r=request(@{@"id":@51,@"action":@"mp4_join",@"export_ids":pair,@"mixed":@NO});assert([r[@"result"][@"mixed"]isEqual:@YES]&&[joinAsked.lastObject[@"do"]isEqual:@"look"]);
 joinNow=@{@"phase":@"joining",@"share":@0.5,@"error":NSNull.null};r=request(@{@"id":@51,@"action":@"mp4_join",@"export_ids":pair,@"mixed":@YES});assert([r[@"result"][@"phase"]isEqual:@"joining"]&&[r[@"result"][@"share"]isEqual:@0.5]&&!r[@"result"][@"error"]);
 NSDictionary *begun=nil;for(NSDictionary *ask in joinAsked)if([ask[@"do"]isEqual:@"start"])begun=ask;NSString *joinedID=begun[@"id"],*joinedPath=begun[@"target"];assert(mp4Identifier(joinedID)&&[joinedPath.lastPathComponent isEqual:[joinedID stringByAppendingString:@".mp4"]]&&mp4NoteOutputs()==YES);
 assert([request(@{@"id":@51,@"action":@"mp4_join",@"export_ids":pair,@"mixed":@NO})[@"error"][@"code"]isEqual:@"mp4_join_busy"]&&[request(@{@"id":@51,@"action":@"mp4_completed_delete",@"export_id":first})[@"error"][@"code"]isEqual:@"mp4_save_busy"]);
 assert([request(@{@"id":@51,@"action":@"mp4_join_cancel"})[@"ok"]isEqual:@YES]&&[joinAsked[joinAsked.count-2][@"do"]isEqual:@"cancel"]);
 assert([@"joined"writeToFile:joinedPath atomically:NO encoding:NSUTF8StringEncoding error:NULL]&&chmod(joinedPath.fileSystemRepresentation,0600)==0);joinNow=@{@"phase":@"done",@"share":@1,@"id":joinedID,@"error":NSNull.null};
 assert([request(@{@"id":@51,@"action":@"mp4_join_status"})[@"result"][@"phase"]isEqual:@"done"]&&mp4NoteOutputs()==YES);assert(shared().count==sharedBefore+1&&[shared()containsObject:@"둘 + 하나 1280x720.mp4"]);
 NSDictionary *(^kept)(NSString *)=^NSDictionary *(NSString *one){for(NSDictionary *record in request(@{@"id":@51,@"action":@"mp4_completed_status"})[@"result"][@"records"])if([record[@"export_id"]isEqual:one])return record;return nil;};
 assert([kept(joinedID)[@"title_localizations"][@"ja"]isEqual:@"二 + 一"]&&!kept(joinedID)[@"fps_num"]&&kept(joinedID)[@"job_id"]==nil);
 for(NSString *one in @[joinedID,first,second])assert([request(@{@"id":@51,@"action":@"mp4_completed_delete",@"export_id":one})[@"ok"]isEqual:@YES]&&!kept(one));
 assert([request(@{@"id":@51,@"action":@"mp4_completed_delete",@"export_id":first})[@"ok"]isEqual:@NO]&&[request(@{@"id":@51,@"action":@"mp4_completed_delete",@"export_id":row[@"output_id"]})[@"ok"]isEqual:@NO]&&kept(row[@"output_id"]));
 assert(shared().count==sharedBefore+1&&[NSFileManager.defaultManager removeItemAtURL:[folder URLByAppendingPathComponent:@"둘 + 하나 1280x720.mp4"]error:NULL]); // The copy in Files is the owner's.
 assert([IDMP4FilesJoined(@[first,second,first])[@"title_localizations"][@"en"]isEqual:@"一 and 2 more"]);
 // History and explicit Save remain available while Python/server is stopped.
 atomic_store(&pythonReady,false);
 assert([request(@{@"id":@52,@"action":@"mp4_completed_status"})[@"result"][@"total"]isEqual:@1]);
 chosen=nil;IdolyEmbeddedServerMP4ExportRecord(row[@"output_id"],^(NSURL*u,NSString*error){assert(!error);chosen=u;});assert([chosen.path isEqual:file]);
 atomic_store(&pythonReady,true);
 // A metadata durability/ownership failure refuses capture before calling the
 // real native Start ABI, without deleting an already completed output.
 NSString *indexPath=[rootDirectory stringByAppendingPathComponent:@".idoly-mp4-completed/roots-v1.json"];
 assert(chmod(indexPath.fileSystemRepresentation,0644)==0);oldStarts=starts;
 r=request(@{@"id":@53,@"action":@"mp4_start",@"fps":@60,@"video_codec":@2,@"video_bitrate":@0});assert([r[@"error"][@"code"]isEqual:@"mp4_catalog_unavailable"]&&starts==oldStarts);
 assert(chmod(indexPath.fileSystemRepresentation,0600)==0&&[NSFileManager.defaultManager fileExistsAtPath:file]);
 row[@"state"]=@"pending";chosen=nil;IdolyEmbeddedServerMP4ExportJob(row[@"job_id"],^(NSURL*u,NSString*error){assert(error);chosen=u;});assert(chosen==nil);row[@"state"]=@"completed";
 saved[@"jobs"]=@[row,row];assert([request(@{@"id":@9,@"action":@"mp4_queue_status"})[@"result"][@"available"]isEqual:@NO]);saved[@"jobs"]=@[row];saved[@"schema"]=@YES;assert([request(@{@"id":@10,@"action":@"mp4_queue_status"})[@"result"][@"available"]isEqual:@NO]);saved[@"schema"]=@1;
 NSMutableDictionary *rotated=[descriptor mutableCopy];rotated[@"epoch"]=@8;descriptor=rotated;assert([request(@{@"id":@11,@"action":@"mp4_queue_status"})[@"ok"]isEqual:@YES]);assert(configurations==2&&queueConfigurations==2);
 NSString *original=[queue stringByAppendingString:@"-original"];assert(rename(queue.fileSystemRepresentation,original.fileSystemRepresentation)==0);assert(symlink(original.fileSystemRepresentation,queue.fileSystemRepresentation)==0);
 assert([request(@{@"id":@12,@"action":@"mp4_queue_status"})[@"ok"]isEqual:@NO]);assert(configurations==2&&queueConfigurations==2);
 // With the menu closed and the progress view hidden nobody asks, and the
 // watcher finds the next one. Last here, as it goes on in another thread.
 assert([appFilesFolder(YES).path hasSuffix:@"/Documents/MP4"]&&[appFilesFolder(NO).lastPathComponent isEqual:@"idoly-mp4-share"]);
 nativeExport=@"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee";request(@{@"id":@51,@"action":@"mp4_status"});
 made=[exports stringByAppendingPathComponent:[nativeExport stringByAppendingString:@".mp4"]];
 assert([@"two shot"writeToFile:made atomically:NO encoding:NSUTF8StringEncoding error:NULL]&&chmod(made.fileSystemRepresentation,0600)==0);
 nativeSessionPhase=@"completed";appWatchOutputs();
 for(unsigned i=0;i<80&&shared().count<2;++i)[NSThread sleepForTimeInterval:0.1];
 assert([shared().lastObject isEqual:@"한국어 노래 1280x720 30fps.mp4"]&&[shared()containsObject:@"한국어 노래 1280x720 30fps (2).mp4"]);
 puts("PASS Foundation queue host requests and private outputs");
}return 0;}
''')
    compiler = subprocess.check_output(["xcrun","--sdk","macosx","--find","clang"],
                                       stderr=subprocess.STDOUT,text=True).strip()
    sdk = subprocess.check_output(["xcrun","--sdk","macosx","--show-sdk-path"],
                                  stderr=subprocess.STDOUT,text=True).strip()
    compiled = subprocess.run([compiler,"-isysroot",sdk,"-mmacosx-version-min=12.0",
                               "-fobjc-arc","-fblocks","-Wall","-Wextra","-Werror",
                               "-I",str(ROOT / "ios-unified/native"),str(source),str(ROOT / "ios-unified/native/IdolyMP4Library.m"),str(ROOT / "ios-unified/native/IdolyMP4Files.m"),"-framework","Foundation","-o",str(output)],
                              check=False,capture_output=True,text=True,timeout=60)
    assert compiled.returncode == 0, "Foundation queue host compilation failed:\n" + compiled.stdout + compiled.stderr
    result = subprocess.run([str(output),str(tmp_path)],check=False,capture_output=True,text=True,timeout=20)
    assert result.returncode == 0, "Foundation queue host execution failed:\n" + result.stdout + result.stderr
    assert result.stdout.strip() == "PASS Foundation queue host requests and private outputs"
    for phase,expected in (("prefs-write","PASS persistent MP4 preferences write"),("prefs-read","PASS persistent MP4 preferences relaunch")):
        result = subprocess.run([str(output),str(tmp_path),phase],check=False,capture_output=True,text=True,timeout=10)
        assert result.returncode == 0, "Foundation preferences execution failed:\n" + result.stdout + result.stderr
        assert result.stdout.strip() == expected
