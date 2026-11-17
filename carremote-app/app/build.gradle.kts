import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
}

kotlin {
    compilerOptions {
        jvmTarget = JvmTarget.JVM_11
    }
}

// Nessuna libreria di interfaccia: viste Android semplici, cosi' gira anche su un Android 11 spoglio
// (autoradio senza servizi Google e con WebView vecchio).
dependencies {
    // Scanner QR (ZXing): nessun servizio Google, funziona anche senza Play Services
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}

android {
    namespace = "com.bigurka.carremote"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.bigurka.carremote"
        minSdk = 28
        targetSdk = 34
        versionCode = 10
        versionName = "0.7.1"
    }
    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
}
