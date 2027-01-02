// SPDX-License-Identifier: AGPL-3.0-or-later
#import "IdolyMP4Files.h"
#include <errno.h>
#include <stdio.h>
#include <unistd.h>

static NSString *const IDMP4NamesKey=@"IdolyMP4Names.v1",*const IDMP4KeepKey=@"IdolyMP4FilesCopy.v1";
static NSString *const IDMP4FolderKey=@"IdolyMP4Folder.v1",*const IDMP4PhotosKey=@"IdolyMP4Photos.v1";
static NSString *const IDMP4CopyWanted=@"?";
void (^IDMP4PhotosSave)(NSURL *,NSString *,void (^)(BOOL));
static const NSUInteger IDMP4NamesLimit=256,IDMP4TitleBytes=160;

NSString *IDMP4FileTitle(NSString *title) {
    NSMutableCharacterSet *refused=[NSMutableCharacterSet characterSetWithCharactersInString:@"/\\:*?\"<>|"];
    [refused addCharactersInRange:NSMakeRange(0,32)];[refused addCharactersInRange:NSMakeRange(0x7f,33)];
    [refused addCharactersInRange:NSMakeRange(0x2028,2)];
    NSMutableString *safe=[NSMutableString new];__block NSUInteger bytes=0;
    [title enumerateSubstringsInRange:NSMakeRange(0,title.length) options:NSStringEnumerationByComposedCharacterSequences
        usingBlock:^(NSString *part,NSRange range,NSRange enclosing,BOOL *stop) {
            (void)range;(void)enclosing;
            if([part rangeOfCharacterFromSet:refused].location!=NSNotFound)part=@" ";
            if([part isEqual:@" "]&&(!safe.length||[safe hasSuffix:@" "]))return;
            NSUInteger size=[part lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
            if(!size)return;
            if(bytes+size>IDMP4TitleBytes){*stop=YES;return;}
            bytes+=size;[safe appendString:part];
        }];
    NSString *name=[safe stringByTrimmingCharactersInSet:[NSCharacterSet characterSetWithCharactersInString:@". "]];
    return name.length?name:@"IDOLY PRIDE MV";
}
BOOL IDMP4FilesWanted(void) {
    id saved=[NSUserDefaults.standardUserDefaults objectForKey:IDMP4KeepKey];
    return ![saved isKindOfClass:NSNumber.class]||[saved boolValue];
}
void IDMP4FilesSetWanted(BOOL wanted) { [NSUserDefaults.standardUserDefaults setBool:wanted forKey:IDMP4KeepKey]; }

static NSNumber *IDMP4Count(id value) {
    return [value isKindOfClass:NSNumber.class]&&[value doubleValue]>=1&&[value doubleValue]<=16384?@([value unsignedIntValue]):@0;
}
static NSDictionary *IDMP4Titles(id value) {
    NSMutableDictionary *titles=[NSMutableDictionary new];
    if([value isKindOfClass:NSDictionary.class])for(NSString *language in @[@"ko",@"ja",@"en"])
        if([value[language]isKindOfClass:NSString.class]&&[value[language]length]&&[value[language]length]<=192)titles[language]=value[language];
    return titles;
}
static NSMutableArray<NSDictionary *> *IDMP4Rows(void) {
    id saved=[NSUserDefaults.standardUserDefaults objectForKey:IDMP4NamesKey];NSMutableArray *rows=[NSMutableArray new];
    if([saved isKindOfClass:NSArray.class])for(id row in saved)
        if([row isKindOfClass:NSDictionary.class]&&[row[@"export_id"]isKindOfClass:NSString.class]&&[row[@"copy"]isKindOfClass:NSString.class]
                &&rows.count<IDMP4NamesLimit)
            [rows addObject:@{@"export_id":row[@"export_id"],@"titles":IDMP4Titles(row[@"titles"]),@"width":IDMP4Count(row[@"width"]),
                @"height":IDMP4Count(row[@"height"]),@"fps_num":IDMP4Count(row[@"fps_num"]),@"copy":row[@"copy"],
                @"photos":[row[@"photos"]isKindOfClass:NSString.class]?row[@"photos"]:@""}];
    return rows;
}
static NSUInteger IDMP4Find(NSArray *rows,NSString *exportID) {
    return [rows indexOfObjectPassingTest:^BOOL(NSDictionary *row,NSUInteger at,BOOL *stop){(void)at;(void)stop;return [row[@"export_id"]isEqual:exportID];}];
}
static NSDictionary *IDMP4Row(NSString *exportID) {
    NSArray *rows=IDMP4Rows();NSUInteger at=exportID?IDMP4Find(rows,exportID):NSNotFound;return at==NSNotFound?nil:rows[at];
}
static void IDMP4SaveRow(NSDictionary *row) {
    NSMutableArray *rows=IDMP4Rows();NSUInteger at=IDMP4Find(rows,row[@"export_id"]);
    if(at!=NSNotFound){if([rows[at]isEqual:row])return;rows[at]=row;}
    else {if(rows.count>=IDMP4NamesLimit)[rows removeObjectAtIndex:0];[rows addObject:row];}
    [NSUserDefaults.standardUserDefaults setObject:rows forKey:IDMP4NamesKey];
}
void IDMP4FilesNote(NSString *exportID,NSDictionary *video,BOOL wantsCopy) {
    if(![exportID isKindOfClass:NSString.class]||exportID.length!=32)return;
    @synchronized(IDMP4NamesKey) { // A copy to a chosen folder ends on another thread.
    NSDictionary *old=IDMP4Row(exportID),*titles=IDMP4Titles(video[@"title_localizations"]);
    NSMutableDictionary *row=[@{@"export_id":exportID,@"titles":titles.count||!old?titles:old[@"titles"]}mutableCopy];
    for(NSString *key in @[@"width",@"height",@"fps_num"]) {
        NSNumber *value=IDMP4Count(video[key]);row[key]=value.unsignedIntValue||!old?value:old[key];
    }
    row[@"copy"]=[old[@"copy"]length]?old[@"copy"]:wantsCopy?IDMP4CopyWanted:@"";row[@"photos"]=old[@"photos"]?:@"";
    IDMP4SaveRow(row);
    }
}
static void IDMP4Set(NSString *exportID,NSString *key,NSString *value) {
    @synchronized(IDMP4NamesKey){NSMutableDictionary *row=[IDMP4Row(exportID)mutableCopy];if(row){row[key]=value;IDMP4SaveRow(row);}}
}
NSDictionary *IDMP4FilesShown(NSString *exportID) {
    NSDictionary *row=IDMP4Row(exportID);NSMutableDictionary *shown=[NSMutableDictionary new];if(!row)return shown;
    if([row[@"titles"]count])shown[@"title_localizations"]=row[@"titles"];
    for(NSString *key in @[@"width",@"height",@"fps_num"])if([row[key]unsignedIntValue])shown[key]=row[key];
    if([row[@"copy"]length]&&![row[@"copy"]isEqual:IDMP4CopyWanted])shown[@"file_copy"]=row[@"copy"];
    return shown;
}
NSDictionary *IDMP4FilesJoined(NSArray<NSString *> *exportIDs) {
    NSMutableDictionary *joined=[NSMutableDictionary new],*titles=[NSMutableDictionary new];NSMutableArray *shown=[NSMutableArray new];
    for(NSString *exportID in exportIDs)[shown addObject:IDMP4FilesShown(exportID)];
    for(NSString *language in @[@"ko",@"ja",@"en"]) {
        NSString *(^title)(NSDictionary *)=^NSString *(NSDictionary *row){NSDictionary *names=row[@"title_localizations"];return names[language]?:names[@"ja"]?:@"";};
        NSString *first=title(shown.firstObject),*last=title(shown.lastObject),*more=[language isEqual:@"ko"]?@"%@ 외 %lu곡":[language isEqual:@"ja"]?@"%@ ほか%lu曲":@"%@ and %lu more";
        if(!first.length)first=@"IDOLY PRIDE MV";
        NSString *whole=shown.count>2||!last.length?[NSString stringWithFormat:more,first,(unsigned long)shown.count-1]:[NSString stringWithFormat:@"%@ + %@",first,last];
        titles[language]=whole.length>192?[whole substringToIndex:192]:whole;
    }
    joined[@"title_localizations"]=titles;
    for(NSString *key in @[@"width",@"height",@"fps_num"]) {
        NSNumber *value=shown.firstObject[key];for(NSDictionary *row in shown)if(![row[key]isEqual:value]){value=nil;break;}
        if(value)joined[key]=value;
    }
    return joined;
}
NSArray<NSString *> *IDMP4FilesAwaited(void) {
    NSMutableArray *awaited=[NSMutableArray new];
    for(NSDictionary *row in IDMP4Rows())if([row[@"copy"]isEqual:IDMP4CopyWanted])[awaited addObject:row[@"export_id"]];
    return awaited;
}
// "Title 1920x1080 60fps.mp4"; the title alone would not tell two exports of a song apart.
static NSString *IDMP4FileName(NSString *exportID,NSString *language) {
    NSDictionary *row=IDMP4Row(exportID),*titles=row[@"titles"];NSString *title=titles[language]?:titles[@"ja"];
    if(!title)return nil;
    NSMutableString *name=[IDMP4FileTitle(title)mutableCopy];
    if([row[@"width"]unsignedIntValue]&&[row[@"height"]unsignedIntValue])[name appendFormat:@" %@x%@",row[@"width"],row[@"height"]];
    if([row[@"fps_num"]unsignedIntValue])[name appendFormat:@" %@fps",row[@"fps_num"]];
    return [name stringByAppendingString:@".mp4"];
}
NSString *IDMP4FilesName(NSString *exportID,NSString *language) { return IDMP4FileName(exportID,language)?:[exportID stringByAppendingString:@".mp4"]; }

BOOL IDMP4PhotosWanted(void) { id saved=[NSUserDefaults.standardUserDefaults objectForKey:IDMP4PhotosKey];return [saved isKindOfClass:NSNumber.class]&&[saved boolValue]; }
void IDMP4PhotosSetWanted(BOOL wanted) { [NSUserDefaults.standardUserDefaults setBool:wanted forKey:IDMP4PhotosKey]; }
void IDMP4PhotosNote(NSString *exportID) { if(![IDMP4Row(exportID)[@"photos"]length])IDMP4Set(exportID,@"photos",IDMP4CopyWanted); }
void IDMP4PhotosDone(NSString *exportID) { IDMP4Set(exportID,@"photos",@"saved"); }
NSArray<NSString *> *IDMP4PhotosAwaited(void) {
    NSMutableArray *awaited=[NSMutableArray new];
    for(NSDictionary *row in IDMP4Rows())if([row[@"photos"]isEqual:IDMP4CopyWanted])[awaited addObject:row[@"export_id"]];
    return awaited;
}

static NSDictionary *IDMP4Folder(void) {
    id saved=[NSUserDefaults.standardUserDefaults objectForKey:IDMP4FolderKey];
    return [saved isKindOfClass:NSDictionary.class]&&[saved[@"bookmark"]isKindOfClass:NSData.class]&&[saved[@"name"]isKindOfClass:NSString.class]?saved:nil;
}
BOOL IDMP4FolderChosen(void) { return IDMP4Folder()!=nil; }
// On a Mac a mark keeps the right to the folder only when it is asked for, with
// options that the iPhone's SDK does not name; on an iPhone every mark does.
static BOOL IDMP4OnMac(void) { if(@available(iOS 13.0,macOS 10.15,*))return NSProcessInfo.processInfo.isMacCatalystApp;return NO; }
static const NSUInteger IDMP4MarkWithRight=1<<11,IDMP4ResolveWithRight=1<<10;
BOOL IDMP4FolderChoose(NSURL *folder) {
    IDMP4PlaceProblem(@"folder",nil);
    if(!folder){[NSUserDefaults.standardUserDefaults removeObjectForKey:IDMP4FolderKey];return YES;}
    BOOL entered=[folder startAccessingSecurityScopedResource];NSString *name=nil;
    NSData *bookmark=IDMP4OnMac()?[folder bookmarkDataWithOptions:IDMP4MarkWithRight includingResourceValuesForKeys:nil relativeToURL:nil error:NULL]:nil;
    BOOL right=bookmark!=nil;
    if(!bookmark)bookmark=[folder bookmarkDataWithOptions:0 includingResourceValuesForKeys:nil relativeToURL:nil error:NULL];
    [folder getResourceValue:&name forKey:NSURLLocalizedNameKey error:NULL];
    if(entered)[folder stopAccessingSecurityScopedResource];
    if(!bookmark)return NO;
    [NSUserDefaults.standardUserDefaults setObject:@{@"bookmark":bookmark,@"right":@(right),@"name":name.length?name:folder.lastPathComponent?:@"/"} forKey:IDMP4FolderKey];
    return YES;
}
void IDMP4InFolder(NSURL *own,void (NS_NOESCAPE ^work)(NSURL *)) {
    NSDictionary *chosen=IDMP4Folder();if(!chosen){work(own);return;}
    BOOL stale=NO;NSURL *folder=[NSURL URLByResolvingBookmarkData:chosen[@"bookmark"] options:[chosen[@"right"]isEqual:@YES]?IDMP4ResolveWithRight:0 relativeToURL:nil bookmarkDataIsStale:&stale error:NULL];
    if(!folder){work(nil);return;}
    BOOL entered=[folder startAccessingSecurityScopedResource];
    if(stale)(void)IDMP4FolderChoose(folder); // It was moved or renamed; the old mark may stop working.
    __block BOOL ran=NO;
    [[[NSFileCoordinator alloc]initWithFilePresenter:nil] coordinateWritingItemAtURL:folder options:0 error:NULL byAccessor:^(NSURL *place) {
        ran=YES;NSNumber *directory=nil;[place getResourceValue:&directory forKey:NSURLIsDirectoryKey error:NULL];
        work(directory.boolValue?place:nil);
    }];
    if(!ran)work(nil);
    if(entered)[folder stopAccessingSecurityScopedResource];
}
static NSMutableDictionary<NSString *,NSString *> *IDMP4Problems;
void IDMP4PlaceProblem(NSString *kind,NSString *problem) {
    @synchronized(IDMP4FolderKey){if(!IDMP4Problems)IDMP4Problems=[NSMutableDictionary new];IDMP4Problems[kind]=problem;}
}
NSDictionary *IDMP4FilesState(void) {
    NSMutableDictionary *state=[@{@"enabled":@((BOOL)IDMP4FilesWanted()),@"folder":IDMP4Folder()[@"name"]?:(id)NSNull.null,
        @"photos":@((BOOL)(IDMP4PhotosWanted()&&IDMP4PhotosSave)),@"photos_available":@((BOOL)(IDMP4PhotosSave!=nil))}mutableCopy];
    @synchronized(IDMP4FolderKey){state[@"problem"]=IDMP4Problems[@"folder"]?:IDMP4Problems[@"photos"];}
    return state;
}
// Never replaces a file. Cocoa would write Hangul letter by letter, which other
// systems then show that way, so the name goes to the file system as it is.
static BOOL IDMP4Rename(NSURL *from,NSURL *folder,NSString *name) {
    const char *target=[folder.path stringByAppendingPathComponent:name].precomposedStringWithCanonicalMapping.UTF8String;
    if(renamex_np(from.fileSystemRepresentation,target,RENAME_EXCL)==0)return YES;
    return errno==ENOTSUP&&access(target,F_OK)!=0&&rename(from.fileSystemRepresentation,target)==0;
}
NSString *IDMP4FilesCopy(NSString *exportID,NSURL *source,NSURL *folder,NSString *language) {
    NSString *name=IDMP4FileName(exportID,language)?:[exportID stringByAppendingString:@".mp4"];
    NSFileManager *files=NSFileManager.defaultManager;
    if(![files fileExistsAtPath:folder.path]) { // A chosen one exists and keeps its own settings.
        if(![files createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:NULL])return nil;
        [folder setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:NULL];
    }
    // On APFS the copy shares the blocks of the source, so it takes no time and no room.
    NSURL *partial=[folder URLByAppendingPathComponent:[NSString stringWithFormat:@".%@.partial",exportID]];
    [files removeItemAtURL:partial error:NULL];
    BOOL good=[files copyItemAtURL:source toURL:partial error:NULL];
    NSNumber *expected=[files attributesOfItemAtPath:source.path error:NULL][NSFileSize],*made=[files attributesOfItemAtPath:partial.path error:NULL][NSFileSize];
    good=good&&expected&&[made isEqual:expected];
    for(NSUInteger number=1;good&&number<100;++number) {
        NSString *shown=number==1?name:[NSString stringWithFormat:@"%@ (%lu).mp4",name.stringByDeletingPathExtension,(unsigned long)number];
        if(!IDMP4Rename(partial,folder,shown))continue;
        IDMP4Set(exportID,@"copy",shown);return shown;
    }
    [files removeItemAtURL:partial error:NULL];return nil;
}
NSURL *IDMP4FilesNamed(NSString *exportID,NSURL *source,NSURL *folder,NSString *language) {
    NSString *name=IDMP4FileName(exportID,language);if(!name)return source;
    NSFileManager *files=NSFileManager.defaultManager;NSURL *partial=[folder URLByAppendingPathComponent:@".partial"];
    [files removeItemAtURL:folder error:NULL]; // Only the copy made for the sheet before this one.
    if(![files createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:NULL]
            ||![files copyItemAtURL:source toURL:partial error:NULL]||!IDMP4Rename(partial,folder,name))return source;
    NSString *path=[folder.path stringByAppendingPathComponent:name].precomposedStringWithCanonicalMapping;
    return [NSURL fileURLWithFileSystemRepresentation:path.UTF8String isDirectory:NO relativeToURL:nil];
}
