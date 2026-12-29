// SPDX-License-Identifier: Apache-2.0
// NuvioTV 1.2.0-beta.6 and 1.2.0-beta.10 on Android 16 x86_64. The original JNI implementation
// owns the player. Keep one observer per attached window, never an mpv pointer.
#include <jni.h>
#include <dlfcn.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct ANativeWindow ANativeWindow;
extern ANativeWindow *ANativeWindow_fromSurface(JNIEnv *, jobject);
extern void ANativeWindow_release(ANativeWindow *);
extern int32_t ANativeWindow_getFormat(ANativeWindow *);
extern int32_t ANativeWindow_getBuffersDataSpace(ANativeWindow *);
extern int32_t ANativeWindow_setBuffersDataSpace(ANativeWindow *, int32_t);
extern int __android_log_print(int, const char *, const char *, ...);
#define LOG(...) __android_log_print(4, "NuvioHdr", __VA_ARGS__)
#define WARN(...) __android_log_print(5, "NuvioHdr", __VA_ARGS__)
#define NAME(method) Java_is_xyz_mpv_MPV_##method
#define LOOKUP(method) lookup("Java_is_xyz_mpv_MPV_" #method)
enum { PQ_SPACE = 0x09c60000, RGB10_A2 = 43 };
static void *original;
extern int observe_stream_transfer(void);
extern void reset_stream_transfer(void);
extern int stream_transfer(int width, int height);

static void *lookup(const char *name) {
    return dlsym(original, name);
}

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved) {
    (void)vm; (void)reserved;
    original = dlopen("libplayer.nuvio-original.so", RTLD_NOW | RTLD_LOCAL);
    if (!original) {
        WARN("Original Nuvio library unavailable: %s", dlerror());
        return JNI_ERR;
    }
    if (!observe_stream_transfer()) WARN("Stream metadata unavailable, using explicit mpv transfer only");
    return JNI_VERSION_1_6;
}

// Keep the exact JNI return types. In particular Kotlin Long is boxed by the
// getter, unboxed by the setter. The float helpers are implemented in Kotlin.
#define FORWARD(T, method, params, args) \
JNIEXPORT T JNICALL NAME(method)(JNIEnv *env, jobject self params) { \
    typedef T (*Fn)(JNIEnv *, jobject params); \
    Fn fn = (Fn)LOOKUP(method); \
    return fn(env, self args); \
}
#define COMMA ,
#define GET(T, name) FORWARD(T, name, COMMA jstring key, COMMA key)
#define SET(T, name) FORWARD(jint, name, COMMA jstring key COMMA T value, COMMA key COMMA value)
FORWARD(void, nativeCreate, COMMA jobject context, COMMA context)
FORWARD(void, nativeInit, , )
static void check_load(JNIEnv *env, jobjectArray args) {
    if (!args || !(*env)->GetArrayLength(env, args)) return;
    jstring first = (*env)->GetObjectArrayElement(env, args, 0);
    if (!first) return;
    const char *name = (*env)->GetStringUTFChars(env, first, NULL);
    if (name) {
        if (!strcmp(name, "loadfile") || !strcmp(name, "loadlist") || !strcmp(name, "stop"))
            reset_stream_transfer();
        (*env)->ReleaseStringUTFChars(env, first, name);
    }
    (*env)->DeleteLocalRef(env, first);
}
JNIEXPORT jint JNICALL NAME(command)(JNIEnv *env, jobject self, jobjectArray args) {
    typedef jint (*Fn)(JNIEnv *, jobject, jobjectArray);
    check_load(env, args);
    return ((Fn)LOOKUP(command))(env, self, args);
}
JNIEXPORT jobject JNICALL NAME(commandNode)(JNIEnv *env, jobject self, jobjectArray args) {
    typedef jobject (*Fn)(JNIEnv *, jobject, jobjectArray);
    check_load(env, args);
    return ((Fn)LOOKUP(commandNode))(env, self, args);
}
FORWARD(jobject, grabThumbnail, COMMA jint size, COMMA size)
FORWARD(jstring, errorString, COMMA jint code, COMMA code)
GET(jobject, getPropertyBoolean)
GET(jobject, getPropertyDouble)
GET(jobject, getPropertyInt)
GET(jobject, getPropertyLong)
GET(jobject, getPropertyNode)
GET(jstring, getPropertyString)
SET(jint, observeProperty)
SET(jstring, setOptionString)
SET(jboolean, setPropertyBoolean)
SET(jdouble, setPropertyDouble)
SET(jint, setPropertyInt)
SET(jlong, setPropertyLong)
SET(jobject, setPropertyNode)
SET(jstring, setPropertyString)

