"""Names and Files-app copies of finished MP4s, on Apple's Foundation and a real file system."""
import os
from pathlib import Path
import platform
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "ios-unified/native"

HARNESS = r'''
#import "IdolyMP4Files.h"
#include <assert.h>
static NSString *at(NSURL *folder,NSString *name){return [folder.path stringByAppendingPathComponent:name];}
static void title(NSString *given,NSString *expected){NSString *made=IDMP4FileTitle(given);if(![made isEqual:expected]){NSLog(@"%@ -> %@",given,made);assert(0);}}
int main(int argc,char **argv){@autoreleasepool{
 assert(argc==2);NSUserDefaults *defaults=NSUserDefaults.standardUserDefaults;NSFileManager *files=NSFileManager.defaultManager;
 for(NSString *key in @[@"IdolyMP4Names.v1",@"IdolyMP4FilesCopy.v1",@"IdolyMP4Folder.v1",@"IdolyMP4Photos.v1"])[defaults removeObjectForKey:key];
 title(@"이별에서 시작되는 이야기",@"이별에서 시작되는 이야기");title(@"Do you believe in music?",@"Do you believe in music");
 title(@"a/b\\c:d  e",@"a b c d e");title(@"..hidden. ",@"hidden");title(@"shiny\nshiny",@"shiny shiny");title(@"??",@"IDOLY PRIDE MV");title(@"",@"IDOLY PRIDE MV");
 title([@"" stringByPaddingToLength:100 withString:@"가" startingAtIndex:0],[@"" stringByPaddingToLength:53 withString:@"가" startingAtIndex:0]);
 NSURL *root=[NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]isDirectory:YES],*folder=[root URLByAppendingPathComponent:@"MP4" isDirectory:YES];
 NSURL *source=[root URLByAppendingPathComponent:@"source.mp4"];assert([@"video"writeToURL:source atomically:NO encoding:NSUTF8StringEncoding error:NULL]);
 NSString *one=@"11111111111111111111111111111111",*two=@"22222222222222222222222222222222",*old=@"33333333333333333333333333333333";
 NSDictionary *video=@{@"title_localizations":@{@"ko":@"노래",@"ja":@"歌"},@"width":@1920,@"height":@1080,@"fps_num":@60};
 assert(IDMP4FilesWanted()&&IDMP4FilesShown(one).count==0&&IDMP4FilesShown(nil).count==0);
 IDMP4FilesNote(@"../short",video,YES);assert(IDMP4FilesAwaited().count==0);
 IDMP4FilesNote(one,@{},YES);IDMP4FilesNote(one,video,YES);IDMP4FilesNote(one,@{@"width":@"x"},NO);IDMP4FilesNote(two,video,YES);IDMP4FilesNote(old,video,NO);
 assert([IDMP4FilesShown(one)isEqual:video]&&([IDMP4FilesAwaited()isEqual:@[one,two]]));
 // A song keeps its own language when the menu's is missing, and nothing of the user is replaced.
 assert([IDMP4FilesCopy(one,source,folder,@"ko")isEqual:@"노래 1920x1080 60fps.mp4"]);
 assert([IDMP4FilesCopy(two,source,folder,@"ko")isEqual:@"노래 1920x1080 60fps (2).mp4"]);
 assert([IDMP4FilesCopy(old,source,folder,@"en")isEqual:@"歌 1920x1080 60fps.mp4"]);
 assert(IDMP4FilesAwaited().count==0&&[IDMP4FilesShown(two)[@"file_copy"]isEqual:@"노래 1920x1080 60fps (2).mp4"]);
 IDMP4FilesNote(one,video,YES);assert(IDMP4FilesAwaited().count==0); // One copy, also when the user deleted it.
 assert([files contentsOfDirectoryAtPath:folder.path error:NULL].count==3);
 for(NSString *name in [files contentsOfDirectoryAtPath:folder.path error:NULL])
  assert([[NSString stringWithContentsOfURL:[folder URLByAppendingPathComponent:name]encoding:NSUTF8StringEncoding error:NULL]isEqual:@"video"]);
 assert(IDMP4FilesCopy(one,[root URLByAppendingPathComponent:@"missing.mp4"],folder,@"ko")==nil&&[files contentsOfDirectoryAtPath:folder.path error:NULL].count==3);
 NSURL *share=[root URLByAppendingPathComponent:@"share" isDirectory:YES];
 for(NSString *identifier in @[one,old])assert([IDMP4FilesNamed(identifier,source,share,@"ja").lastPathComponent isEqual:@"歌 1920x1080 60fps.mp4"]);
 NSURL *korean=IDMP4FilesNamed(one,source,share,@"ko");
 assert([korean.lastPathComponent isEqual:@"노래 1920x1080 60fps.mp4"]&&[[NSString stringWithContentsOfURL:korean encoding:NSUTF8StringEncoding error:NULL]isEqual:@"video"]);
 assert([files contentsOfDirectoryAtPath:share.path error:NULL].count==1&&[files fileExistsAtPath:source.path]);
 assert([IDMP4FilesNamed(@"44444444444444444444444444444444",source,share,@"ja")isEqual:source]);
 IDMP4FilesSetWanted(NO);assert(!IDMP4FilesWanted());IDMP4FilesSetWanted(YES);assert(IDMP4FilesWanted());
 for(unsigned at=0;at<300;++at)IDMP4FilesNote([NSString stringWithFormat:@"%032x",at+16],video,NO);
 assert(IDMP4FilesShown(one).count==0&&IDMP4FilesShown([NSString stringWithFormat:@"%032x",315]).count==4);
 // A chosen folder takes the place of the app's own, also after it was renamed, until the owner goes back.
 NSDictionary *state=IDMP4FilesState();assert([state[@"folder"]isEqual:NSNull.null]&&[state[@"enabled"]isEqual:@YES]&&[state[@"photos_available"]isEqual:@NO]&&!state[@"problem"]&&!IDMP4FolderChosen());
 __block NSURL *given=nil;IDMP4InFolder(folder,^(NSURL *place){given=place;});assert([given isEqual:folder]);
 NSURL *chosen=[root URLByAppendingPathComponent:@"영상 모음" isDirectory:YES],*moved=[root URLByAppendingPathComponent:@"새 이름" isDirectory:YES];
 assert([files createDirectoryAtURL:chosen withIntermediateDirectories:NO attributes:nil error:NULL]&&IDMP4FolderChoose(chosen)&&IDMP4FolderChosen());
 assert([[IDMP4FilesState()[@"folder"]precomposedStringWithCanonicalMapping]isEqual:@"영상 모음"]);
 NSString *three=@"55555555555555555555555555555555";IDMP4FilesNote(three,video,YES);__block NSString *copy=nil;
 IDMP4InFolder(folder,^(NSURL *place){assert(place);copy=IDMP4FilesCopy(three,source,place,@"ko");});
 assert([copy isEqual:@"노래 1920x1080 60fps.mp4"]&&[files fileExistsAtPath:at(chosen,copy)]&&[files contentsOfDirectoryAtPath:folder.path error:NULL].count==3);
 NSNumber *excluded=nil;[[NSURL fileURLWithPath:chosen.path]getResourceValue:&excluded forKey:NSURLIsExcludedFromBackupKey error:NULL];assert(!excluded.boolValue); // Theirs to decide.
 assert([files moveItemAtURL:chosen toURL:moved error:NULL]);given=nil;IDMP4InFolder(folder,^(NSURL *place){given=place;});assert([files fileExistsAtPath:at(given,copy)]);
 assert([files removeItemAtURL:moved error:NULL]);given=folder;IDMP4InFolder(folder,^(NSURL *place){given=place;});assert(given==nil);
 IDMP4PlaceProblem(@"folder",@"folder_unavailable");assert([IDMP4FilesState()[@"problem"]isEqual:@"folder_unavailable"]);
 assert(IDMP4FolderChoose(nil)&&!IDMP4FolderChosen()&&!IDMP4FilesState()[@"problem"]);
 // Photos: only videos made while it is on, each once.
 assert(!IDMP4PhotosWanted()&&IDMP4PhotosAwaited().count==0);IDMP4PhotosSetWanted(YES);assert(IDMP4PhotosWanted()&&[IDMP4FilesState()[@"photos"]isEqual:@NO]);
 IDMP4PhotosSave=^(NSURL *file,NSString *name,void (^done)(BOOL)){(void)file;(void)name;done(YES);};
 assert([IDMP4FilesState()[@"photos"]isEqual:@YES]&&[IDMP4FilesState()[@"photos_available"]isEqual:@YES]);IDMP4PhotosSave=nil;
 IDMP4PhotosNote(three);IDMP4PhotosNote(@"66666666666666666666666666666666");assert([IDMP4PhotosAwaited()isEqual:@[three]]&&[IDMP4FilesName(three,@"ko")isEqual:copy]);
 IDMP4FilesNote(three,video,NO);assert([IDMP4PhotosAwaited()isEqual:@[three]]);IDMP4PhotosDone(three);IDMP4PhotosNote(three);assert(IDMP4PhotosAwaited().count==0);
 IDMP4PhotosSetWanted(NO);
 [defaults setObject:@[@"broken",@{@"export_id":one}]forKey:@"IdolyMP4Names.v1"];assert(IDMP4FilesAwaited().count==0);
 for(NSString *key in @[@"IdolyMP4Names.v1",@"IdolyMP4FilesCopy.v1",@"IdolyMP4Folder.v1",@"IdolyMP4Photos.v1"])[defaults removeObjectForKey:key];
 puts("PASS");
}return 0;}
'''


