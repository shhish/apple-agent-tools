// Private simulator HID protocol, adapted from artemnovichkov/hinge (MIT).
// Attribution and upstream revision: PROVENANCE.txt and licenses/LICENSE-hinge.
#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
#include <mach/mach_time.h>
#include <math.h>
#include <stdatomic.h>

typedef CFTypeRef IOHIDEventRef;
typedef CFTypeRef IOHIDEventSystemClientRef;
extern IOHIDEventRef IOHIDEventCreateVendorDefinedEvent(CFAllocatorRef, uint64_t,
    uint32_t, uint32_t, uint32_t, const uint8_t *, CFIndex, uint32_t);
extern IOHIDEventSystemClientRef IOHIDEventSystemClientCreateWithType(CFAllocatorRef, int, CFDictionaryRef);
extern void IOHIDEventSystemClientDispatchEvent(IOHIDEventSystemClientRef, IOHIDEventRef);
extern CFDataRef IOCFSerialize(CFTypeRef, CFOptionFlags);

@interface CMAngle : NSObject
- (float)angleDegrees;
- (float)mechanicalAngleDegrees;
@end
@interface CMAngleManager : NSObject
+ (BOOL)isAvailable;
- (void)startAngleUpdatesToQueue:(NSOperationQueue *)queue handler:(void (^)(CMAngle *))handler;
- (void)stopAngleUpdates;
@end

static BOOL transmit(double degrees) {
    IOHIDEventSystemClientRef client = IOHIDEventSystemClientCreateWithType(NULL, 4, NULL);
    if (!client) return NO;
    NSDictionary *payload = @{
        @"provider": @"com.apple.Virtualization.VirtualMachines",
        @"source": @"hinge-slider-control", @"type": @"range", @"value": @(degrees)
    };
    // IOCFSerialize's IOKit binary format, NOT an NSPropertyList binary plist.
    CFDataRef data = IOCFSerialize((__bridge CFDictionaryRef)payload, 1);
    IOHIDEventRef event = data ? IOHIDEventCreateVendorDefinedEvent(NULL, mach_absolute_time(),
        0xFF61, 0x5B, 0, CFDataGetBytePtr(data), CFDataGetLength(data), 0) : NULL;
    if (event) {
        IOHIDEventSystemClientDispatchEvent(client, event);
        CFRelease(event);
    }
    if (data) CFRelease(data);
    CFRelease(client);
    return event != NULL;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        BOOL readOnly = argc == 2 && strcmp(argv[1], "get") == 0;
        char *end = NULL;
        double target = argc == 2 ? strtod(argv[1], &end) : NAN;
        if (!readOnly && (argc != 2 || !end || end == argv[1] || *end ||
                          !isfinite(target) || target < 0 || target > 180)) {
            fprintf(stderr, "usage: duo-pose-helper get|<degrees 0..180>\n");
            return 64;
        }
        Class cls = NSClassFromString(@"CMAngleManager");
        if (!cls || ![cls isAvailable]) {
            fprintf(stderr, "duo-pose: target runtime reports no hinge\n");
            return 1;
        }
        CMAngleManager *manager = [[cls alloc] init];
        NSOperationQueue *queue = [NSOperationQueue new];
        queue.maxConcurrentOperationCount = 1;
        __block atomic_bool received, matched;
        atomic_init(&received, false);
        atomic_init(&matched, false);
        __block double observed = NAN;
        [manager startAngleUpdatesToQueue:queue handler:^(CMAngle *angle) {
            observed = [angle angleDegrees];
            double mechanical = [angle respondsToSelector:@selector(mechanicalAngleDegrees)]
                ? [angle mechanicalAngleDegrees] : observed;
            atomic_store(&received, true);
            if (readOnly || fabs(mechanical - target) <= 0.5) atomic_store(&matched, true);
        }];
        if (!readOnly && !transmit(target)) {
            [manager stopAngleUpdates];
            [queue waitUntilAllOperationsAreFinished];
            fprintf(stderr, "duo-pose: failed to create HID event\n");
            return 1;
        }
        CFAbsoluteTime deadline = CFAbsoluteTimeGetCurrent() + 4;
        while (!atomic_load(&matched) && CFAbsoluteTimeGetCurrent() < deadline)
            CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, false);
        [manager stopAngleUpdates];
        [queue waitUntilAllOperationsAreFinished];
        if (!atomic_load(&matched)) {
            fprintf(stderr, "duo-pose: %s (observed %.1f, requested %.1f)\n",
                atomic_load(&received) ? "angle did not reach target" : "no CoreMotion updates",
                observed, target);
            return 1;
        }
        printf("%.1f\n", observed);
        return 0;
    }
}
