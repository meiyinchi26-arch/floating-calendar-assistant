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
    // The parsing cases the Windows tests check too (tests/golden/parse_cases.json).
    sourceSets["androidTest"].assets.directories.add("../../tests/golden")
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

    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
