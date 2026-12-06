pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "habitat-field"
include(":core")

// The Android app needs the Android SDK and Google's Maven repository. Set
// HABITAT_CORE_ONLY=1 to build and test only the platform-independent core.
if (System.getenv("HABITAT_CORE_ONLY") == null) {
    include(":app")
}
