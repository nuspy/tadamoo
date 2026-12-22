plugins {
    id("com.android.application")
}

android {
    // The package of the watch app is the phone app's: the Wearable channel reaches only the app of the same package signed with the same key.
    namespace = "app.basalt.basalt_mobile.wear"
    compileSdk = 36

    defaultConfig {
        applicationId = "app.basalt.basalt_mobile"
        minSdk = 30
        targetSdk = 34
        versionCode = 54
        versionName = "5.4.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets["main"].kotlin.directories.add("../../wear_shared")

    buildTypes {
        release {
            // the phone app is signed with the debug key too; both must carry the same key
            signingConfig = signingConfigs.getByName("debug")
            isMinifyEnabled = false
        }
    }
}

dependencies {
    implementation("com.google.android.gms:play-services-wearable:19.0.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
