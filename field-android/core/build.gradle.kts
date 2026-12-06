plugins {
    alias(libs.plugins.kotlin.jvm)
    alias(libs.plugins.kotlin.serialization)
}

// Bytecode for Java 17 (what Android's toolchain consumes), built with whatever JDK runs Gradle.
java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    api(libs.serialization.json)
    api(libs.coroutines.core)
    api(libs.okhttp)
    testImplementation(kotlin("test"))
    testImplementation(libs.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)
}

tasks.test {
    useJUnitPlatform()
    // Tests read the shared contract examples and test vectors from the repository.
    systemProperty("habitat.contracts", rootDir.resolve("../contracts").absolutePath)
    // -PkotlinRecordsOut=<file> writes Kotlin-made records for the Python validator to check.
    providers.gradleProperty("kotlinRecordsOut").orNull?.let { systemProperty("habitat.kotlinRecordsOut", it) }
}