static const struct { const char *name; const char *value; } targets[] = {
    {"target-prim", "bt.2020"}, {"target-trc", "pq"}, {"target-peak", "10000"},
    {"tone-mapping", "clip"}, {"hdr-compute-peak", "no"}
};
#define COUNT (sizeof(targets) / sizeof(targets[0]))
enum mode { SDR, HDR, TAG_PQ, TAG_HLG };
struct player {
    struct player *next;
    JavaVM *vm;
    jobject self;
    ANativeWindow *window;
    pthread_t thread;
    atomic_int stop;
    enum mode active;
    int32_t previous_space;
    char saved[COUNT][80];
    int changed[COUNT];
    int filter;
};

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static struct player *players;
static atomic_int attached;

// Calls made by the private observer must not leak pending exceptions or
// references into the next poll. All queried values are short ASCII options.
static int exception(JNIEnv *env) {
    if (!(*env)->ExceptionCheck(env)) return 0;
    (*env)->ExceptionClear(env);
    return 1;
}

static int read_value(JNIEnv *env, jobject self, const char *key, char *out, size_t cap) {
    out[0] = 0;
    jstring k = (*env)->NewStringUTF(env, key);
    if (exception(env) || !k) return 0;
    jstring value = NAME(getPropertyString)(env, self, k);
    (*env)->DeleteLocalRef(env, k);
    if (exception(env) || !value) return 0;
    const char *s = (*env)->GetStringUTFChars(env, value, NULL);
    int ok = !exception(env) && s && strlen(s) < cap;
    if (ok) memcpy(out, s, strlen(s) + 1);
    if (s) (*env)->ReleaseStringUTFChars(env, value, s);
    (*env)->DeleteLocalRef(env, value);
    return ok;
}

static int write_value(JNIEnv *env, jobject self, const char *key, const char *value) {
    jstring k = (*env)->NewStringUTF(env, key);
    if (exception(env) || !k) return 0;
    jstring v = (*env)->NewStringUTF(env, value);
    int ok = !exception(env) && v;
    if (ok) {
        jint ret = NAME(setPropertyString)(env, self, k, v);
        ok = !exception(env) && ret >= 0;
    }
    if (v) (*env)->DeleteLocalRef(env, v);
    (*env)->DeleteLocalRef(env, k);
    if (!ok) WARN("Player rejected %s", key);
    return ok;
}

static int tag_transfer(JNIEnv *env, jobject self, enum mode add) {
    // Only the adapter's own filter may be removed.
    const char *args[] = {"vf", add ? "add" : "remove", !add ? "@nuc-hdr" :
        add == TAG_HLG ? "@nuc-hdr:format=gamma=hlg:primaries=bt.2020:colormatrix=bt.2020-ncl" :
        "@nuc-hdr:format=gamma=pq:primaries=bt.2020:colormatrix=bt.2020-ncl"};
    if ((*env)->PushLocalFrame(env, 10) < 0) { exception(env); return 0; }
    jclass str = (*env)->FindClass(env, "java/lang/String");
    jobjectArray list = str ? (*env)->NewObjectArray(env, 3, str, NULL) : NULL;
    int ok = !exception(env) && list;
    for (int i = 0; ok && i < 3; ++i) {
        jstring value = (*env)->NewStringUTF(env, args[i]);
        if (value) (*env)->SetObjectArrayElement(env, list, i, value);
        ok = !exception(env) && value;
    }
    if (ok) {
        jint ret = NAME(command)(env, self, list);
        ok = !exception(env) && ret >= 0;
    }
    (*env)->PopLocalFrame(env, NULL);
    return ok;
}

static void restore(JNIEnv *env, struct player *p) {
    if (p->filter) tag_transfer(env, p->self, SDR);
    p->filter = 0;
    for (size_t i = COUNT; i-- > 0;) {
        if (p->changed[i]) write_value(env, p->self, targets[i].name, p->saved[i]);
        p->changed[i] = 0;
    }
    if (ANativeWindow_getBuffersDataSpace(p->window) == PQ_SPACE)
        ANativeWindow_setBuffersDataSpace(p->window, p->previous_space);
    p->active = SDR;
    LOG("Restored player targets and window dataspace");
}

static int enable(JNIEnv *env, struct player *p, enum mode requested) {
    p->previous_space = ANativeWindow_getBuffersDataSpace(p->window);
    int format = ANativeWindow_getFormat(p->window);
    LOG("HDR source, window format=%d dataspace=%#x", format, p->previous_space);
    if (format != RGB10_A2 || p->previous_space < 0) return 0;
    for (size_t i = 0; i < COUNT; ++i) {
        if (!read_value(env, p->self, targets[i].name, p->saved[i], sizeof(p->saved[i]))) {
            WARN("Could not save %s",targets[i].name);
            return 0;
        }
    }
    if (requested == TAG_PQ || requested == TAG_HLG) {
        p->filter = tag_transfer(env, p->self, requested);
        if (!p->filter) return 0;
    }
    for (size_t i = 0; i < COUNT; ++i) {
        if (!strcmp(targets[i].value, p->saved[i])) continue;
        if (!write_value(env, p->self, targets[i].name, targets[i].value)) goto undo;
        p->changed[i] = 1;
    }
    if (ANativeWindow_setBuffersDataSpace(p->window, PQ_SPACE) ||
        ANativeWindow_getBuffersDataSpace(p->window) != PQ_SPACE) goto undo;
    p->active = requested;
    LOG("BT.2020 PQ active, source override=%d", requested);
    return 1;
undo:
    restore(env, p);
    return 0;
}

