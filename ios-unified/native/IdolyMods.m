// SPDX-License-Identifier: AGPL-3.0-or-later
#import "IdolyMods.h"
#import <WebKit/WebKit.h>

static NSString *const root = @"http://127.0.0.1:8080/client/mods/";

@interface IDModsController : UIViewController <WKNavigationDelegate, WKScriptMessageHandler, UIDocumentPickerDelegate>
@property (nonatomic,strong) WKWebView *web;
@property (nonatomic,strong) UIActivityIndicatorView *waiting;
@property (nonatomic,copy) NSString *language;
@property (nonatomic,strong) NSURL *saved;
@end

/** The page keeps its message handler, which would otherwise keep the controller for ever. */
@interface IDModsRelay : NSObject <WKScriptMessageHandler>
@property (nonatomic,weak) id<WKScriptMessageHandler> target;
@end
@implementation IDModsRelay
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    [self.target userContentController:controller didReceiveScriptMessage:message];
}
@end

@implementation IDModsController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    WKWebViewConfiguration *configuration = [WKWebViewConfiguration new];
    configuration.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    IDModsRelay *relay = [IDModsRelay new]; relay.target = self;
    [configuration.userContentController addScriptMessageHandler:relay name:@"idolyMods"];
    _web = [[WKWebView alloc] initWithFrame:self.view.bounds configuration:configuration];
    _web.translatesAutoresizingMaskIntoConstraints = NO; _web.navigationDelegate = self; _web.hidden = YES;
    _web.accessibilityIdentifier = @"idoly.mods.page";
    _waiting = [[UIActivityIndicatorView alloc] initWithActivityIndicatorStyle:UIActivityIndicatorViewStyleLarge];
    _waiting.translatesAutoresizingMaskIntoConstraints = NO; [_waiting startAnimating];
    [self.view addSubview:_web]; [self.view addSubview:_waiting];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [_web.topAnchor constraintEqualToAnchor:safe.topAnchor], [_web.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_web.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor], [_web.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [_waiting.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor], [_waiting.centerYAnchor constraintEqualToAnchor:self.view.centerYAnchor]]];
    [self open];
}
- (void)dealloc { [self forgetFile]; }
- (void)open {
    NSURL *url = [NSURL URLWithString:[root stringByAppendingFormat:@"app/?lang=%@&size=%ld", _language, (long)IDTextSize()]];
    [_web loadRequest:[NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:10]];
}
- (void)close { [self.navigationController dismissViewControllerAnimated:YES completion:nil]; }

- (void)webView:(WKWebView *)web decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    (void)web; decide([action.request.URL.absoluteString hasPrefix:[root stringByAppendingString:@"app/"]] ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)web didFinishNavigation:(WKNavigation *)navigation { (void)navigation; web.hidden = NO; [_waiting stopAnimating]; }
- (void)webView:(WKWebView *)web didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    (void)web; (void)navigation; (void)error; __weak typeof(self) weakSelf = self; // The server is still starting.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{ if (weakSelf.viewIfLoaded.window) [weakSelf open]; });
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)web { (void)web; [self open]; }

- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    (void)controller; NSDictionary *body = [message.body isKindOfClass:NSDictionary.class] ? message.body : nil;
    NSString *name = [body[@"save"] isKindOfClass:NSString.class] ? body[@"save"] : nil, *address = [body[@"url"] isKindOfClass:NSString.class] ? body[@"url"] : nil;
    if (!message.frameInfo.isMainFrame || !name.length || !([address hasPrefix:[root stringByAppendingString:@"export/"]] || [address hasPrefix:[root stringByAppendingString:@"share/"]])) return;
    NSMutableCharacterSet *bad = [NSMutableCharacterSet characterSetWithCharactersInString:@"/\\:*?\"<>|"]; [bad formUnionWithCharacterSet:NSCharacterSet.controlCharacterSet];
    NSString *safe = [[name componentsSeparatedByCharactersInSet:bad] componentsJoinedByString:@"_"]; if (safe.length > 120) safe = [@"idoly-mod." stringByAppendingString:safe.pathExtension];
    __weak typeof(self) weakSelf = self;
    [[NSURLSession.sharedSession downloadTaskWithURL:[NSURL URLWithString:address] completionHandler:^(NSURL *file, NSURLResponse *response, NSError *error) {
        NSInteger status = [response isKindOfClass:NSHTTPURLResponse.class] ? ((NSHTTPURLResponse *)response).statusCode : 0; if (!file || error || status != 200) return;
        NSURL *folder = [NSURL fileURLWithPath:[NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString] isDirectory:YES], *copy = [folder URLByAppendingPathComponent:safe];
        if (![NSFileManager.defaultManager createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:NULL] || ![NSFileManager.defaultManager moveItemAtURL:file toURL:copy error:NULL]) return;
        dispatch_async(dispatch_get_main_queue(), ^{ typeof(self) me = weakSelf; if (!me.viewIfLoaded.window || me.presentedViewController) { [NSFileManager.defaultManager removeItemAtURL:folder error:NULL]; return; }
            [me forgetFile]; me.saved = folder;
            UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc] initWithURL:copy inMode:UIDocumentPickerModeExportToService];
            picker.delegate = me; [me presentViewController:picker animated:YES completion:nil]; });
    }] resume];
}
- (void)forgetFile { if (_saved) [NSFileManager.defaultManager removeItemAtURL:_saved error:NULL]; _saved = nil; }
- (void)documentPicker:(UIDocumentPickerViewController *)picker didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls { (void)picker; (void)urls; [self forgetFile]; }
- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)picker { (void)picker; [self forgetFile]; }
@end

static NSString *const textSizeKey = @"IdolyTextSize.v1";
static BOOL textSizeValid(id value) {
    return [value isKindOfClass:NSNumber.class] && CFGetTypeID((__bridge CFTypeRef)value) != CFBooleanGetTypeID() && [@[@85, @100, @115, @130, @150] containsObject:value];
}
NSInteger IDTextSize(void) {
    id value = [NSUserDefaults.standardUserDefaults objectForKey:textSizeKey]; return textSizeValid(value) ? [value integerValue] : 100;
}
BOOL IDTextSizeSave(id value) {
    if (!textSizeValid(value)) return NO;
    [NSUserDefaults.standardUserDefaults setObject:value forKey:textSizeKey]; return YES;
}

void IDModsPresent(UIViewController *from, NSString *language, NSString *closeTitle, NSString *title) {
    if (from.presentedViewController) return;
    IDModsController *mods = [IDModsController new]; mods.language = [@[@"ja", @"en"] containsObject:language] ? language : @"ko"; mods.title = title;
    mods.navigationItem.leftBarButtonItem = [[UIBarButtonItem alloc] initWithTitle:closeTitle style:UIBarButtonItemStyleDone target:mods action:@selector(close)];
    UINavigationController *frame = [[UINavigationController alloc] initWithRootViewController:mods];
    frame.modalPresentationStyle = UIModalPresentationFullScreen; [from presentViewController:frame animated:YES completion:nil];
}
