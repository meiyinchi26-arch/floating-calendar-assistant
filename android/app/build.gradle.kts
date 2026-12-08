plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

android {
    namespace = "app.floatingcalendar.assistant"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = "app.floatingcalendar.assistant"
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "0.1"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }      // phones; the emulator
    }
    buildFeatures { compose = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    // Used by the Windows tests too: the parsing cases and the stand-in for Google Calendar.
    sourceSets["androidTest"].assets.directories.add("../../tests/shared")
}

// The Python code is not duplicated: ../../core is copied into the build, under its package name.
val syncCore = tasks.register<Sync>("syncCore") {
    from(rootProject.file("../core")) { into("core") }
    exclude("**/__pycache__/**")
    into(layout.buildDirectory.dir("sharedPython"))
}

chaquopy {
    defaultConfig {
        version = "3.15"
        pip { install("tzdata") }        // Android has no time zone files that Python can read
    }
    sourceSets.getByName("main") { srcDir("build/sharedPython") }
}

// Chaquopy does not follow the task behind a source folder, so say it: without this the app has no Python code.
tasks.matching { it.name.startsWith("merge") && it.name.endsWith("PythonSources") }.configureEach { dependsOn(syncCore) }

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.06.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.12.4")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.10.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-savedstate:2.10.0")
    implementation("com.google.android.gms:play-services-auth:22.0.0")       // Google sign-in

    androidTestImplementation(platform("androidx.compose:compose-bom:2026.06.01"))
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
