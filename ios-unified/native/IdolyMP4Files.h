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
// For the share sheet: a copy with a readable name, or the source itself.
FOUNDATION_EXPORT NSURL *IDMP4FilesNamed(NSString *exportID,NSURL *source,NSURL *folder,NSString *language);
NS_ASSUME_NONNULL_END
