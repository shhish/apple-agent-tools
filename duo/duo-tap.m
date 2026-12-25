// duo-tap helper: <udid> <target-hex> <nx> <ny> [down|up|tap] : send an Indigo touch to a simulator screen target.
#import <Foundation/Foundation.h>
#import <AppKit/AppKit.h>
#include <dlfcn.h>
#include <stdlib.h>
typedef struct { CGFloat x, y; } P;
typedef void *(*MouseFn)(CGPoint *, CGPoint *, uint32_t, NSEventType, CGSize, uint32_t);
@interface NSObject (Sim)
+ (id)sharedServiceContextForDeveloperDir:(NSString *)d error:(NSError **)e;
- (id)defaultDeviceSetWithError:(NSError **)e;
- (NSDictionary *)devicesByUDID;
- (id)initWithDevice:(id)d error:(NSError **)e;
- (void)sendWithMessage:(void *)m freeWhenDone:(BOOL)f completionQueue:(dispatch_queue_t)q completion:(void (^)(NSError *))c;
@end
int main(int argc, const char **argv) {
  @autoreleasepool {
    if (argc < 5) { fprintf(stderr, "usage: duo-tap-helper udid target nx ny [tap|down|up|drag nx2 ny2 steps]\n"); return 64; }
    dlopen("/Library/Developer/PrivateFrameworks/CoreSimulator.framework/CoreSimulator", RTLD_NOW);
    const char *env = getenv("DEVELOPER_DIR");
    NSString *dev_dir = env ? @(env) : @"/Applications/Xcode.app/Contents/Developer";
    NSString *kit = [[dev_dir stringByDeletingLastPathComponent] stringByAppendingPathComponent:@"SharedFrameworks/SimulatorKit.framework/SimulatorKit"];
    void *sk = dlopen(kit.UTF8String, RTLD_NOW);
    if (!sk) { fprintf(stderr, "dlopen SK: %s\n", dlerror()); return 1; }
    MouseFn mouse = (MouseFn)dlsym(sk, "IndigoHIDMessageForMouseNSEvent");
    NSError *err = nil;
    id ctx = [NSClassFromString(@"SimServiceContext") sharedServiceContextForDeveloperDir:dev_dir error:&err];
    id set = [ctx defaultDeviceSetWithError:&err];
    id dev = nil;
    for (id k in [set devicesByUDID]) if ([[k UUIDString] isEqualToString:[NSString stringWithUTF8String:argv[1]]]) dev = [set devicesByUDID][k];
    if (!dev) { fprintf(stderr, "no device\n"); return 1; }
    id client = [[NSClassFromString(@"_TtC12SimulatorKit24SimDeviceLegacyHIDClient") alloc] initWithDevice:dev error:&err];
    if (!client) { fprintf(stderr, "client: %s\n", err.description.UTF8String); return 1; }
    uint32_t target = (uint32_t)strtoul(argv[2], NULL, 16);
    double nx = atof(argv[3]), ny = atof(argv[4]);
    NSString *mode = argc > 5 ? [NSString stringWithUTF8String:argv[5]] : @"tap";
    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    void (^send)(double, double, NSEventType) = ^(double x, double y, NSEventType t) {
      CGPoint p = CGPointMake(x, y);
      void *msg = mouse(&p, NULL, target, t, CGSizeMake(1, 1), 0);
      if (!msg) { fprintf(stderr, "nil msg\n"); return; }
      [client sendWithMessage:msg freeWhenDone:YES completionQueue:dispatch_get_main_queue() completion:^(NSError *e) {
        if (e) fprintf(stderr, "send err %s\n", e.description.UTF8String);
        dispatch_semaphore_signal(sem);
      }];
      while (dispatch_semaphore_wait(sem, DISPATCH_TIME_NOW)) CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.01, true);
    };
    if ([mode isEqualToString:@"tap"]) { send(nx, ny, NSEventTypeLeftMouseDown); usleep(80000); send(nx, ny, NSEventTypeLeftMouseUp); }
    else if ([mode isEqualToString:@"hold"]) { send(nx, ny, NSEventTypeLeftMouseDown); usleep((useconds_t)(atof(argv[6]) * 1e6)); send(nx, ny, NSEventTypeLeftMouseUp); }
    else if ([mode isEqualToString:@"drag"]) {
      double x2 = atof(argv[6]), y2 = atof(argv[7]); int steps = argc > 8 ? atoi(argv[8]) : 20;
      double hold = argc > 9 ? atof(argv[9]) : 0.05;
      send(nx, ny, NSEventTypeLeftMouseDown); usleep((useconds_t)(hold * 1e6));
      for (int i = 1; i <= steps; i++) { send(nx + (x2 - nx) * i / steps, ny + (y2 - ny) * i / steps, NSEventTypeLeftMouseDragged); usleep(16000); }
      usleep(50000); send(x2, y2, NSEventTypeLeftMouseUp);
    }
    else if ([mode isEqualToString:@"double"]) { for (int i=0;i<2;i++){ send(nx, ny, NSEventTypeLeftMouseDown); usleep(50000); send(nx, ny, NSEventTypeLeftMouseUp); usleep(90000);} }
    return 0;
  }
}
