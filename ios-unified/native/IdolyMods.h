// SPDX-License-Identifier: AGPL-3.0-or-later
#import <UIKit/UIKit.h>

/** Opens the outfit editor, a page of the server in this app. ``language`` is ko, ja or en. */
/** The size of the letters in the server menu and the editor, in percent. Other values are ignored. */
NSInteger IDTextSize(void);
BOOL IDTextSizeSave(id value);
void IDModsPresent(UIViewController *from, NSString *language, NSString *closeTitle, NSString *title);