def test_finished_videos_get_their_song_as_a_name_and_one_copy(tmp_path):
    if platform.system() != "Darwin" or not shutil.which("xcrun"):
        pytest.skip("Actual Apple Foundation SDK required")
    source, output = tmp_path / "files.m", tmp_path / "files"
    source.write_text(HARNESS)
    compiler = subprocess.check_output(["xcrun", "--sdk", "macosx", "--find", "clang"], text=True).strip()
    sdk = subprocess.check_output(["xcrun", "--sdk", "macosx", "--show-sdk-path"], text=True).strip()
    built = subprocess.run([compiler, "-isysroot", sdk, "-mmacosx-version-min=12.0", "-fobjc-arc", "-fblocks", "-Wall", "-Wextra", "-Werror",
                            "-I", str(NATIVE), str(source), str(NATIVE / "IdolyMP4Files.m"), "-framework", "Foundation", "-o", str(output)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stdout + built.stderr
    (tmp_path / "root").mkdir()
    ran = subprocess.run([str(output), str(tmp_path / "root")], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout.strip() == "PASS"
    # Whole syllables on the disk, as a computer or an Android phone shows them.
    assert sorted(os.listdir(tmp_path / "root/MP4")) == sorted([
        "노래 1920x1080 60fps.mp4", "노래 1920x1080 60fps (2).mp4", "歌 1920x1080 60fps.mp4"])
