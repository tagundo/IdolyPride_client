// SPDX-License-Identifier: AGPL-3.0-or-later
#import <Foundation/Foundation.h>
NS_ASSUME_NONNULL_BEGIN
// Knows which song each finished MP4 shows and copies it, under that name, to
// the app's folder in the Files app. The private output keeps its random name
// and is never moved or deleted here.
FOUNDATION_EXPORT NSString *IDMP4FileTitle(NSString *title);
FOUNDATION_EXPORT BOOL IDMP4FilesWanted(void);
FOUNDATION_EXPORT void IDMP4FilesSetWanted(BOOL wanted);
// `video` is a status or queue row: title_localizations, width, height, fps_num.
FOUNDATION_EXPORT void IDMP4FilesNote(NSString *exportID,NSDictionary *video,BOOL wantsCopy);
// The same keys, and file_copy once there is a copy. Empty for an unknown video.
FOUNDATION_EXPORT NSDictionary *IDMP4FilesShown(NSString * _Nullable exportID);
FOUNDATION_EXPORT NSArray<NSString *> *IDMP4FilesAwaited(void);
// Returns the name in the folder, or nil. No file that is there is replaced.
FOUNDATION_EXPORT NSString * _Nullable IDMP4FilesCopy(NSString *exportID,NSURL *source,NSURL *folder,NSString *language);
// A folder that the owner chose for these copies, instead of the app's own. nil
// goes back to the own one; NO when the system gives no lasting right to it.
FOUNDATION_EXPORT BOOL IDMP4FolderChoose(NSURL * _Nullable folder);
FOUNDATION_EXPORT BOOL IDMP4FolderChosen(void);
// Runs the work while the app may write there. Without a chosen folder it gets
// `own`, and nil when the chosen one is gone, for example with its USB stick.
FOUNDATION_EXPORT void IDMP4InFolder(NSURL *own,void (NS_NOESCAPE ^work)(NSURL * _Nullable folder));
// Whether finished videos also go to the Photos app, and which still have to.
FOUNDATION_EXPORT BOOL IDMP4PhotosWanted(void);
FOUNDATION_EXPORT void IDMP4PhotosSetWanted(BOOL wanted);
FOUNDATION_EXPORT void IDMP4PhotosNote(NSString *exportID);
FOUNDATION_EXPORT NSArray<NSString *> *IDMP4PhotosAwaited(void);
FOUNDATION_EXPORT void IDMP4PhotosDone(NSString *exportID);
// The songs of several videos as the name of one: "A + B", or "A and 2 more". With their size and rate when all are alike.
FOUNDATION_EXPORT NSDictionary *IDMP4FilesJoined(NSArray<NSString *> *exportIDs);
// Set by the part of the app that knows the Photos app; nil where there is none.
FOUNDATION_EXPORT void (^ _Nullable IDMP4PhotosSave)(NSURL *file,NSString *name,void (^done)(BOOL saved));
FOUNDATION_EXPORT NSString *IDMP4FilesName(NSString *exportID,NSString *language);
// What went wrong with the last copy of a kind ("folder", "photos"); nil when it worked.
FOUNDATION_EXPORT void IDMP4PlaceProblem(NSString *kind,NSString * _Nullable problem);
// What the settings page shows: enabled, folder (its name or null), photos, photos_available, and a problem if there is one.
FOUNDATION_EXPORT NSDictionary *IDMP4FilesState(void);
// For the share sheet: a copy with a readable name, or the source itself.
FOUNDATION_EXPORT NSURL *IDMP4FilesNamed(NSString *exportID,NSURL *source,NSURL *folder,NSString *language);
NS_ASSUME_NONNULL_END