static enum mode source(JNIEnv *env, struct player *p) {
    char gamma[48], width[24], height[24], hw[48];
    if (!read_value(env, p->self, "video-dec-params/gamma", gamma, sizeof(gamma))) {
        if (p->filter || !read_value(env, p->self, "video-params/gamma", gamma, sizeof(gamma)))
            return SDR;
    }
    if (!strcmp(gamma, "pq") || !strcmp(gamma, "hlg")) return HDR;
    // The decoder-open notification has no Java owner. A second simultaneous
    // window makes assignment ambiguous. Only use explicit mpv tags then.
    if (atomic_load(&attached) == 1 &&
        read_value(env, p->self, "hwdec-current", hw, sizeof(hw)) &&
        !strcmp(hw, "mediacodec") &&
        read_value(env, p->self, "video-dec-params/w", width, sizeof(width)) &&
        read_value(env, p->self, "video-dec-params/h", height, sizeof(height))) {
        int transfer = stream_transfer(atoi(width), atoi(height));
        if (transfer == 16) return TAG_PQ;
        if (transfer == 18) return TAG_HLG;
    }
    return SDR;
}

static void *observe(void *arg) {
    struct player *p = arg;
    JNIEnv *env = NULL;
    JavaVM *vm = p->vm;
    if ((*vm)->AttachCurrentThreadAsDaemon(vm, (void *)&env, NULL) != JNI_OK) return NULL;
    enum mode last = SDR;
    int stable = 0, attempts = 0;
    while (!atomic_load(&p->stop)) {
        enum mode next = source(env, p);
        if (next != last) {
            last = next;
            stable = attempts = 0;
        } else if (stable < 3) ++stable;
        if (stable >= 1 && !atomic_load(&p->stop)) {
            if (p->active && (next != p->active ||
                ANativeWindow_getBuffersDataSpace(p->window) != PQ_SPACE)) {
                restore(env, p);
            }
            if (next && !p->active && attempts < 3) {
                ++attempts;
                enable(env, p, next);
            }
        }
        for (int i = 0; i < (stable >= 3 ? 5 : 2) && !atomic_load(&p->stop); i++)
            usleep(50000);
    }
    if (p->active) restore(env, p);
    (*vm)->DetachCurrentThread(vm);
    return NULL;
}

static void release_player(JNIEnv *env, struct player *p) {
    if (p->window) ANativeWindow_release(p->window);
    if (p->self) (*env)->DeleteGlobalRef(env, p->self);
    free(p);
}

static void stop_observing(JNIEnv *env, jobject self) {
    pthread_mutex_lock(&lock);
    struct player **link = &players;
    while (*link && !(*env)->IsSameObject(env, (*link)->self, self)) link = &(*link)->next;
    struct player *p = *link;
    if (p) {
        *link = p->next;
        atomic_store(&p->stop, 1);
        pthread_join(p->thread, NULL);
        atomic_fetch_sub(&attached, 1);
        release_player(env, p);
    }
    pthread_mutex_unlock(&lock);
}

JNIEXPORT void JNICALL NAME(attachSurface)(JNIEnv *env, jobject self, jobject surface) {
    stop_observing(env, self);
    typedef void (*Fn)(JNIEnv *, jobject, jobject);
    ((Fn)LOOKUP(attachSurface))(env, self, surface);
    if (!surface || (*env)->ExceptionCheck(env)) return;
    struct player *p = calloc(1, sizeof(*p));
    if (!p) return;
    atomic_init(&p->stop, 0);
    p->window = ANativeWindow_fromSurface(env, surface);
    if (!p->window || (*env)->GetJavaVM(env, &p->vm) != JNI_OK ||
            !(p->self = (*env)->NewGlobalRef(env, self))) {
        release_player(env, p);
        return;
    }
    pthread_mutex_lock(&lock);
    atomic_fetch_add(&attached, 1);
    if (pthread_create(&p->thread, NULL, observe, p)) {
        atomic_fetch_sub(&attached, 1);
        release_player(env, p);
    } else {
        p->next = players;
        players = p;
    }
    pthread_mutex_unlock(&lock);
}
JNIEXPORT void JNICALL NAME(detachSurface)(JNIEnv *env, jobject self) {
    stop_observing(env, self);
    typedef void (*Fn)(JNIEnv *, jobject);
    ((Fn)LOOKUP(detachSurface))(env, self);
}
JNIEXPORT void JNICALL NAME(nativeDestroy)(JNIEnv *env, jobject self) {
    stop_observing(env, self);
    if (atomic_load(&attached) == 0) reset_stream_transfer();
    typedef void (*Fn)(JNIEnv *, jobject);
    ((Fn)LOOKUP(nativeDestroy))(env, self);
}
