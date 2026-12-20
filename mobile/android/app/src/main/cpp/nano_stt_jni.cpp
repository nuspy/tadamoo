// The JNI layer of NanoStt.kt: open a Cohere Transcribe 2 model from a GGUF file, recognize 16 kHz mono samples, close.
#include <jni.h>

#include <string>

#include "transcribe.h"

namespace {

void fail(JNIEnv * env, const char * what, transcribe_status st) {
    jclass cls = env->FindClass("java/lang/IllegalStateException");
    std::string msg = std::string(what) + ": " + transcribe_status_string(st);
    env->ThrowNew(cls, msg.c_str());
}

}  // namespace

extern "C" {

JNIEXPORT jlong JNICALL Java_app_basalt_basalt_1mobile_NanoStt_nativeOpen(JNIEnv * env, jclass, jstring path, jint threads) {
    const char * file = env->GetStringUTFChars(path, nullptr);
    transcribe_session_params sp;
    transcribe_session_params_init(&sp);
    sp.n_threads = threads;
    transcribe_session * session = nullptr;
    transcribe_status st = transcribe_open(file, nullptr, &sp, &session);
    env->ReleaseStringUTFChars(path, file);
    if (st != TRANSCRIBE_OK) {
        fail(env, "open", st);
        return 0;
    }
    return reinterpret_cast<jlong>(session);
}

// `lang` empty: the model names the language itself; a language the model does not know is an error that says so.
JNIEXPORT jstring JNICALL Java_app_basalt_basalt_1mobile_NanoStt_nativeRun(JNIEnv * env, jclass, jlong handle, jfloatArray pcm, jstring lang) {
    auto * session = reinterpret_cast<transcribe_session *>(handle);
    jsize n = env->GetArrayLength(pcm);
    jfloat * samples = env->GetFloatArrayElements(pcm, nullptr);
    const char * code = env->GetStringUTFChars(lang, nullptr);
    transcribe_run_params rp;
    transcribe_run_params_init(&rp);
    rp.language = code[0] ? code : nullptr;
    transcribe_status st = transcribe_run(session, samples, static_cast<int>(n), &rp);
    env->ReleaseStringUTFChars(lang, code);
    env->ReleaseFloatArrayElements(pcm, samples, JNI_ABORT);
    if (st != TRANSCRIBE_OK) {
        fail(env, st == TRANSCRIBE_ERR_UNSUPPORTED_LANGUAGE ? "language" : "run", st);
        return nullptr;
    }
    return env->NewStringUTF(transcribe_full_text(session));
}

JNIEXPORT void JNICALL Java_app_basalt_basalt_1mobile_NanoStt_nativeClose(JNIEnv *, jclass, jlong handle) {
    if (handle != 0) transcribe_close(reinterpret_cast<transcribe_session *>(handle));
}

}  // extern "C"
