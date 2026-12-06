// The Android Gradle plugin is put on the root classpath only when the app is built, so the
// platform-independent core can be built and tested without Google's Maven repository.
// Keep this version in step with `agp` in gradle/libs.versions.toml.
buildscript {
    repositories {
        google()
        mavenCentral()
    }
    dependencies {
        if (System.getenv("HABITAT_CORE_ONLY") == null) {
            classpath("com.android.tools.build:gradle:8.13.0")
        }
    }
}

plugins {
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.serialization) apply false
    alias(libs.plugins.kotlin.compose) apply false
}
